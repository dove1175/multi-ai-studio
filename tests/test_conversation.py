import unittest

from multi_ai_studio.domain.exceptions import ProviderResponseError
from multi_ai_studio.domain.models import AgentConfig, Role
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.services.conversation import ConversationService

from tests.fakes import RecordingProvider


class ConversationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repository = InMemoryConversationRepository()
        self.registry = ProviderRegistry()
        self.provider = RecordingProvider()
        self.registry.register(self.provider)
        self.service = ConversationService(self.repository, self.registry)
        self.agents = (
            AgentConfig("planner", "Make a plan.", "recording"),
            AgentConfig("reviewer", "Review the plan.", "recording"),
        )
        self.conversation = self.service.start_conversation()

    def run_turn(self, content: str = "design a cloud platform"):
        return self.service.run_turn(
            self.conversation.conversation_id, content, self.agents
        )

    def test_agents_run_in_order_and_receive_previous_agent_response(self) -> None:
        result = self.run_turn()
        self.assertEqual(
            [request.agent.agent_id for request in self.provider.requests],
            ["planner", "reviewer"],
        )
        first, second = self.provider.requests
        self.assertEqual([message.role for message in first.messages], [Role.SYSTEM, Role.USER])
        self.assertEqual(
            [message.role for message in second.messages],
            [Role.SYSTEM, Role.USER, Role.ASSISTANT],
        )
        self.assertEqual(second.messages[-1].agent_id, "planner")
        self.assertEqual(second.messages[-1].content, "response from planner")
        self.assertEqual([message.agent_id for message in result.messages], ["planner", "reviewer"])
        self.assertEqual(result.conversation_id, self.conversation.conversation_id)
        self.assertEqual(result.version, 1)

    def test_each_agent_receives_only_its_own_system_instruction(self) -> None:
        self.run_turn()
        for request, agent in zip(self.provider.requests, self.agents):
            with self.subTest(agent=agent.agent_id):
                instructions = [m for m in request.messages if m.role == Role.SYSTEM]
                self.assertEqual(len(instructions), 1)
                self.assertEqual(instructions[0].content, agent.system_prompt)
        saved = self.service.get_conversation(self.conversation.conversation_id)
        self.assertFalse(any(m.role == Role.SYSTEM for m in saved.messages))

    def test_follow_up_turn_receives_saved_history_in_order(self) -> None:
        self.run_turn("first question")
        self.run_turn("follow-up question")
        second_turn_first_request = self.provider.requests[2]
        self.assertEqual(
            [message.content for message in second_turn_first_request.messages[1:]],
            [
                "first question",
                "response from planner",
                "response from reviewer",
                "follow-up question",
            ],
        )
        saved = self.service.get_conversation(self.conversation.conversation_id)
        self.assertEqual(len(saved.messages), 6)
        self.assertEqual(saved.version, 2)

    def test_other_conversation_does_not_leak_into_provider_context(self) -> None:
        self.run_turn("first conversation secret")
        other = self.service.start_conversation()
        self.service.run_turn(other.conversation_id, "separate question", self.agents)
        request = self.provider.requests[2]
        self.assertEqual(len(request.messages), 2)
        self.assertEqual(request.messages[-1].content, "separate question")

    def test_history_window_preserves_all_current_turn_messages(self) -> None:
        self.service = ConversationService(
            self.repository, self.registry, max_history_messages=1
        )
        self.run_turn("old question")
        self.run_turn("current question")
        first, second = self.provider.requests[2:]
        self.assertEqual(
            [message.content for message in first.messages[1:]],
            ["response from reviewer", "current question"],
        )
        self.assertEqual(
            [message.content for message in second.messages[1:]],
            ["response from reviewer", "current question", "response from planner"],
        )
        self.assertEqual(
            len(self.service.get_conversation(self.conversation.conversation_id).messages),
            6,
        )

    def test_provider_failure_rolls_back_entire_turn_and_keeps_previous_history(self) -> None:
        self.run_turn("saved question")
        before = self.service.get_conversation(self.conversation.conversation_id)
        self.provider.fail_on_call = 4
        with self.assertRaises(ProviderResponseError):
            self.run_turn("failed question")
        after = self.service.get_conversation(self.conversation.conversation_id)
        self.assertEqual(after, before)
        self.assertEqual(len(self.provider.requests), 4)

    def test_mismatched_provider_result_is_rejected_without_saving(self) -> None:
        self.provider.response_provider_id = "unexpected-provider"
        with self.assertRaises(ProviderResponseError):
            self.run_turn()
        self.assertEqual(
            self.service.get_conversation(self.conversation.conversation_id).messages,
            (),
        )

    def test_invalid_inputs_are_rejected_before_calling_provider(self) -> None:
        cases = (
            ("   ", self.agents),
            ("question", ()),
            ("question", (self.agents[0], self.agents[0])),
        )
        for content, agents in cases:
            with self.subTest(content=content, agent_count=len(agents)):
                with self.assertRaises(ValueError):
                    self.service.run_turn(
                        self.conversation.conversation_id, content, agents
                    )
        self.assertEqual(self.provider.requests, [])
        self.assertEqual(
            self.service.get_conversation(self.conversation.conversation_id).messages,
            (),
        )


if __name__ == "__main__":
    unittest.main()
