import unittest

from multi_ai_studio.domain.exceptions import (
    DuplicateProviderError,
    ProviderNotAllowedError,
    ProviderNotFoundError,
)
from multi_ai_studio.domain.models import (
    AgentConfig,
    GenerationRequest,
    Message,
    ProviderCost,
    Role,
)
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.providers.registry import ProviderRegistry

from tests.fakes import RecordingProvider


class ProviderRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = ProviderRegistry()

    def test_explicitly_free_provider_can_be_registered(self) -> None:
        provider = RecordingProvider()
        self.registry.register(provider)
        self.assertIs(self.registry.get("recording"), provider)

    def test_paid_and_unknown_providers_are_rejected(self) -> None:
        for cost in (ProviderCost.PAID, ProviderCost.UNKNOWN):
            with self.subTest(cost=cost):
                with self.assertRaises(ProviderNotAllowedError):
                    self.registry.register(RecordingProvider(cost=cost))
                with self.assertRaises(ProviderNotFoundError):
                    self.registry.get("recording")

    def test_duplicate_registration_preserves_original_provider(self) -> None:
        original = RecordingProvider()
        self.registry.register(original)
        with self.assertRaises(DuplicateProviderError):
            self.registry.register(RecordingProvider())
        self.assertIs(self.registry.get("recording"), original)

    def test_unknown_provider_is_not_replaced_by_a_fallback(self) -> None:
        self.registry.register(MockProvider())
        with self.assertRaises(ProviderNotFoundError):
            self.registry.get("missing")


class MockProviderTests(unittest.TestCase):
    def test_response_is_deterministic_and_uses_current_context(self) -> None:
        provider = MockProvider()
        request = GenerationRequest(
            agent=AgentConfig("reviewer", "Review the plan."),
            messages=(
                Message(role=Role.SYSTEM, content="Review the plan."),
                Message(role=Role.USER, content="old user message"),
                Message(
                    role=Role.ASSISTANT,
                    content="initial plan",
                    agent_id="planner",
                ),
                Message(role=Role.USER, content="latest user message"),
            ),
        )
        first = provider.generate(request)
        second = provider.generate(request)
        self.assertEqual(first, second)
        self.assertEqual(first.provider_id, "mock")
        self.assertEqual(provider.metadata.cost, ProviderCost.FREE)
        self.assertIn("reviewer", first.content)
        self.assertIn("planner", first.content)
        self.assertIn("latest user message", first.content)


if __name__ == "__main__":
    unittest.main()
