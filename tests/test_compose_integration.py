"""Opt-in HTTP checks against the local Nginx -> FastAPI -> PostgreSQL stack."""

import json
import os
import re
import unittest
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@unittest.skipUnless(os.environ.get("STUDIO_RUN_COMPOSE_TESTS") == "1",
                     "set STUDIO_RUN_COMPOSE_TESTS=1 after Compose is healthy")
class ComposeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = int(os.environ.get("STUDIO_WEB_PORT", "18080"))
        if not 1 <= port <= 65535:
            raise ValueError("STUDIO_WEB_PORT must be a valid local port.")
        cls.base = f"http://127.0.0.1:{port}"
        cls.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path, *, method="GET", body=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        selected = {"Origin": self.base}
        if data is not None:
            selected["Content-Type"] = "application/json"
        selected.update(headers or {})
        req = Request(self.base + path, data=data, method=method, headers=selected)
        try:
            with self.opener.open(req, timeout=15) as response:
                return response.status, response.read(), response.headers
        except HTTPError as error:
            return error.code, error.read(), error.headers

    def test_static_spa_assets_and_health(self):
        status, body, _ = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b'<div id="root">', body)
        asset = re.search(rb'src="(/assets/[^"]+\.js)"', body)
        self.assertIsNotNone(asset)
        status, _, headers = self.request(asset.group(1).decode())
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        self.assertEqual(self.request("/healthz")[0], 200)
        status, body, _ = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok", "storage": "postgres"})
        self.assertEqual(self.request("/workspace/example")[0], 200)

    def test_mock_collaboration_persists_and_continues_over_proxy(self):
        status, body, _ = self.request("/api/conversations", method="POST", body={})
        self.assertEqual(status, 201)
        room = json.loads(body)["conversation_id"]
        path = "/api/conversations/" + room
        for index in range(2):
            status, body, _ = self.request(path + "/messages", method="POST", body={
                "prompt": f"Compose Mock integration turn {index + 1}",
                "mode": "collaboration", "planner_provider": "mock", "reviewer_provider": "mock",
            })
            self.assertEqual(status, 200)
            turn = json.loads(body)
            self.assertEqual(turn["version"], index + 1)
            self.assertEqual([m["agent_id"] for m in turn["messages"]], ["planner", "reviewer"])
            self.assertTrue(all(m["provider_id"] == "mock" and m["model_name"] == "mock-v1"
                                for m in turn["messages"]))
            if index:
                self.assertIn("context_messages=6", turn["messages"][-1]["content"])
        # A fresh HTTP read restores canonical records from PostgreSQL.
        status, body, _ = self.request(path)
        self.assertEqual(status, 200)
        history = json.loads(body)
        self.assertEqual(history["version"], 2)
        self.assertEqual(len(history["messages"]), 6)
        self.assertEqual(sum(m["role"] == "user" for m in history["messages"]), 2)
        status, body, _ = self.request("/api/conversations?limit=20&offset=0")
        self.assertEqual(status, 200)
        self.assertIn(room, [item["conversation_id"] for item in json.loads(body)["items"]])

    def test_swagger_openapi_and_api_errors_are_not_spa_html(self):
        status, body, _ = self.request("/api/docs")
        self.assertEqual(status, 200)
        self.assertIn(b"/api/openapi.json", body)
        status, body, _ = self.request("/api/openapi.json")
        self.assertEqual(status, 200)
        schema = json.loads(body)
        self.assertIn({"url": "/api"}, schema["servers"])
        self.assertIn("/conversations/{conversation_id}/messages", schema["paths"])
        status, body, _ = self.request("/api/does-not-exist")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_all_timely_family_contracts_are_served_without_remote_ai_calls(self):
        # Never call model catalogs or generation: the live backend may have real keys.
        status, body, _ = self.request("/api/openapi.json")
        self.assertEqual(status, 200)
        schema = json.loads(body)
        families = ("timely", "timely_claude", "timely_gemini", "timely_solar")
        for provider in families:
            self.assertIn(f"/providers/{provider}/models", schema["paths"])
        providers = schema["components"]["schemas"]["TurnRequest"]["properties"]["provider"]
        for provider in families:
            self.assertIn(provider, json.dumps(providers))
        self.assertNotIn("timely_api_key", body.decode())
        status, body, _ = self.request("/")
        self.assertEqual(status, 200)
        asset = re.search(rb'src="(/assets/[^\"]+\.js)"', body)
        self.assertIsNotNone(asset)
        status, script, _ = self.request(asset.group(1).decode())
        self.assertEqual(status, 200)
        for provider in families:
            self.assertIn(provider.encode(), script)
            self.assertIn(f"/providers/{provider}/models".encode(), script)
        self.assertNotIn(b"TIMELY_API_KEY", script)

    def test_foreign_origin_host_and_hidden_files_are_rejected(self):
        self.assertEqual(self.request("/api/conversations", method="POST", body={},
                                      headers={"Origin": "https://example.com"})[0], 403)
        self.assertEqual(self.request("/api/health", headers={"Host": "public.example"})[0], 400)
        for path in ("/.env", "/.env.db", "/.git/config"):
            self.assertEqual(self.request(path)[0], 404)
        self.assertEqual(self.request("/assets/not-found.js")[0], 404)

    def test_invalid_payload_returns_validation_error(self):
        status, body, _ = self.request("/api/conversations/11111111-1111-4111-8111-111111111111/messages",
                                      method="POST", body={"prompt": "   ", "provider": "mock"})
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(body)["error"]["code"], "validation_error")


if __name__ == "__main__":
    unittest.main()
