"""Deterministic provider that performs no network or filesystem I/O."""

import json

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
        if request.agent.agent_id == "sagwan" and request.agent.office_name:
            last_question = max(index for index, message in enumerate(request.messages) if message.role is Role.USER)
            reports = [message for message in request.messages[last_question + 1:] if message.role is Role.ASSISTANT]
            content = json.dumps({
                "summary": "[Mock 사관] " + latest_user.content[:160] + " — " + (
                    ", ".join(message.office_name or message.agent_id or "신하" for message in reports) + " 보고 기록"
                    if reports else "신하 보고 없음"),
                "unresolved_issues": [], "follow_up_tasks": [],
            }, ensure_ascii=False)
        return GenerationResult(
            content=content, provider_id=self.metadata.provider_id,
            model_name=self.metadata.model_name, finish_reason="stop"
        )
