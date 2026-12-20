"""Synthetic school catalogs and HTTP-only fakes shared by offline/DB tests."""

import json
from contextlib import contextmanager
from unittest.mock import patch

import httpx

from multi_ai_studio.providers.timely import BASE_URL as GPT_URL, TimelyProvider
from multi_ai_studio.providers.timely_claude import (
    ANTHROPIC_VERSION, BASE_URL as CLAUDE_URL, TimelyClaudeProvider,
)

KEY = "unit-test-school-integration-key"
GPT_MODEL = "test-school-gpt"
CLAUDE_MODEL = "test-school-claude"
CLAUDE_OTHER = "test-school-claude-other"


def claude_message(model=CLAUDE_MODEL, *, reason="end_turn", text="학교 Claude 답변"):
    return {"type": "message", "role": "assistant", "model": model,
            "stop_reason": reason, "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 21, "output_tokens": 13}}


class FakeTimely:
    def __init__(self):
        self.calls = []
        self.claude_status = 200
        self.claude_data = None
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request):
        self.calls.append(request)
        url = str(request.url)
        if url.startswith(GPT_URL + "/"):
            assert request.headers["authorization"] == "Bearer " + KEY
            assert "x-api-key" not in request.headers
            if request.method == "GET":
                assert url == GPT_URL + "/models"
                return httpx.Response(200, json={"data": [{"id": GPT_MODEL}]})
            assert url == GPT_URL + "/responses"
            payload = json.loads(request.content)
            return httpx.Response(200, json={"status": "completed", "model": payload["model"],
                "output": [{"type": "message", "role": "assistant", "content": [
                    {"type": "output_text", "text": "학교 GPT 답변"}]}],
                "usage": {"input_tokens": 10, "output_tokens": 7}})
        assert url.startswith(CLAUDE_URL + "/")
        assert request.headers["x-api-key"] == KEY
        assert request.headers["anthropic-version"] == ANTHROPIC_VERSION
        assert "authorization" not in request.headers
        if request.method == "GET":
            assert url == CLAUDE_URL + "/v1/models"
            return httpx.Response(200, json={"data": [{"id": CLAUDE_MODEL}, {"id": CLAUDE_OTHER}],
                                           "has_more": False})
        assert url == CLAUDE_URL + "/v1/messages"
        payload = json.loads(request.content)
        data = self.claude_data if self.claude_data is not None else claude_message(payload["model"])
        return httpx.Response(self.claude_status, json=data)

    @contextmanager
    def adapters(self):
        gpt = TimelyProvider(KEY, transport=self.transport)
        claude = TimelyClaudeProvider(KEY, transport=self.transport)
        with (patch("multi_ai_studio.bootstrap.TimelyProvider", return_value=gpt),
              patch("multi_ai_studio.bootstrap.TimelyClaudeProvider", return_value=claude),
              patch("multi_ai_studio.api.routes.TimelyProvider", return_value=gpt),
              patch("multi_ai_studio.api.routes.TimelyClaudeProvider", return_value=claude)):
            yield gpt, claude
