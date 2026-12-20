"""Sequential agent execution with shared context and atomic turn storage."""

from collections.abc import Sequence

from multi_ai_studio.domain.exceptions import ProviderResponseError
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
    ) -> None:
        if type(max_history_messages) is not int or max_history_messages <= 0:
            raise ValueError("max_history_messages must be a positive integer.")
        self._repository = repository
        self._registry = registry
        self._max_history_messages = max_history_messages

    def start_conversation(self) -> Conversation:
        return self._repository.create()

    def get_conversation(self, conversation_id: str) -> Conversation:
        return self._repository.get(conversation_id)

    def run_turn(
        self,
        conversation_id: str,
        user_input: str,
        agents: Sequence[AgentConfig],
    ) -> TurnResult:
        user_message = Message(role=Role.USER, content=user_input)
        agents = tuple(agents)
        if not agents:
            raise ValueError("At least one agent is required.")
        if len({agent.agent_id for agent in agents}) != len(agents):
            raise ValueError("Agent IDs must be unique within a turn.")
        # Resolve all providers before invoking any adapter.
        providers = tuple(self._registry.get(agent.provider_id) for agent in agents)
        conversation = self._repository.get(conversation_id)
        history = conversation.messages[-self._max_history_messages :]
        pending: list[Message] = [user_message]

        for agent, provider in zip(agents, providers, strict=True):
            # Recheck the allowed free/subscription route immediately before each invocation.
            self._registry.get(agent.provider_id)
            request = GenerationRequest(
                agent=agent,
                messages=(Message(role=Role.SYSTEM, content=agent.system_prompt),)
                + history
                + tuple(pending),
            )
            try:
                response = provider.generate(request)
                if not isinstance(response, GenerationResult):
                    raise ValueError("Provider must return a GenerationResult.")
                if response.provider_id != agent.provider_id:
                    raise ValueError("Response provider ID does not match the request.")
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
            except ProviderResponseError:
                # Adapters expose only sanitized application errors, retaining their type.
                raise
            except Exception:
                # Do not expose credentials, raw request data, or vendor errors.
                # No message is persisted until every agent has succeeded.
                raise ProviderResponseError(
                    f"Agent '{agent.agent_id}' could not produce a valid response."
                ) from None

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
