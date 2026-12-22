"""Composition root; future HTTP adapters can reuse these factories."""

from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.domain.ports import ConversationRepository
from multi_ai_studio.domain.exceptions import ProviderNotFoundError
from multi_ai_studio.domain.models import AgentConfig
from multi_ai_studio.providers.gemini import GeminiProvider
from multi_ai_studio.providers.chatgpt import ChatGPTProvider
from multi_ai_studio.chatgpt.config import ChatGPTConfig
from multi_ai_studio.chatgpt.service import ChatGPTSessions
from multi_ai_studio.providers.groq import GroqProvider
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.providers.timely import TimelyProvider
from multi_ai_studio.providers.timely_claude import TimelyClaudeProvider
from multi_ai_studio.providers.timely_gemini import TimelyGeminiProvider
from multi_ai_studio.providers.timely_solar import TimelySolarProvider
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.services.conversation import ConversationService


def build_agents(settings: Settings) -> tuple[AgentConfig, ...]:
    def model(provider: str, override: str | None) -> str | None:
        if provider == "chatgpt":
            return override or settings.chatgpt_model
        if provider == "timely":
            return override or settings.timely_model or None
        if provider == "timely_claude":
            return override or settings.timely_claude_model or None
        if provider == "timely_gemini":
            return override or settings.timely_gemini_model or None
        if provider == "timely_solar":
            return override or settings.timely_solar_model or None
        return None

    return (
        AgentConfig(
            "planner",
            "사용자 요구사항에 맞는 실행 계획을 제안하세요.",
            settings.planner_provider,
            model(settings.planner_provider, settings.planner_model_name),
        ),
        AgentConfig(
            "reviewer",
            "앞선 AI의 답변을 검토하고 개선점을 제안하세요.",
            settings.reviewer_provider,
            model(settings.reviewer_provider, settings.reviewer_model_name),
        ),
    )


def build_repository(settings: Settings, *, pool_size: int = 0) -> ConversationRepository:
    if settings.storage_id == "memory":
        return InMemoryConversationRepository()
    repository = PostgresConversationRepository(PostgresSettings.from_env(), pool_size=pool_size)
    try:
        repository.initialize_schema()
    except BaseException:
        repository.close()
        raise
    return repository


def build_service(
    settings: Settings | None = None, *, repository: ConversationRepository | None = None,
    chatgpt_sessions: ChatGPTSessions | None = None,
    provider_ids: tuple[str, ...] | None = None,
    metrics=None,
) -> ConversationService:
    settings = settings if settings is not None else Settings.from_env()
    registry = ProviderRegistry()
    registry.register(MockProvider())
    required_provider_ids = settings.required_provider_ids if provider_ids is None else provider_ids
    # Validate every selection before creating any external adapter.
    if any(
        provider_id not in ("mock", "gemini", "groq", "chatgpt", "timely", "timely_claude", "timely_gemini", "timely_solar")
        for provider_id in required_provider_ids
    ):
        raise ProviderNotFoundError("설정된 Provider가 등록되어 있지 않습니다.")
    for provider_id in required_provider_ids:
        if provider_id == "gemini":
            registry.register(
                GeminiProvider(
                    api_key=settings.gemini_api_key,
                    model=settings.gemini_model,
                    timeout_seconds=settings.gemini_timeout_seconds,
                    max_output_tokens=settings.gemini_max_output_tokens,
                )
            )
        elif provider_id == "groq":
            registry.register(
                GroqProvider(
                    api_key=settings.groq_api_key,
                    model=settings.groq_model,
                    timeout_seconds=settings.groq_timeout_seconds,
                    max_completion_tokens=settings.groq_max_completion_tokens,
                )
            )
        elif provider_id == "timely":
            registry.register(TimelyProvider(settings.timely_api_key, settings.timely_model,
                                            timeout_seconds=settings.timely_timeout_seconds))
        elif provider_id == "timely_claude":
            registry.register(TimelyClaudeProvider(
                settings.timely_api_key, settings.timely_claude_model,
                timeout_seconds=settings.timely_timeout_seconds,
                max_tokens=settings.timely_claude_max_tokens,
            ))
        elif provider_id == "timely_gemini":
            registry.register(TimelyGeminiProvider(
                settings.timely_api_key, settings.timely_gemini_model,
                timeout_seconds=settings.timely_timeout_seconds,
                max_output_tokens=settings.timely_gemini_max_output_tokens,
            ))
        elif provider_id == "timely_solar":
            registry.register(TimelySolarProvider(
                settings.timely_api_key, settings.timely_solar_model,
                timeout_seconds=settings.timely_timeout_seconds,
                max_tokens=settings.timely_solar_max_tokens,
            ))
        elif provider_id == "chatgpt":
            sessions = chatgpt_sessions or ChatGPTSessions(ChatGPTConfig.from_env(api_port=settings.api_port))
            registry.register(ChatGPTProvider(sessions, model=settings.chatgpt_model,
                                             account_id=settings.chatgpt_account_id))
        registry.get(provider_id)
    service = ConversationService(
        repository=repository if repository is not None else build_repository(settings),
        registry=registry,
        max_history_messages=settings.max_history_messages,
        metrics=metrics,
    )
    service.usage_account_id = settings.chatgpt_account_id
    return service
