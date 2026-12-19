"""Load PostgreSQL credentials from the existing DB-only environment file."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_DB_ENV_FILE = Path(__file__).resolve().parents[2] / ".env.db"


@dataclass(frozen=True, slots=True)
class PostgresSettings:
    host: str = "127.0.0.1"
    port: int = 5432
    database: str = "multi_ai_studio"
    user: str = "studio"
    password: str = field(default="", repr=False, compare=False)
    schema_name: str = "studio"
    connect_timeout: int = 5

    def __post_init__(self) -> None:
        for name in ("host", "database", "user", "password"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("PostgreSQL 접속 정보가 누락되었습니다.")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("POSTGRES_PORT must be an integer from 1 to 65535.")
        if type(self.connect_timeout) is not int or not 1 <= self.connect_timeout <= 60:
            raise ValueError("POSTGRES_CONNECT_TIMEOUT must be an integer from 1 to 60.")
        if not isinstance(self.schema_name, str) or not re.fullmatch(
            r"[a-z][a-z0-9_]{0,62}", self.schema_name
        ):
            raise ValueError("POSTGRES_SCHEMA must be a lowercase SQL identifier.")

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        env_file: str | Path | None = None,
    ) -> "PostgresSettings":
        values: dict[str, str] = {}
        if environ is None or env_file is not None:
            try:
                values.update(
                    (key, value) for key, value in dotenv_values(
                        Path(env_file) if env_file is not None else DEFAULT_DB_ENV_FILE,
                        encoding="utf-8-sig", interpolate=False,
                    ).items() if value is not None
                )
            except (OSError, UnicodeError):
                raise ValueError(".env.db 접속 설정을 읽을 수 없습니다.") from None
        values.update(os.environ if environ is None else environ)
        try:
            port = int(values.get("POSTGRES_PORT", "5432"))
            timeout = int(values.get("POSTGRES_CONNECT_TIMEOUT", "5"))
        except (TypeError, ValueError):
            raise ValueError("PostgreSQL 포트와 연결 제한 시간은 정수여야 합니다.") from None
        return cls(
            host=values.get("POSTGRES_HOST", "127.0.0.1"),
            port=port, database=values.get("POSTGRES_DB", "multi_ai_studio"),
            user=values.get("POSTGRES_USER", "studio"),
            password=values.get("POSTGRES_PASSWORD", ""),
            schema_name=values.get("POSTGRES_SCHEMA", "studio"),
            connect_timeout=timeout,
        )
