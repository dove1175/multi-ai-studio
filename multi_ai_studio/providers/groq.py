"""Text-only Groq Chat Completions adapter with explicit model/tier selection."""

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

FREE_TIER_MODELS = frozenset({"openai/gpt-oss-120b"})
_API_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider:
    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-120b",
        *,
        timeout_seconds: float = 30.0,
        max_completion_tokens: int = 2048,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if model not in FREE_TIER_MODELS:
            raise ProviderNotAllowedError(
                "Groq는 무료 등급을 확인한 openai/gpt-oss-120b 모델만 허용합니다."
            )
        if not isinstance(api_key, str) or not api_key.strip() or "\n" in api_key or "\r" in api_key:
            raise ProviderAuthenticationError("GROQ_API_KEY 설정을 확인하세요.")
        if (
            type(timeout_seconds) not in (int, float)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("Groq timeout must be a finite positive number.")
        if type(max_completion_tokens) is not int or not 1 <= max_completion_tokens <= 65_536:
            raise ValueError("GROQ_MAX_COMPLETION_TOKENS must be an integer from 1 to 65536.")
        self._max_completion_tokens = max_completion_tokens
        self._api_key = api_key.strip()
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata(
            provider_id="groq", cost=ProviderCost.FREE, model_name=self._model
        )

    def generate(self, request: GenerationRequest) -> GenerationResult:
        payload = self._payload(request)
        try:
            # HTTPX defaults to zero retries; never use the SDK's automatic retries.
            with httpx.Client(
                transport=self._transport,
                timeout=self._timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.post(
                    _API_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                )
        except httpx.TimeoutException:
            raise ProviderTimeoutError(
                "Groq 요청 시간이 초과되었습니다. 잠시 후 직접 다시 시도하세요."
            ) from None
        except httpx.HTTPError:
            raise ProviderConnectionError("Groq API에 연결하지 못했습니다.") from None
        self._check_status(response)
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            model_name = data.get("model", self._model)
            if model_name != self._model:
                raise ValueError
            if data.get("service_tier") not in (None, "on_demand", "default"):
                raise ValueError
            choice = data["choices"][0]
            finish_reason = choice.get("finish_reason")
            if finish_reason not in (None, "stop", "length"):
                raise ValueError
            message = choice["message"]
            if message.get("refusal") or message.get("tool_calls"):
                raise ValueError
            content = message.get("content")
            if content is None:
                content = ""
            if not isinstance(content, str):
                raise ValueError
            if not content.strip():
                if finish_reason == "length":
                    raise ProviderOutputLimitError("groq", finish_reason, self._max_completion_tokens, usage=data.get("usage"))
                raise ValueError
            usage = data.get("usage") or {}
            if not isinstance(usage, dict):
                raise ValueError
            details = usage.get("completion_tokens_details") or {}
            if not isinstance(details, dict):
                raise ValueError
            result = GenerationResult(
                content=content.strip(), provider_id="groq", model_name=model_name,
                finish_reason=finish_reason, output_token_limit=self._max_completion_tokens,
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                reasoning_tokens=details.get("reasoning_tokens"),
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ProviderResponseError(
                "Groq가 허용된 모델의 사용 가능한 텍스트 응답을 반환하지 않았습니다."
            ) from None
        return result

    def _payload(self, request: GenerationRequest) -> dict:
        messages = [{"role": "system", "content": request.agent.system_prompt}]
        for message in request.messages:
            if message.role is Role.SYSTEM:
                continue
            role = (
                "assistant"
                if message.role is Role.ASSISTANT
                and message.agent_id == request.agent.agent_id
                else "user"
            )
            text = message.content
            if message.role is Role.ASSISTANT:
                text = (
                    f"[agent:{message.agent_id or 'assistant'} "
                    f"provider:{message.provider_id or 'unknown'} "
                    f"model:{message.model_name or 'unknown'}]\n{text}"
                )
            if message.is_truncated:
                text = "[이전 응답은 토큰 한도로 잘렸습니다.]\n" + text
            if len(messages) == 1:
                role = "user"
            messages.append({"role": role, "content": text})
        if len(messages) == 1 or messages[-1]["role"] != "user":
            raise ProviderResponseError("Groq 요청에 현재 사용자 문맥이 필요합니다.")
        return {
            "model": self._model,
            "messages": messages,
            "max_completion_tokens": self._max_completion_tokens,
            "n": 1,
            "stream": False,
            "reasoning_effort": "low",
            # GPT-OSS does not support reasoning_format; use include_reasoning.
            "include_reasoning": False,
            "service_tier": "on_demand",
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
                "Groq 호출 한도를 초과했습니다(429). 한도 복구 후 직접 다시 시도하세요."
            )
        if status in (401, 403):
            raise ProviderAuthenticationError(
                "Groq 인증 또는 권한 확인에 실패했습니다. GROQ_API_KEY와 계정 권한을 확인하세요."
            )
        if status in (408, 504):
            raise ProviderTimeoutError("Groq 서버의 응답 시간이 초과되었습니다.")
        raise ProviderResponseError("Groq API 요청이 실패했습니다. 자동 전환 없이 종료합니다.")
