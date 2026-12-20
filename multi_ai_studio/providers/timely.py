"""Official Timely OpenAI Responses adapter; no retries, redirects or fallback."""

import math

import httpx

from multi_ai_studio.domain.exceptions import (
    ProviderAuthenticationError, ProviderConnectionError, ProviderNotAllowedError,
    ProviderRateLimitError, ProviderResponseError, ProviderTimeoutError,
)
from multi_ai_studio.domain.models import (
    GenerationRequest, GenerationResult, ProviderCost, ProviderMetadata, Role,
)

BASE_URL = "https://hello.timelyai.io/api/v2/chat/direct/openai/v1"


class TimelyProvider:
    _base_url = BASE_URL

    def __init__(self, api_key: str, model: str | None = None, *,
                 timeout_seconds: float = 120.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        if not isinstance(api_key, str) or not api_key.strip() or any(c in api_key for c in "\r\n"):
            raise ProviderAuthenticationError("TIMELY_API_KEY 설정을 확인하세요.")
        if (type(timeout_seconds) not in (int, float)
                or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
            raise ValueError("TIMELY_TIMEOUT_SECONDS must be a finite positive number.")
        self._api_key = api_key.strip()
        self._model = model or None
        self._timeout = timeout_seconds
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata("timely", ProviderCost.SCHOOL_QUOTA, self._model)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout,
                              follow_redirects=False, trust_env=False) as client:
                response = client.request(method, self._base_url + path,
                                          headers=self._headers(),
                                          **({"json": payload} if payload is not None else {}))
        except httpx.TimeoutException:
            raise ProviderTimeoutError("Timely 요청 시간이 초과되었습니다.") from None
        except httpx.HTTPError:
            raise ProviderConnectionError("Timely API에 연결하지 못했습니다.") from None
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
        try:
            data = response.json()
            if not isinstance(data, dict) or data.get("error"):
                raise ValueError
            return data
        except (ValueError, TypeError):
            raise ProviderResponseError("Timely 응답 형식이 올바르지 않습니다.") from None

    def list_models(self) -> list[dict[str, str]]:
        data = self._request("GET", "/models")
        return self._parse_models(data)

    @staticmethod
    def _parse_models(data: dict) -> list[dict[str, str]]:
        try:
            if not isinstance(data["data"], list):
                raise ValueError
            models = []
            seen = set()
            for item in data["data"]:
                model = item["id"]
                if (not isinstance(model, str) or not model.strip() or len(model) > 200
                        or any(c.isspace() or ord(c) < 32 for c in model)):
                    raise ValueError
                if model not in seen:
                    models.append({"id": model})
                    seen.add(model)
            return models
        except (ValueError, KeyError, TypeError):
            raise ProviderResponseError("Timely 모델 목록 형식이 올바르지 않습니다.") from None

    def _selected_model(self, request: GenerationRequest) -> str:
        model = request.agent.model_name or self._model
        if not model:
            raise ProviderNotAllowedError("Timely 학교 계정 모델을 직접 선택하세요.")
        if model not in {item["id"] for item in self.list_models()}:
            raise ProviderNotAllowedError("학교 계정 모델 목록에 없는 Timely 모델입니다.")
        return model

    @staticmethod
    def _messages(request: GenerationRequest) -> list[dict[str, str]]:
        messages = []
        for message in request.messages:
            if message.role is Role.SYSTEM:
                continue
            own = message.role is Role.ASSISTANT and message.agent_id == request.agent.agent_id
            text = message.content
            if message.role is Role.ASSISTANT:
                text = (f"[agent:{message.agent_id or 'assistant'} "
                        f"provider:{message.provider_id or 'unknown'} "
                        f"model:{message.model_name or 'unknown'}]\n{text}")
            if message.is_truncated:
                text = "[이전 응답은 토큰 한도로 잘렸습니다.]\n" + text
            messages.append({"role": "assistant" if own else "user", "content": text})
        if not messages:
            raise ProviderResponseError("Timely 요청에 사용자 문맥이 필요합니다.")
        return messages

    def generate(self, request: GenerationRequest) -> GenerationResult:
        model = self._selected_model(request)
        messages = self._messages(request)
        data = self._request("POST", "/responses", {
            "model": model, "instructions": request.agent.system_prompt,
            "input": messages, "store": False, "stream": False,
        })
        try:
            # Never persist partial, failed, refused or tool-only responses.
            if data["status"] != "completed" or data.get("incomplete_details"):
                raise ValueError
            actual_model = data.get("model", model)
            if not isinstance(actual_model, str) or not actual_model.strip():
                raise ValueError
            # OpenAI aliases may resolve to dated snapshots, not unrelated models.
            if actual_model != model and not actual_model.startswith(model + "-"):
                raise ValueError
            output = data["output"]
            if not isinstance(output, list):
                raise ValueError
            texts = []
            for item in output:
                if item["type"] == "reasoning":
                    continue
                if (item["type"] != "message" or item.get("role") != "assistant"
                        or item.get("status") not in (None, "completed")):
                    raise ValueError
                if not isinstance(item["content"], list):
                    raise ValueError
                for part in item["content"]:
                    if part["type"] != "output_text" or not isinstance(part["text"], str):
                        raise ValueError
                    texts.append(part["text"])
            content = "\n".join(texts).strip()
            usage = data.get("usage")
            usage = {} if usage is None else usage
            if not isinstance(usage, dict):
                raise ValueError
            details = usage.get("output_tokens_details")
            details = {} if details is None else details
            if not isinstance(details, dict):
                raise ValueError
            return GenerationResult(
                content=content, provider_id="timely", model_name=actual_model,
                finish_reason="completed", prompt_tokens=usage.get("input_tokens"),
                completion_tokens=usage.get("output_tokens"),
                reasoning_tokens=details.get("reasoning_tokens"),
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderResponseError("Timely가 완료된 텍스트 응답을 반환하지 않았습니다.") from None
