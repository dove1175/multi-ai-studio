"""Fault harness mounted ONLY in the disposable monitoring test stack.

No test routes or failure switches are included in application Docker images.
The test runner writes a mode file through docker compose exec, not public HTTP.
"""

from pathlib import Path
from time import sleep
from unittest.mock import patch

import uvicorn
from fastapi import Request
from prometheus_client import start_http_server

from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.logging import safe_log_config
from multi_ai_studio.api.routes import health as original_health, router
from multi_ai_studio.api.schemas import HealthResponse
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import ProviderResponseError
from multi_ai_studio.providers.mock import MockProvider


def mode():
    file = Path("/tmp/monitoring-fault")
    return file.read_text() if file.exists() else "healthy"


if __name__ == "__main__":
    def health(request: Request):
        selected = mode()
        if selected == "error":
            raise RuntimeError("Mock server failure")
        if selected == "slow":
            sleep(2.3)
        return original_health(request)

    # Register through the public API so dependency/handler caches agree across
    # FastAPI versions. This router belongs only to this disposable process.
    router.routes[:] = [route for route in router.routes if getattr(route, "path", None) != "/health"]
    router.add_api_route("/health", health, methods=["GET"], response_model=HealthResponse)
    app = create_app(Settings.from_env(require_provider_keys=False), trusted_proxy_host="frontend")
    original_generate = MockProvider.generate

    def generate(self, request):
        if mode() == "provider_error":
            raise ProviderResponseError("Mock generation failure")
        return original_generate(self, request)

    start_http_server(9100, addr="0.0.0.0", registry=app.state.metrics.registry)
    with (patch.object(MockProvider, "generate", generate),
          patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("No real AI HTTP")),
          patch("httpx.AsyncHTTPTransport.handle_async_request", side_effect=AssertionError("No real AI HTTP"))):
        uvicorn.run(app, host="0.0.0.0", port=8000, workers=1, proxy_headers=False,
                    server_header=False, root_path="/api", log_config=safe_log_config())
