"""Allow free providers and the explicit ChatGPT subscription route; reject paid APIs."""

from multi_ai_studio.domain.exceptions import (
    DuplicateProviderError,
    ProviderNotAllowedError,
    ProviderNotFoundError,
)
from multi_ai_studio.domain.models import ProviderCost
from multi_ai_studio.domain.ports import AIProvider


def _allowed(metadata) -> bool:
    return metadata.cost is ProviderCost.FREE or (
        metadata.provider_id == "chatgpt" and metadata.cost is ProviderCost.CHATGPT_PLAN
    )


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, AIProvider] = {}

    def register(self, provider: AIProvider) -> None:
        metadata = provider.metadata
        if not _allowed(metadata):
            raise ProviderNotAllowedError("Only free providers or the ChatGPT plan route are allowed.")
        if metadata.provider_id in self._providers:
            raise DuplicateProviderError(f"Provider already registered: {metadata.provider_id}")
        self._providers[metadata.provider_id] = provider

    def get(self, provider_id: str) -> AIProvider:
        try:
            provider = self._providers[provider_id]
        except KeyError:
            raise ProviderNotFoundError(f"Provider not registered: {provider_id}") from None
        metadata = provider.metadata
        if not _allowed(metadata) or metadata.provider_id != provider_id:
            raise ProviderNotAllowedError("Provider metadata changed; execution refused.")
        return provider
