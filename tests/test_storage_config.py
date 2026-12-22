"""Offline storage configuration and sanitized error tests."""

import io
import os
import tempfile
import traceback
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import psycopg

from multi_ai_studio.bootstrap import build_repository
from multi_ai_studio.cli import main
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.domain.exceptions import StorageConnectionError, StorageTransactionError
from multi_ai_studio.domain.models import Conversation, Message, Role
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.repositories.postgres import PostgresConversationRepository

FAKE_PASSWORD = "unit-test-db-password-not-real"


class StorageSettingsTests(unittest.TestCase):
    def test_memory_is_default_and_postgres_can_be_selected(self):
        self.assertEqual(Settings.from_env({}).storage_id, "memory")
        self.assertEqual(Settings.from_env({"STUDIO_STORAGE": "postgres"}).storage_id, "postgres")

    def test_unknown_storage_fails_without_echoing_the_value(self):
        with self.assertRaises(ValueError) as caught:
            Settings.from_env({"STUDIO_STORAGE": FAKE_PASSWORD})
        self.assertNotIn(FAKE_PASSWORD, str(caught.exception))

    def test_database_file_is_read_without_mutation_and_os_values_take_priority(self):
        with tempfile.TemporaryDirectory(prefix="studio-db-settings-") as directory:
            path = Path(directory) / ".env.db"
            path.write_text(
                f"POSTGRES_PASSWORD={FAKE_PASSWORD}\nPOSTGRES_PORT=5432\nPOSTGRES_DB=example\n",
                encoding="utf-8",
            )
            before = path.read_bytes()
            settings = PostgresSettings.from_env({"POSTGRES_PORT": "5433"}, env_file=path)
            self.assertEqual(settings.port, 5433)
            self.assertEqual(settings.database, "example")
            self.assertEqual(settings.password, FAKE_PASSWORD)
            self.assertEqual(path.read_bytes(), before)
            self.assertNotIn(FAKE_PASSWORD, repr(settings))

    def test_explicit_db_mapping_never_reads_real_env_files(self):
        with patch("multi_ai_studio.database.config.dotenv_values", side_effect=AssertionError):
            settings = PostgresSettings.from_env({"POSTGRES_PASSWORD": FAKE_PASSWORD})
        self.assertEqual(settings.host, "127.0.0.1")
        self.assertEqual(settings.schema_name, "studio")

    def test_invalid_connection_fields_are_sanitized(self):
        for values in (
            {}, {"POSTGRES_PASSWORD": ""}, {"POSTGRES_PASSWORD": FAKE_PASSWORD, "POSTGRES_PORT": "x"},
            {"POSTGRES_PASSWORD": FAKE_PASSWORD, "POSTGRES_PORT": "0"},
            {"POSTGRES_PASSWORD": FAKE_PASSWORD, "POSTGRES_SCHEMA": "studio; DROP SCHEMA public"},
            {"POSTGRES_PASSWORD": FAKE_PASSWORD, "POSTGRES_CONNECT_TIMEOUT": "0"},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError) as caught:
                PostgresSettings.from_env(values)
            self.assertNotIn(FAKE_PASSWORD, str(caught.exception))

    def test_memory_repository_needs_no_database_configuration(self):
        with patch("multi_ai_studio.bootstrap.PostgresSettings.from_env", side_effect=AssertionError):
            repository = build_repository(Settings())
        self.assertIsInstance(repository, InMemoryConversationRepository)

    def test_postgres_factory_initializes_only_the_selected_repository(self):
        config = PostgresSettings(password=FAKE_PASSWORD)
        with (
            patch("multi_ai_studio.bootstrap.PostgresSettings.from_env", return_value=config),
            patch("multi_ai_studio.bootstrap.PostgresConversationRepository") as factory,
        ):
            repository = build_repository(Settings(storage_id="postgres"))
        self.assertIs(repository, factory.return_value)
        factory.assert_called_once_with(config, pool_size=0)
        repository.initialize_schema.assert_called_once_with()

    def test_history_settings_do_not_require_unused_ai_credentials(self):
        settings = Settings.from_env({
            "STUDIO_STORAGE": "postgres", "STUDIO_PROVIDER": "gemini"
        }, require_provider_keys=False)
        self.assertEqual(settings.gemini_api_key, "")
        with self.assertRaises(ValueError):
            Settings.from_env({"STUDIO_PROVIDER": "gemini"})

    def test_database_connection_error_hides_driver_password_and_details(self):
        repository = PostgresConversationRepository(PostgresSettings(password=FAKE_PASSWORD))
        with patch("multi_ai_studio.repositories.postgres.psycopg.connect",
                   side_effect=psycopg.OperationalError(FAKE_PASSWORD)):
            with self.assertRaises(StorageConnectionError) as caught:
                repository.create()
        self.assertNotIn(FAKE_PASSWORD, "".join(traceback.format_exception(caught.exception)))

    def test_database_transaction_error_hides_raw_sql_details(self):
        repository = PostgresConversationRepository(PostgresSettings(password=FAKE_PASSWORD))
        connection = MagicMock()
        connection.execute.side_effect = psycopg.errors.CheckViolation(FAKE_PASSWORD)
        with patch("multi_ai_studio.repositories.postgres.psycopg.connect", return_value=connection):
            with self.assertRaises(StorageTransactionError) as caught:
                repository.create()
        self.assertNotIn(FAKE_PASSWORD, "".join(traceback.format_exception(caught.exception)))
        self.assertEqual(connection.__exit__.call_count, 1)

    def test_history_only_prints_restored_records_without_building_providers(self):
        conversation = Conversation(messages=(
            Message(Role.USER, "stored question"),
            Message(Role.ASSISTANT, "stored answer", agent_id="reviewer",
                    provider_id="groq", model_name="openai/gpt-oss-120b",
                    prompt_tokens=12, completion_tokens=8, reasoning_tokens=3),
        ), version=1)
        repository = MagicMock()
        repository.get.return_value = conversation
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("multi_ai_studio.config.dotenv_values", return_value={
                "STUDIO_STORAGE": "postgres", "STUDIO_PROVIDER": "groq"
            }),
            patch("multi_ai_studio.cli.build_repository", return_value=repository),
            patch("multi_ai_studio.cli.build_service", side_effect=AssertionError),
            redirect_stdout(output), redirect_stderr(errors),
        ):
            code = main(["--conversation-id", conversation.conversation_id, "--show-history"])
        self.assertEqual(code, 0)
        self.assertEqual(errors.getvalue(), "")
        self.assertIn("stored question", output.getvalue())
        self.assertIn("stored answer", output.getvalue())
        self.assertIn("prompt_tokens=12", output.getvalue())

    def test_init_db_does_not_require_api_credentials_or_call_ai(self):
        output = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("multi_ai_studio.config.dotenv_values", return_value={
                "STUDIO_STORAGE": "postgres", "STUDIO_PROVIDER": "gemini"
            }),
            patch("multi_ai_studio.cli.build_repository") as factory,
            patch("multi_ai_studio.cli.build_service", side_effect=AssertionError),
            redirect_stdout(output),
        ):
            code = main(["--init-db"])
        self.assertEqual(code, 0)
        factory.assert_called_once()

    def test_history_requires_conversation_id(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(["--show-history"])
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
