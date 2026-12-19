"""Read project .env settings without mutating the process environment."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


@dataclass(frozen=True, slots=True)
class Settings:
    provider_id: str = "mock"
    max_history_messages: int = 50
    gemini_api_key: str = field(default="", repr=False, compare=False)
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("STUDIO_PROVIDER must not be empty.")
        if type(self.max_history_messages) is not int or self.max_history_messages <= 0:
            raise ValueError("STUDIO_MAX_HISTORY_MESSAGES must be a positive integer.")
        if not isinstance(self.gemini_api_key, str):
            raise ValueError("GEMINI_API_KEY must be a string.")
        if not isinstance(self.gemini_model, str) or not self.gemini_model.strip():
            raise ValueError("GEMINI_MODEL must not be empty.")
        if (
            type(self.gemini_timeout_seconds) not in (int, float)
            or not math.isfinite(self.gemini_timeout_seconds)
            or self.gemini_timeout_seconds <= 0
        ):
            raise ValueError("GEMINI_TIMEOUT_SECONDS must be a finite positive number.")
        if self.provider_id == "gemini" and not self.gemini_api_key.strip():
            raise ValueError("Gemini 사용에는 GEMINI_API_KEY 설정이 필요합니다.")

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        env_file: str | Path | None = None,
    ) -> "Settings":
        # Explicit mappings stay isolated unless a test/caller supplies env_file.
        # Normal startup reads only this project's .env, never a parent directory.
        values: dict[str, str] = {}
        path = Path(env_file) if env_file is not None else DEFAULT_ENV_FILE
        if environ is None or env_file is not None:
            try:
                values.update(
                    (key, value)
                    for key, value in dotenv_values(
                        path, encoding="utf-8-sig", interpolate=False
                    ).items()
                    if value is not None
                )
            except (OSError, UnicodeError):
                raise ValueError(".env 설정 파일을 읽을 수 없습니다.") from None
        values.update(os.environ if environ is None else environ)
        try:
            max_history_messages = int(values.get("STUDIO_MAX_HISTORY_MESSAGES", "50"))
        except (TypeError, ValueError):
            raise ValueError("STUDIO_MAX_HISTORY_MESSAGES must be a positive integer.") from None
        try:
            timeout = float(values.get("GEMINI_TIMEOUT_SECONDS", "30"))
        except (TypeError, ValueError):
            raise ValueError("GEMINI_TIMEOUT_SECONDS must be a finite positive number.") from None
        return cls(
            provider_id=values.get("STUDIO_PROVIDER", "mock"),
            max_history_messages=max_history_messages,
            gemini_api_key=values.get("GEMINI_API_KEY", ""),
            gemini_model=values.get("GEMINI_MODEL", "gemini-3.1-flash-lite"),
            gemini_timeout_seconds=timeout,
        )
