"""Process-local storage with immutable snapshots and optimistic concurrency."""

from dataclasses import replace
from threading import RLock
from multi_ai_studio.domain.court import CourtConfig, default_court

from multi_ai_studio.domain.exceptions import (
    ConversationConflictError,
    ConversationNotFoundError,
)
from multi_ai_studio.domain.models import Conversation, ConversationSummary, Message


class InMemoryConversationRepository:
    def __init__(self) -> None:
        self._conversations: dict[str, Conversation] = {}
        self._lock = RLock()
        self._courts: dict[str, CourtConfig] = {}

    def get_court(self, conversation_id: str) -> CourtConfig:
        with self._lock:
            self.get(conversation_id)
            return self._courts.get(conversation_id, default_court())

    def save_court(self, conversation_id: str, config: CourtConfig) -> CourtConfig:
        with self._lock:
            current = self.get_court(conversation_id)
            if current.version != config.version:
                raise ConversationConflictError("Court configuration changed; reload before retrying.")
            saved = replace(config, version=current.version + 1)
            self._courts[conversation_id] = saved
            return saved

    def check_connection(self) -> None:
        return None

    def list_conversations(
        self, *, limit: int = 20, offset: int = 0,
    ) -> tuple[ConversationSummary, ...]:
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid conversation pagination.")
        with self._lock:
            conversations = sorted(
                self._conversations.values(),
                key=lambda item: (-item.created_at.timestamp(), item.conversation_id),
            )[offset:offset + limit]
            return tuple(
                ConversationSummary(item.conversation_id, item.version, item.created_at, len(item.messages))
                for item in conversations
            )

    def create(self) -> Conversation:
        conversation = Conversation()
        with self._lock:
            self._conversations[conversation.conversation_id] = conversation
        return conversation

    def get(self, conversation_id: str) -> Conversation:
        with self._lock:
            try:
                return self._conversations[conversation_id]
            except KeyError:
                raise ConversationNotFoundError("Conversation does not exist.") from None

    def append_messages(
        self,
        conversation_id: str,
        messages: tuple[Message, ...],
        *,
        expected_version: int,
    ) -> Conversation:
        messages = tuple(messages)
        if not messages:
            raise ValueError("messages must not be empty.")
        with self._lock:
            current = self.get(conversation_id)
            if current.version != expected_version:
                raise ConversationConflictError("Conversation changed; reload before retrying.")
            incoming_ids = {message.message_id for message in messages}
            existing_ids = {message.message_id for message in current.messages}
            if len(incoming_ids) != len(messages) or incoming_ids & existing_ids:
                raise ValueError("Message IDs must be unique within a conversation.")
            updated = replace(
                current,
                messages=current.messages + messages,
                version=current.version + 1,
            )
            self._conversations[conversation_id] = updated
            return updated
