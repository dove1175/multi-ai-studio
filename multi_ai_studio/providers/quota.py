"""Only allow-listed structured exhaustion signals can trigger departure.

HTTP 429, Retry-After, RESOURCE_EXHAUSTED and message text are insufficient.
No reset time is inferred from a rate-limit retry delay.
"""

from multi_ai_studio.domain.exceptions import ProviderQuotaExhaustedError


def check_quota(response):
    if response.status_code not in (402, 429):
        return
    try:
        error = response.json().get("error", {})
        if not isinstance(error, dict):
            return
        if error.get("code") in ("insufficient_quota", "billing_hard_limit_reached", "usage_limit_reached") or error.get("type") == "insufficient_quota":
            raise ProviderQuotaExhaustedError()
    except (ValueError, TypeError, AttributeError):
        return
