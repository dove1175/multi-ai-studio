"""Small provider double used to observe orchestration behavior."""

from multi_ai_studio.domain.models import (
    GenerationRequest,
    GenerationResult,
    ProviderCost,
    ProviderMetadata,
)


class RecordingProvider:
    def __init__(
        self,
        provider_id: str = "recording",
        cost: ProviderCost = ProviderCost.FREE,
    ) -> None:
        self.metadata = ProviderMetadata(provider_id=provider_id, cost=cost)
        self.requests: list[GenerationRequest] = []
        self.fail_on_call: int | None = None
        self.response_provider_id: str | None = None

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.requests.append(request)
        if self.fail_on_call == len(self.requests):
            raise RuntimeError("simulated provider failure")
        return GenerationResult(
            content=f"response from {request.agent.agent_id}",
            provider_id=self.response_provider_id or self.metadata.provider_id,
        )
