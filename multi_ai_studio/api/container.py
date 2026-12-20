"""Container-only entry point; the regular CLI remains bound to loopback."""

import sys

import uvicorn
from prometheus_client import start_http_server

from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.logging import safe_log_config
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import StudioError


def main() -> int:
    try:
        settings = Settings.from_env(require_provider_keys=False)
        application = create_app(settings, trusted_proxy_host="frontend")
        # Internal metrics listener, never proxied by Nginx or host-published.
        server, thread = start_http_server(9100, addr="0.0.0.0", registry=application.state.metrics.registry)
        try:
            uvicorn.run(
                application, host="0.0.0.0", port=settings.api_port, workers=1,
                proxy_headers=False, server_header=False, root_path="/api", log_config=safe_log_config(),
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        return 0
    except (StudioError, ValueError):
        print("컨테이너 서버 설정 또는 저장소 연결을 확인하세요.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
