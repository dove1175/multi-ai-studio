"""School-key Solar using Upstage's OpenAI-compatible Chat Completions API."""

import json
import logging
import re

import httpx

from multi_ai_studio.domain.exceptions import ProviderOutputLimitError, ProviderResponseError
from multi_ai_studio.domain.models import GenerationRequest, GenerationResult, ProviderCost, ProviderMetadata
from multi_ai_studio.providers.timely_diagnostics import DiagnosedTimelyProvider, diagnosed, note

BASE_URL = "https://hello.timelyai.io/api/v2/chat/direct/upstage/v1"
_LOGGER = logging.getLogger(__name__)
_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9.-]{0,199}")

# Directional, exact response identities, verified 2026-12-20. Never infer
# aliases by removing hyphens or accepting arbitrary snapshot suffixes.
# https://console.upstage.ai/docs/capabilities/generate/chat
# https://console.upstage.ai/docs/models/solar-mini-4
# https://console.upstage.ai/docs/models/solar-mini-4-5
_DOCUMENTED_ALIASES = {
    "solar-mini4": frozenset({"solar-mini-4-5", "solar-mini-4-5-261203"}),
    "solar-mini-4": frozenset({"solar-mini-4-5", "solar-mini-4-5-261203"}),
    "solar-mini-4-5-preview": frozenset({"solar-mini-4-5", "solar-mini-4-5-261203"}),
    "solar-mini-4-5": frozenset({"solar-mini-4-5-261203"}),
    "solar-pro4": frozenset({"solar-pro-4", "solar-pro4-260806", "solar-pro-4-260806"}),
    "solar-pro-4": frozenset({"solar-pro4", "solar-pro4-260806", "solar-pro-4-260806"}),
    "solar-pro4-260806": frozenset({"solar-pro-4-260806"}),
    "solar-pro-4-260806": frozenset({"solar-pro4-260806"}),
    "solar-pro-4-contributor": frozenset({"solar-pro-4-260806-contributor"}),
}
# Logging has a stricter boundary than ID syntax. Even a syntactically valid
# arbitrary upstream string could contain a token or text: never echo it.
_LOGGABLE_MODELS = frozenset(_DOCUMENTED_ALIASES).union(*_DOCUMENTED_ALIASES.values())


class TimelySolarProvider(DiagnosedTimelyProvider):
    _base_url = BASE_URL

    def __init__(self, api_key: str, model: str | None = None, *,
                 timeout_seconds: float = 120.0, max_tokens: int = 2048,
                 transport: httpx.BaseTransport | None = None) -> None:
        super().__init__(api_key, model, timeout_seconds=timeout_seconds, transport=transport)
        if type(max_tokens) is not int or not 1 <= max_tokens <= 65_536:
            raise ValueError("TIMELY_SOLAR_MAX_TOKENS must be an integer from 1 to 65536.")
        self._max_tokens = max_tokens

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata("timely_solar", ProviderCost.SCHOOL_QUOTA, self._model)

    @diagnosed("model_catalog")
    def list_models(self) -> list[dict[str, str]]:
        data = self._request("GET", "/models")
        note(stage="model_catalog", reason="invalid_catalog")
        return self._parse_models(data)

    def _log_model(self, model: object) -> str:
        if model is None:
            return "missing"
        if isinstance(model, str) and model in _LOGGABLE_MODELS and self._api_key not in model:
            return model
        return "redacted"

    def _response_model(self, data: dict, requested: str) -> str:
        note(stage="response_model", reason="model_missing", returned_model_state="missing")
        if "model" not in data:
            raise ValueError
        actual = data["model"]
        note(reason="model_invalid_type", returned_model_state="invalid")
        if not isinstance(actual, str):
            raise ValueError
        note(reason="model_invalid_format")
        if not _MODEL_ID.fullmatch(actual):
            raise ValueError
        # Only this bounded, documented-name filter may publish an upstream ID.
        note(returned_model=self._log_model(actual), returned_model_state="valid",
             reason="model_mismatch", model_match="mismatch")
        if actual == requested:
            match = "exact"
        elif actual in _DOCUMENTED_ALIASES.get(requested, ()):
            match = "documented_alias"
        else:
            raise ValueError
        note(model_match=match)
        return actual

    @diagnosed("generation")
    def generate(self, request: GenerationRequest) -> GenerationResult:
        requested = self._log_model(request.agent.model_name or self._model)
        note(model=requested, requested_model=requested,
             returned_model=None, returned_model_state="not_received", model_match="not_checked")
        model = self._selected_model(request)
        note(operation="generation", stage="request_context", reason="invalid_context",
             upstream_http_status=None, response_format="not_received", response_shape="not_received")
        context = self._messages(request)
        context[0] = {**context[0], "role": "user"}
        if context[-1]["role"] != "user":
            raise ProviderResponseError("Timely Solar 요청에 현재 사용자 문맥이 필요합니다.")
        data = self._request("POST", "/chat/completions", {
            "model": model, "messages": [{"role": "system", "content": request.agent.system_prompt}, *context],
            "max_tokens": self._max_tokens, "stream": False,
        })
        try:
            actual_model = self._response_model(data, model)
            note(stage="response_choices", reason="invalid_choices")
            choices = data["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError
            choice = choices[0]
            note(stage="response_finish", reason="unsupported_finish_reason")
            reason = choice["finish_reason"]
            message = choice["message"]
            if reason not in ("stop", "length"):
                raise ValueError
            note(stage="response_content", reason="invalid_text_or_refusal_or_tool")
            if (message.get("role") != "assistant" or message.get("refusal")
                    or message.get("tool_calls") or message.get("function_call")):
                raise ValueError
            text = message.get("content")
            text = "" if text is None else text
            if not isinstance(text, str):
                raise ValueError
            if not text.strip() and reason == "length":
                note(reason="empty_output_at_limit")
                raise ProviderOutputLimitError("timely_solar", reason, self._max_tokens, usage=data.get("usage"))
            if not text.strip():
                note(reason="empty_text")
                raise ValueError
            note(stage="response_usage", reason="invalid_usage")
            usage = data.get("usage")
            usage = {} if usage is None else usage
            if not isinstance(usage, dict):
                raise ValueError
            details = usage.get("completion_tokens_details")
            details = {} if details is None else details
            if not isinstance(details, dict):
                raise ValueError
            result = GenerationResult(
                content=text.strip(), provider_id="timely_solar", model_name=actual_model,
                finish_reason=reason, output_token_limit=self._max_tokens,
                prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                reasoning_tokens=details.get("reasoning_tokens"),
            )
            if actual_model != model:
                # Alias resolution is not a failure. Log only after all response
                # validation succeeds; model_name stores the exact returned ID.
                _LOGGER.info("timely_solar_model_resolved %s", json.dumps({
                    "provider_id": "timely_solar", "requested_model": self._log_model(model),
                    "returned_model": self._log_model(actual_model), "model_match": "documented_alias",
                }, sort_keys=True))
            return result
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderResponseError("Timely Solar가 사용 가능한 텍스트 응답을 반환하지 않았습니다.") from None
