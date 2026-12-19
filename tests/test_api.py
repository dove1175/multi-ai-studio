"""FastAPI tests use loopback ASGI clients and never call external AI APIs."""

import json
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.__main__ import main as server_main
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import (
    ConversationConflictError, ProviderAuthenticationError, ProviderConnectionError,
    ProviderOutputLimitError, ProviderRateLimitError, ProviderResponseError,
    ProviderTimeoutError, StorageConnectionError, StorageTransactionError,
)
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.groq import GroqProvider
from multi_ai_studio.repositories.memory import InMemoryConversationRepository

SECRET = "unit-test-secret-never-return-this"
GROQ_MODEL = "openai/gpt-oss-120b"


class ApiTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("httpx.HTTPTransport.handle_request",
                        side_effect=AssertionError("real external HTTP is forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    @contextmanager
    def client(self, settings=None, repository=None, **kwargs):
        app = create_app(settings or Settings(), repository)
        with TestClient(app, base_url="http://127.0.0.1",
                        client=("127.0.0.1", 50000), **kwargs) as client:
            yield client

    def room(self, client):
        response = client.post("/conversations")
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["conversation_id"]

    def test_health_and_swagger_without_credentials(self):
        with self.client() as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok", "storage": "memory"})
            self.assertIn("swagger", client.get("/docs").text.lower())
            schema = client.get("/openapi.json").json()
            self.assertIn("/conversations/{conversation_id}/messages", schema["paths"])
            for name in ("gemini_api_key", "groq_api_key", "password"):
                self.assertNotIn(name, json.dumps(schema).lower())

    def test_create_list_and_read_empty_conversation(self):
        with self.client() as client:
            conversation_id = self.room(client)
            history = client.get("/conversations/" + conversation_id).json()
            self.assertEqual(history["version"], 0)
            self.assertEqual(history["messages"], [])
            listing = client.get("/conversations").json()
            self.assertEqual(listing["items"][0]["conversation_id"], conversation_id)
            self.assertEqual(listing["items"][0]["message_count"], 0)

    def test_mock_collaboration_saves_question_and_two_answers(self):
        with self.client() as client:
            conversation_id = self.room(client)
            response = client.post("/conversations/" + conversation_id + "/messages", json={
                "prompt": "first question", "provider": "mock",
            })
            self.assertEqual(response.status_code, 200, response.text)
            turn = response.json()
            self.assertEqual(turn["version"], 1)
            self.assertEqual([message["agent_id"] for message in turn["messages"]],
                             ["planner", "reviewer"])
            self.assertTrue(all(message["provider_id"] == "mock" for message in turn["messages"]))
            self.assertTrue(all(message["model_name"] == "mock-v1" for message in turn["messages"]))
            history = client.get("/conversations/" + conversation_id).json()
            self.assertEqual(len(history["messages"]), 3)
            self.assertEqual(history["messages"][0]["content"], "first question")
            self.assertEqual(history["messages"][0]["role"], "user")

    def test_follow_up_uses_prior_context_in_same_app(self):
        with self.client() as client:
            conversation_id = self.room(client)
            route = "/conversations/" + conversation_id + "/messages"
            client.post(route, json={"prompt": "first question", "provider": "mock"})
            response = client.post(route, json={"prompt": "follow-up", "provider": "mock"})
            self.assertEqual(response.json()["version"], 2)
            self.assertIn("previous_agents=planner,reviewer",
                          response.json()["messages"][0]["content"])
            self.assertEqual(len(client.get("/conversations/" + conversation_id).json()["messages"]), 6)

    def test_single_mode_runs_only_planner(self):
        with self.client() as client:
            conversation_id = self.room(client)
            response = client.post("/conversations/" + conversation_id + "/messages", json={
                "prompt": "one answer", "provider": "mock", "mode": "single",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["messages"]), 1)
            self.assertEqual(response.json()["messages"][0]["agent_id"], "planner")

    def test_listing_pagination_counts_messages_without_returning_content(self):
        with self.client() as client:
            self.room(client)
            second = self.room(client)
            client.post("/conversations/" + second + "/messages", json={
                "prompt": "single question", "provider": "mock", "mode": "single"
            })
            self.room(client)
            page = client.get("/conversations?limit=1&offset=1").json()
            self.assertEqual(page["items"][0]["conversation_id"], second)
            self.assertEqual(page["items"][0]["message_count"], 2)
            self.assertNotIn("messages", page["items"][0])

    def test_unknown_id_and_invalid_uuid_are_distinct_safe_errors(self):
        with self.client() as client:
            missing = client.get("/conversations/" + str(uuid4()))
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json()["error"]["code"], "conversation_not_found")
            self.assertEqual(client.get("/conversations/not-a-uuid").status_code, 422)

    def test_request_validation_never_echoes_raw_values_or_secret_fields(self):
        cases = (
            {"prompt": ""}, {"prompt": "   "}, {"prompt": 123},
            {"prompt": "x" * 16001}, {"prompt": "q", "provider": SECRET},
            {"prompt": "q", "api_key": SECRET},
            {"prompt": "q", SECRET: "extra-field"},
            {"prompt": "q", "mode": "single", "reviewer_provider": "mock"},
        )
        with self.client() as client:
            conversation_id = self.room(client)
            route = "/conversations/" + conversation_id + "/messages"
            for payload in cases:
                with self.subTest(fields=list(payload)):
                    response = client.post(route, json=payload)
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn(SECRET, response.text)
                    self.assertNotIn('"input"', response.text)
            self.assertEqual(client.get("/conversations/" + conversation_id).json()["messages"], [])

    def test_invalid_json_and_pagination_are_rejected(self):
        with self.client() as client:
            conversation_id = self.room(client)
            response = client.post("/conversations/" + conversation_id + "/messages",
                                   content=SECRET, headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(SECRET, response.text)
            for query in ("limit=0", "limit=101", "offset=-1"):
                self.assertEqual(client.get("/conversations?" + query).status_code, 422)

    def test_create_rejects_credential_fields(self):
        with self.client() as client:
            response = client.post("/conversations", json={"password": SECRET})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(SECRET, response.text)

    def test_selected_unconfigured_provider_is_503_without_external_http(self):
        with self.client() as client:
            conversation_id = self.room(client)
            response = client.post("/conversations/" + conversation_id + "/messages",
                                   json={"prompt": "q", "provider": "gemini"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "provider_configuration_error")

    def test_request_mock_overrides_server_gemini_groq_without_unused_keys(self):
        settings = Settings(
            planner_provider_id="gemini", reviewer_provider_id="groq",
            require_provider_keys=False,
        )
        with self.client(settings) as client:
            conversation_id = self.room(client)
            response = client.post("/conversations/" + conversation_id + "/messages",
                                   json={"prompt": "q", "provider": "mock"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([m["provider_id"] for m in response.json()["messages"]],
                             ["mock", "mock"])
            self.assertEqual(client.app.state.settings.planner_provider, "gemini")
            self.assertEqual(client.app.state.settings.reviewer_provider, "groq")

    def test_single_mode_does_not_require_unused_reviewer_credentials(self):
        settings = Settings(reviewer_provider_id="groq", require_provider_keys=False)
        with self.client(settings) as client:
            conversation_id = self.room(client)
            response = client.post("/conversations/" + conversation_id + "/messages",
                                   json={"prompt": "q", "mode": "single"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()["messages"]), 1)

    def test_provider_selection_and_mixed_context_use_mock_http(self):
        requests = {"gemini": [], "groq": []}
        def gemini_handler(request):
            requests["gemini"].append(json.loads(request.content))
            return httpx.Response(200, json={
                "modelVersion": "gemini-3.1-flash-lite",
                "candidates": [{"finishReason": "STOP",
                                "content": {"parts": [{"text": "Gemini plan"}]}}],
            })
        def groq_handler(request):
            requests["groq"].append(json.loads(request.content))
            return httpx.Response(200, json={
                "model": GROQ_MODEL, "choices": [{"finish_reason": "length",
                "message": {"content": "partial Groq review"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 2048,
                          "completion_tokens_details": {"reasoning_tokens": 1400}},
            })
        gemini = GeminiProvider(SECRET, transport=httpx.MockTransport(gemini_handler))
        groq = GroqProvider(SECRET, transport=httpx.MockTransport(groq_handler))
        settings = Settings(gemini_api_key=SECRET, groq_api_key=SECRET)
        with (
            patch("multi_ai_studio.bootstrap.GeminiProvider", return_value=gemini),
            patch("multi_ai_studio.bootstrap.GroqProvider", return_value=groq),
            self.client(settings) as client,
        ):
            conversation_id = self.room(client)
            route = "/conversations/" + conversation_id + "/messages"
            client.post(route, json={"prompt": "original question", "provider": "mock"})
            response = client.post(route, json={
                "prompt": "mixed follow-up", "planner_provider": "gemini",
                "reviewer_provider": "groq",
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual([m["provider_id"] for m in response.json()["messages"]],
                             ["gemini", "groq"])
            self.assertIn("original question", json.dumps(requests["gemini"][0]))
            self.assertIn("Gemini plan", json.dumps(requests["groq"][0]))
            self.assertIn("original question", json.dumps(requests["groq"][0]))
            self.assertTrue(response.json()["messages"][1]["is_truncated"])
            self.assertEqual(response.json()["messages"][1]["prompt_tokens"], 12)
            self.assertTrue(response.json()["warnings"])
            self.assertNotIn(SECRET, response.text)
            both = client.post(route, json={"prompt": "both Gemini", "provider": "gemini"})
            self.assertEqual([m["provider_id"] for m in both.json()["messages"]],
                             ["gemini", "gemini"])
            override = client.post(route, json={
                "prompt": "agent override", "provider": "mock", "reviewer_provider": "groq"
            })
            self.assertEqual([m["provider_id"] for m in override.json()["messages"]],
                             ["mock", "groq"])

    def test_application_exception_statuses_hide_raw_messages(self):
        cases = (
            (ConversationConflictError(SECRET), 409),
            (ProviderAuthenticationError(SECRET), 502),
            (ProviderConnectionError(SECRET), 502),
            (ProviderRateLimitError(SECRET), 429),
            (ProviderTimeoutError(SECRET), 504),
            (ProviderResponseError(SECRET), 502),
            (ProviderOutputLimitError("groq", "length", 2048), 502),
            (StorageConnectionError(SECRET), 503),
            (StorageTransactionError(SECRET), 503),
        )
        with self.client() as client:
            conversation_id = self.room(client)
            for error, expected in cases:
                service = MagicMock()
                service.run_turn.side_effect = error
                with self.subTest(error=type(error).__name__), patch(
                    "multi_ai_studio.api.routes.build_service", return_value=service
                ):
                    response = client.post("/conversations/" + conversation_id + "/messages",
                                           json={"prompt": "q", "provider": "mock"})
                self.assertEqual(response.status_code, expected)
                self.assertNotIn(SECRET, response.text)

    def test_unexpected_errors_do_not_escape_or_expose_credentials(self):
        repository = InMemoryConversationRepository()
        with self.client(repository=repository) as client:
            with patch.object(repository, "create", side_effect=RuntimeError(SECRET)):
                response = client.post("/conversations")
            self.assertEqual(response.status_code, 500)
            self.assertNotIn(SECRET, response.text)
            self.assertNotIn("Traceback", response.text)

    def test_health_reports_storage_failure_without_connection_details(self):
        repository = InMemoryConversationRepository()
        with self.client(repository=repository) as client:
            with patch.object(repository, "check_connection",
                              side_effect=StorageConnectionError(SECRET)):
                response = client.get("/health")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(SECRET, response.text)

    def test_remote_peer_cannot_spoof_loopback_with_forwarding_header(self):
        app = create_app(Settings())
        with TestClient(app, base_url="http://127.0.0.1",
                        client=("192.0.2.10", 50000)) as client:
            response = client.get("/health", headers={"X-Forwarded-For": "127.0.0.1"})
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.json()["error"]["code"], "local_only")

    def test_host_and_cross_origin_access_are_restricted(self):
        with self.client() as client:
            self.assertEqual(client.get("/health", headers={"Host": "outside.example"}).status_code, 400)
            self.assertEqual(client.post("/conversations", headers={
                "Origin": "https://outside.example"
            }).status_code, 403)
            self.assertEqual(client.get("/health", headers={
                "Origin": "http://127.0.0.1"
            }).status_code, 200)

    def test_ipv6_loopback_is_allowed(self):
        with TestClient(create_app(Settings()), base_url="http://[::1]",
                        client=("::1", 50000)) as client:
            self.assertEqual(client.get("/health").status_code, 200)

    def test_unknown_routes_and_methods_have_safe_json_errors(self):
        with self.client() as client:
            self.assertEqual(client.get("/not-present").json()["error"]["code"], "route_not_found")
            self.assertEqual(client.delete("/conversations").status_code, 405)

    def test_server_entry_point_binds_loopback_and_disables_proxy_headers(self):
        with (
            patch("multi_ai_studio.api.__main__.Settings.from_env", return_value=Settings()),
            patch("multi_ai_studio.api.__main__.uvicorn.run") as run,
        ):
            self.assertEqual(server_main(), 0)
        self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")
        self.assertFalse(run.call_args.kwargs["proxy_headers"])
        self.assertEqual(run.call_args.kwargs["workers"], 1)

    def test_api_port_configuration_is_validated_without_echo(self):
        self.assertEqual(Settings.from_env({"STUDIO_API_PORT": "8001"}).api_port, 8001)
        for value in ("0", "65536", SECRET):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                Settings.from_env({"STUDIO_API_PORT": value})
            self.assertNotIn(SECRET, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
