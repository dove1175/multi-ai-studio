"""Opt-in FastAPI/PostgreSQL tests in a newly created disposable namespace."""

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


@unittest.skipUnless(os.environ.get("STUDIO_RUN_POSTGRES_TESTS") == "1",
                     "set STUDIO_RUN_POSTGRES_TESTS=1 for live API/PostgreSQL tests")
class ApiPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = "studio_api_test_" + uuid4().hex
        cls.db_settings = replace(PostgresSettings.from_env(), schema_name=cls.schema)
        cls.repository = PostgresConversationRepository(cls.db_settings)
        cls._owns_schema = False
        with cls.repository._transaction() as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
        cls._owns_schema = True
        cls.addClassCleanup(cls.cleanup_owned_schema)
        cls.repository.initialize_schema()

    @classmethod
    def cleanup_owned_schema(cls):
        if not cls._owns_schema or not re.fullmatch(r"studio_api_test_[0-9a-f]{32}", cls.schema):
            raise AssertionError("Refusing to remove a schema not created by this test.")
        with cls.repository._transaction() as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
        cls._owns_schema = False

    def setUp(self):
        blocker = patch("httpx.HTTPTransport.handle_request",
                        side_effect=AssertionError("external AI calls forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def client(self, repository=None):
        return TestClient(
            create_app(Settings(storage_id="postgres"),
                       repository if repository is not None else self.repository),
            base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
        )

    def test_api_records_restore_and_continue_after_app_recreation(self):
        with self.client() as client:
            self.assertEqual(client.get("/health").json()["storage"], "postgres")
            room = client.post("/conversations").json()["conversation_id"]
            first = client.post("/conversations/" + room + "/messages",
                                json={"prompt": "first API process", "provider": "mock"})
            self.assertEqual(first.status_code, 200)
        new_repository = PostgresConversationRepository(self.db_settings)
        with self.client(new_repository) as client:
            restored = client.get("/conversations/" + room).json()
            self.assertEqual(len(restored["messages"]), 3)
            second = client.post("/conversations/" + room + "/messages",
                                 json={"prompt": "restored API follow-up", "provider": "mock"})
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()["version"], 2)
            self.assertIn("previous_agents=planner,reviewer",
                          second.json()["messages"][0]["content"])
            self.assertEqual(len(client.get("/conversations/" + room).json()["messages"]), 6)

    def test_postgres_listing_returns_counts_and_pagination(self):
        with self.client() as client:
            room = client.post("/conversations").json()["conversation_id"]
            client.post("/conversations/" + room + "/messages",
                        json={"prompt": "one", "provider": "mock", "mode": "single"})
            page = client.get("/conversations?limit=100&offset=0")
            self.assertEqual(page.status_code, 200)
            row = next(item for item in page.json()["items"] if item["conversation_id"] == room)
            self.assertEqual(row["message_count"], 2)
            self.assertEqual(row["version"], 1)
            self.assertNotIn("messages", row)
            self.assertEqual(client.get("/conversations?limit=1&offset=100").json()["items"], [])

    def test_postgres_connection_failure_is_503_and_hides_password(self):
        wrong = replace(self.db_settings, password="wrong-test-only-password")
        with self.client(PostgresConversationRepository(wrong)) as client:
            response = client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(wrong.password, response.text)
        self.assertNotIn(self.db_settings.password, response.text)


if __name__ == "__main__":
    unittest.main()
