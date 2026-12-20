"""Timely Anthropic Messages API using the existing school's integration key."""

from urllib.parse import urlencode

import httpx

from multi_ai_studio.domain.exceptions import ProviderOutputLimitError, ProviderResponseError
from multi_ai_studio.domain.models import (
    GenerationRequest, GenerationResult, ProviderCost, ProviderMetadata,
)
from multi_ai_studio.providers.timely import TimelyProvider

BASE_URL = "https://hello.timelyai.io/api/v2/chat/direct/anthropic"
ANTHROPIC_VERSION = "2023-06-01"


class TimelyClaudeProvider(TimelyProvider):
    # Reuse Timely credential validation, HTTP/error policy, model parsing and context.
    _base_url = BASE_URL

    def __init__(self, api_key: str, model: str | None = None, *,
                 timeout_seconds: float = 120.0, max_tokens: int = 2048,
                 transport: httpx.BaseTransport | None = None) -> None:
        super().__init__(api_key, model, timeout_seconds=timeout_seconds, transport=transport)
        if type(max_tokens) is not int or not 1 <= max_tokens <= 65_536:
            raise ValueError("TIMELY_CLAUDE_MAX_TOKENS must be an integer from 1 to 65536.")
        self._max_tokens = max_tokens

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata("timely_claude", ProviderCost.SCHOOL_QUOTA, self._model)

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self._api_key, "anthropic-version": ANTHROPIC_VERSION}

    def list_models(self) -> list[dict[str, str]]:
        models: dict[str, dict[str, str]] = {}
        cursors: set[str] = set()
        path = "/v1/models"
        # Pagination is not a retry. Never return a silently incomplete catalog.
        for _ in range(20):
            data = self._request("GET", path)
            page = self._parse_models(data)
            for item in page:
                models.setdefault(item["id"], item)
            more = data.get("has_more", False)
            if type(more) is not bool:
                raise ProviderResponseError("Timely Claude 모델 목록 페이지 형식이 올바르지 않습니다.")
            if not more:
                return list(models.values())
            cursor = data.get("last_id")
            if (not page or not isinstance(cursor, str) or cursor != page[-1]["id"]
                    or cursor in cursors):
                raise ProviderResponseError("Timely Claude 모델 목록 페이지를 확인할 수 없습니다.")
            cursors.add(cursor)
            path = "/v1/models?" + urlencode({"after_id": cursor})
        raise ProviderResponseError("Timely Claude 모델 목록 페이지 한도를 초과했습니다.")

    def generate(self, request: GenerationRequest) -> GenerationResult:
        model = self._selected_model(request)
        messages: list[dict[str, str]] = []
        for message in self._messages(request):
            # A history window starting with our old answer is supplied user context,
            # not an assistant prefill. Merge adjacent roles without losing provenance.
            if not messages:
                message = {**message, "role": "user"}
            if messages and messages[-1]["role"] == message["role"]:
                messages[-1]["content"] += "\n\n" + message["content"]
            else:
                messages.append(dict(message))
        if messages[-1]["role"] != "user":
            raise ProviderResponseError("Timely Claude 요청에 현재 사용자 문맥이 필요합니다.")
        data = self._request("POST", "/v1/messages", {
            "model": model, "max_tokens": self._max_tokens,
            "system": request.agent.system_prompt, "messages": messages, "stream": False,
        })
        try:
            reason = data["stop_reason"]
            if (data["type"] != "message" or data["role"] != "assistant"
                    or data["model"] != model or data.get("stop_details")
                    or reason not in ("end_turn", "max_tokens", "stop_sequence")):
                raise ValueError
            if not isinstance(data["content"], list):
                raise ValueError
            texts = []
            for block in data["content"]:
                if block["type"] in ("thinking", "redacted_thinking"):
                    continue  # Never expose or persist internal thinking/signatures.
                if block["type"] != "text" or not isinstance(block["text"], str):
                    raise ValueError
                texts.append(block["text"])
            content = "\n".join(texts).strip()
            if not content and reason == "max_tokens":
                raise ProviderOutputLimitError("timely_claude", reason, self._max_tokens, usage=data.get("usage"))
            usage = data.get("usage")
            usage = {} if usage is None else usage
            if not isinstance(usage, dict):
                raise ValueError
            return GenerationResult(
                content=content, provider_id="timely_claude", model_name=model,
                finish_reason=reason, output_token_limit=self._max_tokens,
                prompt_tokens=usage.get("input_tokens"), completion_tokens=usage.get("output_tokens"),
                # Anthropic output_tokens includes thinking; no separate counter is assumed.
                reasoning_tokens=None,
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderResponseError("Timely Claude가 사용 가능한 텍스트 응답을 반환하지 않았습니다.") from None
