"""Immutable values shared by services and adapters."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


def _new_id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class ProviderCost(StrEnum):
    FREE = "free"
    PAID = "paid"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ProviderMetadata:
    provider_id: str
    cost: ProviderCost = ProviderCost.UNKNOWN

    def __post_init__(self) -> None:
        _require_text(self.provider_id, "provider_id")
        if not isinstance(self.cost, ProviderCost):
            raise ValueError("cost must be a ProviderCost value.")


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str
    agent_id: str | None = None
    message_id: str = field(default_factory=_new_id)
    created_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not isinstance(self.role, Role):
            raise ValueError("role must be a Role value.")
        _require_text(self.content, "content")
        _require_text(self.message_id, "message_id")
        if self.agent_id is not None:
            _require_text(self.agent_id, "agent_id")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware.")


@dataclass(frozen=True, slots=True)
class AgentConfig:
    agent_id: str
    system_prompt: str
    provider_id: str = "mock"

    def __post_init__(self) -> None:
        _require_text(self.agent_id, "agent_id")
        _require_text(self.system_prompt, "system_prompt")
        _require_text(self.provider_id, "provider_id")


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    agent: AgentConfig
    messages: tuple[Message, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "messages", tuple(self.messages))
        if not self.messages:
            raise ValueError("messages must not be empty.")


@dataclass(frozen=True, slots=True)
class GenerationResult:
    content: str
    provider_id: str

    def __post_init__(self) -> None:
        _require_text(self.content, "content")
        _require_text(self.provider_id, "provider_id")


@dataclass(frozen=True, slots=True)
class Conversation:
    conversation_id: str = field(default_factory=_new_id)
    messages: tuple[Message, ...] = ()
    version: int = 0
    created_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        _require_text(self.conversation_id, "conversation_id")
        object.__setattr__(self, "messages", tuple(self.messages))
        if type(self.version) is not int or self.version < 0:
            raise ValueError("version must be a non-negative integer.")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware.")


@dataclass(frozen=True, slots=True)
class TurnResult:
    conversation_id: str
    messages: tuple[Message, ...]
    version: int
