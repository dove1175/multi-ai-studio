"""Real Provider adapters + pooled PostgreSQL + execution ledger, fake vendor HTTP only."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
from psycopg import sql

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from tests.chatgpt_fakes import CLIENT_ID, make_sessions

GEMINI, GROQ = "generativelanguage.googleapis.com", "api.groq.com"
MODELS = {"gemini": "gemini-3.1-flash-lite", "groq": "openai/gpt-oss-120b", "chatgpt": "test-plan-a"}


def answer(host):
    if host == GEMINI:
        return httpx.Response(200, json={
            "modelVersion": MODELS["gemini"], "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "계획"}]}}],
            "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7}})
    return httpx.Response(200, json={
        "model": MODELS["groq"], "choices": [{"finish_reason": "stop", "message": {"content": "검토"}}],
        "usage": {"prompt_tokens": 13, "completion_tokens": 9}})


@unittest.skipUnless(os.environ.get("STUDIO_COURT_TEST_PORT"), "requires disposable test DB port")
class ProviderLedgerPostgresTests(unittest.TestCase):
    def setUp(self):
        schema = "provider_ledger_test_" + uuid4().hex
        settings = PostgresSettings(host="127.0.0.1", port=int(os.environ["STUDIO_COURT_TEST_PORT"]), database="court_test",
                                    user="court_test", password="court_test_only", schema_name=schema)
        self.repo = PostgresConversationRepository(settings, pool_size=10)
        self.addCleanup(self.repo.close)
        with self.repo._transaction() as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(self.drop, schema)
        self.repo.initialize_schema()
        self.calls, self.failure = [], {}

        def vendor(_transport, request):
            request.read()
            self.calls.append(request.url.host)
            failure = self.failure.get(request.url.host)
            if isinstance(failure, Exception):
                raise failure
            return failure or answer(request.url.host)
        patcher = patch("httpx.HTTPTransport.handle_request", new=vendor)
        patcher.start()
        self.addCleanup(patcher.stop)
        temporary = tempfile.TemporaryDirectory(prefix="studio-ledger-")
        self.addCleanup(temporary.cleanup)
        self.sessions, self.openai = make_sessions(Path(temporary.name) / "auth")
        self.client = TestClient(
            create_app(Settings(storage_id="postgres", gemini_api_key="test-only", groq_api_key="test-only"),
                       self.repo, chatgpt_sessions=self.sessions),
            base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000), follow_redirects=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def drop(self, schema):
        assert schema.startswith("provider_ledger_test_")
        with self.repo._transaction() as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

    def sign_in(self):
        started = self.client.post("/chatgpt/auth/start", json={}, headers={"Origin": "http://127.0.0.1:8000"}).json()
        location = httpx.URL(self.client.get(started["authorize_path"].removeprefix("/api")).headers["location"])
        self.openai.nonce = location.params["nonce"]
        self.client.get("/auth/callback", params={"code": "test-code", "state": location.params["state"], "client_id": CLIENT_ID})
        account = self.client.get("/chatgpt/status").json()["active_account_id"]
        self.client.post(f"/chatgpt/accounts/{account}/confirm-plan", json={"confirmed": True})
        return account

    def room(self, *providers):
        room = self.client.post("/conversations").json()["conversation_id"]
        path = f"/conversations/{room}"
        court = self.client.get(path + "/court").json()
        court["execution_order"] = [item["office_id"] for item in court["appointments"][:len(providers)]]
        for item, provider in zip(court["appointments"], providers):
            item.update(provider_id=provider, model_name=MODELS[provider])
        return path, self.client.put(path + "/court", json=court).json()["version"]

    def meet(self, path, version, request_id=None, **extra):
        request_id = request_id or str(uuid4())
        response = self.client.post(path + "/court/meetings/stream", json={
            "prompt": "실제 연동 경로", "config_version": version, "request_id": request_id, **extra})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        return response, events, request_id

    def test_three_providers_share_context_persist_and_replay_without_new_calls(self):
        account = self.sign_in()
        path, version = self.room("gemini", "groq", "chatgpt")
        _, events, request_id = self.meet(path, version, chatgpt_account_id=account)
        self.assertEqual([e["type"] for e in events], ["meeting_started"] + ["agent_started", "agent_generating", "agent_completed"] * 3
                         + ["meeting_completed"])
        self.assertEqual((self.calls, len(self.openai.inferences)), ([GEMINI, GROQ], 1))
        self.assertIn("검토", str(self.openai.inferences[0]["input"]))
        saved = self.client.get(path).json()
        self.assertEqual([m["provider_id"] for m in saved["messages"]], [None, "gemini", "groq", "chatgpt"])
        self.assertEqual(self.client.get(f"{path}/executions/{request_id}").json()["status"], "completed")
        replay, events, _ = self.meet(path, version, request_id, chatgpt_account_id=account)
        self.assertEqual((replay.headers["x-studio-replayed"], events[-1]["type"]), ("true", "meeting_completed"))
        self.assertEqual((self.calls, len(self.openai.inferences)), ([GEMINI, GROQ], 1))
        self.assertEqual(self.client.get(path).json(), saved)

    def test_vendor_failures_call_once_save_nothing_and_release_the_room(self):
        cases = (
            (httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}}), 429, "provider_rate_limit"),
            (httpx.ReadTimeout("private"), 504, "provider_timeout"),
            (httpx.ConnectError("private"), 502, "provider_connection_error"),
            (httpx.Response(401, json={"error": {"message": "private"}}), 502, "provider_authentication_error"),
            (httpx.Response(503, text="private"), 502, "provider_response_error"),
        )
        for failure, status, code in cases:
            with self.subTest(code):
                path, version = self.room("gemini", "groq")
                self.calls.clear()
                self.failure = {GROQ: failure}
                response, events, request_id = self.meet(path, version)
                self.assertEqual((events[-1]["type"], events[-1]["status"], events[-1]["error"]["code"]),
                                 ("meeting_failed", status, code))
                self.assertNotIn("private", response.text)
                self.assertFalse(events[-2]["limit_exceeded"])
                self.assertEqual(self.calls, [GEMINI, GROQ])
                self.assertEqual(self.client.get(path).json()["messages"], [])
                self.assertEqual(self.client.get(f"{path}/executions/{request_id}").json()["status"], "failed")
                self.assertEqual(self.meet(path, version, request_id)[0].status_code, 409)
                self.assertEqual(self.calls, [GEMINI, GROQ])  # no automatic or same-ID rerun
                self.failure = {}
                self.assertEqual(self.meet(path, version)[1][-1]["type"], "meeting_completed")  # explicit new request

    def test_confirmed_quota_blocks_calls_until_the_user_returns_the_office(self):
        path, version = self.room("groq")
        self.failure = {GROQ: httpx.Response(429, json={"error": {"code": "insufficient_quota"}})}
        _, events, _ = self.meet(path, version)
        self.assertEqual((events[-1]["error"]["code"], events[-2]["limit_exceeded"]), ("provider_quota_exhausted", True))
        self.failure = {}
        self.assertEqual(self.meet(path, version)[0].status_code, 409)
        self.assertEqual(self.calls, [GROQ])
        office = self.client.get(path + "/court").json()["execution_order"][0]
        self.client.post(f"{path}/court/offices/{office}/return", json={"recovery_confirmed": True})
        self.assertEqual(self.calls, [GROQ])
        self.assertEqual(self.meet(path, version)[1][-1]["type"], "meeting_completed")


if __name__ == "__main__":
    unittest.main()
