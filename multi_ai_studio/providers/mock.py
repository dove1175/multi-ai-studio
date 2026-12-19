"""Deterministic provider that performs no network or filesystem I/O."""

from multi_ai_studio.domain.models import (
    GenerationRequest,
    GenerationResult,
    ProviderCost,
    ProviderMetadata,
    Role,
)


class MockProvider:
    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata(provider_id="mock", cost=ProviderCost.FREE, model_name="mock-v1")

    def generate(self, request: GenerationRequest) -> GenerationResult:
        latest_user = next(
            (message for message in reversed(request.messages) if message.role is Role.USER),
            None,
        )
        if latest_user is None:
            raise ValueError("MockProvider requires a user message.")
        previous_agents = [
            message.agent_id or "assistant"
            for message in request.messages
            if message.role is Role.ASSISTANT
        ]
        content = (
            f"[Mock:{request.agent.agent_id}] "
            f"user={latest_user.content[:160]} | "
            f"previous_agents={','.join(previous_agents) or 'none'} | "
            f"context_messages={len(request.messages)}"
        )
        return GenerationResult(
            content=content, provider_id=self.metadata.provider_id,
            model_name=self.metadata.model_name, finish_reason="stop"
        )
