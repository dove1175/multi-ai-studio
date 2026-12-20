"""Observed application usage, never an estimate of the provider's remaining quota."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from multi_ai_studio.domain.exceptions import ProviderQuotaExhaustedError, ProviderRateLimitError


def account_scope(provider, account_id=None):
    if provider.startswith("timely"):
        return "school:timely"
    return f"personal:{provider}:{account_id if provider == 'chatgpt' and account_id else 'configured'}"


def error_kind(error):
    if isinstance(error, ProviderQuotaExhaustedError) or getattr(error, "code", None) == "subscription_sharing_usage_limit_exceeded":
        return "quota_exhausted"
    if isinstance(error, ProviderRateLimitError) or getattr(error, "provider_status", None) == 429:
        return "rate_limit"
    return "error"


@dataclass(frozen=True)
class UsageCall:
    conversation_id: str
    office_id: str
    provider_id: str
    model_name: str
    account_scope: str
    call_id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    outcome: str = "pending"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None


def summarize(calls, now=None):
    now = now or datetime.now(UTC)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    groups = {}
    for call in calls:
        if call.provider_id == "mock":
            continue
        key = (call.office_id, call.provider_id, call.model_name, call.account_scope)
        group = groups.setdefault(key, dict(zip(
            ("office_id", "provider_id", "model_name", "account_scope"), key)))
        for period, start in (("daily", day), ("weekly", week), ("cumulative", None)):
            totals = group.setdefault(period, {"calls": 0, "prompt_tokens": 0,
                "completion_tokens": 0, "reasoning_tokens": 0, "unknown_calls": 0,
                "unknown_prompt_tokens": 0, "unknown_completion_tokens": 0, "unknown_reasoning_tokens": 0})
            if start is not None and call.created_at < start:
                continue
            totals["calls"] += 1
            unknown = False
            for name in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                value = getattr(call, name)
                if value is None:
                    totals["unknown_" + name] += 1
                    unknown = True
                else:
                    totals[name] += value
            totals["unknown_calls"] += int(unknown)
    return list(groups.values())
