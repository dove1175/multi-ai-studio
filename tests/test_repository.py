import unittest
from dataclasses import FrozenInstanceError

from multi_ai_studio.domain.exceptions import (
    ConversationConflictError,
    ConversationNotFoundError,
)
from multi_ai_studio.domain.models import Message, Role
from multi_ai_studio.repositories.memory import InMemoryConversationRepository


class InMemoryConversationRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repository = InMemoryConversationRepository()

    def test_conversations_have_independent_histories(self) -> None:
        first = self.repository.create()
        second = self.repository.create()
        self.assertNotEqual(first.conversation_id, second.conversation_id)
        messages = (Message(role=Role.USER, content="private to the first"),)
        self.repository.append_messages(
            first.conversation_id, messages, expected_version=first.version
        )
        self.assertEqual(self.repository.get(first.conversation_id).messages, messages)
        self.assertEqual(self.repository.get(second.conversation_id).messages, ())

    def test_append_returns_new_snapshot_and_preserves_order(self) -> None:
        before = self.repository.create()
        user = Message(role=Role.USER, content="question")
        assistant = Message(
            role=Role.ASSISTANT, content="answer", agent_id="planner"
        )
        after = self.repository.append_messages(
            before.conversation_id,
            (user, assistant),
            expected_version=before.version,
        )
        self.assertEqual(before.messages, ())
        self.assertEqual(before.version, 0)
        self.assertEqual(after.messages, (user, assistant))
        self.assertEqual(after.version, 1)

    def test_returned_history_and_messages_are_immutable(self) -> None:
        conversation = self.repository.create()
        saved = self.repository.append_messages(
            conversation.conversation_id,
            (Message(role=Role.USER, content="original"),),
            expected_version=conversation.version,
        )
        with self.assertRaises(FrozenInstanceError):
            saved.messages = ()
        with self.assertRaises(FrozenInstanceError):
            saved.messages[0].content = "tampered"
        self.assertEqual(
            self.repository.get(conversation.conversation_id).messages[0].content,
            "original",
        )

    def test_stale_writer_is_rejected_without_losing_saved_history(self) -> None:
        before = self.repository.create()
        first_message = Message(role=Role.USER, content="winner")
        self.repository.append_messages(
            before.conversation_id, (first_message,), expected_version=0
        )
        with self.assertRaises(ConversationConflictError):
            self.repository.append_messages(
                before.conversation_id,
                (Message(role=Role.USER, content="stale writer"),),
                expected_version=0,
            )
        self.assertEqual(
            self.repository.get(before.conversation_id).messages, (first_message,)
        )

    def test_unknown_conversation_is_never_created_implicitly(self) -> None:
        with self.assertRaises(ConversationNotFoundError):
            self.repository.get("missing")
        with self.assertRaises(ConversationNotFoundError):
            self.repository.append_messages(
                "missing",
                (Message(role=Role.USER, content="question"),),
                expected_version=0,
            )


if __name__ == "__main__":
    unittest.main()
