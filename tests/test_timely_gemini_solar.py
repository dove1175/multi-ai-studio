"""Official school Gemini/Solar protocols; synthetic catalogs, keys and HTTP only."""

import json
import unittest
from contextlib import nullcontext
from dataclasses import replace
from io import StringIO
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.cli import _print_message
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError, ProviderConnectionError, ProviderNotAllowedError,
    ProviderOutputLimitError, ProviderRateLimitError, ProviderResponseError, ProviderTimeoutError,
)
from multi_ai_studio.domain.models import AgentConfig, GenerationRequest, Message, ProviderCost, Role
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.providers.timely_gemini import BASE_URL as GEMINI_URL, TimelyGeminiProvider
from multi_ai_studio.providers.timely_solar import BASE_URL as SOLAR_URL, TimelySolarProvider
from tests.timely_fakes import (
    KEY, GPT_MODEL, CLAUDE_MODEL, GEMINI_MODEL, GEMINI_OTHER, SOLAR_MODEL, SOLAR_OTHER,
    FakeTimely, gemini_message, solar_message,
)

FAMILIES = ((TimelyGeminiProvider, "timely_gemini", GEMINI_MODEL),
            (TimelySolarProvider, "timely_solar", SOLAR_MODEL))


class TimelyGeminiSolarTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeTimely()
        self.enterContext(patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real HTTP forbidden")))

    def request(self, provider_id, model, messages=None):
        return GenerationRequest(AgentConfig("planner", "system instruction", provider_id, model),
                                 messages or (Message(Role.USER, "question"),))

    def client(self, settings=None):
        # Also safe when run individually, without the offline runner's dotenv patch.
        app = create_app(settings or Settings(timely_api_key=KEY))
        self.enterContext(patch("multi_ai_studio.chatgpt.config.dotenv_values", return_value={}))
        return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))

    def test_gemini_native_catalog_headers_payload_usage_and_model_snapshot(self):
        provider = TimelyGeminiProvider(KEY, max_output_tokens=1234, transport=self.fake.transport)
        self.fake.gemini_data = gemini_message(GEMINI_MODEL + "-001")
        result = provider.generate(self.request("timely_gemini", GEMINI_MODEL))
        self.assertEqual([str(c.url) for c in self.fake.calls],
                         [GEMINI_URL + "/v1beta/models", GEMINI_URL + f"/v1beta/models/{GEMINI_MODEL}:generateContent"])
        self.assertEqual(json.loads(self.fake.calls[-1].content), {
            "systemInstruction": {"parts": [{"text": "system instruction"}]},
            "contents": [{"role": "user", "parts": [{"text": "question"}]}],
            "generationConfig": {"candidateCount": 1, "maxOutputTokens": 1234}})
        self.assertEqual((result.provider_id, result.model_name, result.finish_reason),
                         ("timely_gemini", GEMINI_MODEL + "-001", "STOP"))
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (31, 17, 5))
        self.assertEqual(result.output_token_limit, 1234)
        self.assertNotIn(KEY, str(self.fake.calls[-1].url))

    def test_solar_catalog_bearer_chat_completions_not_responses(self):
        provider = TimelySolarProvider(KEY, max_tokens=1024, transport=self.fake.transport)
        result = provider.generate(self.request("timely_solar", SOLAR_MODEL))
        self.assertEqual([str(c.url) for c in self.fake.calls], [SOLAR_URL + "/models", SOLAR_URL + "/chat/completions"])
        self.assertEqual(json.loads(self.fake.calls[-1].content), {
            "model": SOLAR_MODEL, "messages": [{"role": "system", "content": "system instruction"},
                                               {"role": "user", "content": "question"}],
            "max_tokens": 1024, "stream": False})
        self.assertEqual((result.provider_id, result.model_name, result.finish_reason), ("timely_solar", SOLAR_MODEL, "stop"))
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (41, 19, None))
        self.assertEqual(result.output_token_limit, 1024)

    def test_shared_key_separate_models_limits_and_registration(self):
        settings = Settings.from_env({"TIMELY_API_KEY": KEY, "STUDIO_PLANNER_PROVIDER": "timely_gemini",
            "STUDIO_REVIEWER_PROVIDER": "timely_solar", "TIMELY_GEMINI_MODEL": GEMINI_MODEL,
            "TIMELY_SOLAR_MODEL": SOLAR_MODEL, "TIMELY_GEMINI_MAX_OUTPUT_TOKENS": "1234", "TIMELY_SOLAR_MAX_TOKENS": "2345"})
        self.assertNotIn(KEY, repr(settings))
        self.assertEqual([agent.model_name for agent in build_agents(settings)], [GEMINI_MODEL, SOLAR_MODEL])
        self.assertEqual([a.model_name for a in build_agents(replace(settings, planner_model_name=GEMINI_OTHER,
                         reviewer_model_name=SOLAR_OTHER))], [GEMINI_OTHER, SOLAR_OTHER])
        with (patch("multi_ai_studio.bootstrap.TimelyGeminiProvider") as gemini,
              patch("multi_ai_studio.bootstrap.TimelySolarProvider") as solar):
            gemini.return_value = TimelyGeminiProvider(KEY)
            solar.return_value = TimelySolarProvider(KEY)
            build_service(settings)
        gemini.assert_called_once_with(KEY, GEMINI_MODEL, timeout_seconds=120.0, max_output_tokens=1234)
        solar.assert_called_once_with(KEY, SOLAR_MODEL, timeout_seconds=120.0, max_tokens=2345)
        registry = ProviderRegistry()
        for cls, name, _ in FAMILIES:
            provider = cls(KEY)
            registry.register(provider)
            self.assertIs(registry.get(name), provider)
            self.assertIs(provider.metadata.cost, ProviderCost.SCHOOL_QUOTA)
            for values in ({"STUDIO_PROVIDER": name}, {"STUDIO_PROVIDER": name, "GEMINI_API_KEY": KEY, "UPSTAGE_API_KEY": KEY}):
                with self.subTest(name=name), self.assertRaises(ValueError) as caught:
                    Settings.from_env(values)
                self.assertIn("TIMELY_API_KEY", str(caught.exception))
        build_service(Settings())
        self.assertEqual(self.fake.calls, [])

    def test_constructor_and_settings_validation_without_key_leaks(self):
        for cls, name, _ in FAMILIES:
            limit = "max_output_tokens" if name == "timely_gemini" else "max_tokens"
            setting = "TIMELY_GEMINI_MAX_OUTPUT_TOKENS" if name == "timely_gemini" else "TIMELY_SOLAR_MAX_TOKENS"
            for value in (0, -1, 65537, True, 1.5, KEY):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError) as caught:
                    cls(KEY, **{limit: value})
                self.assertNotIn(KEY, str(caught.exception))
            for value in ("0", "-1", "65537", KEY):
                with self.assertRaises(ValueError):
                    Settings.from_env({setting: value})
            for key in ("", " ", "bad\nkey", "bad\rkey"):
                with self.assertRaises(ProviderAuthenticationError):
                    cls(key)
            for value in (0, -1, float("inf"), float("nan"), True):
                with self.assertRaises(ValueError):
                    cls(KEY, timeout_seconds=value)

    def test_missing_foreign_and_path_models_never_generate(self):
        for cls, name, model in FAMILIES:
            provider = cls(KEY, transport=self.fake.transport)
            for selected in (None, GPT_MODEL, CLAUDE_MODEL, "../bad", "models/" + model, "not-in-list"):
                with self.subTest(name=name, selected=selected), self.assertRaises(ProviderNotAllowedError):
                    provider.generate(self.request(name, selected))
        self.assertTrue(all(c.method == "GET" for c in self.fake.calls))

    def test_gemini_paginated_catalog_filters_nongeneration_and_deduplicates(self):
        calls = []

        def handler(request):
            calls.append(request)
            self.assertEqual(request.headers["x-goog-api-key"], KEY)
            if len(calls) == 1:
                return httpx.Response(200, json={"models": [{"name": "models/" + GEMINI_MODEL},
                    {"name": "models/embed-only", "supportedGenerationMethods": ["embedContent"]}], "nextPageToken": "next+/=?"})
            self.assertEqual(request.url.params["pageToken"], "next+/=?")
            return httpx.Response(200, json={"models": [{"name": "models/" + GEMINI_MODEL}, {"name": "models/" + GEMINI_OTHER}]})

        provider = TimelyGeminiProvider(KEY, transport=httpx.MockTransport(handler))
        self.assertEqual(provider.list_models(), [{"id": GEMINI_MODEL}, {"id": GEMINI_OTHER}])
        self.assertEqual(len(calls), 2)

    def test_gemini_bad_catalog_cursor_and_page_limit_fail_closed(self):
        for data in ({}, {"models": {}}, {"models": [None]}, {"models": [{"name": "bad"}]},
                     {"models": [{"name": "models/../x"}]}, {"models": [{"name": "models/%2Fbad"}]},
                     {"models": [{"name": "models/x", "supportedGenerationMethods": "generateContent"}]},
                     {"models": [], "nextPageToken": None}, {"models": [], "nextPageToken": "repeated"}):
            provider = TimelyGeminiProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))
            with self.subTest(data=data), self.assertRaises(ProviderResponseError):
                provider.list_models()
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={"models": [], "nextPageToken": str(len(calls))})

        with self.assertRaises(ProviderResponseError):
            TimelyGeminiProvider(KEY, transport=httpx.MockTransport(handler)).list_models()
        self.assertEqual(len(calls), 20)

    def test_solar_empty_malformed_and_duplicate_catalog(self):
        for data, expected in (({"data": []}, []), ({"data": [{"id": SOLAR_MODEL}] * 2}, [{"id": SOLAR_MODEL}])):
            provider = TimelySolarProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))
            self.assertEqual(provider.list_models(), expected)
        for data in ({}, {"data": {}}, {"data": [None]}, {"data": [{"id": "bad\nmodel"}]}):
            provider = TimelySolarProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))
            with self.assertRaises(ProviderResponseError):
                provider.list_models()

    def test_both_http_endpoints_errors_are_sanitized_no_retry_or_redirect(self):
        for cls, name, model in FAMILIES:
            for status, error in ((401, ProviderAuthenticationError), (403, ProviderAuthenticationError),
                    (429, ProviderRateLimitError), (408, ProviderTimeoutError), (504, ProviderTimeoutError),
                    (400, ProviderResponseError), (402, ProviderResponseError), (404, ProviderResponseError),
                    (500, ProviderResponseError), (503, ProviderResponseError), (302, ProviderResponseError)):
                for generation in (False, True):
                    calls = []

                    def handler(request):
                        calls.append(request)
                        return httpx.Response(status, json={"error": {"message": KEY}}, headers={"Retry-After": "0", "Location": "https://example.invalid"})

                    provider = cls(KEY, transport=httpx.MockTransport(handler))
                    with patch.object(provider, "list_models", return_value=[{"id": model}]) if generation else nullcontext():
                        with self.subTest(name=name, status=status, generation=generation), self.assertRaises(error) as caught:
                            provider.generate(self.request(name, model)) if generation else provider.list_models()
                    self.assertNotIn(KEY, str(caught.exception))
                    self.assertEqual(len(calls), 1)

    def test_both_transport_errors_and_nonjson_no_retry(self):
        for cls, name, model in FAMILIES:
            for failure, expected in ((httpx.ReadTimeout(KEY), ProviderTimeoutError), (httpx.ConnectError(KEY), ProviderConnectionError)):
                for generation in (False, True):
                    calls = []

                    def handler(request):
                        calls.append(request)
                        raise failure

                    provider = cls(KEY, transport=httpx.MockTransport(handler))
                    with patch.object(provider, "list_models", return_value=[{"id": model}]) if generation else nullcontext():
                        with self.assertRaises(expected) as caught:
                            provider.generate(self.request(name, model)) if generation else provider.list_models()
                    self.assertNotIn(KEY, str(caught.exception))
                    self.assertEqual(len(calls), 1)
            for data in (KEY, "[]", "null"):
                provider = cls(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, text=data)))
                with self.assertRaises(ProviderResponseError):
                    provider.list_models()

    def test_partial_and_empty_limit_preserves_reason_budget_cli_and_no_retry(self):
        for cls, name, model in FAMILIES:
            reason = "MAX_TOKENS" if name == "timely_gemini" else "length"
            factory = gemini_message if name == "timely_gemini" else solar_message
            setattr(self.fake, name.removeprefix("timely_") + "_data", factory(reason=reason, text="partial"))
            provider = cls(KEY, transport=self.fake.transport)
            result = provider.generate(self.request(name, model))
            self.assertTrue(result.is_truncated)
            self.assertEqual(result.finish_reason, reason)
            message = Message(Role.ASSISTANT, result.content, provider_id=name, finish_reason=reason,
                              output_token_limit=result.output_token_limit)
            output = StringIO()
            with patch("sys.stdout", output):
                _print_message(message)
            self.assertIn("TIMELY_GEMINI_MAX_OUTPUT_TOKENS" if name == "timely_gemini" else "TIMELY_SOLAR_MAX_TOKENS", output.getvalue())
            setattr(self.fake, name.removeprefix("timely_") + "_data", factory(reason=reason, text=""))
            with self.assertRaises(ProviderOutputLimitError) as caught:
                provider.generate(self.request(name, model))
            self.assertIn("TIMELY_", str(caught.exception))

    def test_hidden_thinking_and_optional_usage_not_invented(self):
        self.fake.gemini_data = gemini_message()
        self.fake.gemini_data["candidates"][0]["content"]["parts"].insert(0, {"thought": True, "text": "private thinking", "thoughtSignature": "private"})
        self.fake.gemini_data["usageMetadata"] = {"promptTokenCount": 9, "cachedContentTokenCount": 70}
        result = TimelyGeminiProvider(KEY, transport=self.fake.transport).generate(self.request("timely_gemini", GEMINI_MODEL))
        self.assertNotIn("private", result.content)
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (9, None, None))
        self.fake.solar_data = solar_message()
        self.fake.solar_data["choices"][0]["message"]["reasoning_content"] = "private thinking"
        self.fake.solar_data.pop("usage")
        result = TimelySolarProvider(KEY, transport=self.fake.transport).generate(self.request("timely_solar", SOLAR_MODEL))
        self.assertNotIn("private", result.content)
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (None, None, None))

    def test_gemini_refusal_tool_malformed_response_and_usage_rejected(self):
        valid = gemini_message()
        for changed in ({"modelVersion": SOLAR_MODEL}, {"modelVersion": GEMINI_MODEL + "-bad\n"},
                        {"promptFeedback": {"blockReason": "SAFETY"}}, {"candidates": []}, {"candidates": {}},
                        {"candidates": [{"finishReason": "SAFETY"}]}, {"candidates": [{"content": {}}]},
                        {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"functionCall": {}}]}}]},
                        {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "x", "inlineData": {}}]}}]},
                        {"usageMetadata": []}, {"usageMetadata": {"thoughtsTokenCount": -1}},
                        {"usageMetadata": {"promptTokenCount": True}}):
            self.fake.gemini_data = {**valid, **changed}
            with self.subTest(changed=changed), self.assertRaises(ProviderResponseError):
                TimelyGeminiProvider(KEY, transport=self.fake.transport).generate(self.request("timely_gemini", GEMINI_MODEL))

    def test_solar_refusal_tool_malformed_response_and_usage_rejected(self):
        valid = solar_message()
        for changed in ({"model": GEMINI_MODEL}, {"model": SOLAR_MODEL + "-bad\n"}, {"choices": []}, {"choices": {}}, {"choices": [None]},
                        {"choices": [{"finish_reason": "content_filter", "message": {}}]},
                        {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "x", "tool_calls": [{}]}}]},
                        {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "x", "refusal": "no"}}]},
                        {"choices": [{"finish_reason": "stop", "message": {"role": "user", "content": "x"}}]},
                        {"usage": []}, {"usage": {"prompt_tokens": -1}}, {"usage": {"completion_tokens_details": []}}):
            self.fake.solar_data = {**valid, **changed}
            with self.subTest(changed=changed), self.assertRaises(ProviderResponseError):
                TimelySolarProvider(KEY, transport=self.fake.transport).generate(self.request("timely_solar", SOLAR_MODEL))

    def test_history_window_own_other_provenance_and_truncation(self):
        messages = (Message(Role.SYSTEM, "ignored"),
            Message(Role.ASSISTANT, "old own", agent_id="planner", provider_id="timely", model_name=GPT_MODEL),
            Message(Role.USER, "question"), Message(Role.ASSISTANT, "own", agent_id="planner"),
            Message(Role.ASSISTANT, "review", agent_id="reviewer", provider_id="timely_claude", model_name=CLAUDE_MODEL, finish_reason="max_tokens"),
            Message(Role.USER, "follow-up"))
        for cls, name, model in FAMILIES:
            cls(KEY, transport=self.fake.transport).generate(self.request(name, model, messages))
            payload = json.loads(self.fake.calls[-1].content)
            context = payload.get("contents", payload.get("messages"))
            self.assertIn("old own", str(context))
            self.assertIn("provider:timely_claude", str(context))
            self.assertIn("토큰 한도", str(context))
            self.assertIn("follow-up", str(context[-1]))
            self.assertNotIn("ignored", str(payload))

    def test_api_catalogs_and_mixed_provider_followups_both_agent_orders(self):
        choices = (("timely_gemini", GEMINI_MODEL), ("timely_solar", SOLAR_MODEL),
                   ("timely", GPT_MODEL), ("timely_claude", CLAUDE_MODEL))
        with self.fake.adapters(), self.client() as client:
            for name, model in choices[:2]:
                response = client.get(f"/providers/{name}/models")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn({"id": model}, response.json()["models"])
                self.assertEqual(response.headers["cache-control"], "no-store")
            for left, right in ((choices[0], choices[1]), (choices[1], choices[0]),
                                (choices[0], choices[2]), (choices[3], choices[1])):
                room = client.post("/conversations").json()["conversation_id"]
                route = f"/conversations/{room}/messages"
                for turn in range(2):
                    response = client.post(route, json={"prompt": f"question {turn}",
                        "planner_provider": left[0], "planner_model": left[1], "reviewer_provider": right[0], "reviewer_model": right[1]})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual([m["provider_id"] for m in response.json()["messages"]], [left[0], right[0]])
                    self.assertEqual([m["model_name"] for m in response.json()["messages"]], [left[1], right[1]])
                    sent = json.loads(self.fake.calls[-1].content)
                    self.assertIn("답변", str(sent))  # Current Planner is Reviewer context.
                    if turn:
                        self.assertIn("question 0", str(sent))
                history = client.get(f"/conversations/{room}").json()
                self.assertEqual(len(history["messages"]), 6)
                self.assertNotIn(KEY, str(history))

    def test_api_two_models_same_family_are_independent(self):
        with self.fake.adapters(), self.client() as client:
            for name, models in (("timely_gemini", (GEMINI_MODEL, GEMINI_OTHER)), ("timely_solar", (SOLAR_MODEL, SOLAR_OTHER))):
                room = client.post("/conversations").json()["conversation_id"]
                response = client.post(f"/conversations/{room}/messages", json={"prompt": "q", "provider": name,
                    "planner_model": models[0], "reviewer_model": models[1]})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual([m["model_name"] for m in response.json()["messages"]], list(models))

    def test_api_failure_preserves_previous_turn_and_single_partial_metadata(self):
        with self.fake.adapters(), self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            route = f"/conversations/{room}/messages"
            client.post(route, json={"prompt": "saved", "provider": "mock"})
            for _, name, model in FAMILIES:
                prefix = name.removeprefix("timely_")
                for remote, expected in ((401, 502), (403, 502), (429, 429), (504, 504), (500, 502)):
                    self.fake.calls.clear()
                    setattr(self.fake, prefix + "_status", remote)
                    setattr(self.fake, prefix + "_data", {"error": {"message": KEY}})
                    response = client.post(route, json={"prompt": "not saved", "planner_provider": "timely", "planner_model": GPT_MODEL,
                                                        "reviewer_provider": name, "reviewer_model": model})
                    self.assertEqual(response.status_code, expected, response.text)
                    self.assertNotIn(KEY, response.text)
                    self.assertEqual([c.method for c in self.fake.calls], ["GET", "POST", "GET", "POST"])
                    self.assertEqual(client.get(f"/conversations/{room}").json()["version"], 1)
                setattr(self.fake, prefix + "_status", 200)
                factory = gemini_message if prefix == "gemini" else solar_message
                reason = "MAX_TOKENS" if prefix == "gemini" else "length"
                setattr(self.fake, prefix + "_data", factory(reason=reason, text="partial"))
                single_room = client.post("/conversations").json()["conversation_id"]
                response = client.post(f"/conversations/{single_room}/messages", json={
                    "prompt": "q", "mode": "single", "planner_provider": name, "planner_model": model})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(response.json()["warnings"])
                self.assertTrue(response.json()["messages"][0]["is_truncated"])
                self.assertEqual(response.json()["messages"][0]["finish_reason"], reason)

    def test_api_missing_shared_key_keeps_mock_and_history_no_vendor_key_fallback(self):
        with self.client(Settings()) as client:
            for _, name, _ in FAMILIES:
                self.assertEqual(client.get(f"/providers/{name}/models").status_code, 503)
                room = client.post("/conversations").json()["conversation_id"]
                self.assertEqual(client.post(f"/conversations/{room}/messages", json={"prompt": "q", "provider": name}).status_code, 503)
                self.assertEqual(client.post(f"/conversations/{room}/messages", json={"prompt": "q", "provider": "mock"}).status_code, 200)
            schema = client.get("/openapi.json").text
            self.assertIn("timely_gemini", schema)
            self.assertIn("timely_solar", schema)
            self.assertNotIn("timely_api_key", schema)
        self.assertEqual(self.fake.calls, [])

    def test_api_catalog_errors_and_unselected_foreign_models_never_post(self):
        with self.fake.adapters(), self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get(f"/conversations/{room}").status_code, 200)
            self.assertEqual(self.fake.calls, [])
            for cls, name, model in FAMILIES:
                for error, status in ((ProviderAuthenticationError(KEY), 502), (ProviderRateLimitError(KEY), 429),
                                      (ProviderTimeoutError(KEY), 504), (ProviderResponseError(KEY), 502)):
                    with patch.object(cls, "list_models", side_effect=error):
                        response = client.get(f"/providers/{name}/models")
                    self.assertEqual(response.status_code, status)
                    self.assertNotIn(KEY, response.text)
                for selected in (None, GPT_MODEL, "foreign"):
                    payload = {"prompt": "q", "mode": "single", "planner_provider": name}
                    if selected is not None:
                        payload["planner_model"] = selected
                    response = client.post(f"/conversations/{room}/messages", json=payload)
                    # Preserve the service's existing sanitized generation-error mapping.
                    self.assertEqual(response.status_code, 502, (name, selected, response.text))
                with patch.object(cls, "list_models", return_value=[]):
                    response = client.get(f"/providers/{name}/models")
                    self.assertEqual(response.json(), {"models": []})
                    self.assertEqual(client.post(f"/conversations/{room}/messages", json={"prompt": "q", "mode": "single",
                        "planner_provider": name, "planner_model": model}).status_code, 502)
            self.assertTrue(all(call.method == "GET" for call in self.fake.calls))
            self.assertEqual(client.get(f"/conversations/{room}").json()["messages"], [])

    def failure_detail(self, action, error=ProviderResponseError):
        with self.assertLogs("multi_ai_studio.providers.timely_diagnostics", level="WARNING") as logs:
            with self.assertRaises(error):
                action()
        self.assertEqual(len(logs.records), 1)  # Catalog recheck must not double-log.
        record = logs.records[0]
        self.assertIsNone(record.exc_info)
        self.assertTrue(record.getMessage().startswith("timely_provider_failure "))
        self.assertNotIn(KEY, record.getMessage())
        return json.loads(record.getMessage().split(" ", 1)[1])

    def test_diagnostics_http_200_parse_failures_identify_exact_stage(self):
        for cls, name, model in FAMILIES:
            factory = gemini_message if name == "timely_gemini" else solar_message
            fields = (("modelVersion", "model"), ("candidates", "choices"),
                      ("usageMetadata", "usage"))
            index = 0 if name == "timely_gemini" else 1
            for pair, value, stage in ((fields[0], "other-model", "response_model"),
                    (fields[1], [], "response_candidates" if index == 0 else "response_choices"),
                    (fields[2], [], "response_usage")):
                data = {**factory(), pair[index]: value}
                provider = cls(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))
                with patch.object(provider, "list_models", return_value=[{"id": model}]):
                    detail = self.failure_detail(lambda: provider.generate(self.request(name, model)))
                self.assertEqual(detail["provider_id"], name)
                self.assertEqual(detail["operation"], "generation")
                self.assertEqual(detail["stage"], stage)
                self.assertEqual((detail["http_status"], detail["upstream_http_status"]), (502, 200))
                self.assertEqual(detail["response_format"], "application/json")
                self.assertEqual(detail["response_shape"], "candidates" if index == 0 else "choices")

    def test_solar_response_model_missing_type_and_format_are_distinct(self):
        cases = [({}, "model_missing", "missing")]
        cases.extend(({"model": value}, "model_invalid_type", "invalid")
                     for value in (None, True, 123, [], {}))
        cases.extend(({"model": value}, "model_invalid_format", "invalid")
                     for value in ("", " solar-mini4", "solar-mini4 ", "solar-mini4\n",
                                   "solar/mini4", "SOLAR-MINI4", "solar-한글", "s" * 201))
        for fields, reason, state in cases:
            with self.subTest(fields=fields):
                data = solar_message()
                data.pop("model")
                data.update(fields)
                self.fake.solar_data = data
                self.fake.calls.clear()
                provider = TimelySolarProvider(KEY, transport=self.fake.transport)
                with patch.object(provider, "list_models", return_value=[{"id": "solar-mini4"}]):
                    detail = self.failure_detail(lambda: provider.generate(self.request("timely_solar", "solar-mini4")))
                self.assertEqual((detail["stage"], detail["reason"]), ("response_model", reason))
                self.assertEqual(detail["returned_model_state"], state)
                self.assertIsNone(detail["returned_model"])
                self.assertEqual(detail["requested_model"], "solar-mini4")
                self.assertEqual(detail["model_match"], "not_checked")
                self.assertEqual((detail["http_status"], detail["upstream_http_status"]), (502, 200))
                self.assertEqual(len(self.fake.calls), 1)

    def test_solar_only_documented_directional_aliases_are_accepted(self):
        aliases = {
            "solar-mini4": ("solar-mini-4-5", "solar-mini-4-5-261203"),
            "solar-mini-4": ("solar-mini-4-5", "solar-mini-4-5-261203"),
            "solar-mini-4-5-preview": ("solar-mini-4-5", "solar-mini-4-5-261203"),
            "solar-mini-4-5": ("solar-mini-4-5-261203",),
            "solar-pro4": ("solar-pro-4", "solar-pro4-260806", "solar-pro-4-260806"),
            "solar-pro-4": ("solar-pro4", "solar-pro4-260806", "solar-pro-4-260806"),
            "solar-pro4-260806": ("solar-pro-4-260806",),
            "solar-pro-4-260806": ("solar-pro4-260806",),
            "solar-pro-4-contributor": ("solar-pro-4-260806-contributor",),
        }
        for requested, returns in aliases.items():
            for actual in returns:
                with self.subTest(requested=requested, actual=actual):
                    self.fake.calls.clear()
                    self.fake.solar_data = solar_message(actual)
                    provider = TimelySolarProvider(KEY, transport=self.fake.transport)
                    with (patch.object(provider, "list_models", return_value=[{"id": requested}]),
                          self.assertNoLogs("multi_ai_studio.providers.timely_diagnostics", level="WARNING"),
                          self.assertLogs("multi_ai_studio.providers.timely_solar", level="INFO") as logs):
                        result = provider.generate(self.request("timely_solar", requested))
                    self.assertEqual(result.model_name, actual)
                    self.assertEqual(json.loads(self.fake.calls[0].content)["model"], requested)
                    self.assertEqual(len(self.fake.calls), 1)
                    self.assertEqual(len(logs.records), 1)
                    detail = json.loads(logs.records[0].getMessage().split(" ", 1)[1])
                    self.assertEqual(detail, {"provider_id": "timely_solar", "requested_model": requested,
                        "returned_model": actual, "model_match": "documented_alias"})
                    self.assertNotIn(KEY, logs.output[0])
                    self.assertNotIn(result.content, logs.output[0])
                    self.assertIsNone(logs.records[0].exc_info)

    def test_solar_unconfirmed_suffix_cross_family_and_reverse_mapping_rejected(self):
        for requested, actual in (("solar-mini4", "solar-mini4-unknown"),
                ("solar-mini4", "solar-mini4-260922"), ("solar-mini4", "solar-mini-4-5-999999"),
                ("solar-mini4", "solar-pro-4"), ("solar-mini4", GEMINI_MODEL),
                ("solar-mini-4-5-261203", "solar-mini4"),
                ("solar-pro-4", "solar-pro-4-260806-contributor")):
            with self.subTest(requested=requested, actual=actual):
                self.fake.solar_data = solar_message(actual)
                self.fake.calls.clear()
                provider = TimelySolarProvider(KEY, transport=self.fake.transport)
                with patch.object(provider, "list_models", return_value=[{"id": requested}]):
                    detail = self.failure_detail(lambda: provider.generate(self.request("timely_solar", requested)))
                self.assertEqual((detail["stage"], detail["reason"]), ("response_model", "model_mismatch"))
                self.assertEqual(detail["model_match"], "mismatch")
                self.assertEqual(detail["returned_model_state"], "valid")
                expected = actual if actual in ("solar-pro-4", "solar-mini4", "solar-pro-4-260806-contributor") else "redacted"
                self.assertEqual(detail["returned_model"], expected)
                self.assertEqual(detail["requested_model"], requested)
                self.assertEqual(len(self.fake.calls), 1)

    def test_solar_model_log_redacts_keys_untrusted_ids_and_payloads(self):
        for actual in (KEY, "solar-" + KEY, "solar-private-token-canary", "private-body\ncanary"):
            self.fake.solar_data = solar_message(actual, text="private-answer-canary")
            self.fake.solar_data["debug"] = "private-header-canary"
            provider = TimelySolarProvider(KEY, transport=self.fake.transport)
            with patch.object(provider, "list_models", return_value=[{"id": "solar-mini4"}]):
                detail = self.failure_detail(lambda: provider.generate(self.request("timely_solar", "solar-mini4")))
            for secret in (actual, "private-answer-canary", "private-header-canary"):
                self.assertNotIn(secret, json.dumps(detail))
            self.assertIn(detail["returned_model"], (None, "redacted"))
        # Even a documented name must not be logged if it contains the key.
        provider = TimelySolarProvider("mini4", transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=solar_message("solar-mini4"))))
        with patch.object(provider, "list_models", return_value=[{"id": "solar-pro-4"}]):
            detail = self.failure_detail(lambda: provider.generate(self.request("timely_solar", "solar-pro-4")))
        self.assertEqual(detail["returned_model"], "redacted")
        self.assertNotIn("mini4", json.dumps(detail))

    def test_solar_alias_diagnostics_survive_later_validation_but_not_next_call(self):
        provider = TimelySolarProvider(KEY, transport=self.fake.transport)
        with (patch.object(provider, "list_models", return_value=[{"id": "solar-mini4"}]),
              self.assertNoLogs("multi_ai_studio.providers.timely_solar", level="INFO")):
            self.fake.solar_data = {**solar_message("solar-mini-4-5-261203"), "usage": []}
            detail = self.failure_detail(lambda: provider.generate(self.request("timely_solar", "solar-mini4")))
            self.assertEqual(detail["stage"], "response_usage")
            self.assertEqual(detail["model_match"], "documented_alias")
            self.assertEqual(detail["requested_model"], "solar-mini4")
            self.assertEqual(detail["returned_model"], "solar-mini-4-5-261203")
            self.fake.solar_data.pop("model")
            detail = self.failure_detail(lambda: provider.generate(self.request("timely_solar", "solar-mini4")))
            self.assertEqual(detail["reason"], "model_missing")
            self.assertIsNone(detail["returned_model"])
            self.assertEqual(detail["model_match"], "not_checked")

    def test_solar_exact_model_success_has_no_resolution_log(self):
        self.fake.solar_data = solar_message("solar-mini4")
        provider = TimelySolarProvider(KEY, model="solar-mini4", transport=self.fake.transport)
        with (patch.object(provider, "list_models", return_value=[{"id": "solar-mini4"}]),
              self.assertNoLogs("multi_ai_studio.providers.timely_solar", level="INFO"),
              self.assertNoLogs("multi_ai_studio.providers.timely_diagnostics", level="WARNING")):
            result = provider.generate(self.request("timely_solar", None))
        self.assertEqual(result.model_name, "solar-mini4")

    def test_solar_documented_alias_api_preserves_actual_model_and_gemini(self):
        with (self.fake.adapters(), self.client() as client,
              patch.object(TimelySolarProvider, "list_models", return_value=[{"id": "solar-mini4"}])):
            self.fake.solar_data = solar_message("solar-mini-4-5-261203")
            room = client.post("/conversations").json()["conversation_id"]
            response = client.post(f"/conversations/{room}/messages", json={"prompt": "private-question",
                "planner_provider": "timely_gemini", "planner_model": GEMINI_MODEL,
                "reviewer_provider": "timely_solar", "reviewer_model": "solar-mini4"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual([m["model_name"] for m in response.json()["messages"]],
                             [GEMINI_MODEL, "solar-mini-4-5-261203"])
            stored = client.get(f"/conversations/{room}").json()["messages"]
            self.assertEqual(stored[-1]["model_name"], "solar-mini-4-5-261203")
            self.assertEqual(json.loads(self.fake.calls[-1].content)["model"], "solar-mini4")

    def test_diagnostics_http_error_allowlists_no_keys_tokens_bodies_or_headers(self):
        secrets = (KEY, "private-prompt-canary", "private-answer-canary", "private-token-canary")
        for cls, name, _ in FAMILIES:
            model = "gemini-unit-test" if name == "timely_gemini" else "solar-mini4"
            calls = []

            def handler(request):
                calls.append(request)
                return httpx.Response(400, json={"error": {
                    "code": "INVALID_ARGUMENT", "param": "max_tokens", "message": " ".join(secrets),
                }}, headers={"x-request-id": " ".join(secrets), "x-debug": KEY})

            provider = cls(KEY, transport=httpx.MockTransport(handler))
            request = GenerationRequest(AgentConfig("planner", secrets[1], name, model),
                                        (Message(Role.USER, secrets[2]),))
            with patch.object(provider, "list_models", return_value=[{"id": model}]):
                detail = self.failure_detail(lambda: provider.generate(request=request))
            self.assertEqual(len(calls), 1)
            self.assertEqual(detail["model"], model)
            self.assertEqual(detail["stage"], "http_response")
            self.assertEqual(detail["upstream_http_status"], 400)
            self.assertEqual(detail["upstream_error_code"], "INVALID_ARGUMENT")
            self.assertEqual(detail["param"], "max_tokens")
            for secret in secrets:
                self.assertNotIn(secret, json.dumps(detail))
            expected_fields = {"provider_id", "model", "operation", "stage", "reason",
                "upstream_http_status", "http_status", "response_format", "response_shape",
                "upstream_error_code", "param", "error_code"}
            if name == "timely_solar":
                expected_fields.update({"requested_model", "returned_model", "returned_model_state", "model_match"})
            self.assertEqual(set(detail), expected_fields)

    def test_diagnostics_untrusted_models_error_codes_media_types_are_redacted(self):
        for cls, name, _ in FAMILIES:
            prefix = "gemini-" if name == "timely_gemini" else "solar-"
            for model in (KEY, prefix + KEY, "arbitrary-secret-model"):
                provider = cls(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200,
                    json={"error": {"code": KEY, "param": KEY, "message": KEY}},
                    headers={"content-type": KEY})))
                with patch.object(provider, "list_models", return_value=[{"id": model}]):
                    detail = self.failure_detail(lambda: provider.generate(self.request(name, model)))
                self.assertEqual(detail["model"], "redacted")
                self.assertEqual(detail["response_format"], "other")
                self.assertEqual(detail["upstream_error_code"], "unrecognized")
                self.assertNotIn("param", detail)
                self.assertEqual(detail["reason"], "upstream_error_envelope")

    def test_diagnostics_nonjson_sse_null_and_arrays_do_not_dump_body(self):
        for cls, name, model in FAMILIES:
            for body, content_type, shape in ((KEY, "text/html", "non_json"),
                    ("data: " + KEY + "\n\n", "text/event-stream", "non_json"),
                    ("null", "application/json", "null"), ("[]", "application/json", "array")):
                provider = cls(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(
                    200, text=body, headers={"content-type": content_type})))
                with patch.object(provider, "list_models", return_value=[{"id": model}]):
                    detail = self.failure_detail(lambda: provider.generate(self.request(name, model)))
                self.assertEqual(detail["stage"], "response_json")
                self.assertEqual(detail["response_format"], content_type)
                self.assertEqual(detail["response_shape"], shape)

    def test_diagnostics_catalog_recheck_failure_and_transport_status_not_confused(self):
        for cls, name, model in FAMILIES:
            provider = cls(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(403, json={"error": KEY})))
            detail = self.failure_detail(lambda: provider.generate(self.request(name, model)), ProviderAuthenticationError)
            self.assertEqual(detail["operation"], "model_catalog")
            self.assertEqual(detail["upstream_http_status"], 403)
            self.assertEqual(detail["error_code"], "provider_authentication_error")
            for failure, error in ((httpx.ReadTimeout(KEY), ProviderTimeoutError),
                                   (httpx.ConnectError(KEY), ProviderConnectionError)):
                def handler(request):
                    raise failure
                provider = cls(KEY, transport=httpx.MockTransport(handler))
                with patch.object(provider, "list_models", return_value=[{"id": model}]):
                    detail = self.failure_detail(lambda: provider.generate(self.request(name, model)), error)
                self.assertEqual(detail["stage"], "transport")
                self.assertIsNone(detail["upstream_http_status"])
                self.assertEqual(detail["response_format"], "not_received")

    def test_diagnostics_success_has_no_failure_log_and_calls_do_not_share_state(self):
        with self.assertNoLogs("multi_ai_studio.providers.timely_diagnostics", level="WARNING"):
            for cls, name, model in FAMILIES:
                cls(KEY, transport=self.fake.transport).generate(self.request(name, model))
        for cls, name, model in FAMILIES:
            provider = cls(KEY, transport=self.fake.transport)
            detail = self.failure_detail(lambda: provider.generate(self.request(name, None)), ProviderNotAllowedError)
            self.assertEqual(detail["provider_id"], name)
            self.assertEqual(detail["stage"], "model_selection")
            self.assertEqual(detail["model"], "missing")
            self.assertIsNone(detail["upstream_http_status"])
            self.assertEqual(detail["response_shape"], "not_received")

    def test_diagnostics_empty_text_vs_budget_exhaustion(self):
        for cls, name, model in FAMILIES:
            factory = gemini_message if name == "timely_gemini" else solar_message
            prefix = name.removeprefix("timely_")
            provider = cls(KEY, transport=self.fake.transport)
            for reason, expected, error in (("STOP" if prefix == "gemini" else "stop", "empty_text", ProviderResponseError),
                    ("MAX_TOKENS" if prefix == "gemini" else "length", "empty_output_at_limit", ProviderOutputLimitError)):
                setattr(self.fake, prefix + "_data", factory(reason=reason, text=""))
                detail = self.failure_detail(lambda: provider.generate(self.request(name, model)), error)
                self.assertEqual(detail["stage"], "response_content")
                self.assertEqual(detail["reason"], expected)
                self.assertEqual(detail["upstream_http_status"], 200)

    def test_diagnostics_api_reviewer_failure_identified_and_turn_not_saved(self):
        with self.fake.adapters(), self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            self.fake.solar_data = {**solar_message(), "model": "unrelated-model"}
            with self.assertLogs("multi_ai_studio.providers.timely_diagnostics", level="WARNING") as logs:
                response = client.post(f"/conversations/{room}/messages", json={"prompt": "private-prompt",
                    "planner_provider": "timely_gemini", "planner_model": GEMINI_MODEL,
                    "reviewer_provider": "timely_solar", "reviewer_model": SOLAR_MODEL})
            self.assertEqual(response.status_code, 502)
            self.assertEqual(len(logs.records), 1)
            detail = json.loads(logs.records[0].getMessage().split(" ", 1)[1])
            self.assertEqual(detail["provider_id"], "timely_solar")
            self.assertEqual(detail["stage"], "response_model")
            self.assertNotIn("private-prompt", logs.output[0])
            self.assertEqual(client.get(f"/conversations/{room}").json()["messages"], [])
