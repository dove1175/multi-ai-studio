"""Termination and output-budget tests use fake keys and in-memory HTTP only."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx

from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.cli import main
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import ProviderOutputLimitError, ProviderResponseError
from multi_ai_studio.domain.models import AgentConfig, GenerationRequest, Message, Role
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.groq import GroqProvider

GEMINI_KEY = "unit-test-gemini-key-not-real"
GROQ_KEY = "unit-test-groq-key-not-real"


def groq_response(reason="stop", content="reviewer answer", usage=None):
    body = {
        "model": "openai/gpt-oss-120b",
        "choices": [{"finish_reason": reason, "message": {"content": content}}],
    }
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


def gemini_response(reason="STOP", content="planner answer"):
    candidate = {"finishReason": reason}
    if content is not None:
        candidate["content"] = {"parts": [{"text": content}]}
    return httpx.Response(200, json={
        "modelVersion": "gemini-3.1-flash-lite", "candidates": [candidate]
    })


class OutputLimitSettingsTests(unittest.TestCase):
    def test_defaults_preserve_the_previous_2048_token_budget(self):
        settings = Settings.from_env({})
        self.assertEqual(settings.groq_max_completion_tokens, 2048)
        self.assertEqual(settings.gemini_max_output_tokens, 2048)

    def test_env_values_are_parsed_and_existing_file_is_not_changed(self):
        with tempfile.TemporaryDirectory(prefix="studio-output-limits-") as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text(
                "GROQ_MAX_COMPLETION_TOKENS=2048\nGEMINI_MAX_OUTPUT_TOKENS=1024\n",
                encoding="utf-8",
            )
            before = env_file.read_bytes()
            settings = Settings.from_env(
                {"GROQ_MAX_COMPLETION_TOKENS": "4096"}, env_file=env_file
            )
            self.assertEqual(settings.groq_max_completion_tokens, 4096)
            self.assertEqual(settings.gemini_max_output_tokens, 1024)
            self.assertEqual(env_file.read_bytes(), before)

    def test_invalid_or_excessive_budgets_are_rejected_without_echoing_values(self):
        for name in ("GROQ_MAX_COMPLETION_TOKENS", "GEMINI_MAX_OUTPUT_TOKENS"):
            for value in ("0", "-1", "65537", "1.5", "inf", "nan", "", GROQ_KEY):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(ValueError) as caught:
                        Settings.from_env({name: value})
                    self.assertIn(name, str(caught.exception))
                    self.assertNotIn(GROQ_KEY, str(caught.exception))
        for field in ("groq_max_completion_tokens", "gemini_max_output_tokens"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                Settings(**{field: True})

    def test_documented_model_maximum_is_accepted_as_a_setting(self):
        settings = Settings.from_env({
            "GROQ_MAX_COMPLETION_TOKENS": "65536", "GEMINI_MAX_OUTPUT_TOKENS": "65536"
        })
        self.assertEqual(settings.groq_max_completion_tokens, 65536)
        self.assertEqual(settings.gemini_max_output_tokens, 65536)


class OutputLimitProviderTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("socket.socket", side_effect=AssertionError("real network forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.requests = []

    def request(self, provider):
        return GenerationRequest(
            AgentConfig("reviewer", "Review the plan.", provider),
            (Message(Role.USER, "user requirements"),),
        )

    def transport(self, response):
        def record(request):
            self.requests.append(request)
            return response
        return httpx.MockTransport(record)

    def test_groq_length_preserves_partial_text_termination_and_usage(self):
        provider = GroqProvider(
            GROQ_KEY, max_completion_tokens=2048,
            transport=self.transport(groq_response("length", "unfinished sentence", {
                "completion_tokens": 2048,
                "completion_tokens_details": {"reasoning_tokens": 1400},
            })),
        )
        result = provider.generate(self.request("groq"))
        self.assertEqual(result.content, "unfinished sentence")
        self.assertEqual(result.finish_reason, "length")
        self.assertEqual(result.output_token_limit, 2048)
        self.assertEqual(result.completion_tokens, 2048)
        self.assertEqual(result.reasoning_tokens, 1400)
        self.assertTrue(result.is_truncated)
        self.assertEqual(len(self.requests), 1)

    def test_groq_configured_budget_is_sent_without_changing_model_or_tier(self):
        provider = GroqProvider(
            GROQ_KEY, max_completion_tokens=4096,
            transport=self.transport(groq_response()),
        )
        result = provider.generate(self.request("groq"))
        body = json.loads(self.requests[0].content)
        self.assertEqual(body["max_completion_tokens"], 4096)
        self.assertEqual(body["model"], "openai/gpt-oss-120b")
        self.assertEqual(body["service_tier"], "on_demand")
        self.assertFalse(body["include_reasoning"])
        self.assertEqual(result.output_token_limit, 4096)
        self.assertFalse(result.is_truncated)

    def test_stop_is_not_inferred_to_be_truncation_from_text_or_usage(self):
        provider = GroqProvider(
            GROQ_KEY, max_completion_tokens=64,
            transport=self.transport(groq_response("stop", "sentence without punctuation", {
                "completion_tokens": 64
            })),
        )
        result = provider.generate(self.request("groq"))
        self.assertEqual(result.finish_reason, "stop")
        self.assertFalse(result.is_truncated)

    def test_missing_finish_reason_and_usage_remain_unknown(self):
        result = GroqProvider(
            GROQ_KEY, transport=self.transport(groq_response(None))
        ).generate(self.request("groq"))
        self.assertIsNone(result.finish_reason)
        self.assertIsNone(result.completion_tokens)
        self.assertIsNone(result.reasoning_tokens)
        self.assertFalse(result.is_truncated)

    def test_groq_empty_token_limited_output_has_an_actionable_error_without_retry(self):
        for content in ("", " ", None):
            self.requests.clear()
            with self.subTest(content=content):
                provider = GroqProvider(
                    GROQ_KEY, max_completion_tokens=32,
                    transport=self.transport(groq_response("length", content)),
                )
                with self.assertRaises(ProviderOutputLimitError) as caught:
                    provider.generate(self.request("groq"))
                self.assertEqual(caught.exception.finish_reason, "length")
                self.assertEqual(caught.exception.output_token_limit, 32)
                self.assertIn("GROQ_MAX_COMPLETION_TOKENS", str(caught.exception))
                self.assertNotIn(GROQ_KEY, str(caught.exception))
                self.assertEqual(len(self.requests), 1)

    def test_gemini_max_tokens_is_recorded_and_custom_budget_is_sent(self):
        provider = GeminiProvider(
            GEMINI_KEY, max_output_tokens=1024,
            transport=self.transport(gemini_response("MAX_TOKENS", "partial plan")),
        )
        result = provider.generate(self.request("gemini"))
        body = json.loads(self.requests[0].content)
        self.assertEqual(body["generationConfig"]["maxOutputTokens"], 1024)
        self.assertEqual(result.finish_reason, "MAX_TOKENS")
        self.assertEqual(result.output_token_limit, 1024)
        self.assertEqual(result.content, "partial plan")
        self.assertTrue(result.is_truncated)
        self.assertEqual(len(self.requests), 1)

    def test_gemini_empty_token_limited_candidate_reports_budget_exhaustion(self):
        provider = GeminiProvider(
            GEMINI_KEY, max_output_tokens=32,
            transport=self.transport(gemini_response("MAX_TOKENS", None)),
        )
        with self.assertRaises(ProviderOutputLimitError) as caught:
            provider.generate(self.request("gemini"))
        self.assertEqual(caught.exception.finish_reason, "MAX_TOKENS")
        self.assertIn("GEMINI_MAX_OUTPUT_TOKENS", str(caught.exception))
        self.assertEqual(len(self.requests), 1)

    def test_both_adapters_validate_budget_before_http(self):
        for provider, argument in (
            (GroqProvider, "max_completion_tokens"), (GeminiProvider, "max_output_tokens")
        ):
            for value in (0, -1, 65537, True, 1.5):
                with self.subTest(provider=provider.__name__, value=value):
                    with self.assertRaises(ValueError):
                        provider("fake-key", **{argument: value})
        self.assertEqual(self.requests, [])

    def test_malformed_usage_does_not_leak_vendor_data(self):
        for usage in (
            {"completion_tokens": -1},
            {"completion_tokens": GROQ_KEY},
            {"completion_tokens_details": {"reasoning_tokens": True}},
        ):
            with self.subTest(usage=usage), self.assertRaises(ProviderResponseError) as caught:
                GroqProvider(
                    GROQ_KEY, transport=self.transport(groq_response(usage=usage))
                ).generate(self.request("groq"))
            self.assertNotIn(GROQ_KEY, str(caught.exception))


class OutputLimitCollaborationTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("socket.socket", side_effect=AssertionError("real network forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.calls = []
        self.groq_bodies = []
        self.gemini_bodies = []
        self.planner_reason = "STOP"
        self.reviewer_reason = "length"
        self.reviewer_text = "unfinished reviewer sentence"
        self.values = {
            "STUDIO_PROVIDER": "mock",
            "STUDIO_PLANNER_PROVIDER": "gemini", "STUDIO_REVIEWER_PROVIDER": "groq",
            "GEMINI_API_KEY": GEMINI_KEY, "GROQ_API_KEY": GROQ_KEY,
            "GEMINI_MAX_OUTPUT_TOKENS": "1024", "GROQ_MAX_COMPLETION_TOKENS": "4096",
        }
        self.gemini = GeminiProvider(
            GEMINI_KEY, max_output_tokens=1024,
            transport=httpx.MockTransport(self.handle_gemini),
        )
        self.groq = GroqProvider(
            GROQ_KEY, max_completion_tokens=4096,
            transport=httpx.MockTransport(self.handle_groq),
        )

    def handle_gemini(self, request):
        self.calls.append("gemini")
        self.gemini_bodies.append(json.loads(request.content))
        return gemini_response(self.planner_reason)

    def handle_groq(self, request):
        self.calls.append("groq")
        self.groq_bodies.append(json.loads(request.content))
        return groq_response(self.reviewer_reason, self.reviewer_text, {
            "completion_tokens": 4096,
            "completion_tokens_details": {"reasoning_tokens": 2600},
        })

    def factories(self):
        return (
            patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=self.gemini),
            patch("multi_ai_studio.bootstrap.GroqProvider", return_value=self.groq),
        )

    def service(self):
        gemini_patch, groq_patch = self.factories()
        settings = Settings.from_env(self.values)
        with gemini_patch as gemini_factory, groq_patch as groq_factory:
            service = build_service(settings)
        self.assertEqual(gemini_factory.call_args.kwargs["max_output_tokens"], 1024)
        self.assertEqual(groq_factory.call_args.kwargs["max_completion_tokens"], 4096)
        return service, build_agents(settings)

    def run_cli(self):
        output, errors = io.StringIO(), io.StringIO()
        gemini_patch, groq_patch = self.factories()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("multi_ai_studio.config.dotenv_values", return_value=self.values),
            gemini_patch, groq_patch, redirect_stdout(output), redirect_stderr(errors),
        ):
            code = main(["--prompt", "test collaboration"])
        return code, output.getvalue(), errors.getvalue()

    def test_partial_response_metadata_is_saved_without_automatic_continuation(self):
        service, agents = self.service()
        conversation = service.start_conversation()
        result = service.run_turn(conversation.conversation_id, "question", agents)
        reviewer = result.messages[1]
        self.assertTrue(reviewer.is_truncated)
        self.assertEqual(reviewer.finish_reason, "length")
        self.assertEqual(reviewer.output_token_limit, 4096)
        self.assertEqual(reviewer.completion_tokens, 4096)
        self.assertEqual(reviewer.reasoning_tokens, 2600)
        self.assertEqual(service.get_conversation(conversation.conversation_id).messages[-1], reviewer)
        self.assertEqual(self.calls, ["gemini", "groq"])

    def test_truncated_planner_is_marked_as_incomplete_in_reviewer_context(self):
        self.planner_reason = "MAX_TOKENS"
        self.reviewer_reason = "stop"
        service, agents = self.service()
        conversation = service.start_conversation()
        result = service.run_turn(conversation.conversation_id, "question", agents)
        text = json.dumps(self.groq_bodies[0]["messages"], ensure_ascii=False)
        self.assertIn("planner answer", text)
        self.assertIn("토큰 한도로 잘렸습니다", text)
        self.assertTrue(result.messages[0].is_truncated)
        self.assertFalse(result.messages[1].is_truncated)
        self.assertEqual(self.calls, ["gemini", "groq"])

    def test_follow_up_keeps_truncation_status_in_gemini_context(self):
        service, agents = self.service()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "first question", agents)
        self.reviewer_reason = "stop"
        service.run_turn(conversation.conversation_id, "follow-up", agents)
        text = json.dumps(self.gemini_bodies[1]["contents"], ensure_ascii=False)
        self.assertIn("unfinished reviewer sentence", text)
        self.assertIn("토큰 한도로 잘렸습니다", text)
        self.assertEqual(self.calls, ["gemini", "groq", "gemini", "groq"])

    def test_cli_shows_finish_reason_budget_usage_and_truncation_warning(self):
        code, output, errors = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(errors, "")
        self.assertIn("finish_reason=length", output)
        self.assertIn("output_token_limit=4096", output)
        self.assertIn("completion_tokens=4096", output)
        self.assertIn("reasoning_tokens=2600", output)
        self.assertIn("[응답 잘림]", output)
        self.assertIn("GROQ_MAX_COMPLETION_TOKENS", output)
        self.assertIn("자동 재호출하지 않습니다", output)
        self.assertNotIn(GEMINI_KEY, output)
        self.assertNotIn(GROQ_KEY, output)
        self.assertEqual(self.calls, ["gemini", "groq"])

    def test_cli_stop_and_unknown_finish_reasons_do_not_claim_truncation(self):
        for reason, expected in (("stop", "stop"), (None, "unknown")):
            self.calls.clear()
            self.reviewer_reason = reason
            with self.subTest(reason=reason):
                code, output, errors = self.run_cli()
                self.assertEqual(code, 0)
                self.assertEqual(errors, "")
                self.assertIn("finish_reason=" + expected, output)
                self.assertNotIn("[응답 잘림]", output)
                self.assertEqual(self.calls, ["gemini", "groq"])

    def test_empty_token_limited_turn_is_not_saved_and_previous_history_is_preserved(self):
        self.reviewer_reason = "stop"
        service, agents = self.service()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "saved question", agents)
        before = service.get_conversation(conversation.conversation_id)
        self.reviewer_reason = "length"
        self.reviewer_text = ""
        with self.assertRaises(ProviderOutputLimitError):
            service.run_turn(conversation.conversation_id, "failed question", agents)
        self.assertEqual(service.get_conversation(conversation.conversation_id), before)
        self.assertEqual(self.calls, ["gemini", "groq", "gemini", "groq"])

    def test_cli_empty_token_limited_output_reports_reason_without_retry(self):
        self.reviewer_text = ""
        code, output, errors = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("finish_reason=length", errors)
        self.assertIn("output_token_limit=4096", errors)
        self.assertIn("GROQ_MAX_COMPLETION_TOKENS", errors)
        self.assertNotIn(GEMINI_KEY, output + errors)
        self.assertNotIn(GROQ_KEY, output + errors)
        self.assertEqual(self.calls, ["gemini", "groq"])


if __name__ == "__main__":
    unittest.main()
