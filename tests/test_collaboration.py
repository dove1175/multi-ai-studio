"""Mixed-provider settings and orchestration tests; no real API or project .env access."""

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
from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError, ProviderNotAllowedError,
    ProviderNotFoundError, ProviderRateLimitError, ProviderResponseError,
)
from multi_ai_studio.domain.models import AgentConfig
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.groq import GroqProvider

GEMINI_KEY = "unit-test-gemini-key-not-real"
GROQ_KEY = "unit-test-groq-key-not-real"
GEMINI_MODEL = "gemini-3.1-flash-lite-001"
GROQ_MODEL = "openai/gpt-oss-120b"


class ProviderSelectionTests(unittest.TestCase):
    def test_global_provider_is_inherited_by_both_agents(self):
        for provider, keys in (
            ("mock", {}), ("gemini", {"GEMINI_API_KEY": GEMINI_KEY}),
            ("groq", {"GROQ_API_KEY": GROQ_KEY}),
        ):
            with self.subTest(provider=provider):
                settings = Settings.from_env({"STUDIO_PROVIDER": provider, **keys})
                self.assertEqual([agent.provider_id for agent in build_agents(settings)],
                                 [provider, provider])
                self.assertEqual(settings.required_provider_ids, (provider,))

    def test_single_override_changes_only_the_selected_agent(self):
        settings = Settings.from_env({
            "STUDIO_PROVIDER": "groq", "STUDIO_PLANNER_PROVIDER": "gemini",
            "GEMINI_API_KEY": GEMINI_KEY, "GROQ_API_KEY": GROQ_KEY,
        })
        self.assertEqual([agent.provider_id for agent in build_agents(settings)], ["gemini", "groq"])

    def test_blank_overrides_inherit_global_provider(self):
        settings = Settings.from_env({
            "STUDIO_PROVIDER": "groq", "GROQ_API_KEY": GROQ_KEY,
            "STUDIO_PLANNER_PROVIDER": "", "STUDIO_REVIEWER_PROVIDER": "   ",
        })
        self.assertEqual((settings.planner_provider, settings.reviewer_provider), ("groq", "groq"))

    def test_overridden_unused_global_provider_does_not_require_a_key(self):
        settings = Settings(
            provider_id="gemini", planner_provider_id="mock", reviewer_provider_id="mock"
        )
        with patch("multi_ai_studio.bootstrap.GeminiProvider") as gemini_factory:
            service = build_service(settings)
        gemini_factory.assert_not_called()
        conversation = service.start_conversation()
        result = service.run_turn(conversation.conversation_id, "offline", build_agents(settings))
        self.assertEqual([message.provider_id for message in result.messages], ["mock", "mock"])

    def test_only_effectively_selected_providers_require_credentials(self):
        with self.assertRaises(ValueError) as caught:
            Settings.from_env({
                "STUDIO_PROVIDER": "mock",
                "STUDIO_PLANNER_PROVIDER": "gemini", "GEMINI_API_KEY": GEMINI_KEY,
                "STUDIO_REVIEWER_PROVIDER": "groq",
            })
        self.assertIn("GROQ_API_KEY", str(caught.exception))
        self.assertNotIn(GEMINI_KEY, str(caught.exception))

    def test_unknown_agent_provider_is_rejected_before_adapter_creation(self):
        settings = Settings(
            provider_id="gemini", gemini_api_key=GEMINI_KEY, reviewer_provider_id="unknown"
        )
        with (
            patch("multi_ai_studio.bootstrap.GeminiProvider") as factory,
            self.assertRaises(ProviderNotFoundError),
        ):
            build_service(settings)
        factory.assert_not_called()

    def test_groq_model_allowlist_is_enforced_during_bootstrap(self):
        with self.assertRaises(ProviderNotAllowedError):
            build_service(Settings(
                provider_id="groq", groq_api_key=GROQ_KEY, groq_model="another-model"
            ))

    def test_both_keys_are_excluded_from_settings_repr(self):
        settings = Settings(
            planner_provider_id="gemini", reviewer_provider_id="groq",
            gemini_api_key=GEMINI_KEY, groq_api_key=GROQ_KEY,
        )
        self.assertNotIn(GEMINI_KEY, repr(settings))
        self.assertNotIn(GROQ_KEY, repr(settings))

    def test_dotenv_agent_selection_can_be_overridden_without_modifying_file(self):
        with tempfile.TemporaryDirectory(prefix="multi-ai-studio-collaboration-") as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text(
                f"STUDIO_PROVIDER=mock\nSTUDIO_PLANNER_PROVIDER=gemini\n"
                f"STUDIO_REVIEWER_PROVIDER=groq\nGEMINI_API_KEY={GEMINI_KEY}\n"
                f"GROQ_API_KEY={GROQ_KEY}\n",
                encoding="utf-8",
            )
            before = env_file.read_bytes()
            settings = Settings.from_env(
                {"STUDIO_REVIEWER_PROVIDER": "mock"}, env_file=env_file
            )
            self.assertEqual((settings.planner_provider, settings.reviewer_provider),
                             ("gemini", "mock"))
            self.assertEqual(env_file.read_bytes(), before)

    def test_invalid_groq_timeout_is_rejected_without_echoing_the_value(self):
        for timeout in ("0", "-1", "inf", "nan", GROQ_KEY):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError) as caught:
                Settings.from_env({"GROQ_TIMEOUT_SECONDS": timeout})
            self.assertNotIn(GROQ_KEY, str(caught.exception))


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("socket.socket", side_effect=AssertionError("real network forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.calls = []
        self.gemini_requests = []
        self.groq_requests = []
        self.gemini_status = 200
        self.groq_status = 200
        self.values = {
            "STUDIO_PROVIDER": "mock",
            "STUDIO_PLANNER_PROVIDER": "gemini",
            "STUDIO_REVIEWER_PROVIDER": "groq",
            "GEMINI_API_KEY": GEMINI_KEY,
            "GROQ_API_KEY": GROQ_KEY,
        }
        self.gemini = GeminiProvider(
            GEMINI_KEY, transport=httpx.MockTransport(self.handle_gemini)
        )
        self.groq = GroqProvider(
            GROQ_KEY, transport=httpx.MockTransport(self.handle_groq)
        )

    def handle_gemini(self, request):
        self.calls.append("gemini")
        self.gemini_requests.append(json.loads(request.content))
        if self.gemini_status != 200:
            return httpx.Response(self.gemini_status, text=GEMINI_KEY)
        return httpx.Response(200, json={
            "modelVersion": GEMINI_MODEL,
            "candidates": [{"content": {"parts": [
                {"text": f"complete planner answer {len(self.gemini_requests)}"}
            ]}, "finishReason": "STOP"}],
        })

    def handle_groq(self, request):
        self.calls.append("groq")
        self.groq_requests.append(json.loads(request.content))
        if self.groq_status != 200:
            return httpx.Response(self.groq_status, text=GROQ_KEY)
        return httpx.Response(200, json={
            "model": GROQ_MODEL, "service_tier": "on_demand",
            "choices": [{"message": {
                "role": "assistant", "content": f"reviewer answer {len(self.groq_requests)}"
            }, "finish_reason": "stop"}],
        })

    def service(self, **overrides):
        settings = Settings.from_env({**self.values, **overrides})
        with (
            patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=self.gemini),
            patch("multi_ai_studio.bootstrap.GroqProvider", return_value=self.groq),
        ):
            service = build_service(settings)
        return service, build_agents(settings)

    def test_full_planner_answer_and_user_context_reach_groq_reviewer(self):
        service, agents = self.service()
        conversation = service.start_conversation()
        result = service.run_turn(conversation.conversation_id, "user requirements", agents)
        self.assertEqual(self.calls, ["gemini", "groq"])
        body = self.groq_requests[0]
        text = json.dumps(body["messages"])
        self.assertIn("user requirements", text)
        self.assertIn("complete planner answer 1", text)
        self.assertIn("provider:gemini", text)
        self.assertIn(GEMINI_MODEL, text)
        self.assertEqual([m.provider_id for m in result.messages], ["gemini", "groq"])
        self.assertEqual([m.model_name for m in result.messages], [GEMINI_MODEL, GROQ_MODEL])
        saved = service.get_conversation(conversation.conversation_id)
        self.assertEqual(saved.messages[1:], result.messages)

    def test_follow_up_preserves_both_providers_previous_answers(self):
        service, agents = self.service()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "first question", agents)
        service.run_turn(conversation.conversation_id, "follow-up question", agents)
        self.assertEqual(self.calls, ["gemini", "groq", "gemini", "groq"])
        for body in (self.gemini_requests[1], self.groq_requests[1]):
            text = json.dumps(body)
            for expected in ("first question", "complete planner answer 1",
                             "reviewer answer 1", "follow-up question"):
                self.assertIn(expected, text)
        self.assertIn("complete planner answer 2", json.dumps(self.groq_requests[1]))
        self.assertEqual(len(service.get_conversation(conversation.conversation_id).messages), 6)

    def test_history_limit_keeps_current_planner_answer(self):
        service, agents = self.service(STUDIO_MAX_HISTORY_MESSAGES="1")
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "old question", agents)
        service.run_turn(conversation.conversation_id, "new question", agents)
        text = json.dumps(self.groq_requests[1])
        self.assertIn("new question", text)
        self.assertIn("complete planner answer 2", text)
        self.assertIn("reviewer answer 1", text)
        self.assertNotIn("old question", text)

    def test_other_conversations_are_isolated(self):
        service, agents = self.service()
        first, second = service.start_conversation(), service.start_conversation()
        service.run_turn(first.conversation_id, "private first conversation", agents)
        service.run_turn(second.conversation_id, "independent second question", agents)
        self.assertNotIn("private first conversation", json.dumps(self.groq_requests[1]))
        self.assertIn("independent second question", json.dumps(self.groq_requests[1]))

    def test_reviewer_429_rolls_back_turn_and_does_not_retry_or_fall_back(self):
        service, agents = self.service()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "saved turn", agents)
        before = service.get_conversation(conversation.conversation_id)
        self.groq_status = 429
        with self.assertRaises(ProviderRateLimitError):
            service.run_turn(conversation.conversation_id, "failed turn", agents)
        self.assertEqual(service.get_conversation(conversation.conversation_id), before)
        self.assertEqual(self.calls, ["gemini", "groq", "gemini", "groq"])

    def test_planner_auth_failure_stops_before_reviewer(self):
        service, agents = self.service()
        conversation = service.start_conversation()
        self.gemini_status = 401
        with self.assertRaises(ProviderAuthenticationError):
            service.run_turn(conversation.conversation_id, "failed turn", agents)
        self.assertEqual(self.calls, ["gemini"])
        self.assertEqual(service.get_conversation(conversation.conversation_id).messages, ())

    def test_cli_outputs_each_actual_provider_and_reported_model(self):
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("multi_ai_studio.config.dotenv_values", return_value=self.values),
            patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=self.gemini),
            patch("multi_ai_studio.bootstrap.GroqProvider", return_value=self.groq),
            redirect_stdout(output), redirect_stderr(errors),
        ):
            code = main(["--prompt", "collaboration demo"])
        self.assertEqual(code, 0)
        self.assertEqual(errors.getvalue(), "")
        text = output.getvalue()
        self.assertIn(f"planner [provider=gemini model={GEMINI_MODEL}]", text)
        self.assertIn(f"reviewer [provider=groq model={GROQ_MODEL}]", text)
        self.assertLess(text.index("planner [provider="), text.index("reviewer [provider="))
        self.assertNotIn(GEMINI_KEY, text)
        self.assertNotIn(GROQ_KEY, text)

    def test_cli_error_keeps_key_hidden_and_reports_groq_failure(self):
        self.groq_status = 429
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("multi_ai_studio.config.dotenv_values", return_value=self.values),
            patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=self.gemini),
            patch("multi_ai_studio.bootstrap.GroqProvider", return_value=self.groq),
            redirect_stdout(output), redirect_stderr(errors),
        ):
            code = main(["--prompt", "failed collaboration"])
        self.assertEqual(code, 1)
        self.assertIn("Groq", errors.getvalue())
        self.assertIn("429", errors.getvalue())
        text = output.getvalue() + errors.getvalue()
        self.assertNotIn(GEMINI_KEY, text)
        self.assertNotIn(GROQ_KEY, text)
        self.assertEqual(self.calls, ["gemini", "groq"])

    def test_groq_global_selection_creates_one_shared_adapter(self):
        settings = Settings(provider_id="groq", groq_api_key=GROQ_KEY)
        with (
            patch("multi_ai_studio.bootstrap.GroqProvider", return_value=self.groq) as factory,
            patch("multi_ai_studio.bootstrap.GeminiProvider") as unused,
        ):
            service = build_service(settings)
        factory.assert_called_once_with(
            api_key=GROQ_KEY, model=GROQ_MODEL, timeout_seconds=30.0,
            max_completion_tokens=2048,
        )
        unused.assert_not_called()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "both Groq", build_agents(settings))
        self.assertEqual(self.calls, ["groq", "groq"])

    def test_gemini_reported_unexpected_model_is_rejected(self):
        provider = GeminiProvider(GEMINI_KEY, transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={
                "modelVersion": "unexpected-model",
                "candidates": [{"content": {"parts": [{"text": "answer"}]}}],
            })
        ))
        from multi_ai_studio.domain.models import GenerationRequest, Message, Role

        with self.assertRaises(ProviderResponseError):
            provider.generate(GenerationRequest(
                AgentConfig("planner", "plan", "gemini"), (Message(Role.USER, "question"),)
            ))


if __name__ == "__main__":
    unittest.main()
