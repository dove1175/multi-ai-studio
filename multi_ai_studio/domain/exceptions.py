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


class AssignmentReviewRequiredError(ConversationConflictError):
    """The independent worker plan needs human editing or rejection."""


class StorageConnectionError(StudioError):
    """The selected database could not be reached or authenticated."""


class StorageTransactionError(StudioError):
    """A database transaction or stored representation could not be completed."""


class ProviderResponseError(StudioError):
    """A provider failed or returned an invalid response."""


class InvalidAssignmentError(ProviderResponseError):
    """The single supervisor plan cannot be used; never invoke a repair call."""


class ProviderOutputLimitError(ProviderResponseError):
    """The generation budget was exhausted without any visible answer."""

    def __init__(self, provider_id: str, finish_reason: str, output_token_limit: int, *, usage=None) -> None:
        usage = usage if isinstance(usage, dict) else {}
        details = usage.get("completion_tokens_details") or {}
        details = details if isinstance(details, dict) else {}
        if "gemini" in provider_id:
            counters = (usage.get("promptTokenCount"), usage.get("candidatesTokenCount"), usage.get("thoughtsTokenCount"))
        elif provider_id == "timely_claude":
            counters = (usage.get("input_tokens"), usage.get("output_tokens"), None)
        else:
            counters = (usage.get("prompt_tokens"), usage.get("completion_tokens"), details.get("reasoning_tokens"))
        for name, value in zip(("prompt_tokens", "completion_tokens", "reasoning_tokens"), counters):
            setattr(self, name, value if type(value) is int and value >= 0 else None)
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
    """A transient/unspecified rate limit; not evidence of exhausted usage."""


class ProviderQuotaExhaustedError(ProviderRateLimitError):
    """A structured provider response explicitly confirmed exhausted usage."""

    def __init__(self, reset_at=None):
        self.reset_at = reset_at
        super().__init__("제공자가 사용량 한도 소진을 확인했습니다. 회복 확인 전까지 퇴청합니다.")


class ProviderAuthenticationError(ProviderResponseError):
    """The selected provider rejected the credentials or project permissions."""


class ProviderTimeoutError(ProviderResponseError):
    """The selected provider exceeded a configured or server-side deadline."""


class ProviderConnectionError(ProviderResponseError):
    """The selected provider could not be reached."""


class ExecutionConflictError(ConversationConflictError):
    """Accepted/ambiguous execution; never infer permission to regenerate."""
    def __init__(self, message="Execution requires review", request_id=None):
        self.request_id=request_id
        super().__init__(message)
