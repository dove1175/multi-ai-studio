"""Opt-in isolated DB tests. Never read .env/.env.db or connect to the app DB.

Requires a newly started disposable PostgreSQL container with the fixed, public
test credentials below and its random loopback port in STUDIO_COURT_TEST_PORT.
"""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg import sql

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.domain.court import default_court
from multi_ai_studio.domain.exceptions import ConversationConflictError
from multi_ai_studio.repositories.postgres import PostgresConversationRepository


@unittest.skipUnless(os.environ.get("STUDIO_COURT_TEST_PORT"), "requires isolated court test container")
class CourtPostgresTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("No real AI HTTP")))
        self.settings = PostgresSettings(
            host="127.0.0.1", port=int(os.environ["STUDIO_COURT_TEST_PORT"]),
            database="court_test", user="court_test", password="court_test_only",
            schema_name="court_test_" + uuid4().hex,
        )
        self.repo = PostgresConversationRepository(self.settings)

    def test_v1_upgrade_preserves_legacy_rows_and_is_idempotent(self):
        # Simulate an actual v1 database, including a legacy answer before upgrade.
        v1 = files("multi_ai_studio.repositories").joinpath("sql/001_init.sql").read_text(encoding="utf-8")
        schema = sql.Identifier(self.settings.schema_name)
        with self.repo._transaction() as connection:
            connection.execute(sql.SQL(v1).format(schema=schema), prepare=False)
            connection.execute(sql.SQL(
                "INSERT INTO {}.conversations (conversation_id, version, created_at) VALUES ('legacy', 1, CURRENT_TIMESTAMP)"
            ).format(schema))
            connection.execute(sql.SQL(
                "INSERT INTO {}.messages (conversation_id, message_id, ordinal, turn_version, role, content, "
                "agent_id, provider_id, model_name, created_at) VALUES "
                "('legacy', 'old-answer', 1, 1, 'assistant', 'keep this answer', 'planner', 'mock', 'mock-v1', CURRENT_TIMESTAMP)"
            ).format(schema))
        self.repo.initialize_schema()
        restored = self.repo.get("legacy")
        self.assertEqual(restored.messages[0].content, "keep this answer")
        self.assertIsNone(restored.messages[0].office_name)
        self.assertEqual(restored.messages[0].agent_id, "planner")
        self.assertEqual(self.repo.get_court("legacy"), default_court())
        self.repo.initialize_schema()
        self.assertEqual(self.repo.get("legacy"), restored)
        with self.repo._transaction() as connection:
            versions = connection.execute(sql.SQL("SELECT version FROM {}.schema_migrations ORDER BY version").format(schema)).fetchall()
        self.assertEqual([row["version"] for row in versions], [1, 2])

    def test_configuration_and_provenance_survive_repository_and_api_restart(self):
        self.repo.initialize_schema()
        with TestClient(create_app(Settings(storage_id="postgres"), self.repo),
                        base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
            id = client.post("/conversations").json()["conversation_id"]
            path = f"/conversations/{id}/court"
            config = client.get(path).json()
            config["execution_order"] = ["gongjo", "uuijeong", "jwauijeong"]
            config["appointments"][8]["system_prompt"] = "저장되는 공조판서 지침"
            saved = client.put(path, json=config).json()
            result = client.post(path + "/meetings", json={"prompt": "Mock DB 검증", "config_version": saved["version"]})
            self.assertEqual(result.status_code, 200, result.text)
            before = client.get(f"/conversations/{id}").json()
        new_repo = PostgresConversationRepository(self.settings)
        with TestClient(create_app(Settings(storage_id="postgres"), new_repo),
                        base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
            self.assertEqual(client.get(path).json(), saved)
            self.assertEqual(client.get(f"/conversations/{id}").json(), before)
            self.assertEqual(before["messages"][1]["office_name"], "공조판서")
            self.assertEqual(before["messages"][1]["model_name"], "mock-v1")
            followup = client.post(path + "/meetings", json={"prompt": "이어서", "config_version": saved["version"]})
            self.assertEqual(followup.status_code, 200, followup.text)
            self.assertIn("previous_agents=gongjo,uuijeong,jwauijeong", followup.json()["messages"][0]["content"])
            # A new appointment cannot change any old message snapshot.
            saved["appointments"][8].update(provider_id="timely", model_name="test-model")
            self.assertEqual(client.put(path, json=saved).status_code, 200)
            self.assertEqual(client.get(f"/conversations/{id}").json()["messages"][:4], before["messages"])

    def test_concurrent_first_save_accepts_exactly_one_writer(self):
        self.repo.initialize_schema()
        id = self.repo.create().conversation_id
        config = default_court()

        def save():
            try:
                return self.repo.save_court(id, config).version
            except ConversationConflictError:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: save(), range(2)))
        self.assertCountEqual(results, [1, "conflict"])


if __name__ == "__main__":
    unittest.main()
