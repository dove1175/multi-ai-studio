"""Local web OAuth is exercised with fake issuer responses and test signatures."""

import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.chatgpt import COOKIE, SESSION_COOKIE
from multi_ai_studio.api.logging import SafeAccessLog
from multi_ai_studio.config import Settings
from tests.chatgpt_fakes import CLIENT_ID, make_sessions


class ChatGPTApiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="studio-siwc-api-")
        self.addCleanup(temporary.cleanup)
        self.sessions, self.fake = make_sessions(Path(temporary.name) / "auth")
        self.client = TestClient(create_app(Settings(), chatgpt_sessions=self.sessions),
                                 base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000),
                                 follow_redirects=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        blocker = patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real HTTP forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def sign_in(self, *, confirm=True):
        response = self.client.post("/chatgpt/auth/start", json={},
                                    headers={"Origin": "http://127.0.0.1:8000"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=lax", response.headers["set-cookie"])
        started = response.json()
        launch = self.client.get(started["authorize_path"].removeprefix("/api"))
        self.assertEqual(launch.status_code, 302)
        self.assertTrue(launch.headers["location"].startswith("https://auth.openai.com/api/accounts/authorize?"))
        params = {key: value[0] for key, value in parse_qs(urlsplit(launch.headers["location"]).query).items()}
        self.fake.nonce = params["nonce"]
        callback = self.client.get("/auth/callback", params={
            "code": "test-code", "state": params["state"], "client_id": CLIENT_ID,
        })
        self.assertEqual(callback.status_code, 303)
        self.assertEqual(callback.headers["location"], "/auth/result?outcome=completed")
        self.assertNotIn("test-code", callback.headers["location"])
        self.assertIn(SESSION_COOKIE, self.client.cookies)
        status = self.client.get("/chatgpt/status").json()
        account = status["active_account_id"]
        if confirm:
            self.assertEqual(self.client.post("/chatgpt/accounts/" + account + "/confirm-plan",
                                             json={"confirmed": True}).status_code, 200)
        return account

    def test_no_login_models_and_generation_are_blocked_without_external_calls(self):
        status = self.client.get("/chatgpt/status")
        self.assertEqual(status.json()["accounts"], [])
        self.assertEqual(status.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get("/chatgpt/models").status_code, 401)
        room = self.client.post("/conversations").json()["conversation_id"]
        turn = self.client.post("/conversations/" + room + "/messages", json={
            "prompt": "not signed in", "provider": "chatgpt", "planner_model": "test-plan-a",
            "reviewer_model": "test-plan-b",
        })
        self.assertEqual(turn.status_code, 401)
        self.assertFalse(self.fake.requests)

    def test_login_status_models_and_cookie_never_expose_openai_tokens(self):
        account = self.sign_in()
        for response in (self.client.get("/chatgpt/status"), self.client.get("/chatgpt/models")):
            self.assertEqual(response.status_code, 200)
            for secret in ("test-access-token", "test-refresh-token", "id_token", "client_id", "test-subject"):
                self.assertNotIn(secret, response.text)
        self.assertNotIn("test-access-token", self.client.cookies[SESSION_COOKIE])
        self.assertEqual(self.client.get("/chatgpt/models").json()["account_id"], account)

    def test_browser_without_app_session_cannot_use_or_disconnect_saved_account(self):
        account = self.sign_in()
        self.client.cookies.clear()
        status = self.client.get("/chatgpt/status").json()
        self.assertIsNone(status["active_account_id"])
        self.assertFalse(status["accounts"][0]["connected"])
        self.assertEqual(self.client.get("/chatgpt/models").status_code, 401)
        self.assertEqual(self.client.post("/chatgpt/accounts/" + account + "/disconnect", json={}).status_code, 401)

    def test_two_agent_models_are_recorded_and_context_is_transferred(self):
        account = self.sign_in()
        room = self.client.post("/conversations").json()["conversation_id"]
        response = self.client.post("/conversations/" + room + "/messages", json={
            "prompt": "Web collaboration", "planner_provider": "chatgpt", "reviewer_provider": "chatgpt",
            "planner_model": "test-plan-a", "reviewer_model": "test-plan-b", "chatgpt_account_id": account,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual([message["model_name"] for message in response.json()["messages"]], ["test-plan-a", "test-plan-b"])
        history = self.client.get("/conversations/" + room).json()
        self.assertEqual(len(history["messages"]), 3)
        self.assertIn("Test answer 1", str(self.fake.inferences[1]["input"]))
        self.assertNotIn("test-access-token", str(history))

    def test_plan_confirmation_cannot_be_implicitly_accepted(self):
        account = self.sign_in(confirm=False)
        path = "/chatgpt/accounts/" + account + "/confirm-plan"
        for body in ({}, {"confirmed": False}, {"confirmed": "true"}, {"confirmed": 1}):
            self.assertEqual(self.client.post(path, json=body).status_code, 422)
        self.assertFalse(self.sessions.status()["accounts"][0]["plan_only_confirmed"])

    def test_disconnect_attempts_official_revoke_and_clears_app_session_access(self):
        account = self.sign_in()
        response = self.client.post("/chatgpt/accounts/" + account + "/disconnect", json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["remote_revocation_confirmed"])
        self.assertEqual(str(self.fake.requests[-1].url), "https://auth.openai.com/api/accounts/oauth/revoke")
        self.assertEqual(self.client.get("/chatgpt/models").status_code, 401)

    def test_callback_duplicate_values_and_foreign_origin_do_not_exchange(self):
        self.client.post("/chatgpt/auth/start", json={})
        response = self.client.get("/auth/callback?state=one&state=two&code=test-code")
        self.assertEqual(response.headers["location"], "/auth/result?outcome=failed")
        self.assertFalse(self.fake.token_forms)
        self.assertEqual(self.client.post("/chatgpt/auth/start", json={},
                                         headers={"Origin": "https://untrusted.example"}).status_code, 403)

    def test_callback_without_bound_browser_cookie_is_rejected(self):
        started = self.client.post("/chatgpt/auth/start", json={}).json()
        launch = self.client.get(started["authorize_path"].removeprefix("/api"))
        params = parse_qs(urlsplit(launch.headers["location"]).query)
        self.fake.nonce = params["nonce"][0]
        self.client.cookies.delete(COOKIE)
        response = self.client.get("/auth/callback", params={
            "state": params["state"][0], "code": "test-code", "client_id": CLIENT_ID,
        })
        self.assertEqual(response.headers["location"], "/auth/result?outcome=failed")
        self.assertFalse(self.fake.token_forms)

    def test_known_stream_limit_error_exposes_safe_diagnostics_only(self):
        account = self.sign_in()
        self.fake.events = [{"type": "response.failed", "response": {
            "error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "test-access-token"},
        }}]
        room = self.client.post("/conversations").json()["conversation_id"]
        response = self.client.post("/conversations/" + room + "/messages", json={
            "prompt": "limit", "provider": "chatgpt", "planner_model": "test-plan-a",
            "reviewer_model": "test-plan-a", "chatgpt_account_id": account,
        })
        self.assertEqual(response.status_code, 429)
        detail = response.json()["error"]
        self.assertEqual(detail["code"], "subscription_sharing_usage_limit_exceeded")
        self.assertEqual(detail["provider_http_status"], 200)
        self.assertEqual(detail["response_shape"], "stream")
        self.assertNotIn("test-access-token", response.text)
        self.assertEqual(self.client.get("/conversations/" + room).json()["messages"], [])

    def test_access_logs_drop_callback_query_strings(self):
        record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0,
                                   '%s - "%s %s HTTP/%s" %d',
                                   ("127.0.0.1", "GET", "/auth/callback?code=test-code&state=test-state", "1.1", 303),
                                   None)
        SafeAccessLog().filter(record)
        self.assertNotIn("test-code", record.getMessage())
        self.assertNotIn("test-state", record.getMessage())
        self.assertIn("/auth/callback", record.getMessage())


    def test_official_flat_stream_error_preserves_code_and_does_not_save_turn(self):
        account = self.sign_in()
        self.fake.events = [{
            "type": "error", "code": "subscription_sharing_unsupported_capability",
            "param": "model", "message": "test-access-token test-refresh-token",
        }]
        room = self.client.post("/conversations").json()["conversation_id"]
        with self.assertLogs("multi_ai_studio.providers.chatgpt", level="WARNING"):
            response = self.client.post("/conversations/" + room + "/messages", json={
                "prompt": "mock error only", "provider": "chatgpt", "planner_model": "test-plan-a",
                "reviewer_model": "test-plan-a", "chatgpt_account_id": account,
            })
        self.assertEqual(response.status_code, 400)
        detail = response.json()["error"]
        self.assertEqual(detail["code"], "subscription_sharing_unsupported_capability")
        self.assertEqual(detail["provider_http_status"], 200)
        self.assertEqual(detail["param"], "model")
        self.assertEqual(detail["request_id"], "req_testinference")
        self.assertNotIn("test-access-token", response.text)
        self.assertNotIn("test-refresh-token", response.text)
        self.assertEqual(len(self.fake.inferences), 1)
        self.assertEqual(self.client.get("/conversations/" + room).json()["messages"], [])
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])


if __name__ == "__main__":
    unittest.main()
