"""Composition root; future HTTP adapters can reuse this service factory."""

from multi_ai_studio.config import Settings
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.services.conversation import ConversationService


def build_service(settings: Settings | None = None) -> ConversationService:
    settings = settings if settings is not None else Settings.from_env()
    registry = ProviderRegistry()
    registry.register(MockProvider())
    if settings.provider_id == "gemini":
        registry.register(
            GeminiProvider(
                api_key=settings.gemini_api_key,
                model=settings.gemini_model,
                timeout_seconds=settings.gemini_timeout_seconds,
            )
        )
    registry.get(settings.provider_id)
    return ConversationService(
        repository=InMemoryConversationRepository(),
        registry=registry,
        max_history_messages=settings.max_history_messages,
    )
