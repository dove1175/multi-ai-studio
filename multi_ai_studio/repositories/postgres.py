"""PostgreSQL persistence with atomic turns and version-checked concurrency."""

from contextlib import contextmanager
from dataclasses import asdict, replace
from importlib.resources import files

import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from multi_ai_studio.domain.court import Appointment, CourtConfig, default_court
from multi_ai_studio.domain.annals import Annal, MinisterOpinion, initial_title, record_meeting

from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.domain.exceptions import (
    ConversationConflictError,
    ConversationNotFoundError,
    StorageConnectionError,
    StorageTransactionError,
)
from multi_ai_studio.domain.models import Conversation, ConversationSummary, Message, Role
from multi_ai_studio.domain.usage import UsageCall


class PostgresConversationRepository:
    def __init__(self, settings: PostgresSettings, *, pool_size: int = 0) -> None:
        self._settings = settings
        self._schema = sql.Identifier(settings.schema_name)
        self._pool = None
        if type(pool_size) is not int or not 0 <= pool_size <= 40:
            raise ValueError("pool_size must be between 0 and 40")
        if pool_size:
            self._pool = ConnectionPool(
                kwargs=dict(host=settings.host, port=settings.port, dbname=settings.database,
                    user=settings.user, password=settings.password, connect_timeout=settings.connect_timeout,
                    options="-c timezone=UTC -c statement_timeout=10000 -c lock_timeout=5000", row_factory=dict_row),
                min_size=min(2, pool_size), max_size=pool_size, max_waiting=40,
                timeout=settings.connect_timeout, open=False, reconnect_timeout=settings.connect_timeout,
            )
            try:
                self._pool.open(wait=True, timeout=settings.connect_timeout)
            except (psycopg.Error, PoolTimeout):
                self._pool.close()
                raise StorageConnectionError("PostgreSQL 연결 풀을 준비하지 못했습니다.") from None

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()


    @contextmanager
    def _transaction(self):
        if self._pool is not None:
            try:
                # The pool context commits/rolls back and returns the connection.
                # Borrow only for DB work, never across AI generation.
                with self._pool.connection() as connection:
                    yield connection
            except PoolTimeout:
                raise StorageConnectionError("DB 연결 대기 시간이 초과되었습니다.") from None
            except psycopg.Error:
                raise StorageTransactionError("DB 트랜잭션 처리에 실패했습니다. 저장 상태를 확인하세요.") from None
            return
        try:
            connection = psycopg.connect(
                host=self._settings.host, port=self._settings.port,
                dbname=self._settings.database, user=self._settings.user,
                password=self._settings.password,
                connect_timeout=self._settings.connect_timeout,
                options="-c timezone=UTC -c statement_timeout=10000 -c lock_timeout=5000",
                row_factory=dict_row,
            )
        except psycopg.Error:
            raise StorageConnectionError(
                "PostgreSQL에 연결하지 못했습니다. DB 상태와 .env.db 접속 설정을 확인하세요."
            ) from None
        try:
            # Commits on success, rolls back on an exception, always closes.
            with connection:
                yield connection
        except psycopg.Error:
            raise StorageTransactionError(
                "DB 트랜잭션 처리에 실패했습니다. 저장 상태를 확인한 뒤 직접 다시 시도하세요."
            ) from None

    def initialize_schema(self) -> None:
        script = files("multi_ai_studio.repositories").joinpath("sql/001_init.sql").read_text(
            encoding="utf-8"
        )
        with self._transaction() as connection:
            # Serialize additive initialization only; AI requests never hold this lock.
            connection.execute("SELECT pg_advisory_xact_lock(732482001)")
            # Already current: skip DDL. Its table locks can deadlock with live
            # writes whenever another instance starts (rolling update, scale-out).
            if self._schema_version(connection) == 6:
                return
            connection.execute(sql.SQL(script).format(schema=self._schema), prepare=False)
            migration = files("multi_ai_studio.repositories").joinpath("sql/002_court.sql").read_text(encoding="utf-8")
            connection.execute(sql.SQL(migration).format(schema=self._schema), prepare=False)
            migration = files("multi_ai_studio.repositories").joinpath("sql/003_annals.sql").read_text(encoding="utf-8")
            connection.execute(sql.SQL(migration).format(schema=self._schema), prepare=False)
            migration = files("multi_ai_studio.repositories").joinpath("sql/004_usage.sql").read_text(encoding="utf-8")
            connection.execute(sql.SQL(migration).format(schema=self._schema), prepare=False)
            migration = files("multi_ai_studio.repositories").joinpath("sql/005_distributed.sql").read_text(encoding="utf-8")
            connection.execute(sql.SQL(migration).format(schema=self._schema), prepare=False)
            migration = files("multi_ai_studio.repositories").joinpath("sql/006_orchestration.sql").read_text(encoding="utf-8")
            connection.execute(sql.SQL(migration).format(schema=self._schema), prepare=False)
            version = connection.execute(
                sql.SQL("SELECT max(version) AS version FROM {}.schema_migrations").format(
                    self._schema
                )
            ).fetchone()["version"]
            if version != 6:
                raise StorageTransactionError("지원하지 않는 DB 스키마 버전입니다.")

    def _schema_version(self, connection):
        table = connection.execute(
            "SELECT to_regclass(%s) AS name", (self._settings.schema_name + ".schema_migrations",)
        ).fetchone()["name"]
        if table is None:
            return None
        return connection.execute(
            sql.SQL("SELECT max(version) AS version FROM {}.schema_migrations").format(self._schema)
        ).fetchone()["version"]

    def record_usage(self, call):
        if call.provider_id == "mock":
            return
        data = asdict(call)
        del data["created_at"]
        with self._transaction() as connection:
            connection.execute(sql.SQL(
                "INSERT INTO {}.usage_calls (call_id, created_at, record) VALUES (%s, %s, %s) "
                "ON CONFLICT (call_id) DO UPDATE SET record = EXCLUDED.record"
            ).format(self._schema), (call.call_id, call.created_at, Jsonb(data)))

    def list_usage(self):
        with self._transaction() as connection:
            rows = connection.execute(sql.SQL(
                "SELECT created_at, record FROM {}.usage_calls ORDER BY created_at"
            ).format(self._schema)).fetchall()
            return tuple(UsageCall(**row["record"], created_at=row["created_at"]) for row in rows)

    def get_usage_block(self, scope):
        with self._transaction() as connection:
            row = connection.execute(sql.SQL(
                "SELECT record FROM {}.usage_blocks WHERE account_scope = %s"
            ).format(self._schema), (scope,)).fetchone()
            return row["record"] if row else None

    def set_usage_block(self, scope, block):
        with self._transaction() as connection:
            if block is None:
                connection.execute(sql.SQL("DELETE FROM {}.usage_blocks WHERE account_scope = %s").format(self._schema), (scope,))
            else:
                connection.execute(sql.SQL(
                    "INSERT INTO {}.usage_blocks (account_scope, record) VALUES (%s, %s) "
                    "ON CONFLICT (account_scope) DO UPDATE SET record = EXCLUDED.record"
                ).format(self._schema), (scope, Jsonb(block)))

    def get_court(self, conversation_id: str) -> CourtConfig:
        with self._transaction() as connection:
            header = connection.execute(sql.SQL(
                "SELECT conversation_id FROM {}.conversations WHERE conversation_id = %s FOR SHARE"
            ).format(self._schema), (conversation_id,)).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            row = connection.execute(sql.SQL(
                "SELECT version, config FROM {}.court_configs WHERE conversation_id = %s"
            ).format(self._schema), (conversation_id,)).fetchone()
            if row is None:
                return default_court()
            try:
                return CourtConfig(tuple(Appointment(**item) for item in row["config"]["appointments"]),
                                   tuple(row["config"]["execution_order"]), row["version"],
                                   row["config"].get("auto_summary", False))
            except (KeyError, TypeError, ValueError):
                raise StorageTransactionError("저장된 관직 설정을 읽을 수 없습니다.") from None

    def save_court(self, conversation_id: str, config: CourtConfig) -> CourtConfig:
        with self._transaction() as connection:
            header = connection.execute(sql.SQL(
                "SELECT conversation_id FROM {}.conversations WHERE conversation_id = %s FOR UPDATE"
            ).format(self._schema), (conversation_id,)).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            current = connection.execute(sql.SQL(
                "SELECT version FROM {}.court_configs WHERE conversation_id = %s"
            ).format(self._schema), (conversation_id,)).fetchone()
            if (current["version"] if current else 0) != config.version:
                raise ConversationConflictError("Court configuration changed; reload before retrying.")
            saved = replace(config, version=config.version + 1)
            data = asdict(saved)
            del data["version"]
            connection.execute(sql.SQL(
                "INSERT INTO {}.court_configs (conversation_id, version, config) VALUES (%s, %s, %s) "
                "ON CONFLICT (conversation_id) DO UPDATE SET version = EXCLUDED.version, config = EXCLUDED.config"
            ).format(self._schema), (conversation_id, saved.version, Jsonb(data)))
            return saved

    def check_connection(self) -> None:
        with self._transaction() as connection:
            connection.execute("SELECT 1")

    def rename(self, conversation_id: str, title: str) -> Conversation:
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            raise ValueError("Invalid conversation title.")
        with self._transaction() as connection:
            header = connection.execute(sql.SQL(
                "UPDATE {}.conversations SET title = %s WHERE conversation_id = %s RETURNING *"
            ).format(self._schema), (title.strip(), conversation_id)).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            return self._snapshot(connection, header)

    def delete(self, conversation_id: str) -> None:
        with self._transaction() as connection:
            header = connection.execute(sql.SQL(
                "SELECT conversation_id FROM {}.conversations WHERE conversation_id = %s FOR UPDATE"
            ).format(self._schema), (conversation_id,)).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            for table in ("annals", "court_configs", "messages", "conversations"):
                connection.execute(sql.SQL("DELETE FROM {}.{} WHERE conversation_id = %s").format(
                    self._schema, sql.Identifier(table)), (conversation_id,))

    @staticmethod
    def _annal(row) -> Annal:
        data = dict(row["record"])
        data["minister_opinions"] = tuple(MinisterOpinion(**item) for item in data["minister_opinions"])
        for key in ("unresolved_issues", "follow_up_tasks"):
            data[key] = tuple(data[key])
        return Annal(**data, created_at=row["created_at"])

    def list_annals(self, conversation_id: str) -> tuple[Annal, ...]:
        with self._transaction() as connection:
            header = connection.execute(sql.SQL(
                "SELECT conversation_id FROM {}.conversations WHERE conversation_id = %s FOR SHARE"
            ).format(self._schema), (conversation_id,)).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            rows = connection.execute(sql.SQL(
                "SELECT record, created_at FROM {}.annals WHERE conversation_id = %s ORDER BY created_at DESC, annal_id ASC"
            ).format(self._schema), (conversation_id,)).fetchall()
            return tuple(self._annal(row) for row in rows)

    def decide_annal(self, conversation_id: str, annal_id: str, decision: str) -> Annal:
        with self._transaction() as connection:
            row = connection.execute(sql.SQL(
                "UPDATE {}.annals SET record = jsonb_set(record, '{{king_decision}}', %s) "
                "WHERE conversation_id = %s AND annal_id = %s RETURNING record, created_at"
            ).format(self._schema), (Jsonb(decision), conversation_id, annal_id)).fetchone()
            if row is None:
                raise ConversationNotFoundError("Annal does not exist.")
            return self._annal(row)

    def list_conversations(
        self, *, limit: int = 20, offset: int = 0,
    ) -> tuple[ConversationSummary, ...]:
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid conversation pagination.")
        with self._transaction() as connection:
            rows = connection.execute(
                sql.SQL(
                    "SELECT c.conversation_id, c.version, c.created_at, c.title, "
                    "(SELECT count(*) FROM {schema}.messages m "
                    " WHERE m.conversation_id = c.conversation_id) AS message_count "
                    "FROM {schema}.conversations c "
                    "ORDER BY c.created_at DESC, c.conversation_id ASC LIMIT %s OFFSET %s"
                ).format(schema=self._schema), (limit, offset),
            ).fetchall()
            return tuple(ConversationSummary(**row) for row in rows)

    def create(self) -> Conversation:
        conversation = Conversation()
        with self._transaction() as connection:
            connection.execute(
                sql.SQL(
                    "INSERT INTO {}.conversations (conversation_id, version, created_at) "
                    "VALUES (%s, %s, %s)"
                ).format(self._schema),
                (conversation.conversation_id, conversation.version, conversation.created_at),
            )
        return conversation

    def get(self, conversation_id: str) -> Conversation:
        with self._transaction() as connection:
            # A shared parent-row lock keeps header/version and message reads consistent.
            header = connection.execute(
                sql.SQL(
                    "SELECT conversation_id, version, created_at, title FROM {}.conversations "
                    "WHERE conversation_id = %s FOR SHARE"
                ).format(self._schema), (conversation_id,),
            ).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            return self._snapshot(connection, header)

    def append_messages(
        self, conversation_id: str, messages: tuple[Message, ...], *, expected_version: int, execution=None, workflow=None,
    ) -> Conversation:
        messages = tuple(messages)
        if not messages:
            raise ValueError("messages must not be empty.")
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version must be a non-negative integer.")
        if len({message.message_id for message in messages}) != len(messages):
            raise ValueError("Message IDs must be unique within a conversation.")
        with self._transaction() as connection:
            header = connection.execute(
                sql.SQL(
                    "SELECT conversation_id, version, created_at, title FROM {}.conversations "
                    "WHERE conversation_id = %s FOR UPDATE"
                ).format(self._schema), (conversation_id,),
            ).fetchone()
            if header is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            if header["version"] != expected_version:
                raise ConversationConflictError("Conversation changed; reload before retrying.")
            if execution is not None:
                from multi_ai_studio.services.distributed import fence
                fence(self, connection, execution)
            if workflow is not None:
                workflow.check(connection)
            current = self._snapshot(connection, header)
            if {message.message_id for message in messages} & {
                message.message_id for message in current.messages
            }:
                raise ValueError("Message IDs must be unique within a conversation.")
            ordinal = connection.execute(
                sql.SQL(
                    "SELECT COALESCE(max(ordinal), 0) AS ordinal FROM {}.messages "
                    "WHERE conversation_id = %s"
                ).format(self._schema), (conversation_id,),
            ).fetchone()["ordinal"]
            statement = sql.SQL(
                "INSERT INTO {}.messages "
                "(conversation_id, message_id, ordinal, turn_version, role, content, "
                "agent_id, provider_id, model_name, finish_reason, output_token_limit, "
                "prompt_tokens, completion_tokens, reasoning_tokens, created_at, office_name) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            ).format(self._schema)
            rows = [
                (conversation_id, message.message_id, ordinal + index, expected_version + 1,
                 message.role.value, message.content, message.agent_id, message.provider_id,
                 message.model_name, message.finish_reason, message.output_token_limit,
                 message.prompt_tokens, message.completion_tokens, message.reasoning_tokens,
                 message.created_at, message.office_name)
                for index, message in enumerate(messages, start=1)
            ]
            with connection.cursor() as cursor:
                cursor.executemany(statement, rows)
            updated = connection.execute(
                sql.SQL(
                    "UPDATE {}.conversations SET version = version + 1, title = CASE WHEN title = '' THEN %s ELSE title END "
                    "WHERE conversation_id = %s AND version = %s "
                    "RETURNING conversation_id, version, created_at, title"
                ).format(self._schema), (initial_title(current.messages + messages), conversation_id, expected_version),
            ).fetchone()
            if updated is None:
                raise ConversationConflictError("Conversation changed; reload before retrying.")
            annal = record_meeting(conversation_id, updated["version"], messages)
            if annal is not None:
                data = asdict(annal)
                del data["created_at"]
                connection.execute(sql.SQL(
                    "INSERT INTO {}.annals (conversation_id, annal_id, turn_version, created_at, record) "
                    "VALUES (%s, %s, %s, %s, %s)"
                ).format(self._schema), (conversation_id, annal.annal_id, annal.turn_version,
                                        annal.created_at, Jsonb(data)))
            if execution is not None:
                connection.execute(sql.SQL("UPDATE {}.executions SET state='completed', result_version=%s, message_ids=%s WHERE request_id=%s AND owner=%s").format(self._schema),
                    (updated["version"], Jsonb([m.message_id for m in messages if m.role == Role.ASSISTANT]), execution.request_id, execution.owner))
            if workflow is not None:
                workflow.commit(connection, messages, updated["version"])
            saved = self._snapshot(connection, updated)
        return saved

    def _snapshot(self, connection, header) -> Conversation:
        rows = connection.execute(
            sql.SQL(
                "SELECT message_id, role, content, agent_id, provider_id, model_name, "
                "finish_reason, output_token_limit, prompt_tokens, completion_tokens, "
                "reasoning_tokens, created_at, office_name FROM {}.messages "
                "WHERE conversation_id = %s ORDER BY ordinal"
            ).format(self._schema), (header["conversation_id"],),
        ).fetchall()
        try:
            messages = tuple(
                Message(
                    message_id=row["message_id"], role=Role(row["role"]), content=row["content"],
                    agent_id=row["agent_id"], provider_id=row["provider_id"],
                    model_name=row["model_name"], finish_reason=row["finish_reason"],
                    output_token_limit=row["output_token_limit"], prompt_tokens=row["prompt_tokens"],
                    completion_tokens=row["completion_tokens"], reasoning_tokens=row["reasoning_tokens"],
                    created_at=row["created_at"],
                    office_name=row["office_name"],
                )
                for row in rows
            )
            return Conversation(
                conversation_id=header["conversation_id"], version=header["version"],
                created_at=header["created_at"], messages=messages,
                title=header["title"],
            )
        except (KeyError, TypeError, ValueError):
            raise StorageTransactionError("저장된 대화 기록 형식을 읽을 수 없습니다.") from None
