"""Groq API contract tests with fake credentials and blocked real sockets."""

import json
import traceback
import unittest
from unittest.mock import patch

import httpx

from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderNotAllowedError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from multi_ai_studio.domain.models import (
    AgentConfig, GenerationRequest, Message, ProviderCost, Role,
)
from multi_ai_studio.providers.groq import GroqProvider

FAKE_KEY = "unit-test-groq-key-not-a-real-credential"
MODEL = "openai/gpt-oss-120b"


def success(content="reviewed answer", **extra):
    return httpx.Response(200, json={
        "model": MODEL,
        "service_tier": "on_demand",
        "choices": [{"message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        **extra,
    })


class GroqProviderTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("socket.socket", side_effect=AssertionError("real network forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.requests = []
        self.request = GenerationRequest(
            AgentConfig("reviewer", "Review the plan.", "groq"),
            (
                Message(Role.SYSTEM, "Review the plan."),
                Message(Role.USER, "Design a cloud platform."),
                Message(Role.ASSISTANT, "complete planner answer", agent_id="planner",
                        provider_id="gemini", model_name="gemini-3.1-flash-lite"),
            ),
        )

    def provider(self, handler=None, **kwargs):
        def record(request):
            self.requests.append(request)
            return success() if handler is None else handler(request)

        return GroqProvider(FAKE_KEY, transport=httpx.MockTransport(record), **kwargs)

    def test_official_endpoint_auth_model_and_context(self):
        result = self.provider().generate(self.request)
        self.assertEqual((result.provider_id, result.model_name), ("groq", MODEL))
        sent = self.requests[0]
        self.assertEqual(str(sent.url), "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.headers["Authorization"], "Bearer " + FAKE_KEY)
        body = json.loads(sent.content)
        self.assertEqual(body["model"], MODEL)
        self.assertEqual(body["service_tier"], "on_demand")
        self.assertFalse(body["stream"])
        self.assertFalse(body["include_reasoning"])
        self.assertNotIn("reasoning_format", body)
        self.assertNotIn("tools", body)
        self.assertNotIn(FAKE_KEY, sent.content.decode())
        self.assertEqual(body["messages"][0], {"role": "system", "content": "Review the plan."})
        self.assertEqual(body["messages"][-1]["role"], "user")
        self.assertIn("complete planner answer", body["messages"][-1]["content"])
        self.assertIn("provider:gemini", body["messages"][-1]["content"])

    def test_own_previous_answers_use_assistant_role(self):
        request = GenerationRequest(self.request.agent, (
            Message(Role.USER, "first question"),
            Message(Role.ASSISTANT, "own answer", agent_id="reviewer",
                    provider_id="groq", model_name=MODEL),
            Message(Role.USER, "follow-up"),
        ))
        self.provider().generate(request)
        messages = json.loads(self.requests[0].content)["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])

    def test_truncated_assistant_history_is_supplied_as_user_context(self):
        request = GenerationRequest(self.request.agent, (
            Message(Role.ASSISTANT, "orphaned answer", agent_id="reviewer"),
            Message(Role.USER, "new question"),
        ))
        self.provider().generate(request)
        messages = json.loads(self.requests[0].content)["messages"]
        self.assertEqual(messages[1]["role"], "user")
        self.assertIn("orphaned answer", messages[1]["content"])

    def test_missing_current_context_does_not_send_http(self):
        request = GenerationRequest(self.request.agent, (Message(Role.SYSTEM, "system only"),))
        with self.assertRaises(ProviderResponseError):
            self.provider().generate(request)
        self.assertEqual(self.requests, [])

    def test_only_allowlisted_free_plan_model_is_accepted(self):
        for model in ("openai/gpt-oss-20b", "paid-model", "../other", ""):
            with self.subTest(model=model), self.assertRaises(ProviderNotAllowedError):
                self.provider(model=model)
        self.assertEqual(self.provider().metadata.cost, ProviderCost.FREE)
        self.assertEqual(self.provider().metadata.model_name, MODEL)

    def test_invalid_keys_are_rejected_without_disclosing_them(self):
        for key in ("", " ", "invalid\nheader", "invalid\rheader"):
            with self.subTest(key=key), self.assertRaises(ProviderAuthenticationError):
                GroqProvider(key)
        self.assertNotIn(FAKE_KEY, repr(self.provider()))

    def test_timeout_configuration_reaches_the_transport(self):
        self.provider(timeout_seconds=0.5).generate(self.request)
        self.assertEqual(self.requests[0].extensions["timeout"]["connect"], 0.5)
        self.assertEqual(self.requests[0].extensions["timeout"]["read"], 0.5)

    def test_invalid_timeouts_are_rejected_before_http(self):
        for timeout in (0, -1, float("inf"), float("nan"), True):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.provider(timeout_seconds=timeout)
        self.assertEqual(self.requests, [])

    def test_http_error_types_are_sanitized_and_not_retried(self):
        cases = (
            (401, ProviderAuthenticationError), (403, ProviderAuthenticationError),
            (429, ProviderRateLimitError), (408, ProviderTimeoutError),
            (504, ProviderTimeoutError), (400, ProviderResponseError),
            (404, ProviderResponseError), (500, ProviderResponseError),
            (503, ProviderResponseError),
        )
        for status, error_type in cases:
            with self.subTest(status=status):
                previous = len(self.requests)
                with self.assertRaises(error_type) as caught:
                    self.provider(lambda _, code=status: httpx.Response(
                        code, text=FAKE_KEY, headers={"retry-after": "1"}
                    )).generate(self.request)
                self.assertNotIn(FAKE_KEY, str(caught.exception))
                self.assertEqual(len(self.requests), previous + 1)

    def test_transport_errors_hide_raw_exception_and_key(self):
        for transport_error, application_error in (
            (httpx.ReadTimeout, ProviderTimeoutError),
            (httpx.ConnectTimeout, ProviderTimeoutError),
            (httpx.ConnectError, ProviderConnectionError),
        ):
            def fail(request, error_type=transport_error):
                raise error_type("raw vendor detail " + FAKE_KEY, request=request)

            with self.subTest(error=transport_error.__name__):
                previous = len(self.requests)
                with self.assertRaises(application_error) as caught:
                    self.provider(fail).generate(self.request)
                self.assertNotIn(FAKE_KEY, "".join(traceback.format_exception(caught.exception)))
                self.assertEqual(len(self.requests), previous + 1)

    def test_redirect_does_not_forward_the_bearer_key(self):
        with self.assertRaises(ProviderResponseError):
            self.provider(lambda _: httpx.Response(
                307, headers={"location": "https://example.invalid/other"}
            )).generate(self.request)
        self.assertEqual(len(self.requests), 1)

    def test_invalid_or_blocked_responses_are_rejected(self):
        responses = (
            httpx.Response(200, text=FAKE_KEY),
            httpx.Response(200, json=[]),
            httpx.Response(200, json={"choices": []}),
            httpx.Response(200, json={"choices": [None]}),
            success(" "),
            success(None),
            success(choices=[{"message": {"content": "blocked"}, "finish_reason": "content_filter"}]),
            success(choices=[{"message": {"content": "not text", "tool_calls": [{"id": "tool"}]}}]),
            success(choices=[{"message": {"content": "not text", "refusal": "refused"}}]),
        )
        for response in responses:
            with self.subTest(response=response.status_code):
                with self.assertRaises(ProviderResponseError) as caught:
                    self.provider(lambda _, value=response: value).generate(self.request)
                self.assertNotIn(FAKE_KEY, str(caught.exception))

    def test_unexpected_response_model_or_service_tier_is_not_accepted(self):
        for response in (success(model="another-model"), success(service_tier="performance")):
            with self.subTest(response=response.status_code), self.assertRaises(ProviderResponseError):
                self.provider(lambda _, value=response: value).generate(self.request)
        self.assertEqual(len(self.requests), 2)

    def test_reasoning_is_not_returned_as_the_answer(self):
        response = success(choices=[{
            "finish_reason": "stop",
            "message": {"content": "final answer", "reasoning": "internal reasoning"},
        }])
        result = self.provider(lambda _: response).generate(self.request)
        self.assertEqual(result.content, "final answer")
        self.assertNotIn("internal reasoning", result.content)


if __name__ == "__main__":
    unittest.main()
