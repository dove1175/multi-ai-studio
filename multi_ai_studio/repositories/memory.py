"""Process-local storage with immutable snapshots and optimistic concurrency."""

from dataclasses import replace
from threading import RLock
from multi_ai_studio.domain.annals import Annal, initial_title, record_meeting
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
        self._annals: dict[str, tuple[Annal, ...]] = {}
        self._usage_calls = {}
        self._usage_blocks = {}

    def record_usage(self, call):
        if call.provider_id != "mock":
            with self._lock:
                self._usage_calls[call.call_id] = call

    def list_usage(self):
        with self._lock:
            return tuple(self._usage_calls.values())

    def get_usage_block(self, scope):
        with self._lock:
            return self._usage_blocks.get(scope)

    def set_usage_block(self, scope, block):
        with self._lock:
            if block is None:
                self._usage_blocks.pop(scope, None)
            else:
                self._usage_blocks[scope] = dict(block)

    def rename(self, conversation_id: str, title: str) -> Conversation:
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            raise ValueError("Invalid conversation title.")
        with self._lock:
            updated = replace(self.get(conversation_id), title=title.strip())
            self._conversations[conversation_id] = updated
            return updated

    def delete(self, conversation_id: str) -> None:
        with self._lock:
            self.get(conversation_id)
            for key,row in list(getattr(self,'_workflows',{}).items()):
                if row['conversation_id']==conversation_id:
                    self._workflows.pop(key,None);self._workflow_calls.pop(key,None)
            self._annals.pop(conversation_id, None)
            self._courts.pop(conversation_id, None)
            del self._conversations[conversation_id]

    def list_annals(self, conversation_id: str) -> tuple[Annal, ...]:
        with self._lock:
            self.get(conversation_id)
            return tuple(sorted(self._annals.get(conversation_id, ()), key=lambda item:(-item.created_at.timestamp(),item.annal_id)))

    def decide_annal(self, conversation_id: str, annal_id: str, decision: str) -> Annal:
        with self._lock:
            records = self.list_annals(conversation_id)
            for item in records:
                if item.annal_id == annal_id:
                    updated = replace(item, king_decision=decision)
                    self._annals[conversation_id] = tuple(updated if a == item else a for a in records)
                    return updated
            raise ConversationNotFoundError("Annal does not exist.")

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
                ConversationSummary(item.conversation_id, item.version, item.created_at, len(item.messages), item.title)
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
                title=current.title or initial_title(current.messages + messages),
            )
            annal = record_meeting(conversation_id, updated.version, messages)
            if annal is not None:
                self._annals[conversation_id] = (annal,) + self._annals.get(conversation_id, ())
            self._conversations[conversation_id] = updated
            return updated
