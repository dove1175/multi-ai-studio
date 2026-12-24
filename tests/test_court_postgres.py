"""Opt-in isolated DB tests. Never read .env/.env.db or connect to the app DB.

Requires a newly started disposable PostgreSQL container with the fixed, public
test credentials below and its random loopback port in STUDIO_COURT_TEST_PORT.
"""

import os
import unittest
from dataclasses import replace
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
from multi_ai_studio.domain.models import Message, Role
from multi_ai_studio.domain.exceptions import StorageTransactionError, ConversationNotFoundError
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
        self.assertEqual(self.repo.get_court("legacy"), replace(default_court(), version=1, execution_order=("yeonguijeong", "jwauijeong")))
        self.repo.initialize_schema()
        self.assertEqual(self.repo.get("legacy"), restored)
        with self.repo._transaction() as connection:
            versions = connection.execute(sql.SQL("SELECT version FROM {}.schema_migrations ORDER BY version").format(schema)).fetchall()
        self.assertEqual([row["version"] for row in versions], [1, 2, 3, 4, 5, 6])

    def test_v3_usage_upgrade_preserves_settings_and_backfills_only_real_usage(self):
        from psycopg.types.json import Jsonb

        explicit_config = {
            "appointments": [{"office_id": "ijo", "provider_id": "mock",
                              "model_name": "mock-v1", "system_prompt": "preserve exactly"}],
            "execution_order": ["ijo"], "auto_summary": False,
        }
        with self.repo._transaction() as connection:
            for name in ("001_init.sql", "002_court.sql", "003_annals.sql"):
                script = files("multi_ai_studio.repositories").joinpath("sql/" + name).read_text(encoding="utf-8")
                connection.execute(sql.SQL(script).format(schema=self.repo._schema), prepare=False)
            connection.execute(sql.SQL(
                "INSERT INTO {}.conversations (conversation_id, version, created_at) "
                "VALUES ('implicit', 0, now()), ('explicit', 3, now())"
            ).format(self.repo._schema))
            connection.execute(sql.SQL(
                "INSERT INTO {}.court_configs (conversation_id, version, config) VALUES ('explicit', 7, %s)"
            ).format(self.repo._schema), (Jsonb(explicit_config),))
            connection.execute(sql.SQL(
                "INSERT INTO {}.messages (conversation_id, message_id, ordinal, turn_version, role, content, "
                "agent_id, provider_id, model_name, prompt_tokens, completion_tokens, created_at) VALUES "
                "('explicit', 'old-ai', 1, 1, 'assistant', 'historical', 'ijo', 'gemini', 'old-model', 12, 8, now()), "
                "('implicit', 'old-mock', 1, 1, 'assistant', 'mock', 'ijo', 'mock', 'mock-v1', 999, 999, now())"
            ).format(self.repo._schema))

        def snapshot():
            with self.repo._transaction() as connection:
                return {
                    table: connection.execute(sql.SQL("SELECT * FROM {}.{} ORDER BY {}").format(
                        self.repo._schema, sql.Identifier(table), sql.Identifier(order)
                    )).fetchall()
                    for table, order in (("court_configs", "conversation_id"), ("messages", "message_id"),
                                         ("usage_calls", "call_id"), ("usage_blocks", "account_scope"),
                                         ("schema_migrations", "version"))
                }

        self.repo.initialize_schema()
        first = snapshot()
        explicit = next(row for row in first["court_configs"] if row["conversation_id"] == "explicit")
        self.assertEqual((explicit["version"], explicit["config"]), (7, explicit_config))
        implicit = next(row for row in first["court_configs"] if row["conversation_id"] == "implicit")
        self.assertEqual(implicit["config"]["execution_order"], ["yeonguijeong", "jwauijeong"])
        self.assertEqual(len(implicit["config"]["appointments"]), 10)
        self.assertEqual(len(first["messages"]), 2)
        self.assertEqual(len(first["usage_calls"]), 1)
        self.assertEqual(first["usage_calls"][0]["record"]["prompt_tokens"], 12)
        self.assertIsNone(first["usage_calls"][0]["record"]["reasoning_tokens"])
        self.assertEqual([row["version"] for row in first["schema_migrations"]], [1, 2, 3, 4, 5, 6])
        self.repo.initialize_schema()
        self.assertEqual(snapshot(), first)
        new_room = self.repo.create().conversation_id
        self.repo.set_usage_block("school:timely", {"reason": "quota_exhausted", "reset_at": None})
        before_restart = snapshot()
        self.repo.initialize_schema()
        self.assertEqual(snapshot(), before_restart)
        self.assertEqual(self.repo.get_court(new_room).execution_order, ())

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

    def seed_annals(self):
        self.repo.initialize_schema()
        id = self.repo.create().conversation_id
        self.repo.save_court(id, replace(default_court(), auto_summary=True))
        messages = (
            Message(Role.USER, "첫 정무 질문"),
            Message(Role.ASSISTANT, "신하 의견", agent_id="gongjo", office_name="공조판서"),
            Message(Role.ASSISTANT, '{"summary":"정리","unresolved_issues":["쟁점"],"follow_up_tasks":["확인"]}',
                    agent_id="sagwan", office_name="사관", provider_id="mock", model_name="mock-v1"),
        )
        self.repo.append_messages(id, messages, expected_version=0)
        return id, messages

    def test_annals_title_decision_and_scoped_delete_survive_restart(self):
        id, _ = self.seed_annals()
        other, _ = self.seed_annals()
        before = self.repo.get(other), self.repo.get_court(other), self.repo.list_annals(other)
        self.assertEqual(self.repo.get(id).title, "첫 정무 질문")
        self.repo.rename(id, "수정된 방 이름")
        record = self.repo.list_annals(id)[0]
        self.repo.decide_annal(id, record.annal_id, "국왕 승인")
        self.assertEqual(self.repo.list_annals(id)[0].king_decision, "국왕 승인")
        # Recreate repository + application, using only the disposable database.
        new_repo = PostgresConversationRepository(self.settings)
        new_repo.initialize_schema()
        self.assertEqual(new_repo.get(id).title, "수정된 방 이름")
        self.assertTrue(new_repo.get_court(id).auto_summary)
        self.assertEqual(new_repo.list_annals(id)[0].king_decision, "국왕 승인")
        with TestClient(create_app(Settings(storage_id="postgres"), new_repo),
                        base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
            self.assertEqual(client.get(f"/conversations/{id}/annals").json()[0]["summary"], "정리")
            self.assertEqual(client.delete(f"/conversations/{id}").status_code, 204)
        restarted = PostgresConversationRepository(self.settings)
        with self.assertRaises(ConversationNotFoundError):
            restarted.get(id)
        self.assertEqual((restarted.get(other), restarted.get_court(other), restarted.list_annals(other)), before)
        with restarted._transaction() as connection:
            for table in ("messages", "court_configs", "annals", "conversations"):
                count = connection.execute(sql.SQL("SELECT count(*) AS n FROM {}.{} WHERE conversation_id = %s").format(
                    restarted._schema, sql.Identifier(table)), (id,)).fetchone()["n"]
                self.assertEqual(count, 0, table)

    def test_v2_upgrade_preserves_old_config_and_messages(self):
        schema = self.repo._schema
        with self.repo._transaction() as connection:
            for name in ("001_init.sql", "002_court.sql"):
                script = files("multi_ai_studio.repositories").joinpath("sql/" + name).read_text(encoding="utf-8")
                connection.execute(sql.SQL(script).format(schema=schema), prepare=False)
            connection.execute(sql.SQL("INSERT INTO {}.conversations VALUES ('v2-room', 0, CURRENT_TIMESTAMP)").format(schema))
        self.repo.save_court("v2-room", default_court())
        self.repo.initialize_schema()
        self.assertFalse(self.repo.get_court("v2-room").auto_summary)
        self.assertEqual(self.repo.get_court("v2-room").version, 1)
        self.assertEqual(self.repo.get("v2-room").messages, ())
        self.repo.initialize_schema()
        self.assertEqual(self.repo.get("v2-room").title, "")

    def test_delete_failure_rolls_back_all_child_deletions(self):
        id, _ = self.seed_annals()
        before = self.repo.get(id), self.repo.get_court(id), self.repo.list_annals(id)
        with self.repo._transaction() as connection:
            connection.execute(sql.SQL("CREATE FUNCTION {}.reject_delete() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'test rollback'; END; $$").format(self.repo._schema))
            connection.execute(sql.SQL("CREATE TRIGGER reject_delete BEFORE DELETE ON {}.messages FOR EACH ROW EXECUTE FUNCTION {}.reject_delete()").format(self.repo._schema, self.repo._schema))
        with self.assertRaises(StorageTransactionError):
            self.repo.delete(id)
        self.assertEqual((self.repo.get(id), self.repo.get_court(id), self.repo.list_annals(id)), before)

    def test_annal_insert_failure_rolls_back_messages_title_and_version(self):
        id, messages = self.seed_annals()
        before = self.repo.get(id), self.repo.list_annals(id)
        fresh = self.repo.create().conversation_id
        fresh_before = self.repo.get(fresh)
        with self.repo._transaction() as connection:
            connection.execute(sql.SQL("CREATE FUNCTION {}.reject_annal() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'test rollback'; END; $$").format(self.repo._schema))
            connection.execute(sql.SQL("CREATE TRIGGER reject_annal BEFORE INSERT ON {}.annals FOR EACH ROW EXECUTE FUNCTION {}.reject_annal()").format(self.repo._schema, self.repo._schema))
        with self.assertRaises(StorageTransactionError):
            self.repo.append_messages(fresh, messages, expected_version=0)
        self.assertEqual(self.repo.get(fresh), fresh_before)
        self.assertEqual(self.repo.list_annals(fresh), ())
        self.assertEqual((self.repo.get(id), self.repo.list_annals(id)), before)

    def test_mock_historian_meeting_end_to_end_postgres(self):
        self.repo.initialize_schema()
        with TestClient(create_app(Settings(storage_id="postgres"), self.repo),
                        base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
            id = client.post("/conversations").json()["conversation_id"]
            path = f"/conversations/{id}"
            config = client.get(path + "/court").json()
            self.assertEqual(config["execution_order"], [])
            config["execution_order"] = ["yeonguijeong", "jwauijeong"]
            saved = client.put(path + "/court", json=config).json()
            result = client.post(path + "/court/meetings", json={"prompt": "첫 회의", "config_version": saved["version"]})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(client.get(path + "/annals").json(), [])
            config = client.get(path + "/court").json()
            config["auto_summary"] = True
            saved = client.put(path + "/court", json=config).json()
            result = client.post(path + "/court/meetings/stream", json={
                "prompt": "사관 회의", "config_version": saved["version"], "request_id": str(uuid4())})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIn('"meeting_completed"', result.text)
        restarted = PostgresConversationRepository(self.settings)
        records = restarted.list_annals(id)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].turn_version, 2)
        self.assertTrue(records[0].summary.startswith("[Mock 사관]"))
        self.assertEqual([m.office_id for m in records[0].minister_opinions], ["yeonguijeong", "jwauijeong"])
        self.assertEqual(restarted.get(id).title, "첫 회의")
        self.assertEqual(len(restarted.get(id).messages), 7)

    def test_reinitializing_current_schema_never_waits_for_live_writes(self):
        """A new instance (scale-out) must not take DDL locks while requests write."""
        self.repo.initialize_schema()
        room = self.repo.create().conversation_id
        with self.repo._transaction() as live:
            live.execute(sql.SQL("UPDATE {}.conversations SET title='live' WHERE conversation_id=%s").format(
                self.repo._schema), (room,))
            # Before the version check this waited for the ALTER TABLE lock and failed.
            PostgresConversationRepository(self.settings).initialize_schema()
        self.assertEqual(self.repo.get(room).title, "live")

    def test_usage_and_quota_persist_independently_of_rooms_and_mock_is_excluded(self):
        from multi_ai_studio.domain.usage import UsageCall, summarize
        self.repo.initialize_schema()
        room = self.repo.create().conversation_id
        call = UsageCall(room, "ijo", "gemini", "test-model", "personal:gemini:configured",
                         prompt_tokens=12, completion_tokens=5)
        self.repo.record_usage(call)
        self.repo.record_usage(call)
        self.repo.record_usage(replace(call, provider_id="mock", call_id=str(uuid4())))
        self.repo.set_usage_block(call.account_scope, {"reason":"quota_exhausted", "reset_at":None})
        other = PostgresConversationRepository(self.settings)
        other.initialize_schema()
        self.assertEqual(other.list_usage(), (call,))
        self.assertEqual(summarize(other.list_usage())[0]["cumulative"]["calls"], 1)
        self.assertIsNotNone(other.get_usage_block(call.account_scope))
        other.delete(room)
        self.assertEqual(other.list_usage(), (call,))
        other.set_usage_block(call.account_scope, None)
        self.assertIsNone(self.repo.get_usage_block(call.account_scope))


if __name__ == "__main__":
    unittest.main()
