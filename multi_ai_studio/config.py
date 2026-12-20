"""Read project .env settings without mutating the process environment."""

import math
import os
from collections.abc import Mapping
from dataclasses import InitVar, dataclass, field
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
_OUTPUT_LIMIT_SETTINGS = (
    "GEMINI_MAX_OUTPUT_TOKENS", "GROQ_MAX_COMPLETION_TOKENS", "TIMELY_CLAUDE_MAX_TOKENS",
    "TIMELY_GEMINI_MAX_OUTPUT_TOKENS", "TIMELY_SOLAR_MAX_TOKENS",
)


@dataclass(frozen=True, slots=True)
class Settings:
    provider_id: str = "mock"
    max_history_messages: int = 50
    gemini_api_key: str = field(default="", repr=False, compare=False)
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_timeout_seconds: float = 30.0
    planner_provider_id: str | None = None
    reviewer_provider_id: str | None = None
    groq_api_key: str = field(default="", repr=False, compare=False)
    groq_model: str = "openai/gpt-oss-120b"
    groq_timeout_seconds: float = 30.0
    gemini_max_output_tokens: int = 2048
    groq_max_completion_tokens: int = 2048
    storage_id: str = "memory"
    api_port: int = 8000
    chatgpt_model: str | None = None
    planner_model_name: str | None = None
    reviewer_model_name: str | None = None
    chatgpt_account_id: str | None = None
    timely_api_key: str = field(default="", repr=False, compare=False)
    timely_model: str = ""
    timely_timeout_seconds: float = 120.0
    timely_claude_model: str = ""
    timely_claude_max_tokens: int = 2048
    timely_gemini_model: str = ""
    timely_gemini_max_output_tokens: int = 2048
    timely_solar_model: str = ""
    timely_solar_max_tokens: int = 2048
    require_provider_keys: InitVar[bool] = True

    def __post_init__(self, require_provider_keys: bool) -> None:
        if type(self.api_port) is not int or not 1 <= self.api_port <= 65535:
            raise ValueError("STUDIO_API_PORT must be an integer from 1 to 65535.")
        if self.storage_id not in ("memory", "postgres"):
            raise ValueError("STUDIO_STORAGE must be memory or postgres.")
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("STUDIO_PROVIDER must not be empty.")
        if type(self.max_history_messages) is not int or self.max_history_messages <= 0:
            raise ValueError("STUDIO_MAX_HISTORY_MESSAGES must be a positive integer.")
        for field_name in ("planner_provider_id", "reviewer_provider_id"):
            value = getattr(self, field_name)
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError("Agent provider overrides must be strings.")
                object.__setattr__(self, field_name, value.strip() or None)
        for setting in _OUTPUT_LIMIT_SETTINGS:
            limit = getattr(self, setting.lower())
            if type(limit) is not int or not 1 <= limit <= 65_536:
                raise ValueError(f"{setting} must be an integer from 1 to 65536.")
        for prefix in ("gemini", "groq", "timely"):
            key = getattr(self, f"{prefix}_api_key")
            model = getattr(self, f"{prefix}_model")
            timeout = getattr(self, f"{prefix}_timeout_seconds")
            if not isinstance(key, str):
                raise ValueError(f"{prefix.upper()}_API_KEY must be a string.")
            if not isinstance(model, str) or (prefix != "timely" and not model.strip()):
                raise ValueError(f"{prefix.upper()}_MODEL must not be empty.")
            if (
                type(timeout) not in (int, float)
                or not math.isfinite(timeout)
                or timeout <= 0
            ):
                raise ValueError(
                    f"{prefix.upper()}_TIMEOUT_SECONDS must be a finite positive number."
                )
            selected = prefix in self.required_provider_ids or (
                prefix == "timely" and any(provider in self.required_provider_ids
                    for provider in ("timely_claude", "timely_gemini", "timely_solar"))
            )
            if require_provider_keys and selected and not key.strip():
                raise ValueError(f"{prefix.upper()} 사용에는 {prefix.upper()}_API_KEY 설정이 필요합니다.")
        for setting in ("TIMELY_CLAUDE_MODEL", "TIMELY_GEMINI_MODEL", "TIMELY_SOLAR_MODEL"):
            if not isinstance(getattr(self, setting.lower()), str):
                raise ValueError(f"{setting} must be a string.")

    @property
    def planner_provider(self) -> str:
        return self.planner_provider_id or self.provider_id

    @property
    def reviewer_provider(self) -> str:
        return self.reviewer_provider_id or self.provider_id

    @property
    def required_provider_ids(self) -> tuple[str, ...]:
        """Resolve overrides first; unused global providers need no credentials."""
        return tuple(dict.fromkeys((self.planner_provider, self.reviewer_provider)))

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        env_file: str | Path | None = None,
        require_provider_keys: bool = True,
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
        limits: dict[str, int] = {}
        for setting in _OUTPUT_LIMIT_SETTINGS:
            try:
                limits[setting] = int(values.get(setting, "2048"))
            except (TypeError, ValueError):
                raise ValueError(f"{setting} must be an integer from 1 to 65536.") from None
        try:
            api_port = int(values.get("STUDIO_API_PORT", "8000"))
        except (TypeError, ValueError):
            raise ValueError("STUDIO_API_PORT must be an integer from 1 to 65535.") from None
        timeouts: dict[str, float] = {}
        for prefix in ("GEMINI", "GROQ", "TIMELY"):
            try:
                timeouts[prefix] = float(values.get(f"{prefix}_TIMEOUT_SECONDS", "120" if prefix == "TIMELY" else "30"))
            except (TypeError, ValueError):
                raise ValueError(
                    f"{prefix}_TIMEOUT_SECONDS must be a finite positive number."
                ) from None
        return cls(
            provider_id=values.get("STUDIO_PROVIDER", "mock"),
            timely_api_key=values.get("TIMELY_API_KEY", ""),
            timely_model=values.get("TIMELY_MODEL", ""),
            timely_timeout_seconds=timeouts["TIMELY"],
            timely_claude_model=values.get("TIMELY_CLAUDE_MODEL", ""),
            timely_claude_max_tokens=limits["TIMELY_CLAUDE_MAX_TOKENS"],
            timely_gemini_model=values.get("TIMELY_GEMINI_MODEL", ""),
            timely_gemini_max_output_tokens=limits["TIMELY_GEMINI_MAX_OUTPUT_TOKENS"],
            timely_solar_model=values.get("TIMELY_SOLAR_MODEL", ""),
            timely_solar_max_tokens=limits["TIMELY_SOLAR_MAX_TOKENS"],
            chatgpt_model=values.get("CHATGPT_MODEL") or None,
            planner_model_name=values.get("STUDIO_PLANNER_MODEL") or None,
            reviewer_model_name=values.get("STUDIO_REVIEWER_MODEL") or None,
            max_history_messages=max_history_messages,
            gemini_api_key=values.get("GEMINI_API_KEY", ""),
            gemini_model=values.get("GEMINI_MODEL", "gemini-3.1-flash-lite"),
            gemini_timeout_seconds=timeouts["GEMINI"],
            planner_provider_id=values.get("STUDIO_PLANNER_PROVIDER"),
            reviewer_provider_id=values.get("STUDIO_REVIEWER_PROVIDER"),
            groq_api_key=values.get("GROQ_API_KEY", ""),
            groq_model=values.get("GROQ_MODEL", "openai/gpt-oss-120b"),
            groq_timeout_seconds=timeouts["GROQ"],
            gemini_max_output_tokens=limits["GEMINI_MAX_OUTPUT_TOKENS"],
            groq_max_completion_tokens=limits["GROQ_MAX_COMPLETION_TOKENS"],
            storage_id=values.get("STUDIO_STORAGE", "memory"),
            api_port=api_port,
            require_provider_keys=require_provider_keys,
        )
