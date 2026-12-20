"""School-key Gemini generateContent adapter, not the direct free-tier route."""

import re
from urllib.parse import urlencode

import httpx

from multi_ai_studio.domain.exceptions import ProviderOutputLimitError, ProviderResponseError
from multi_ai_studio.domain.models import GenerationRequest, GenerationResult, ProviderCost, ProviderMetadata
from multi_ai_studio.providers.timely_diagnostics import DiagnosedTimelyProvider, diagnosed, note

BASE_URL = "https://hello.timelyai.io/api/v2/chat/direct/google"
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


class TimelyGeminiProvider(DiagnosedTimelyProvider):
    _base_url = BASE_URL

    def __init__(self, api_key: str, model: str | None = None, *,
                 timeout_seconds: float = 120.0, max_output_tokens: int = 2048,
                 transport: httpx.BaseTransport | None = None) -> None:
        super().__init__(api_key, model, timeout_seconds=timeout_seconds, transport=transport)
        if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 65_536:
            raise ValueError("TIMELY_GEMINI_MAX_OUTPUT_TOKENS must be an integer from 1 to 65536.")
        self._max_output_tokens = max_output_tokens

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata("timely_gemini", ProviderCost.SCHOOL_QUOTA, self._model)

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._api_key}

    @diagnosed("model_catalog")
    def list_models(self) -> list[dict[str, str]]:
        models: dict[str, dict[str, str]] = {}
        cursors: set[str] = set()
        path = "/v1beta/models"
        for _ in range(20):
            data = self._request("GET", path)
            note(stage="model_catalog", reason="invalid_catalog")
            try:
                if not isinstance(data["models"], list):
                    raise ValueError
                for item in data["models"]:
                    name = item["name"]
                    if not isinstance(name, str) or not name.startswith("models/"):
                        raise ValueError
                    model = name.removeprefix("models/")
                    if not _MODEL_ID.fullmatch(model):
                        raise ValueError
                    methods = item.get("supportedGenerationMethods")
                    if methods is not None:
                        if not isinstance(methods, list) or any(not isinstance(m, str) for m in methods):
                            raise ValueError
                        if "generateContent" not in methods:
                            continue
                    models.setdefault(model, {"id": model})
                cursor = data.get("nextPageToken", "")
                if not isinstance(cursor, str) or len(cursor) > 4096 or cursor in cursors:
                    raise ValueError
                if not cursor:
                    return list(models.values())
                cursors.add(cursor)
                path = "/v1beta/models?" + urlencode({"pageToken": cursor})
            except (ValueError, KeyError, TypeError, AttributeError):
                raise ProviderResponseError("Timely Gemini 모델 목록 형식이 올바르지 않습니다.") from None
        note(reason="catalog_page_limit")
        raise ProviderResponseError("Timely Gemini 모델 목록 페이지 한도를 초과했습니다.")

    @diagnosed("generation")
    def generate(self, request: GenerationRequest) -> GenerationResult:
        model = self._selected_model(request)
        note(operation="generation", stage="request_context", reason="invalid_context",
             upstream_http_status=None, response_format="not_received", response_shape="not_received")
        contents: list[dict] = []
        for message in self._messages(request):
            role = "model" if contents and message["role"] == "assistant" else "user"
            part = {"text": message["content"]}
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": role, "parts": [part]})
        if contents[-1]["role"] != "user":
            raise ProviderResponseError("Timely Gemini 요청에 현재 사용자 문맥이 필요합니다.")
        data = self._request("POST", f"/v1beta/models/{model}:generateContent", {
            "systemInstruction": {"parts": [{"text": request.agent.system_prompt}]},
            "contents": contents,
            "generationConfig": {"candidateCount": 1, "maxOutputTokens": self._max_output_tokens},
        })
        try:
            note(stage="response_model", reason="model_mismatch_or_invalid")
            actual_model = data.get("modelVersion", model)
            if (not isinstance(actual_model, str) or not _MODEL_ID.fullmatch(actual_model)
                    or (actual_model != model and not actual_model.startswith(model + "-"))):
                raise ValueError
            note(stage="response_safety", reason="prompt_blocked_or_invalid")
            feedback = data.get("promptFeedback", {})
            if not isinstance(feedback, dict) or feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
                raise ValueError
            note(stage="response_candidates", reason="invalid_candidates")
            candidates = data["candidates"]
            if not isinstance(candidates, list) or len(candidates) != 1:
                raise ValueError
            candidate = candidates[0]
            note(stage="response_finish", reason="unsupported_finish_reason")
            reason = candidate["finishReason"]
            if reason not in ("STOP", "MAX_TOKENS"):
                raise ValueError
            note(stage="response_content", reason="invalid_text_content")
            content = candidate.get("content", {})
            if content.get("role", "model") != "model" or not isinstance(content.get("parts", []), list):
                raise ValueError
            texts = []
            for part in content.get("parts", []):
                if part.get("thought") is True:
                    continue
                # No tool execution or mixed image/tool success in this text-only adapter.
                if not isinstance(part.get("text"), str) or set(part) - {"text", "thought", "thoughtSignature"}:
                    raise ValueError
                texts.append(part["text"])
            text = "".join(texts).strip()
            if not text and reason == "MAX_TOKENS":
                note(reason="empty_output_at_limit")
                raise ProviderOutputLimitError("timely_gemini", reason, self._max_output_tokens, usage=data.get("usageMetadata"))
            if not text:
                note(reason="empty_text")
                raise ValueError
            note(stage="response_usage", reason="invalid_usage")
            usage = data.get("usageMetadata")
            usage = {} if usage is None else usage
            if not isinstance(usage, dict):
                raise ValueError
            return GenerationResult(
                content=text, provider_id="timely_gemini", model_name=actual_model,
                finish_reason=reason, output_token_limit=self._max_output_tokens,
                prompt_tokens=usage.get("promptTokenCount"), completion_tokens=usage.get("candidatesTokenCount"),
                reasoning_tokens=usage.get("thoughtsTokenCount"),
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderResponseError("Timely Gemini가 사용 가능한 텍스트 응답을 반환하지 않았습니다.") from None
