"""Sequential agent execution with shared context and atomic turn storage."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from time import perf_counter
from multi_ai_studio.domain.usage import UsageCall, account_scope, error_kind

from multi_ai_studio.domain.exceptions import ConversationConflictError, ProviderResponseError
from multi_ai_studio.services.execution import ExecutionEvent
from multi_ai_studio.domain.models import (
    AgentConfig,
    Conversation,
    GenerationRequest,
    GenerationResult,
    Message,
    Role,
    TurnResult,
)
from multi_ai_studio.domain.ports import ConversationRepository
from multi_ai_studio.providers.registry import ProviderRegistry


class ConversationService:
    def __init__(
        self,
        repository: ConversationRepository,
        registry: ProviderRegistry,
        *,
        max_history_messages: int = 50,
        metrics=None,
    ) -> None:
        if type(max_history_messages) is not int or max_history_messages <= 0:
            raise ValueError("max_history_messages must be a positive integer.")
        self._repository = repository
        self._registry = registry
        self._max_history_messages = max_history_messages
        self.usage_account_id = None
        self._metrics = metrics

    def start_conversation(self) -> Conversation:
        return self._repository.create()

    def get_conversation(self, conversation_id: str) -> Conversation:
        return self._repository.get(conversation_id)

    def run_turn(
        self,
        conversation_id: str,
        user_input: str,
        agents: Sequence[AgentConfig],
        *,
        on_event: Callable[[ExecutionEvent], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
        contexts: dict[str, tuple[Message, ...]] | None = None,
        transform: Callable[[Message], Message] | None = None,
        on_generation: Callable[[dict], None] | None = None,
    ) -> TurnResult:
        user_message = Message(role=Role.USER, content=user_input)
        agents = tuple(agents)
        if not agents:
            raise ValueError("At least one agent is required.")
        if len({agent.agent_id for agent in agents}) != len(agents):
            raise ValueError("Agent IDs must be unique within a turn.")
        if contexts is not None and set(contexts) != {agent.agent_id for agent in agents}:
            raise ValueError("Independent contexts must match the selected agents.")
        # Resolve all providers before invoking any adapter.
        providers = tuple(self._registry.get(agent.provider_id) for agent in agents)
        conversation = self._repository.get(conversation_id)
        history = conversation.messages[-self._max_history_messages :]
        pending: list[Message] = [user_message]

        def check_cancelled():
            if cancelled is not None and cancelled():
                raise ConversationConflictError("Meeting connection closed; inspect history.")

        def notify(phase, agent, limited=False):
            if on_event is not None:
                on_event(ExecutionEvent(phase, agent.agent_id, limited))

        for agent, provider in zip(agents, providers, strict=True):
            check_cancelled()
            scope = account_scope(agent.provider_id, self.usage_account_id)
            if agent.provider_id != "mock" and self._repository.get_usage_block(scope):
                raise ConversationConflictError("한도 회복 확인 전까지 해당 계정의 신하는 퇴청 상태입니다.")
            notify("agent_started", agent)
            # Recheck the allowed free/subscription route immediately before each invocation.
            self._registry.get(agent.provider_id)
            request = GenerationRequest(
                agent=agent,
                messages=(Message(role=Role.SYSTEM, content=agent.system_prompt),)
                + (history + tuple(pending) if contexts is None else contexts[agent.agent_id]),
            )
            notify("agent_generating", agent)
            call = UsageCall(conversation_id, agent.agent_id, agent.provider_id,
                             agent.model_name or provider.metadata.model_name or "unknown", scope)
            self._repository.record_usage(call)
            try:
                generation_started, generation_success = perf_counter(), False
                response = None
                try:
                    response = provider.generate(request)
                    if not isinstance(response, GenerationResult):
                        raise ValueError("Provider must return a GenerationResult.")
                    if response.provider_id != agent.provider_id:
                        raise ValueError("Response provider ID does not match the request.")
                    generation_success = True
                finally:
                    elapsed = perf_counter() - generation_started
                    if self._metrics is not None:
                        self._metrics.provider_finished(agent.provider_id, generation_success, elapsed)
                    if on_generation is not None:
                        on_generation({"call_id":call.call_id,"agent_id":agent.agent_id,
                            "provider_id":agent.provider_id,"model_name":getattr(response,"model_name",None) or call.model_name,
                            "elapsed_ms":elapsed*1000,"outcome":"provider_completed" if generation_success else "provider_failed",
                            "prompt_tokens":getattr(response,"prompt_tokens",None),
                            "completion_tokens":getattr(response,"completion_tokens",None),
                            "reasoning_tokens":getattr(response,"reasoning_tokens",None)})
                self._repository.record_usage(replace(call, outcome="completed",
                    model_name=response.model_name or call.model_name,
                    prompt_tokens=response.prompt_tokens, completion_tokens=response.completion_tokens,
                    reasoning_tokens=response.reasoning_tokens))
                pending.append(
                    Message(
                        role=Role.ASSISTANT,
                        content=response.content,
                        agent_id=agent.agent_id,
                        office_name=agent.office_name,
                        provider_id=response.provider_id,
                        model_name=response.model_name or provider.metadata.model_name,
                        finish_reason=response.finish_reason,
                        output_token_limit=response.output_token_limit,
                        completion_tokens=response.completion_tokens,
                        reasoning_tokens=response.reasoning_tokens,
                        prompt_tokens=response.prompt_tokens,
                    )
                )
                if transform is not None:
                    pending[-1] = transform(pending[-1])
            except ProviderResponseError as error:
                kind = error_kind(error)
                limited = kind == "quota_exhausted"
                self._repository.record_usage(replace(call, outcome=kind,
                    prompt_tokens=getattr(error, "prompt_tokens", None),
                    completion_tokens=getattr(error, "completion_tokens", None),
                    reasoning_tokens=getattr(error, "reasoning_tokens", None)))
                if limited and agent.provider_id != "mock":
                    reset = getattr(error, "reset_at", None)
                    self._repository.set_usage_block(scope, {"reason":"quota_exhausted",
                        "departed_at":datetime.now(UTC).isoformat(),
                        "reset_at":reset.isoformat() if isinstance(reset, datetime) and reset.tzinfo else None})
                notify("agent_failed", agent, limited)
                # Adapters expose only sanitized application errors, retaining their type.
                raise
            except Exception:
                self._repository.record_usage(replace(call, outcome="error"))
                notify("agent_failed", agent)
                # Do not expose credentials, raw request data, or vendor errors.
                # No message is persisted until every agent has succeeded.
                raise ProviderResponseError(
                    f"Agent '{agent.agent_id}' could not produce a valid response."
                ) from None

            notify("agent_completed", agent)
        check_cancelled()
        saved = self._repository.append_messages(
            conversation_id,
            tuple(pending),
            expected_version=conversation.version,
        )
        return TurnResult(
            conversation_id=saved.conversation_id,
            messages=tuple(pending[1:]),
            version=saved.version,
        )
