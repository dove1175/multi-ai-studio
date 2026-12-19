"""Environment configuration without reading secrets at import time."""

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    provider_id: str = "mock"
    max_history_messages: int = 50

    def __post_init__(self) -> None:
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("STUDIO_PROVIDER must not be empty.")
        if type(self.max_history_messages) is not int or self.max_history_messages <= 0:
            raise ValueError("STUDIO_MAX_HISTORY_MESSAGES must be a positive integer.")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        values = os.environ if environ is None else environ
        try:
            max_history_messages = int(values.get("STUDIO_MAX_HISTORY_MESSAGES", "50"))
        except (TypeError, ValueError):
            raise ValueError("STUDIO_MAX_HISTORY_MESSAGES must be a positive integer.") from None
        return cls(
            provider_id=values.get("STUDIO_PROVIDER", "mock"),
            max_history_messages=max_history_messages,
        )
