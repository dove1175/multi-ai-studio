"""Text-only Responses SSE using ChatGPT OAuth; no paid API-key path."""

import json
import logging
import re

import httpx

from multi_ai_studio.chatgpt.client import response_error
from multi_ai_studio.chatgpt.errors import ChatGPTError, MESSAGES
from multi_ai_studio.domain.models import GenerationResult, ProviderCost, ProviderMetadata, Role

_LOGGER = logging.getLogger(__name__)
# Only fixed protocol values enter logs. Never log bodies, headers, models,
# prompts, exception text, account identifiers, or authentication information.
_DIAGNOSTIC_CODES = frozenset(MESSAGES) | {
    "server_error", "invalid_request_error", "invalid_value", "invalid_prompt",
    "unsupported_parameter", "model_not_found", "context_length_exceeded",
    "rate_limit_exceeded", "insufficient_quota", "invalid_api_key",
    "content_policy_violation",
}
_DIAGNOSTIC_PARAMS = frozenset({
    "model", "input", "tools", "service_tier", "store", "stream", "max_output_tokens",
})
_EVENT_TYPES = frozenset({
    "error", "response.failed", "response.incomplete", "response.completed",
    "response.created", "response.in_progress", "response.queued",
    "response.output_item.added", "response.output_item.done",
    "response.content_part.added", "response.content_part.done",
    "response.output_text.delta", "response.output_text.done",
    "response.refusal.delta", "response.refusal.done",
    "response.reasoning_summary_text.delta", "response.reasoning_summary_text.done",
    "response.reasoning_text.delta", "response.reasoning_text.done",
})


def _error_diagnostics(diagnostics, data):
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        code, param = error.get("code"), error.get("param")
        diagnostics["upstream_error_code"] = (
            code if isinstance(code, str) and code in _DIAGNOSTIC_CODES else "unrecognized"
        )
        if isinstance(param, str) and param in _DIAGNOSTIC_PARAMS:
            diagnostics["param"] = param


def _log_failure(diagnostics, error):
    detail = {**diagnostics, "error_code": error.code, "http_status": error.status}
    if error.provider_status is not None:
        detail["upstream_http_status"] = error.provider_status
    if error.request_id is not None:
        detail["request_id"] = error.request_id
    if error.shape is not None:
        detail["response_shape"] = error.shape
    _LOGGER.warning("chatgpt_provider_failure %s", json.dumps(detail, sort_keys=True))


