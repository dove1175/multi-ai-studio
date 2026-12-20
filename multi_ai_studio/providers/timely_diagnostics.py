"""Failure-only diagnostics for school Gemini/Solar; never record payloads."""

import json
import logging
import re
from contextvars import ContextVar
from functools import wraps

import httpx

from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError, ProviderConnectionError, ProviderNotAllowedError,
    ProviderOutputLimitError, ProviderRateLimitError, ProviderResponseError,
    ProviderTimeoutError, StudioError,
)
from multi_ai_studio.providers.timely import TimelyProvider

_LOGGER = logging.getLogger(__name__)
# Per invocation, including nested catalog rechecks; never provider-instance state.
_CURRENT: ContextVar[dict | None] = ContextVar("timely_diagnostics", default=None)
_ERROR_CODES = {
    ProviderOutputLimitError: ("provider_output_limit", 502),
    ProviderAuthenticationError: ("provider_authentication_error", 502),
    ProviderRateLimitError: ("provider_rate_limit", 429),
    ProviderTimeoutError: ("provider_timeout", 504),
    ProviderConnectionError: ("provider_connection_error", 502),
    # ConversationService wraps a generation-time selection error as a response error.
    ProviderNotAllowedError: ("provider_not_allowed", 502),
}
_CODES = frozenset({
    "INVALID_ARGUMENT", "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "NOT_FOUND",
    "UNAUTHENTICATED", "INTERNAL", "UNAVAILABLE", "DEADLINE_EXCEEDED",
    "invalid_request_error", "unsupported_parameter", "model_not_found",
    "context_length_exceeded", "rate_limit_exceeded", "insufficient_quota",
})
_PARAMS = frozenset({"model", "messages", "max_tokens", "stream", "contents",
                     "systemInstruction", "generationConfig", "maxOutputTokens", "candidateCount"})


def note(**fields) -> None:
    """Internal callers supply fixed stages/reasons, never upstream strings."""
    diagnostics = _CURRENT.get()
    if diagnostics is not None:
        diagnostics.update(fields)


def diagnosed(operation):
    def decorate(function):
        @wraps(function)
        def wrapped(self, *args, **kwargs):
            if _CURRENT.get() is not None:
                return function(self, *args, **kwargs)
            request = args[0] if args else kwargs.get("request")
            requested = (request.agent.model_name or self._model) if request is not None else self._model
            # Models are the only variable identifiers allowed in this event. Do not
            # echo arbitrary overrides, credential-shaped IDs, headers or exceptions.
            family = "gemini" if self.metadata.provider_id == "timely_gemini" else "solar"
            safe_model = requested if (
                isinstance(requested, str)
                and re.fullmatch(f"{family}-[a-z0-9][a-z0-9.-]{{0,99}}", requested)
                and self._api_key not in requested
            ) else "redacted" if requested else "missing"
            diagnostics = {"provider_id": self.metadata.provider_id, "model": safe_model,
                           "operation": operation, "stage": "model_selection" if request is not None else "model_catalog",
                           "reason": "model_selection" if request is not None else "invalid_catalog",
                           "upstream_http_status": None, "response_format": "not_received",
                           "response_shape": "not_received"}
            token = _CURRENT.set(diagnostics)
            try:
                return function(self, *args, **kwargs)
            except StudioError as error:
                code, status = _ERROR_CODES.get(type(error), ("provider_response_error", 502))
                _LOGGER.warning("timely_provider_failure %s", json.dumps(
                    {**diagnostics, "error_code": code, "http_status": status}, sort_keys=True,
                ))
                raise
            finally:
                _CURRENT.reset(token)
        return wrapped
    return decorate


def _shape(data):
    if isinstance(data, dict):
        for key in ("error", "candidates", "choices", "models", "data"):
            if key in data:
                return key
        return "object"
    return "array" if isinstance(data, list) else "null" if data is None else "scalar"


class DiagnosedTimelyProvider(TimelyProvider):
    """Same HTTP policy as TimelyProvider, scoped to the two diagnosed adapters."""

    def _selected_model(self, request):
        try:
            return super()._selected_model(request)
        except ProviderNotAllowedError:
            note(stage="model_selection", reason="model_missing_or_unavailable")
            raise

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        note(operation="model_catalog" if method == "GET" else "generation",
             stage="transport", reason="transport_error", upstream_http_status=None,
             response_format="not_received", response_shape="not_received")
        diagnostics = _CURRENT.get()
        if diagnostics is not None:
            diagnostics.pop("upstream_error_code", None)
            diagnostics.pop("param", None)
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout,
                              follow_redirects=False, trust_env=False) as client:
                response = client.request(method, self._base_url + path, headers=self._headers(),
                                          **({"json": payload} if payload is not None else {}))
        except httpx.TimeoutException:
            note(reason="timeout")
            raise ProviderTimeoutError("Timely 요청 시간이 초과되었습니다.") from None
        except httpx.HTTPError:
            raise ProviderConnectionError("Timely API에 연결하지 못했습니다.") from None
        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        note(stage="http_response", reason="http_status", upstream_http_status=response.status_code,
             response_format=media_type if media_type in (
                 "application/json", "text/event-stream", "text/html", "text/plain",
             ) else "other" if media_type else "missing")
        try:
            data = response.json()
            note(response_shape=_shape(data))
        except (ValueError, TypeError):
            data = None
            note(response_shape="non_json")
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            error = data["error"]
            code = error.get("status", error.get("code", error.get("type")))
            param = error.get("param")
            note(upstream_error_code=code if isinstance(code, str) and code in _CODES else "unrecognized")
            if isinstance(param, str) and param in _PARAMS:
                note(param=param)
        from multi_ai_studio.providers.quota import check_quota
        check_quota(response)
        if response.status_code in (401, 403):
            raise ProviderAuthenticationError("Timely 키와 학교 스페이스·그룹 권한을 확인하세요.")
        if response.status_code == 429:
            raise ProviderRateLimitError("Timely 호출 한도를 초과했습니다. 자동 재시도하지 않습니다.")
        if response.status_code in (408, 504):
            raise ProviderTimeoutError("Timely 서버 응답 시간이 초과되었습니다.")
        if not 200 <= response.status_code < 300:
            raise ProviderResponseError("Timely API 요청이 실패했습니다.")
        note(stage="response_json", reason="invalid_json_object")
        if not isinstance(data, dict) or data.get("error"):
            if isinstance(data, dict) and data.get("error"):
                note(reason="upstream_error_envelope")
            raise ProviderResponseError("Timely 응답 형식이 올바르지 않습니다.")
        return data
