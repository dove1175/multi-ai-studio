"""Gemini contract tests: every HTTP request uses an in-memory transport."""

import io
import json
import os
import traceback
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import httpx

from multi_ai_studio.bootstrap import build_service
from multi_ai_studio.cli import main
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderNotAllowedError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from multi_ai_studio.domain.models import (
    AgentConfig,
    GenerationRequest,
    Message,
    ProviderCost,
    Role,
)
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.services.conversation import ConversationService

FAKE_KEY = "unit-test-key-not-a-real-credential"


def successful_response(text: str = "generated answer") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}
            ]
        },
    )


class GeminiProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        no_network = patch("socket.socket", side_effect=AssertionError("real network forbidden"))
        no_network.start()
        self.addCleanup(no_network.stop)
        self.requests: list[httpx.Request] = []
        self.request = GenerationRequest(
            agent=AgentConfig("reviewer", "Review the earlier plan.", "gemini"),
            messages=(
                Message(Role.SYSTEM, "Review the earlier plan."),
                Message(Role.USER, "Design a cloud platform."),
                Message(Role.ASSISTANT, "planner answer", agent_id="planner"),
            ),
        )

    def provider(self, handler=None, **kwargs) -> GeminiProvider:
        def record(request):
            self.requests.append(request)
            return handler(request) if handler is not None else successful_response()

        return GeminiProvider(FAKE_KEY, transport=httpx.MockTransport(record), **kwargs)

    def test_official_endpoint_headers_and_payload_preserve_agent_context(self) -> None:
        result = self.provider().generate(self.request)
        self.assertEqual(result.content, "generated answer")
        self.assertEqual(result.provider_id, "gemini")
        sent = self.requests[0]
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.url.host, "generativelanguage.googleapis.com")
        self.assertEqual(sent.url.path, "/v1beta/models/gemini-3.1-flash-lite:generateContent")
        self.assertEqual(sent.url.query, b"")
        self.assertEqual(sent.headers["x-goog-api-key"], FAKE_KEY)
        body = json.loads(sent.content)
        self.assertNotIn(FAKE_KEY, sent.content.decode())
        self.assertEqual(
            body["systemInstruction"]["parts"], [{"text": self.request.agent.system_prompt}]
        )
        self.assertEqual(body["contents"][0]["role"], "user")
        self.assertEqual(
            body["contents"][0]["parts"],
            [{"text": "Design a cloud platform."}, {"text": "[agent:planner]\nplanner answer"}],
        )
        self.assertEqual(set(body), {"systemInstruction", "contents", "generationConfig"})
        self.assertEqual(body["generationConfig"]["candidateCount"], 1)

    def test_own_history_uses_model_role_and_other_agent_is_user_context(self) -> None:
        request = GenerationRequest(
            self.request.agent,
            (
                Message(Role.USER, "first question"),
                Message(Role.ASSISTANT, "own previous answer", agent_id="reviewer"),
                Message(Role.USER, "follow-up"),
                Message(Role.ASSISTANT, "other agent answer", agent_id="planner"),
            ),
        )
        self.provider().generate(request)
        contents = json.loads(self.requests[0].content)["contents"]
        self.assertEqual([item["role"] for item in contents], ["user", "model", "user"])
        self.assertIn("reviewer", contents[1]["parts"][0]["text"])
        self.assertIn("planner", contents[2]["parts"][1]["text"])

    def test_truncated_history_starting_with_model_is_accepted_as_context(self) -> None:
        request = GenerationRequest(
            self.request.agent,
            (
                Message(Role.ASSISTANT, "orphaned prior answer", agent_id="reviewer"),
                Message(Role.USER, "new question"),
            ),
        )
        self.provider().generate(request)
        contents = json.loads(self.requests[0].content)["contents"]
        self.assertEqual(len(contents), 1)
        self.assertEqual(contents[0]["role"], "user")
        self.assertIn("orphaned prior answer", contents[0]["parts"][0]["text"])

    def test_no_user_context_is_rejected_without_http(self) -> None:
        request = GenerationRequest(
            self.request.agent, (Message(Role.SYSTEM, "only a system instruction"),)
        )
        with self.assertRaises(ProviderResponseError):
            self.provider().generate(request)
        self.assertEqual(self.requests, [])

    def test_only_the_verified_free_tier_model_is_allowed(self) -> None:
        for model in (
            "gemini-3.1-pro-preview",
            "gemini-3.1-flash-lite-preview",
            "models/gemini-3.1-flash-lite",
            "../../other-model",
        ):
            with self.subTest(model=model), self.assertRaises(ProviderNotAllowedError):
                GeminiProvider(FAKE_KEY, model=model)
        self.assertEqual(self.provider().metadata.cost, ProviderCost.FREE)
        self.assertEqual(self.requests, [])

    def test_empty_or_multiline_keys_are_rejected(self) -> None:
        for key in ("", "   ", "invalid\nheader", "invalid\rheader"):
            with self.subTest(key=key), self.assertRaises(ProviderAuthenticationError):
                GeminiProvider(key)
        self.assertNotIn(FAKE_KEY, repr(self.provider()))

    def test_timeout_is_sent_to_the_http_client(self) -> None:
        self.provider(timeout_seconds=0.25).generate(self.request)
        self.assertEqual(self.requests[0].extensions["timeout"]["read"], 0.25)
        self.assertEqual(self.requests[0].extensions["timeout"]["connect"], 0.25)

    def test_invalid_timeouts_are_rejected_before_http(self) -> None:
        for timeout in (0, -1, float("inf"), float("nan"), True):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.provider(timeout_seconds=timeout)
        self.assertEqual(self.requests, [])

    def test_429_is_sanitized_and_never_retried_or_routed_elsewhere(self) -> None:
        provider = self.provider(lambda _: httpx.Response(429, text=FAKE_KEY))
        with self.assertRaises(ProviderRateLimitError) as caught:
            provider.generate(self.request)
        self.assertIn("429", str(caught.exception))
        self.assertNotIn(FAKE_KEY, str(caught.exception))
        self.assertEqual(len(self.requests), 1)

    def test_authentication_http_errors_are_sanitized(self) -> None:
        for status in (401, 403):
            with self.subTest(status=status):
                with self.assertRaises(ProviderAuthenticationError) as caught:
                    self.provider(lambda _, code=status: httpx.Response(code, text=FAKE_KEY)).generate(
                        self.request
                    )
                self.assertNotIn(FAKE_KEY, str(caught.exception))
        self.assertEqual(len(self.requests), 2)

    def test_legacy_400_invalid_key_is_an_authentication_error(self) -> None:
        response = httpx.Response(
            400,
            json={"error": {"message": FAKE_KEY, "details": [{"reason": "API_KEY_INVALID"}]}},
        )
        with self.assertRaises(ProviderAuthenticationError) as caught:
            self.provider(lambda _: response).generate(self.request)
        self.assertNotIn(FAKE_KEY, str(caught.exception))

    def test_408_and_504_are_timeout_errors(self) -> None:
        for status in (408, 504):
            with self.subTest(status=status), self.assertRaises(ProviderTimeoutError):
                self.provider(lambda _, code=status: httpx.Response(code, text=FAKE_KEY)).generate(
                    self.request
                )
        self.assertEqual(len(self.requests), 2)

    def test_transport_timeout_does_not_expose_vendor_error_or_key(self) -> None:
        def timeout(request):
            raise httpx.ReadTimeout("vendor details: " + FAKE_KEY, request=request)

        with self.assertRaises(ProviderTimeoutError) as caught:
            self.provider(timeout).generate(self.request)
        rendered = "".join(traceback.format_exception(caught.exception))
        self.assertNotIn(FAKE_KEY, rendered)
        self.assertEqual(len(self.requests), 1)

    def test_connection_failure_is_sanitized_without_retry(self) -> None:
        def fail(request):
            raise httpx.ConnectError("vendor details: " + FAKE_KEY, request=request)

        with self.assertRaises(ProviderConnectionError) as caught:
            self.provider(fail).generate(self.request)
        self.assertNotIn(FAKE_KEY, "".join(traceback.format_exception(caught.exception)))
        self.assertEqual(len(self.requests), 1)

    def test_redirects_are_not_followed(self) -> None:
        provider = self.provider(
            lambda _: httpx.Response(302, headers={"location": "https://example.invalid/other"})
        )
        with self.assertRaises(ProviderResponseError):
            provider.generate(self.request)
        self.assertEqual(len(self.requests), 1)

    def test_other_http_errors_do_not_echo_body_or_fall_back(self) -> None:
        for status in (400, 404, 500, 503):
            with self.subTest(status=status), self.assertRaises(ProviderResponseError) as caught:
                self.provider(lambda _, code=status: httpx.Response(code, text=FAKE_KEY)).generate(
                    self.request
                )
            self.assertNotIn(FAKE_KEY, str(caught.exception))
        self.assertEqual(len(self.requests), 4)

    def test_malformed_and_blocked_responses_are_rejected(self) -> None:
        responses = (
            httpx.Response(200, text=FAKE_KEY),
            httpx.Response(200, json=[]),
            httpx.Response(200, json={"candidates": []}),
            httpx.Response(200, json={"candidates": [None]}),
            httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}),
            httpx.Response(200, json={"candidates": [
                {"finishReason": "SAFETY", "content": {"parts": [{"text": FAKE_KEY}]}}
            ]}),
            successful_response("   "),
            httpx.Response(200, json={"candidates": [
                {"content": {"parts": [{"text": "private thought", "thought": True}]}}
            ]}),
        )
        for response in responses:
            with self.subTest(response_code=response.status_code):
                with self.assertRaises(ProviderResponseError) as caught:
                    self.provider(lambda _, value=response: value).generate(self.request)
                self.assertNotIn(FAKE_KEY, str(caught.exception))

    def test_text_parts_are_combined_without_thought_parts(self) -> None:
        response = httpx.Response(200, json={"candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [
                {"text": "private thought", "thought": True},
                {"text": "first "},
                {"text": "second"},
                {"inlineData": {"data": "ignored"}},
            ]},
        }]})
        result = self.provider(lambda _: response).generate(self.request)
        self.assertEqual(result.content, "first second")

    def test_bootstrap_selects_gemini_and_keeps_mock_available(self) -> None:
        provider = self.provider()
        settings = Settings(provider_id="gemini", gemini_api_key=FAKE_KEY)
        with patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=provider) as factory:
            service = build_service(settings)
        factory.assert_called_once_with(
            api_key=FAKE_KEY, model="gemini-3.1-flash-lite", timeout_seconds=30.0,
            max_output_tokens=2048,
        )
        conversation = service.start_conversation()
        service.run_turn(
            conversation.conversation_id, "offline first", (AgentConfig("mock-agent", "plan"),)
        )
        self.assertEqual(self.requests, [])
        result = service.run_turn(
            conversation.conversation_id,
            "use Gemini",
            (
                AgentConfig("planner", "Plan.", "gemini"),
                AgentConfig("reviewer", "Review.", "gemini"),
            ),
        )
        self.assertEqual(len(result.messages), 2)
        self.assertEqual(len(self.requests), 2)
        second_body = json.loads(self.requests[1].content)
        second_text = json.dumps(second_body["contents"])
        self.assertIn("[agent:planner]", second_text)
        self.assertIn("generated answer", second_text)

    def test_service_preserves_typed_failure_and_previous_saved_turn(self) -> None:
        def handler(_):
            if len(self.requests) == 4:
                return httpx.Response(429, text=FAKE_KEY)
            return successful_response()

        registry = ProviderRegistry()
        registry.register(self.provider(handler))
        service = ConversationService(InMemoryConversationRepository(), registry)
        conversation = service.start_conversation()
        agents = (
            AgentConfig("planner", "Plan.", "gemini"),
            AgentConfig("reviewer", "Review.", "gemini"),
        )
        service.run_turn(conversation.conversation_id, "saved turn", agents)
        before = service.get_conversation(conversation.conversation_id)
        with self.assertRaises(ProviderRateLimitError):
            service.run_turn(conversation.conversation_id, "failed turn", agents)
        self.assertEqual(service.get_conversation(conversation.conversation_id), before)
        self.assertEqual(len(self.requests), 4)

    def test_cli_reports_actionable_sanitized_errors(self) -> None:
        for status, expected in ((429, "429"), (401, "GEMINI_API_KEY"), (504, "시간")):
            output, errors = io.StringIO(), io.StringIO()
            provider = self.provider(lambda _, code=status: httpx.Response(code, text=FAKE_KEY))
            with (
                self.subTest(status=status),
                patch.dict(os.environ, {}, clear=True),
                patch("multi_ai_studio.config.dotenv_values", return_value={
                    "STUDIO_PROVIDER": "gemini", "GEMINI_API_KEY": FAKE_KEY
                }),
                patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=provider),
                redirect_stdout(output),
                redirect_stderr(errors),
            ):
                code = main(["--prompt", "test question"])
            self.assertEqual(code, 1)
            self.assertIn(expected, errors.getvalue())
            self.assertNotIn(FAKE_KEY, output.getvalue() + errors.getvalue())
            self.assertNotIn("Traceback", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
