"""Opt-in live PostgreSQL tests in a newly created, disposable test schema.

Only schemas created by this test class are removed. Existing schemas/rows are
never cleared. Set STUDIO_RUN_POSTGRES_TESTS=1 to run against the local .env.db.
"""

import json
import os
import re
import subprocess
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from psycopg import sql

from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.domain.exceptions import (
    ConversationConflictError, ConversationNotFoundError, ProviderResponseError,
    StorageConnectionError, StorageTransactionError,
)
from multi_ai_studio.domain.models import AgentConfig, Message, Role
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.groq import GroqProvider
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.services.conversation import ConversationService
from tests.fakes import RecordingProvider

import httpx

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.environ.get("STUDIO_RUN_POSTGRES_TESTS") == "1",
                     "set STUDIO_RUN_POSTGRES_TESTS=1 for live PostgreSQL tests")
class PostgresIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema_name = "studio_test_" + uuid4().hex
        cls.settings = replace(PostgresSettings.from_env(), schema_name=cls.schema_name)
        cls.repository = PostgresConversationRepository(cls.settings)
        cls._owns_schema = False
        # CREATE without IF NOT EXISTS proves that this test did not adopt existing data.
        with cls.repository._transaction() as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema_name)))
        cls._owns_schema = True
        cls.addClassCleanup(cls.cleanup_owned_schema)
        cls.repository.initialize_schema()

    @classmethod
    def cleanup_owned_schema(cls):
        if not cls._owns_schema or not re.fullmatch(r"studio_test_[0-9a-f]{32}", cls.schema_name):
            raise AssertionError("Refusing cleanup of a schema not created by this test.")
        with cls.repository._transaction() as connection:
            connection.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema_name))
            )
        cls._owns_schema = False

    def setUp(self):
        blocker = patch("httpx.HTTPTransport.handle_request",
                        side_effect=AssertionError("real AI HTTP requests are forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.repo = PostgresConversationRepository(self.settings)

    def service(self, registry=None, repository=None):
        if registry is None:
            registry = ProviderRegistry()
            registry.register(MockProvider())
        return ConversationService(repository or self.repo, registry)

    def test_all_message_fields_and_utc_timestamps_survive_new_repository(self):
        conversation = self.repo.create()
        messages = (
            Message(Role.USER, "사용자 질문"),
            Message(Role.ASSISTANT, "AI 답변", agent_id="reviewer",
                    provider_id="groq", model_name="openai/gpt-oss-120b",
                    finish_reason="length", output_token_limit=2048,
                    prompt_tokens=23, completion_tokens=2048, reasoning_tokens=1500),
        )
        saved = self.repo.append_messages(conversation.conversation_id, messages, expected_version=0)
        restored = PostgresConversationRepository(self.settings).get(conversation.conversation_id)
        self.assertEqual(restored, saved)
        self.assertEqual(restored.messages, messages)
        self.assertTrue(restored.messages[1].is_truncated)
        self.assertEqual(restored.messages[1].created_at.utcoffset().total_seconds(), 0)

    def test_repeated_schema_initialization_preserves_existing_rows(self):
        conversation = self.repo.create()
        saved = self.repo.append_messages(
            conversation.conversation_id, (Message(Role.USER, "keep this data"),), expected_version=0
        )
        self.repo.initialize_schema()
        self.repo.initialize_schema()
        self.assertEqual(self.repo.get(conversation.conversation_id), saved)

    def test_unknown_conversation_is_not_created_implicitly(self):
        unknown = str(uuid4())
        with self.assertRaises(ConversationNotFoundError):
            self.repo.get(unknown)
        with self.assertRaises(ConversationNotFoundError):
            self.repo.append_messages(
                unknown, (Message(Role.USER, "question"),), expected_version=0
            )

    def test_stale_writer_cannot_overwrite_committed_history(self):
        conversation = self.repo.create()
        saved = self.repo.append_messages(
            conversation.conversation_id, (Message(Role.USER, "winner"),), expected_version=0
        )
        with self.assertRaises(ConversationConflictError):
            self.repo.append_messages(
                conversation.conversation_id, (Message(Role.USER, "stale"),), expected_version=0
            )
        self.assertEqual(self.repo.get(conversation.conversation_id), saved)

    def test_concurrent_writers_allow_exactly_one_version_update(self):
        conversation = self.repo.create()
        barrier = threading.Barrier(2)
        def write(label):
            repository = PostgresConversationRepository(self.settings)
            barrier.wait(timeout=10)
            try:
                repository.append_messages(
                    conversation.conversation_id, (Message(Role.USER, label),), expected_version=0
                )
                return "saved"
            except ConversationConflictError:
                return "conflict"
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(write, label) for label in ("first", "second")]
            results = [future.result(timeout=20) for future in futures]
        self.assertCountEqual(results, ["saved", "conflict"])
        restored = self.repo.get(conversation.conversation_id)
        self.assertEqual(restored.version, 1)
        self.assertEqual(len(restored.messages), 1)

    def test_failed_second_insert_rolls_back_entire_batch_and_version(self):
        conversation = self.repo.create()
        messages = (
            Message(Role.USER, "must also roll back"),
            # Exceeds PostgreSQL BIGINT, forcing an actual database transaction error.
            Message(Role.ASSISTANT, "invalid token counter", completion_tokens=2**70),
        )
        with self.assertRaises(StorageTransactionError):
            self.repo.append_messages(conversation.conversation_id, messages, expected_version=0)
        self.assertEqual(self.repo.get(conversation.conversation_id), conversation)

    def test_duplicate_message_ids_preserve_previous_history(self):
        conversation = self.repo.create()
        message = Message(Role.USER, "original")
        saved = self.repo.append_messages(
            conversation.conversation_id, (message,), expected_version=0
        )
        with self.assertRaises(ValueError):
            self.repo.append_messages(conversation.conversation_id, (message,), expected_version=1)
        self.assertEqual(self.repo.get(conversation.conversation_id), saved)

    def test_conversation_context_is_isolated(self):
        service = self.service()
        agents = (AgentConfig("planner", "plan"), AgentConfig("reviewer", "review"))
        first, second = service.start_conversation(), service.start_conversation()
        service.run_turn(first.conversation_id, "first private question", agents)
        registry = ProviderRegistry()
        recorder = RecordingProvider("recording")
        registry.register(recorder)
        restored_service = self.service(registry)
        restored_service.run_turn(
            second.conversation_id, "second question",
            (AgentConfig("planner", "plan", "recording"),),
        )
        self.assertNotIn("first private question",
                         [message.content for message in recorder.requests[0].messages])

    def test_failed_ai_turn_keeps_prior_postgres_history(self):
        service = self.service()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "saved", (AgentConfig("planner", "plan"),))
        before = self.repo.get(conversation.conversation_id)
        registry = ProviderRegistry()
        registry.register(MockProvider())
        failing = RecordingProvider("failing")
        failing.fail_on_call = 1
        registry.register(failing)
        with self.assertRaises(ProviderResponseError):
            self.service(registry).run_turn(
                conversation.conversation_id, "failed", (
                    AgentConfig("planner", "plan"), AgentConfig("reviewer", "review", "failing")
                ),
            )
        self.assertEqual(self.repo.get(conversation.conversation_id), before)

    def test_cli_restarts_restore_and_continue_the_same_conversation(self):
        env = os.environ.copy()
        env.update({
            "STUDIO_STORAGE": "postgres", "STUDIO_PROVIDER": "mock",
            "STUDIO_PLANNER_PROVIDER": "mock", "STUDIO_REVIEWER_PROVIDER": "mock",
            "POSTGRES_SCHEMA": self.schema_name, "GEMINI_API_KEY": "", "GROQ_API_KEY": "",
        })
        def run_cli(*arguments):
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "-m", "multi_ai_studio", *arguments],
                cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        first = run_cli("--prompt", "first process question")
        conversation_id = re.search(r"conversation_id=([0-9a-f-]+)", first).group(1)
        second = run_cli("--conversation-id", conversation_id, "--prompt", "second process question")
        self.assertIn("loaded_messages=3", second)
        self.assertIn("previous_agents=planner,reviewer", second)
        restored = self.repo.get(conversation_id)
        self.assertEqual(restored.version, 2)
        self.assertEqual(len(restored.messages), 6)
        history = run_cli("--conversation-id", conversation_id, "--show-history")
        self.assertIn("first process question", history)
        self.assertIn("second process question", history)
        self.assertEqual(self.repo.get(conversation_id), restored)

    def test_restored_mock_context_reaches_other_models_without_real_http(self):
        service = self.service()
        conversation = service.start_conversation()
        service.run_turn(conversation.conversation_id, "persisted original question", (
            AgentConfig("planner", "plan"), AgentConfig("reviewer", "review")
        ))
        requests = {}
        def gemini_handler(request):
            requests["gemini"] = json.loads(request.content)
            return httpx.Response(200, json={
                "modelVersion": "gemini-3.1-flash-lite",
                "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 8,
                                  "thoughtsTokenCount": 2},
                "candidates": [{"finishReason": "STOP",
                                "content": {"parts": [{"text": "Gemini mock plan"}]}}],
            })
        def groq_handler(request):
            requests["groq"] = json.loads(request.content)
            return httpx.Response(200, json={
                "model": "openai/gpt-oss-120b",
                "usage": {"prompt_tokens": 25, "completion_tokens": 12,
                          "completion_tokens_details": {"reasoning_tokens": 3}},
                "choices": [{"finish_reason": "stop",
                             "message": {"content": "Groq mock review"}}],
            })
        registry = ProviderRegistry()
        registry.register(GeminiProvider("fake-gemini", transport=httpx.MockTransport(gemini_handler)))
        registry.register(GroqProvider("fake-groq", transport=httpx.MockTransport(groq_handler)))
        new_repository = PostgresConversationRepository(self.settings)
        new_service = self.service(registry, new_repository)
        new_service.run_turn(conversation.conversation_id, "follow-up with other models", (
            AgentConfig("planner", "plan", "gemini"), AgentConfig("reviewer", "review", "groq")
        ))
        self.assertIn("persisted original question", json.dumps(requests["gemini"]))
        self.assertIn("persisted original question", json.dumps(requests["groq"]))
        self.assertIn("Gemini mock plan", json.dumps(requests["groq"]))
        restored = PostgresConversationRepository(self.settings).get(conversation.conversation_id)
        self.assertEqual([m.provider_id for m in restored.messages[-2:]], ["gemini", "groq"])
        self.assertEqual(restored.messages[-2].prompt_tokens, 20)
        self.assertEqual(restored.messages[-1].prompt_tokens, 25)
        self.assertEqual(restored.messages[-1].reasoning_tokens, 3)

    def test_incorrect_database_password_is_a_sanitized_connection_error(self):
        wrong = replace(self.settings, password="deliberately-wrong-test-password")
        with self.assertRaises(StorageConnectionError) as caught:
            PostgresConversationRepository(wrong).create()
        self.assertNotIn(wrong.password, str(caught.exception))
        self.assertNotIn(self.settings.password, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
