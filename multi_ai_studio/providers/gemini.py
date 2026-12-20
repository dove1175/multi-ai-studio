"""Text-only Gemini Developer API adapter using Google's generateContent REST API."""

import math

import httpx

from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderNotAllowedError,
    ProviderOutputLimitError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from multi_ai_studio.domain.models import (
    GenerationRequest,
    GenerationResult,
    ProviderCost,
    ProviderMetadata,
    Role,
)

# Verified against Google's official pricing/model documentation.
# Never accept arbitrary model paths, paid-only models, or automatic fallbacks.
FREE_TIER_MODELS = frozenset({"gemini-3.1-flash-lite"})
_API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiProvider:
    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.1-flash-lite",
        *,
        timeout_seconds: float = 30.0,
        max_output_tokens: int = 2048,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if model not in FREE_TIER_MODELS:
            raise ProviderNotAllowedError(
                "Gemini는 무료 등급을 확인한 gemini-3.1-flash-lite 모델만 허용합니다."
            )
        if not isinstance(api_key, str) or not api_key.strip() or "\n" in api_key or "\r" in api_key:
            raise ProviderAuthenticationError("GEMINI_API_KEY 설정을 확인하세요.")
        if (
            type(timeout_seconds) not in (int, float)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("Gemini timeout must be a finite positive number.")
        if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 65_536:
            raise ValueError("GEMINI_MAX_OUTPUT_TOKENS must be an integer from 1 to 65536.")
        self._max_output_tokens = max_output_tokens
        self._api_key = api_key.strip()
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        # FREE means free-tier-eligible model, not verified account billing status.
        return ProviderMetadata(provider_id="gemini", cost=ProviderCost.FREE, model_name=self._model)

    def generate(self, request: GenerationRequest) -> GenerationResult:
        payload = self._payload(request)
        try:
            # A fresh, scoped client closes connections after each request.
            # HTTPX has no retries by default; redirects and ambient proxies are disabled.
            with httpx.Client(
                transport=self._transport,
                timeout=self._timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.post(
                    f"{_API_ROOT}/{self._model}:generateContent",
                    headers={"x-goog-api-key": self._api_key},
                    json=payload,
                )
        except httpx.TimeoutException:
            raise ProviderTimeoutError(
                "Gemini 요청 시간이 초과되었습니다. 잠시 후 직접 다시 시도하세요."
            ) from None
        except httpx.HTTPError:
            raise ProviderConnectionError("Gemini API에 연결하지 못했습니다.") from None

        self._check_status(response)
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            model_name = data.get("modelVersion", self._model)
            if (
                not isinstance(model_name, str)
                or not (model_name == self._model or model_name.startswith(self._model + "-"))
                or not all(character.isascii() and (character.isalnum() or character in ".-/")
                           for character in model_name)
            ):
                raise ValueError
            feedback = data.get("promptFeedback", {})
            if not isinstance(feedback, dict) or feedback.get("blockReason") not in (
                None, "BLOCK_REASON_UNSPECIFIED"
            ):
                raise ValueError
            candidate = data["candidates"][0]
            finish_reason = candidate.get("finishReason")
            if finish_reason not in (None, "STOP", "MAX_TOKENS"):
                raise ValueError
            parts = candidate.get("content", {}).get("parts", [])
            if not isinstance(parts, list):
                raise ValueError
            text = "".join(
                part["text"]
                for part in parts
                if isinstance(part, dict)
                and part.get("thought") is not True
                and isinstance(part.get("text"), str)
            ).strip()
            if not text:
                if finish_reason == "MAX_TOKENS":
                    raise ProviderOutputLimitError("gemini", finish_reason, self._max_output_tokens, usage=data.get("usageMetadata"))
                raise ValueError
            usage = data.get("usageMetadata") or {}
            if not isinstance(usage, dict):
                raise ValueError
            result = GenerationResult(
                content=text, provider_id="gemini", model_name=model_name,
                finish_reason=finish_reason, output_token_limit=self._max_output_tokens,
                prompt_tokens=usage.get("promptTokenCount"),
                completion_tokens=usage.get("candidatesTokenCount"),
                reasoning_tokens=usage.get("thoughtsTokenCount"),
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            # Never include vendor response bodies, prompts, or HTTP request objects.
            raise ProviderResponseError(
                "Gemini가 사용 가능한 텍스트 응답을 반환하지 않았습니다."
            ) from None
        return result

    def _payload(self, request: GenerationRequest) -> dict:
        contents: list[dict] = []
        for message in request.messages:
            if message.role is Role.SYSTEM:
                continue
            # Other agents' answers are external context for the current agent.
            role = (
                "model"
                if message.role is Role.ASSISTANT
                and message.agent_id == request.agent.agent_id
                else "user"
            )
            text = message.content
            if message.role is Role.ASSISTANT:
                text = f"[agent:{message.agent_id or 'assistant'}]\n{text}"
            if message.is_truncated:
                text = "[이전 응답은 토큰 한도로 잘렸습니다.]\n" + text
            # A bounded history can begin with an earlier model answer.
            # Represent that orphaned answer as supplied context, not a model prefill.
            if not contents:
                role = "user"
            part = {"text": text}
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": role, "parts": [part]})
        if not contents or contents[-1]["role"] != "user":
            raise ProviderResponseError("Gemini 요청에 현재 사용자 문맥이 필요합니다.")
        return {
            "systemInstruction": {"parts": [{"text": request.agent.system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "candidateCount": 1, "maxOutputTokens": self._max_output_tokens
            },
        }

    @staticmethod
    def _check_status(response: httpx.Response) -> None:
        from multi_ai_studio.providers.quota import check_quota
        check_quota(response)
        status = response.status_code
        if 200 <= status < 300:
            return
        if status == 429:
            raise ProviderRateLimitError(
                "Gemini 호출 한도를 초과했습니다(429). 한도 복구 후 직접 다시 시도하세요."
            )
        if status in (401, 403) or (status == 400 and _is_invalid_key(response)):
            raise ProviderAuthenticationError(
                "Gemini 인증 또는 권한 확인에 실패했습니다. GEMINI_API_KEY와 프로젝트 권한을 확인하세요."
            )
        if status in (408, 504):
            raise ProviderTimeoutError("Gemini 서버의 응답 시간이 초과되었습니다.")
        raise ProviderResponseError("Gemini API 요청이 실패했습니다. 자동 전환 없이 종료합니다.")


def _is_invalid_key(response: httpx.Response) -> bool:
    """Recognize structured legacy 400 auth errors without displaying their body."""
    try:
        error = response.json().get("error", {})
        if error.get("status") == "UNAUTHENTICATED" or error.get("code") == "authentication_error":
            return True
        return any(
            isinstance(detail, dict)
            and detail.get("reason") in {
                "API_KEY_INVALID",
                "API_KEY_EXPIRED",
                "API_KEY_SERVICE_BLOCKED",
                "API_KEY_HTTP_REFERRER_BLOCKED",
                "API_KEY_IP_ADDRESS_BLOCKED",
            }
            for detail in error.get("details", [])
        )
    except (ValueError, AttributeError, TypeError):
        return False
