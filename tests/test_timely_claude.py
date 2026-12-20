"""Claude protocol, shared-key policy and GPT/Claude collaboration; no real AI."""

import json
import unittest
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError, ProviderConnectionError, ProviderNotAllowedError,
    ProviderOutputLimitError, ProviderRateLimitError, ProviderResponseError, ProviderTimeoutError,
)
from multi_ai_studio.domain.models import AgentConfig, GenerationRequest, Message, Role
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.providers.timely_claude import BASE_URL, TimelyClaudeProvider
from tests.timely_fakes import KEY, GPT_MODEL, CLAUDE_MODEL, CLAUDE_OTHER, FakeTimely, claude_message


class TimelyClaudeTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeTimely()
        self.provider = TimelyClaudeProvider(KEY, transport=self.fake.transport)
        self.request = GenerationRequest(AgentConfig("planner", "system instruction", "timely_claude", CLAUDE_MODEL),
                                         (Message(Role.USER, "question"),))
        blocker = patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("real HTTP forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def test_messages_protocol_headers_usage_and_exact_paths(self):
        result = self.provider.generate(self.request)
        self.assertEqual([str(r.url) for r in self.fake.calls], [BASE_URL + "/v1/models", BASE_URL + "/v1/messages"])
        self.assertEqual(json.loads(self.fake.calls[-1].content), {
            "model": CLAUDE_MODEL, "max_tokens": 2048, "system": "system instruction",
            "messages": [{"role": "user", "content": "question"}], "stream": False,
        })
        self.assertEqual((result.provider_id, result.model_name, result.finish_reason),
                         ("timely_claude", CLAUDE_MODEL, "end_turn"))
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (21, 13, None))
        self.assertEqual(result.output_token_limit, 2048)
        self.assertFalse(result.is_truncated)
        self.assertNotIn(KEY, str(self.fake.calls[-1].url))

    def test_shared_key_settings_and_independent_default_models(self):
        settings = Settings.from_env({"TIMELY_API_KEY": KEY, "STUDIO_PLANNER_PROVIDER": "timely",
                                      "STUDIO_REVIEWER_PROVIDER": "timely_claude", "TIMELY_MODEL": GPT_MODEL,
                                      "TIMELY_CLAUDE_MODEL": CLAUDE_MODEL, "TIMELY_CLAUDE_MAX_TOKENS": "1234"})
        self.assertNotIn(KEY, repr(settings))
        self.assertEqual([a.model_name for a in build_agents(settings)], [GPT_MODEL, CLAUDE_MODEL])
        with patch("multi_ai_studio.bootstrap.TimelyClaudeProvider", return_value=self.provider) as constructor:
            build_service(replace(settings, planner_provider_id="mock"))
        constructor.assert_called_once_with(KEY, CLAUDE_MODEL, timeout_seconds=120.0, max_tokens=1234)
        for values in ({"STUDIO_PROVIDER": "timely_claude"},
                       {"STUDIO_PROVIDER": "timely_claude", "ANTHROPIC_API_KEY": KEY}):
            with self.assertRaises(ValueError) as caught:
                Settings.from_env(values)
            self.assertIn("TIMELY_API_KEY", str(caught.exception))
        registry = ProviderRegistry()
        registry.register(self.provider)
        self.assertIs(registry.get("timely_claude"), self.provider)

    def test_invalid_budgets_keys_timeouts_and_unused_provider(self):
        for value in (0, -1, 65537, True, 1.5, "invalid"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                TimelyClaudeProvider(KEY, max_tokens=value)
        for value in ("0", "-1", "65537", KEY):
            with self.assertRaises(ValueError) as caught:
                Settings.from_env({"TIMELY_CLAUDE_MAX_TOKENS": value})
            self.assertNotIn(KEY, str(caught.exception))
        for key in ("", "  ", "bad\nkey", "bad\rkey"):
            with self.assertRaises(ProviderAuthenticationError):
                TimelyClaudeProvider(key)
        for value in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                TimelyClaudeProvider(KEY, timeout_seconds=value)
        build_service(Settings())  # No Timely key needed for unused adapters.
        self.assertEqual(self.fake.calls, [])

    def test_unselected_and_gpt_ids_never_generate_claude(self):
        for model in (None, GPT_MODEL, "not-in-catalog"):
            with self.subTest(model=model), self.assertRaises(ProviderNotAllowedError):
                self.provider.generate(replace(self.request, agent=replace(self.request.agent, model_name=model)))
        self.assertTrue(all(r.method == "GET" for r in self.fake.calls))

    def test_catalog_pagination_dedup_and_no_silent_partial_results(self):
        calls = []

        def handler(request):
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(200, json={"data": [{"id": CLAUDE_MODEL}], "has_more": True, "last_id": CLAUDE_MODEL})
            self.assertEqual(request.url.params["after_id"], CLAUDE_MODEL)
            return httpx.Response(200, json={"data": [{"id": CLAUDE_MODEL}, {"id": CLAUDE_OTHER}], "has_more": False})

        provider = TimelyClaudeProvider(KEY, transport=httpx.MockTransport(handler))
        self.assertEqual(provider.list_models(), [{"id": CLAUDE_MODEL}, {"id": CLAUDE_OTHER}])
        self.assertEqual(len(calls), 2)
        for data in ({}, {"data": {}}, {"data": [None]}, {"data": [{"id": ""}]},
                     {"data": [{"id": "bad\nmodel"}]}, {"data": [], "has_more": True},
                     {"data": [{"id": CLAUDE_MODEL}], "has_more": "true"},
                     {"data": [{"id": CLAUDE_MODEL}], "has_more": True, "last_id": "bad"},
                     {"data": [{"id": CLAUDE_MODEL}], "has_more": True, "last_id": CLAUDE_MODEL}):
            provider = TimelyClaudeProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))
            with self.subTest(data=data), self.assertRaises(ProviderResponseError):
                provider.list_models()

    def test_empty_catalog_and_invalid_json(self):
        provider = TimelyClaudeProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"data": []})))
        self.assertEqual(provider.list_models(), [])
        with self.assertRaises(ProviderNotAllowedError):
            provider.generate(self.request)
        for data in (KEY, "[]"):
            provider = TimelyClaudeProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, text=data)))
            with self.assertRaises(ProviderResponseError):
                provider.list_models()

    def test_http_errors_both_endpoints_one_attempt_sanitized(self):
        for status, error in ((401, ProviderAuthenticationError), (403, ProviderAuthenticationError),
                              (429, ProviderRateLimitError), (408, ProviderTimeoutError), (504, ProviderTimeoutError),
                              (400, ProviderResponseError), (402, ProviderResponseError), (404, ProviderResponseError),
                              (500, ProviderResponseError), (529, ProviderResponseError), (302, ProviderResponseError)):
            for generating in (False, True):
                calls = []

                def handler(request):
                    calls.append(request)
                    return httpx.Response(status, json={"error": {"message": KEY}},
                                          headers={"Retry-After": "0", "Location": "https://example.invalid"})

                provider = TimelyClaudeProvider(KEY, transport=httpx.MockTransport(handler))
                with patch.object(provider, "list_models", return_value=[{"id": CLAUDE_MODEL}]) if generating else nullcontext():
                    with self.subTest(status=status, generating=generating), self.assertRaises(error) as caught:
                        provider.generate(self.request) if generating else provider.list_models()
                self.assertNotIn(KEY, str(caught.exception))
                self.assertEqual(len(calls), 1)

    def test_transport_errors_both_endpoints_no_retry(self):
        for error, expected in ((httpx.ReadTimeout(KEY), ProviderTimeoutError), (httpx.ConnectError(KEY), ProviderConnectionError)):
            for generating in (False, True):
                calls = []

                def handler(request):
                    calls.append(request)
                    raise error

                provider = TimelyClaudeProvider(KEY, transport=httpx.MockTransport(handler))
                with patch.object(provider, "list_models", return_value=[{"id": CLAUDE_MODEL}]) if generating else nullcontext():
                    with self.assertRaises(expected) as caught:
                        provider.generate(self.request) if generating else provider.list_models()
                self.assertNotIn(KEY, str(caught.exception))
                self.assertEqual(len(calls), 1)

    def test_thinking_hidden_and_optional_usage_not_invented(self):
        self.fake.claude_data = claude_message()
        self.fake.claude_data["content"].insert(0, {"type": "thinking", "thinking": "private thoughts", "signature": "private"})
        self.fake.claude_data["content"].insert(1, {"type": "redacted_thinking", "data": "private"})
        self.fake.claude_data["usage"] = {"input_tokens": 9, "cache_read_input_tokens": 50}
        result = self.provider.generate(self.request)
        self.assertNotIn("private", result.content)
        self.assertEqual(result.prompt_tokens, 9)  # Raw input_tokens, not an invented cache total.
        self.assertIsNone(result.completion_tokens)
        self.assertIsNone(result.reasoning_tokens)

    def test_truncation_keeps_text_and_raw_reason_empty_budget_is_error(self):
        self.fake.claude_data = claude_message(reason="max_tokens", text="partial")
        result = self.provider.generate(self.request)
        self.assertTrue(result.is_truncated)
        self.assertEqual(result.finish_reason, "max_tokens")
        self.fake.claude_data = claude_message(reason="max_tokens", text="")
        with self.assertRaises(ProviderOutputLimitError) as caught:
            self.provider.generate(self.request)
        self.assertIn("TIMELY_CLAUDE_MAX_TOKENS", str(caught.exception))

    def test_malformed_refusal_tool_pause_model_and_usage_fail_closed(self):
        for change in ({"type": "error"}, {"role": "user"}, {"model": GPT_MODEL}, {"content": []},
                       {"stop_reason": None}, {"stop_reason": "tool_use"}, {"stop_reason": "pause_turn"},
                       {"stop_reason": "refusal"}, {"stop_reason": "model_context_window_exceeded"},
                       {"stop_details": {"type": "refusal"}}, {"content": [{"type": "tool_use"}]},
                       {"content": [{"type": "text", "text": 8}]}, {"content": None},
                       {"usage": []}, {"usage": {"input_tokens": True}}, {"usage": {"output_tokens": -1}}):
            self.fake.claude_data = {**claude_message(), **change}
            with self.subTest(change=change), self.assertRaises(ProviderResponseError):
                self.provider.generate(self.request)

    def test_history_roles_merge_provenance_and_window_start(self):
        request = replace(self.request, messages=(
            Message(Role.SYSTEM, "ignored"),
            Message(Role.ASSISTANT, "old own", agent_id="planner", provider_id="timely_claude", model_name=CLAUDE_MODEL),
            Message(Role.USER, "question"),
            Message(Role.ASSISTANT, "own", agent_id="planner", provider_id="timely_claude", model_name=CLAUDE_MODEL),
            Message(Role.ASSISTANT, "other", agent_id="reviewer", provider_id="timely", model_name=GPT_MODEL, finish_reason="max_tokens"),
            Message(Role.USER, "follow-up"),
        ))
        self.provider.generate(request)
        messages = json.loads(self.fake.calls[-1].content)["messages"]
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user"])
        self.assertIn("old own", messages[0]["content"])
        self.assertIn("question", messages[0]["content"])
        self.assertIn("provider:timely", messages[-1]["content"])
        self.assertIn("토큰 한도", messages[-1]["content"])
        self.assertIn("follow-up", messages[-1]["content"])

    def client(self, settings=None):
        return TestClient(create_app(settings or Settings(timely_api_key=KEY)),
                          base_url="http://127.0.0.1", client=("127.0.0.1", 50000))

    def test_api_two_families_both_orders_follow_up_and_metadata(self):
        with self.fake.adapters(), self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            self.assertEqual(self.fake.calls, [])
            for provider, model in (("timely", GPT_MODEL), ("timely_claude", CLAUDE_MODEL)):
                response = client.get(f"/providers/{provider}/models")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIn({"id": model}, response.json()["models"])
            route = f"/conversations/{room}/messages"
            for planner, reviewer, pm, rm in (("timely", "timely_claude", GPT_MODEL, CLAUDE_MODEL),
                                             ("timely_claude", "timely", CLAUDE_OTHER, GPT_MODEL)):
                response = client.post(route, json={"prompt": "follow-up", "planner_provider": planner,
                    "reviewer_provider": reviewer, "planner_model": pm, "reviewer_model": rm})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual([m["provider_id"] for m in response.json()["messages"]], [planner, reviewer])
                self.assertEqual([m["model_name"] for m in response.json()["messages"]], [pm, rm])
            claude_posts = [json.loads(r.content) for r in self.fake.calls if r.method == "POST" and r.url.path.endswith("/messages")]
            self.assertIn("학교 GPT 답변", str(claude_posts[0]["messages"]))
            self.assertIn("학교 Claude 답변", str(claude_posts[1]["messages"]))
            history = client.get(f"/conversations/{room}").json()
            self.assertEqual(len(history["messages"]), 6)
            self.assertIsNone(history["messages"][2]["reasoning_tokens"])
            self.assertNotIn(KEY, str(history))

    def test_api_reviewer_failure_preserves_previous_turn_no_retry(self):
        with self.fake.adapters(), self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            route = f"/conversations/{room}/messages"
            client.post(route, json={"prompt": "saved", "provider": "mock"})
            payload = {"prompt": "not saved", "planner_provider": "timely", "planner_model": GPT_MODEL,
                       "reviewer_provider": "timely_claude", "reviewer_model": CLAUDE_MODEL}
            for remote, status in ((401, 502), (403, 502), (429, 429), (504, 504), (500, 502)):
                self.fake.calls.clear()
                self.fake.claude_status = remote
                self.fake.claude_data = {"error": {"message": KEY}}
                response = client.post(route, json=payload)
                self.assertEqual(response.status_code, status)
                self.assertNotIn(KEY, response.text)
                self.assertEqual([r.method for r in self.fake.calls], ["GET", "POST", "GET", "POST"])
                saved = client.get(f"/conversations/{room}").json()
                self.assertEqual(saved["version"], 1)
                self.assertEqual(len(saved["messages"]), 3)

    def test_api_truncation_and_single_mode_with_unused_reviewer(self):
        with self.fake.adapters(), self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            self.fake.claude_data = claude_message(reason="max_tokens", text="partial")
            response = client.post(f"/conversations/{room}/messages", json={
                "prompt": "q", "mode": "single", "planner_provider": "timely_claude", "planner_model": CLAUDE_MODEL})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.json()["warnings"])
            message = response.json()["messages"][0]
            self.assertTrue(message["is_truncated"])
            self.assertEqual(message["finish_reason"], "max_tokens")
            self.assertEqual(len(client.get(f"/conversations/{room}").json()["messages"]), 2)

    def test_api_missing_key_catalog_errors_and_invalid_overrides(self):
        with self.client(Settings()) as client:
            self.assertEqual(client.get("/providers/timely_claude/models").status_code, 503)
            room = client.post("/conversations").json()["conversation_id"]
            response = client.post(f"/conversations/{room}/messages", json={"prompt": "q", "provider": "timely_claude"})
            self.assertEqual(response.status_code, 503)
        with self.fake.adapters() as (_, claude), self.client() as client:
            for error, status in ((ProviderAuthenticationError(KEY), 502), (ProviderRateLimitError(KEY), 429),
                                  (ProviderTimeoutError(KEY), 504), (ProviderResponseError(KEY), 502)):
                with patch.object(claude, "list_models", side_effect=error):
                    response = client.get("/providers/timely_claude/models")
                self.assertEqual(response.status_code, status)
                self.assertNotIn(KEY, response.text)
            room = client.post("/conversations").json()["conversation_id"]
            response = client.post(f"/conversations/{room}/messages", json={"prompt": "q", "provider": "mock", "planner_model": CLAUDE_MODEL})
            self.assertEqual(response.status_code, 400)
            schema = client.get("/openapi.json").text
            self.assertIn("timely_claude", schema)
            self.assertNotIn("timely_api_key", schema)
