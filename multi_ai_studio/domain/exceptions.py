"""Errors that inbound adapters can translate into CLI or HTTP responses."""


class StudioError(Exception):
    """Base application error."""


class ProviderNotAllowedError(StudioError):
    """A provider is not explicitly classified as free."""


class ProviderNotFoundError(StudioError):
    """The requested provider has not been registered."""


class DuplicateProviderError(StudioError):
    """A provider ID is already registered."""


class ConversationNotFoundError(StudioError):
    """The requested conversation does not exist."""


class ConversationConflictError(StudioError):
    """Another turn changed a conversation before this turn could be saved."""


class StorageConnectionError(StudioError):
    """The selected database could not be reached or authenticated."""


class StorageTransactionError(StudioError):
    """A database transaction or stored representation could not be completed."""


class ProviderResponseError(StudioError):
    """A provider failed or returned an invalid response."""


class ProviderOutputLimitError(ProviderResponseError):
    """The generation budget was exhausted without any visible answer."""

    def __init__(self, provider_id: str, finish_reason: str, output_token_limit: int) -> None:
        self.provider_id = provider_id
        self.finish_reason = finish_reason
        self.output_token_limit = output_token_limit
        setting = {
            "groq": "GROQ_MAX_COMPLETION_TOKENS",
            "timely_claude": "TIMELY_CLAUDE_MAX_TOKENS",
            "timely_gemini": "TIMELY_GEMINI_MAX_OUTPUT_TOKENS",
            "timely_solar": "TIMELY_SOLAR_MAX_TOKENS",
        }.get(provider_id, "GEMINI_MAX_OUTPUT_TOKENS")
        super().__init__(
            f"{provider_id} 토큰 한도로 응답 본문이 생성되지 않았습니다 "
            f"(finish_reason={finish_reason}, output_token_limit={output_token_limit}). "
            f"{setting} 설정을 확인하세요. 자동 재호출하지 않습니다."
        )


class ProviderRateLimitError(ProviderResponseError):
    """The selected provider rejected a request because quota was exhausted."""


class ProviderAuthenticationError(ProviderResponseError):
    """The selected provider rejected the credentials or project permissions."""


class ProviderTimeoutError(ProviderResponseError):
    """The selected provider exceeded a configured or server-side deadline."""


class ProviderConnectionError(ProviderResponseError):
    """The selected provider could not be reached."""
