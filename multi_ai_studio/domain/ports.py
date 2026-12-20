"""Contracts for replacing AI and persistence without changing the service."""

from typing import Protocol
from multi_ai_studio.domain.annals import Annal
from multi_ai_studio.domain.court import CourtConfig

from multi_ai_studio.domain.models import (
    Conversation,
    ConversationSummary,
    GenerationRequest,
    GenerationResult,
    Message,
    ProviderMetadata,
)


class AIProvider(Protocol):
    @property
    def metadata(self) -> ProviderMetadata:
        """Return a stable provider ID and an explicit cost classification."""
        ...

    def generate(self, request: GenerationRequest) -> GenerationResult:
        """Generate one response; adapters own timeouts and quota handling."""
        ...


class ConversationRepository(Protocol):
    def record_usage(self, call) -> None:
        ...

    def list_usage(self) -> tuple:
        ...

    def get_usage_block(self, scope: str) -> dict | None:
        ...

    def set_usage_block(self, scope: str, block: dict | None) -> None:
        ...

    def rename(self, conversation_id: str, title: str) -> Conversation:
        ...

    def delete(self, conversation_id: str) -> None:
        ...

    def list_annals(self, conversation_id: str) -> tuple["Annal", ...]:
        ...

    def decide_annal(self, conversation_id: str, annal_id: str, decision: str) -> "Annal":
        ...

    def get_court(self, conversation_id: str) -> CourtConfig:
        ...

    def save_court(self, conversation_id: str, config: CourtConfig) -> CourtConfig:
        """Replace court configuration only if config.version matches storage."""
        ...

    def check_connection(self) -> None:
        ...

    def list_conversations(
        self, *, limit: int = 20, offset: int = 0,
    ) -> tuple[ConversationSummary, ...]:
        ...

    def create(self) -> Conversation:
        ...

    def get(self, conversation_id: str) -> Conversation:
        ...

    def append_messages(
        self,
        conversation_id: str,
        messages: tuple[Message, ...],
        *,
        expected_version: int,
    ) -> Conversation:
        """Atomically append all messages if the version still matches."""
        ...