class ChatGPTProvider:
    def __init__(self, sessions, *, model=None, account_id=None):
        self._sessions = sessions
        self._model = model
        self._account_id = account_id

    @property
    def metadata(self):
        return ProviderMetadata("chatgpt", ProviderCost.CHATGPT_PLAN, self._model)

    def generate(self, request):
        model = request.agent.model_name or self._model
        if not model:
            raise ChatGPTError("chatgpt_model_required", 400)
        # Read the account-specific catalog with the same grant used for inference.
        grant = self._sessions.token(account_id=self._account_id, inference=True)
        self._sessions.check_grant(grant)
        diagnostics = {"stage": "model_catalog", "reason": "upstream_error"}
        try:
            catalog = self._sessions.http.models(grant.access_token)
            if model not in {item["slug"] for item in catalog}:
                raise ChatGPTError("chatgpt_model_unavailable", 400)
            self._sessions.check_grant(grant)
            diagnostics.update(stage="request", reason="input_validation")
            payload = {
                "model": model, "instructions": request.agent.system_prompt,
                "input": self._input(request), "store": False, "stream": True,
            }
            diagnostics.update(stage="transport", reason="request_failed")
            with self._sessions.http.client() as client:
                with client.stream(
                    "POST", "https://api.openai.com/v1/responses",
                    headers={"Authorization": "Bearer " + grant.access_token,
                             "Accept": "text/event-stream"},
                    json=payload,
                ) as response:
                    # HTTPX Headers performs case-insensitive lookup; do not convert
                    # to dict (which could introduce case-sensitive lookups).
                    header_count = sum(key.lower() == b"content-type" for key, _ in response.headers.raw)
                    header_value = response.headers.get("content-type")
                    media_type = (header_value or "").split(";", 1)[0].strip().lower()
                    header_state = (
                        "missing" if header_count == 0 and header_value is None else
                        "lookup_mismatch" if header_count == 0 or header_value is None else
                        "multiple" if header_count != 1 else
                        "empty" if not media_type else "present"
                    )
                    diagnostics.update(content_type_state=header_state,
                                       content_type_header_count=header_count)
                    diagnostics.update(
                        stage="http_response", reason="http_status",
                        upstream_http_status=response.status_code,
                        response_format=media_type if media_type in (
                            "text/event-stream", "application/json"
                        ) else "other" if media_type else "missing",
                    )
                    # Use the existing strict request-ID filter, never raw headers.
                    request_id = ChatGPTError(request_id=response.headers.get("x-request-id")).request_id
                    if request_id is not None:
                        diagnostics["request_id"] = request_id
                    if response.status_code != 200:
                        raw = b""
                        for chunk in response.iter_bytes():
                            raw += chunk
                            if len(raw) > 64_000:
                                diagnostics["reason"] = "error_body_too_large"
                                raise ChatGPTError(
                                    "chatgpt_response_error", 502,
                                    provider_status=response.status_code, request_id=request_id,
                                )
                        try:
                            data = json.loads(raw)
                        except (ValueError, TypeError):
                            diagnostics["reason"] = "non_json_http_error"
                            data = {}
                        _error_diagnostics(diagnostics, data)
                        raise response_error(data, response.status_code, request_id=request_id)
                    missing_header = header_state == "missing"
                    if not missing_header and (header_state != "present" or media_type != "text/event-stream"):
                        diagnostics["reason"] = "unexpected_content_type"
                        raise ChatGPTError(
                            "chatgpt_response_error", 502, provider_status=200, request_id=request_id,
                        )
                    result = self._consume(
                        response, diagnostics=diagnostics, require_sse_framing=missing_header,
                    )
                    if missing_header:
                        # A missing header is an upstream anomaly, not proof of SSE.
                        # Emit only after framing, JSON and completed output validate.
                        _LOGGER.warning(
                            "chatgpt_provider_stream_validated %s",
                            json.dumps({
                                "reason": "validated_sse_missing_content_type",
                                "upstream_http_status": 200, "content_type_state": "missing",
                                "event_count": diagnostics["event_count"],
                            }, sort_keys=True),
                        )
            diagnostics.update(stage="account_check", reason="grant_changed")
            self._sessions.check_grant(grant)
            return result
        except ChatGPTError as error:
            _log_failure(diagnostics, error)
            self._sessions.note_failure(grant.account_id, error)
            raise
        except httpx.TimeoutException:
            error = ChatGPTError("chatgpt_timeout", 504)
            diagnostics["reason"] = "timeout"
            _log_failure(diagnostics, error)
            raise error from None
        except httpx.HTTPError:
            error = ChatGPTError("chatgpt_connection_error", 502)
            diagnostics["reason"] = "transport_error"
            _log_failure(diagnostics, error)
            raise error from None

    @staticmethod
    def _input(request):
        messages = []
        for message in request.messages:
            if message.role is Role.SYSTEM:
                continue
            role = "assistant" if message.role is Role.ASSISTANT and message.agent_id == request.agent.agent_id else "user"
            text = message.content
            if message.role is Role.ASSISTANT:
                text = (f"[agent:{message.agent_id or 'assistant'} provider:{message.provider_id or 'unknown'} "
                        f"model:{message.model_name or 'unknown'}]\n" + text)
            if message.is_truncated:
                text = "[이전 응답은 토큰 한도로 잘렸습니다.]\n" + text
            messages.append({"role": role, "content": text})
        if not messages:
            raise ChatGPTError("chatgpt_response_error", 400)
        return messages

    def _consume(self, response, *, diagnostics=None, require_sse_framing=False):
        diagnostics = diagnostics if diagnostics is not None else {}
        diagnostics.update(stage="sse", reason="missing_completed", event_count=0)
        parts = []
        event_name = None
        size = 0
        try:
            for line in response.iter_lines():
                size += len(line)
                if size > 8_000_000:
                    diagnostics["reason"] = "stream_too_large"
                    raise ValueError
                if require_sse_framing and line:
                    field, separator, value = line.partition(":")
                    if line.startswith(":"):
                        continue
                    if field == "event":
                        event_name = value.removeprefix(" ") if separator else ""
                        continue
                    if field in ("id", "retry"):
                        continue
                    if field != "data":
                        diagnostics["reason"] = "invalid_sse_framing"
                        raise ValueError
                if line.startswith("data:"):
                    parts.append(line[5:].removeprefix(" "))
                elif not line and parts:
                    body = "\n".join(parts)
                    parts = []
                    if body.strip() == "[DONE]":
                        break  # Transport end is not a successful Responses terminal event.
                    diagnostics["reason"] = "invalid_sse_json"
                    event = json.loads(body)
                    if not isinstance(event, dict):
                        diagnostics["reason"] = "invalid_event_object"
                        raise ValueError
                    kind = event.get("type")
                    if require_sse_framing:
                        if not isinstance(kind, str) or not (
                            kind == "error" or re.fullmatch(r"response\.[a-z_]+(?:\.[a-z_]+)*", kind)
                        ):
                            diagnostics["reason"] = "invalid_event_type"
                            raise ValueError
                        if event_name and event_name != kind:
                            diagnostics["reason"] = "sse_event_type_mismatch"
                            raise ValueError
                    event_name = None
                    diagnostics.update(
                        event_count=diagnostics["event_count"] + 1,
                        last_event=kind if isinstance(kind, str) and kind in _EVENT_TYPES else "other",
                        reason="missing_completed",
                    )
                    if kind in ("error", "response.failed"):
                        # The official error event has top-level code/param/message.
                        # response.failed instead nests those under response.error.
                        detail = (
                            event if isinstance(event.get("error"), dict) else {"error": event}
                        ) if kind == "error" else event.get("response")
                        if not isinstance(detail, dict):
                            diagnostics["reason"] = "invalid_failed_response"
                            raise ValueError
                        diagnostics["reason"] = "upstream_stream_error"
                        _error_diagnostics(diagnostics, detail)
                        raise response_error(detail, 200, request_id=response.headers.get("x-request-id"), shape="stream")
                    if kind == "response.incomplete":
                        diagnostics["reason"] = "incomplete_terminal"
                        detail = event.get("response")
                        incomplete = detail.get("incomplete_details") if isinstance(detail, dict) else None
                        reason = incomplete.get("reason") if isinstance(incomplete, dict) else None
                        diagnostics["incomplete_reason"] = (
                            reason if isinstance(reason, str) and reason in (
                                "max_output_tokens", "content_filter", "steered",
                            ) else "unrecognized"
                        )
                        raise ChatGPTError(
                            "chatgpt_incomplete_response", 502, provider_status=200,
                            request_id=response.headers.get("x-request-id"), shape="stream",
                        )
                    if kind == "response.completed":
                        return self._completed(event.get("response"), diagnostics=diagnostics)
                elif not line:
                    event_name = None
            # Never treat deltas or [DONE] alone as a completed, persistable turn.
            diagnostics["reason"] = "missing_completed"
            raise ChatGPTError(
                "chatgpt_incomplete_response", 502, provider_status=200,
                request_id=response.headers.get("x-request-id"), shape="stream",
            )
        except ChatGPTError:
            raise
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ChatGPTError(
                "chatgpt_response_error", 502, provider_status=200,
                request_id=response.headers.get("x-request-id"), shape="stream",
            ) from None

    @staticmethod
    def _completed(data, *, diagnostics=None):
        diagnostics = diagnostics if diagnostics is not None else {}
        diagnostics.update(stage="completed_response", reason="invalid_completed_status")
        try:
            if not isinstance(data, dict) or data.get("status") != "completed":
                raise ValueError
            texts = []
            diagnostics["reason"] = "invalid_output"
            if not isinstance(data["output"], list):
                raise ValueError
            for item in data["output"]:
                if item.get("type") == "reasoning":
                    continue
                diagnostics["reason"] = "unsupported_output_item"
                if item.get("type") != "message" or item.get("role") != "assistant":
                    raise ValueError
                diagnostics["reason"] = "invalid_message_content"
                for part in item["content"]:
                    if part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                        raise ValueError
                    texts.append(part["text"])
            content = "\n".join(texts).strip()
            diagnostics["reason"] = "empty_output_text"
            if not content:
                raise ValueError
            model = data.get("model")
            diagnostics["reason"] = "missing_response_model"
            if not isinstance(model, str) or not model.strip():
                raise ValueError
            diagnostics["reason"] = "invalid_usage"
            usage = data.get("usage") or {}
            details = usage.get("output_tokens_details") or {}
            return GenerationResult(
                content=content, provider_id="chatgpt", model_name=model,
                finish_reason="completed", output_token_limit=None,
                prompt_tokens=usage.get("input_tokens"), completion_tokens=usage.get("output_tokens"),
                reasoning_tokens=details.get("reasoning_tokens"),
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ChatGPTError(
                "chatgpt_response_error", 502, provider_status=200,
                request_id=diagnostics.get("request_id"), shape="stream",
            ) from None
