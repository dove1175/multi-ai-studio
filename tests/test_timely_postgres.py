"""Opt-in real DB/API restoration with fake GPT/Claude HTTP, never real AI."""

import json
import os
import re
import unittest
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg import sql

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from tests.timely_fakes import (
    KEY, GPT_MODEL, CLAUDE_MODEL, GEMINI_MODEL, SOLAR_MODEL,
    FakeTimely, claude_message, gemini_message, solar_message,
)


@unittest.skipUnless(os.environ.get("STUDIO_RUN_POSTGRES_TESTS") == "1",
                     "set STUDIO_RUN_POSTGRES_TESTS=1 for Timely PostgreSQL persistence")
class TimelyPostgresTests(unittest.TestCase):
    def setUp(self):
        self.schema = "studio_timely_test_" + uuid4().hex
        self.db = replace(PostgresSettings.from_env(), schema_name=self.schema)
        self.repository = PostgresConversationRepository(self.db)
        with self.repository._transaction() as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_owned_schema)
        self.repository.initialize_schema()
        self.fake = FakeTimely()
        self.enterContext(self.fake.adapters())
        self.enterContext(patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real HTTP forbidden")))

    def drop_owned_schema(self):
        if not re.fullmatch(r"studio_timely_test_[0-9a-f]{32}", self.schema):
            raise AssertionError("Refusing cleanup of an unowned schema")
        with self.repository._transaction() as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def client(self):
        # A new repository and app each time, sharing only the real test DB namespace.
        repository = PostgresConversationRepository(self.db)
        app = create_app(Settings(storage_id="postgres", timely_api_key=KEY), repository=repository)
        return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))

    def test_mixed_turn_restores_all_metadata_after_app_recreation_and_continues(self):
        self.fake.claude_data = claude_message(reason="max_tokens", text="partial school answer")
        with self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            response = client.post(f"/conversations/{room}/messages", json={
                "prompt": "original question", "planner_provider": "timely", "planner_model": GPT_MODEL,
                "reviewer_provider": "timely_claude", "reviewer_model": CLAUDE_MODEL})
            self.assertEqual(response.status_code, 200, response.text)
            before = client.get(f"/conversations/{room}").json()
        with self.client() as client:
            restored = client.get(f"/conversations/{room}").json()
            self.assertEqual(restored, before)  # Includes IDs, timestamps and all metadata.
            message = restored["messages"][2]
            self.assertEqual((message["provider_id"], message["model_name"]), ("timely_claude", CLAUDE_MODEL))
            self.assertEqual((message["finish_reason"], message["output_token_limit"]), ("max_tokens", 2048))
            self.assertEqual((message["prompt_tokens"], message["completion_tokens"], message["reasoning_tokens"]), (21, 13, None))
            self.assertTrue(message["is_truncated"])
            self.fake.claude_data = None
            response = client.post(f"/conversations/{room}/messages", json={
                "prompt": "continue after restart", "planner_provider": "timely_claude", "planner_model": CLAUDE_MODEL,
                "reviewer_provider": "timely", "reviewer_model": GPT_MODEL})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(client.get(f"/conversations/{room}").json()["messages"]), 6)
        posts = [json.loads(call.content) for call in self.fake.calls if call.method == "POST"]
        self.assertIn("original question", str(posts[2]["messages"]))
        self.assertIn("partial school answer", str(posts[2]["messages"]))
        self.assertIn("토큰 한도", str(posts[2]["messages"]))
        stored = self.repository.get(room)
        self.assertEqual(stored.version, 2)
        self.assertNotIn(KEY, str(stored))

    def test_reviewer_error_leaves_no_partial_question_or_planner_in_real_db(self):
        with self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            route = f"/conversations/{room}/messages"
            self.assertEqual(client.post(route, json={"prompt": "saved", "provider": "mock"}).status_code, 200)
            before = self.repository.get(room)
            self.fake.claude_status = 429
            self.fake.claude_data = {"error": {"message": KEY}}
            response = client.post(route, json={"prompt": "must not persist", "planner_provider": "timely",
                "planner_model": GPT_MODEL, "reviewer_provider": "timely_claude", "reviewer_model": CLAUDE_MODEL})
            self.assertEqual(response.status_code, 429)
            self.assertNotIn(KEY, response.text)
        self.assertEqual(PostgresConversationRepository(self.db).get(room), before)
        self.assertEqual([call.method for call in self.fake.calls], ["GET", "POST", "GET", "POST"])

    def test_gemini_solar_metadata_restores_and_reversed_agents_continue(self):
        self.fake.gemini_data = gemini_message(reason="MAX_TOKENS", text="partial Gemini")
        self.fake.solar_data = solar_message(reason="length", text="partial Solar")
        with self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            response = client.post(f"/conversations/{room}/messages", json={
                "prompt": "original school question", "planner_provider": "timely_gemini", "planner_model": GEMINI_MODEL,
                "reviewer_provider": "timely_solar", "reviewer_model": SOLAR_MODEL})
            self.assertEqual(response.status_code, 200, response.text)
            before = client.get(f"/conversations/{room}").json()
        with self.client() as client:
            restored = client.get(f"/conversations/{room}").json()
            self.assertEqual(restored, before)
            for message, expected in zip(restored["messages"][1:], (
                ("timely_gemini", GEMINI_MODEL, "MAX_TOKENS", 31, 17, 5),
                ("timely_solar", SOLAR_MODEL, "length", 41, 19, None),
            )):
                self.assertEqual(tuple(message[key] for key in ("provider_id", "model_name", "finish_reason",
                                 "prompt_tokens", "completion_tokens", "reasoning_tokens")), expected)
                self.assertEqual(message["output_token_limit"], 2048)
                self.assertTrue(message["is_truncated"])
            self.fake.gemini_data = self.fake.solar_data = None
            response = client.post(f"/conversations/{room}/messages", json={
                "prompt": "continue school conversation", "planner_provider": "timely_solar", "planner_model": SOLAR_MODEL,
                "reviewer_provider": "timely_gemini", "reviewer_model": GEMINI_MODEL})
            self.assertEqual(response.status_code, 200, response.text)
        for call in [c for c in self.fake.calls if c.method == "POST"][-2:]:
            payload = str(json.loads(call.content))
            self.assertIn("original school question", payload)
            self.assertIn("partial Gemini", payload)
            self.assertIn("partial Solar", payload)
            self.assertIn("토큰 한도", payload)
        stored = PostgresConversationRepository(self.db).get(room)
        self.assertEqual((stored.version, len(stored.messages)), (2, 6))
        self.assertNotIn(KEY, str(stored))

    def test_gemini_and_solar_reviewer_failures_leave_existing_db_turn_unchanged(self):
        with self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            route = f"/conversations/{room}/messages"
            self.assertEqual(client.post(route, json={"prompt": "saved", "provider": "mock"}).status_code, 200)
            before = self.repository.get(room)
            for family, model in (("gemini", GEMINI_MODEL), ("solar", SOLAR_MODEL)):
                self.fake.calls.clear()
                setattr(self.fake, family + "_status", 429)
                setattr(self.fake, family + "_data", {"error": {"message": KEY}})
                response = client.post(route, json={"prompt": "must not persist", "planner_provider": "timely", "planner_model": GPT_MODEL,
                    "reviewer_provider": "timely_" + family, "reviewer_model": model})
                self.assertEqual(response.status_code, 429, response.text)
                self.assertNotIn(KEY, response.text)
                self.assertEqual(PostgresConversationRepository(self.db).get(room), before)
                self.assertEqual([c.method for c in self.fake.calls], ["GET", "POST", "GET", "POST"])
