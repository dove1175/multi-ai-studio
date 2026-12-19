"""Process-local storage with immutable snapshots and optimistic concurrency."""

from dataclasses import replace
from threading import RLock

from multi_ai_studio.domain.exceptions import (
    ConversationConflictError,
    ConversationNotFoundError,
)
from multi_ai_studio.domain.models import Conversation, Message


class InMemoryConversationRepository:
    def __init__(self) -> None:
        self._conversations: dict[str, Conversation] = {}
        self._lock = RLock()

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
