"""All Timely traffic uses HTTPX MockTransport and synthetic credentials/models."""

import json
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.bootstrap import build_agents
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError, ProviderConnectionError, ProviderNotAllowedError,
    ProviderRateLimitError, ProviderResponseError, ProviderTimeoutError,
)
from multi_ai_studio.domain.models import AgentConfig, GenerationRequest, Message, Role
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.providers.timely import BASE_URL, TimelyProvider

KEY = "unit-test-timely-secret"
MODELS = ["test-school-plan", "test-school-review"]


def completed(model=MODELS[0]):
    return {"status": "completed", "model": model, "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "role": "assistant", "status": "completed", "content": [
            {"type": "output_text", "text": "학교 모델 답변"},
        ]},
    ], "usage": {"input_tokens": 12, "output_tokens": 8,
                 "output_tokens_details": {"reasoning_tokens": 3}}}


class TimelyTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.generation = completed()
        self.model_data = {"data": [{"id": model} for model in MODELS]}

        def handler(request):
            self.calls.append(request)
            self.assertEqual(request.headers["Authorization"], "Bearer " + KEY)
            self.assertTrue(str(request.url).startswith(BASE_URL + "/"))
            if request.method == "GET":
                return httpx.Response(200, json=self.model_data)
            return httpx.Response(200, json=self.generation)

        self.transport = httpx.MockTransport(handler)
        self.provider = TimelyProvider(KEY, transport=self.transport)
        self.request = GenerationRequest(AgentConfig("planner", "plan", "timely", MODELS[0]),
                                         (Message(Role.USER, "question"),))

    def test_catalog_and_responses_payload_usage(self):
        result = self.provider.generate(self.request)
        self.assertEqual(result.model_name, MODELS[0])
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (12, 8, 3))
        self.assertEqual([call.method for call in self.calls], ["GET", "POST"])
        self.assertEqual(str(self.calls[-1].url), BASE_URL + "/responses")
        payload = json.loads(self.calls[-1].content)
        self.assertEqual(payload, {"model": MODELS[0], "instructions": "plan",
                                  "input": [{"role": "user", "content": "question"}],
                                  "store": False, "stream": False})
        self.assertNotIn(KEY, self.calls[-1].url.query.decode())

    def test_snapshot_model_and_missing_usage_preserved_without_estimates(self):
        self.generation = {**completed(), "model": MODELS[0] + "-2026-12-01", "usage": None}
        result = self.provider.generate(self.request)
        self.assertEqual(result.model_name, MODELS[0] + "-2026-12-01")
        self.assertIsNone(result.prompt_tokens)
        self.assertIsNone(result.completion_tokens)
        self.assertIsNone(result.output_token_limit)

    def test_registry_and_explicit_env_agent_models(self):
        settings = Settings.from_env({"TIMELY_API_KEY": KEY, "STUDIO_PROVIDER": "timely",
                                      "STUDIO_PLANNER_MODEL": MODELS[0],
                                      "STUDIO_REVIEWER_MODEL": MODELS[1]})
        self.assertNotIn(KEY, repr(settings))
        self.assertEqual([a.model_name for a in build_agents(settings)], MODELS)
        registry = ProviderRegistry()
        registry.register(self.provider)
        self.assertIs(registry.get("timely"), self.provider)
        with self.assertRaises(ValueError):
            Settings.from_env({"STUDIO_PROVIDER": "timely"})
        for value in ("nan", "inf", "0", "-1", KEY):
            with self.assertRaises(ValueError):
                Settings.from_env({"TIMELY_TIMEOUT_SECONDS": value})

    def test_no_default_or_unlisted_model_generation(self):
        for model in (None, "not-in-school-catalog"):
            with self.subTest(model=model), self.assertRaises(ProviderNotAllowedError):
                self.provider.generate(replace(self.request, agent=AgentConfig("planner", "plan", "timely", model)))
        self.assertTrue(all(call.method == "GET" for call in self.calls))

    def test_catalog_empty_duplicates_and_invalid_shapes(self):
        self.model_data = {"data": []}
        self.assertEqual(self.provider.list_models(), [])
        self.model_data = {"data": [{"id": MODELS[0]}] * 2}
        self.assertEqual(self.provider.list_models(), [{"id": MODELS[0]}])
        for data in ({}, {"data": {}}, {"data": [None]}, {"data": [{"id": ""}]},
                     {"data": [{"id": "bad\nmodel"}]}, {"data": [{"id": 3}]}):
            self.model_data = data
            with self.subTest(data=data), self.assertRaises(ProviderResponseError):
                self.provider.list_models()

    def test_http_failures_sanitized_single_attempt_both_routes(self):
        for status, error in ((401, ProviderAuthenticationError), (403, ProviderAuthenticationError),
                              (429, ProviderRateLimitError), (408, ProviderTimeoutError),
                              (504, ProviderTimeoutError), (500, ProviderResponseError),
                              (302, ProviderResponseError)):
            for generation in (False, True):
                calls = []

                def handler(request):
                    calls.append(request)
                    return httpx.Response(status, json={"error": {"message": KEY}},
                                          headers={"Retry-After": "0", "Location": "https://example.invalid"})

                provider = TimelyProvider(KEY, transport=httpx.MockTransport(handler))
                with patch.object(provider, "list_models", return_value=[{"id": MODELS[0]}]) if generation else nullcontext():
                    with self.subTest(status=status, generation=generation), self.assertRaises(error) as caught:
                        provider.generate(self.request) if generation else provider.list_models()
                self.assertNotIn(KEY, str(caught.exception))
                self.assertEqual(len(calls), 1)

    def test_network_errors_no_retry(self):
        for error, expected in ((httpx.ReadTimeout(KEY), ProviderTimeoutError),
                                (httpx.ConnectError(KEY), ProviderConnectionError)):
            calls = []

            def handler(request):
                calls.append(request)
                raise error

            provider = TimelyProvider(KEY, transport=httpx.MockTransport(handler))
            with self.assertRaises(expected) as caught:
                provider.list_models()
            self.assertNotIn(KEY, str(caught.exception))
            self.assertEqual(len(calls), 1)

    def test_invalid_json_response(self):
        provider = TimelyProvider(KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, text=KEY)))
        with self.assertRaises(ProviderResponseError):
            provider.list_models()

    def test_failed_partial_refused_tool_and_invalid_usage_rejected(self):
        for change in ({"status": "failed"}, {"status": "incomplete"}, {"status": "in_progress"},
                       {"error": {"message": KEY}}, {"output": []}, {"output": None},
                       {"output": [{"type": "function_call"}]}, {"model": "unrequested-model"},
                       {"output": [{"type": "message", "role": "assistant", "content": [{"type": "refusal"}]}]},
                       {"usage": {"output_tokens": -1}}, {"usage": []}):
            self.generation = {**completed(), **change}
            with self.subTest(change=change), self.assertRaises(ProviderResponseError):
                self.provider.generate(self.request)

    def test_cross_agent_context_and_own_history(self):
        request = replace(self.request, messages=(
            Message(Role.SYSTEM, "ignored"), Message(Role.USER, "question"),
            Message(Role.ASSISTANT, "own", agent_id="planner", provider_id="timely", model_name=MODELS[0]),
            Message(Role.ASSISTANT, "review", agent_id="reviewer", provider_id="mock", model_name="mock-v1", finish_reason="length"),
            Message(Role.USER, "follow-up"),
        ))
        self.provider.generate(request)
        messages = json.loads(self.calls[-1].content)["input"]
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "user"])
        self.assertIn("agent:reviewer provider:mock model:mock-v1", messages[2]["content"])
        self.assertIn("토큰 한도", messages[2]["content"])

    def test_api_catalog_selection_atomic_history_and_error_mapping(self):
        self.generation.pop("model")
        settings = Settings(timely_api_key=KEY)
        with (patch("multi_ai_studio.api.routes.TimelyProvider", return_value=self.provider),
              patch("multi_ai_studio.bootstrap.TimelyProvider", return_value=self.provider),
              patch("multi_ai_studio.chatgpt.config.dotenv_values", return_value={}),
              TestClient(create_app(settings), base_url="http://127.0.0.1",
                         client=("127.0.0.1", 50000)) as client):
            room = client.post("/conversations").json()["conversation_id"]
            self.assertEqual(self.calls, [])
            catalog = client.get("/providers/timely/models")
            self.assertEqual(catalog.json(), {"models": [{"id": m} for m in MODELS]})
            self.assertEqual(catalog.headers["cache-control"], "no-store")
            route = f"/conversations/{room}/messages"
            payload = {"prompt": "question", "planner_provider": "timely", "reviewer_provider": "timely",
                       "planner_model": MODELS[0], "reviewer_model": MODELS[1]}
            response = client.post(route, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            posts = [json.loads(c.content) for c in self.calls if c.method == "POST"]
            self.assertEqual([p["model"] for p in posts], MODELS)
            self.assertIn("학교 모델 답변", posts[1]["input"][-1]["content"])
            self.assertEqual(len(client.get(f"/conversations/{room}").json()["messages"]), 3)
            for exc, status in ((ProviderAuthenticationError(KEY), 502),
                                (ProviderRateLimitError(KEY), 429), (ProviderTimeoutError(KEY), 504),
                                (ProviderResponseError(KEY), 502)):
                with patch.object(self.provider, "generate", side_effect=exc):
                    failure = client.post(route, json=payload)
                self.assertEqual(failure.status_code, status)
                self.assertNotIn(KEY, failure.text)
            self.generation = {**completed(), "status": "incomplete"}
            self.assertEqual(client.post(route, json=payload).status_code, 502)
            self.assertEqual(len(client.get(f"/conversations/{room}").json()["messages"]), 3)
            self.assertNotIn(KEY, client.get("/openapi.json").text)

    def test_api_missing_key_keeps_mock_and_history_available(self):
        with (patch("multi_ai_studio.chatgpt.config.dotenv_values", return_value={}),
              TestClient(create_app(Settings()), base_url="http://127.0.0.1",
                         client=("127.0.0.1", 50000)) as client):
            self.assertEqual(client.get("/providers/timely/models").status_code, 503)
            room = client.post("/conversations").json()["conversation_id"]
            self.assertEqual(client.post(f"/conversations/{room}/messages", json={
                "prompt": "offline", "provider": "mock"}).status_code, 200)

    def test_api_mixed_provider_follow_up_and_reviewer_failure_rolls_back(self):
        self.generation.pop("model")  # Use requested alias when upstream omits model.
        with (patch("multi_ai_studio.api.routes.TimelyProvider", return_value=self.provider),
              patch("multi_ai_studio.bootstrap.TimelyProvider", return_value=self.provider),
              patch("multi_ai_studio.chatgpt.config.dotenv_values", return_value={}),
              TestClient(create_app(Settings(timely_api_key=KEY)), base_url="http://127.0.0.1",
                         client=("127.0.0.1", 50000)) as client):
            room = client.post("/conversations").json()["conversation_id"]
            route = f"/conversations/{room}/messages"
            self.assertEqual(client.post(route, json={"prompt": "first", "provider": "mock"}).status_code, 200)
            payload = {"prompt": "follow-up", "planner_provider": "mock",
                       "reviewer_provider": "timely", "reviewer_model": MODELS[1]}
            self.assertEqual(client.post(route, json=payload).status_code, 200)
            sent = json.loads(self.calls[-1].content)
            self.assertEqual(sent["model"], MODELS[1])
            self.assertIn("first", str(sent["input"]))
            self.assertIn("provider:mock", sent["input"][-1]["content"])
            self.generation["status"] = "failed"
            self.assertEqual(client.post(route, json=payload).status_code, 502)
            saved = client.get(f"/conversations/{room}").json()
            self.assertEqual(saved["version"], 2)
            self.assertEqual(len(saved["messages"]), 6)

    def test_compose_key_is_runtime_backend_only_and_secret_files_ignored(self):
        root = Path(__file__).resolve().parents[1]
        compose = (root / "compose.yaml").read_text(encoding="utf-8")
        postgres, remainder = compose.split("  backend:\n", 1)
        backend, frontend = remainder.split("  frontend:\n", 1)
        self.assertIn("TIMELY_API_KEY: ${TIMELY_API_KEY:-}", backend)
        self.assertIn("TIMELY_CLAUDE_MODEL: ${TIMELY_CLAUDE_MODEL:-}", backend)
        self.assertIn("TIMELY_CLAUDE_MAX_TOKENS: ${TIMELY_CLAUDE_MAX_TOKENS:-2048}", backend)
        for setting, default in (("TIMELY_GEMINI_MODEL", ""), ("TIMELY_GEMINI_MAX_OUTPUT_TOKENS", "2048"),
                                 ("TIMELY_SOLAR_MODEL", ""), ("TIMELY_SOLAR_MAX_TOKENS", "2048")):
            self.assertIn(f"{setting}: ${{{setting}:-{default}}}", backend)
        self.assertNotIn("TIMELY", postgres)
        self.assertNotIn("TIMELY", frontend)
        self.assertNotIn("args:", compose)
        self.assertIn("name: multi-ai-studio_postgres_data", compose)
        for path in (root / "Dockerfile.backend", root / "frontend/Dockerfile"):
            self.assertNotIn("TIMELY_API_KEY", path.read_text(encoding="utf-8"))
        for path in (root / ".dockerignore", root / "frontend/.dockerignore"):
            ignore = path.read_text(encoding="utf-8")
            self.assertIn("**/.env", ignore)
            self.assertIn("**/.env.*", ignore)
