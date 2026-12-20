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


def _validate_completion_info(
    finish_reason: str | None,
    output_token_limit: int | None,
    completion_tokens: int | None,
    reasoning_tokens: int | None,
    prompt_tokens: int | None = None,
) -> None:
    if finish_reason is not None:
        _require_text(finish_reason, "finish_reason")
    if output_token_limit is not None and (
        type(output_token_limit) is not int or output_token_limit <= 0
    ):
        raise ValueError("output_token_limit must be a positive integer.")
    for value in (completion_tokens, reasoning_tokens, prompt_tokens):
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("Token usage counts must be non-negative integers.")


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class ProviderCost(StrEnum):
    FREE = "free"
    CHATGPT_PLAN = "chatgpt_plan"
    SCHOOL_QUOTA = "school_quota"
    PAID = "paid"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ProviderMetadata:
    provider_id: str
    cost: ProviderCost = ProviderCost.UNKNOWN
    model_name: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.provider_id, "provider_id")
        if not isinstance(self.cost, ProviderCost):
            raise ValueError("cost must be a ProviderCost value.")
        if self.model_name is not None:
            _require_text(self.model_name, "model_name")


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str
    agent_id: str | None = None
    message_id: str = field(default_factory=_new_id)
    created_at: datetime = field(default_factory=_now)
    provider_id: str | None = None
    model_name: str | None = None
    finish_reason: str | None = None
    output_token_limit: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    prompt_tokens: int | None = None
    office_name: str | None = None

    @property
    def is_truncated(self) -> bool:
        return self.finish_reason in ("length", "MAX_TOKENS", "max_tokens")

    def __post_init__(self) -> None:
        _validate_completion_info(
            self.finish_reason, self.output_token_limit, self.completion_tokens,
            self.reasoning_tokens, self.prompt_tokens,
        )
        if not isinstance(self.role, Role):
            raise ValueError("role must be a Role value.")
        _require_text(self.content, "content")
        _require_text(self.message_id, "message_id")
        if self.agent_id is not None:
            _require_text(self.agent_id, "agent_id")
        if self.office_name is not None:
            _require_text(self.office_name, "office_name")
        if self.provider_id is not None:
            _require_text(self.provider_id, "provider_id")
        if self.model_name is not None:
            _require_text(self.model_name, "model_name")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware.")


@dataclass(frozen=True, slots=True)
class AgentConfig:
    agent_id: str
    system_prompt: str
    provider_id: str = "mock"
    model_name: str | None = None
    office_name: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.agent_id, "agent_id")
        _require_text(self.system_prompt, "system_prompt")
        _require_text(self.provider_id, "provider_id")
        if self.model_name is not None:
            _require_text(self.model_name, "model_name")
        if self.office_name is not None:
            _require_text(self.office_name, "office_name")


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
    model_name: str | None = None
    finish_reason: str | None = None
    output_token_limit: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    prompt_tokens: int | None = None

    @property
    def is_truncated(self) -> bool:
        return self.finish_reason in ("length", "MAX_TOKENS", "max_tokens")

    def __post_init__(self) -> None:
        _validate_completion_info(
            self.finish_reason, self.output_token_limit, self.completion_tokens,
            self.reasoning_tokens, self.prompt_tokens,
        )
        _require_text(self.content, "content")
        _require_text(self.provider_id, "provider_id")
        if self.model_name is not None:
            _require_text(self.model_name, "model_name")


@dataclass(frozen=True, slots=True)
class Conversation:
    conversation_id: str = field(default_factory=_new_id)
    messages: tuple[Message, ...] = ()
    version: int = 0
    created_at: datetime = field(default_factory=_now)
    title: str = ""

    def __post_init__(self) -> None:
        _require_text(self.conversation_id, "conversation_id")
        object.__setattr__(self, "messages", tuple(self.messages))
        if type(self.version) is not int or self.version < 0:
            raise ValueError("version must be a non-negative integer.")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware.")


@dataclass(frozen=True, slots=True)
class ConversationSummary:
    conversation_id: str
    version: int
    created_at: datetime
    message_count: int
    title: str = ""


@dataclass(frozen=True, slots=True)
class TurnResult:
    conversation_id: str
    messages: tuple[Message, ...]
    version: int
