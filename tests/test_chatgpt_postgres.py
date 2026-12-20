"""Opt-in real PostgreSQL persistence of a mock-transport ChatGPT plan turn."""

from dataclasses import replace
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from psycopg import sql

from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from tests.chatgpt_fakes import login, make_sessions


@unittest.skipUnless(os.environ.get("STUDIO_RUN_POSTGRES_TESTS") == "1",
                     "set STUDIO_RUN_POSTGRES_TESTS=1 for real PostgreSQL persistence")
class ChatGPTPostgresTests(unittest.TestCase):
    def test_oauth_provider_metadata_restores_without_saving_credentials_in_messages(self):
        schema = "studio_siwc_test_" + uuid4().hex
        settings = replace(PostgresSettings.from_env(), schema_name=schema)
        repository = PostgresConversationRepository(settings)
        owned = False
        temporary = tempfile.TemporaryDirectory(prefix="studio-siwc-pg-")
        try:
            with repository._transaction() as connection:
                connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            owned = True
            repository.initialize_schema()
            sessions, fake = make_sessions(Path(temporary.name) / "auth")
            account, _, _ = login(sessions, fake)
            selected = Settings(planner_provider_id="chatgpt", reviewer_provider_id="mock",
                                planner_model_name="test-plan-a", chatgpt_account_id=account)
            with patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real HTTP forbidden")):
                service = build_service(selected, repository=repository, chatgpt_sessions=sessions)
                room = service.start_conversation()
                service.run_turn(room.conversation_id, "PostgreSQL plan persistence", build_agents(selected))
                restored_repository = PostgresConversationRepository(settings)
                restored = restored_repository.get(room.conversation_id)
                self.assertEqual(restored.version, 1)
                self.assertEqual(len(restored.messages), 3)
                self.assertEqual(restored.messages[1].provider_id, "chatgpt")
                self.assertEqual(restored.messages[1].model_name, "test-plan-a")
                self.assertEqual(restored.messages[1].prompt_tokens, 12)
                self.assertEqual(restored.messages[1].finish_reason, "completed")
                self.assertNotIn("test-access-token", str(restored.messages))
                self.assertNotIn("test-refresh-token", str(restored.messages))
                mock_settings = Settings()
                continued = build_service(mock_settings, repository=restored_repository)
                result = continued.run_turn(room.conversation_id, "Continue after restoration", build_agents(mock_settings))
                self.assertIn("previous_agents=planner,reviewer", result.messages[0].content)
                self.assertEqual(len(restored_repository.get(room.conversation_id).messages), 6)
        finally:
            temporary.cleanup()
            if owned:
                if not re.fullmatch(r"studio_siwc_test_[0-9a-f]{32}", schema):
                    raise AssertionError("Refusing cleanup of an unowned schema")
                with repository._transaction() as connection:
                    connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
