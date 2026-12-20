"""Run the local-only Uvicorn server with python -m multi_ai_studio.api."""

import sys

import uvicorn

from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.logging import safe_log_config
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import StudioError


def main() -> int:
    try:
        settings = Settings.from_env(require_provider_keys=False)
        uvicorn.run(
            create_app(settings), host="127.0.0.1", port=settings.api_port,
            workers=1, proxy_headers=False, server_header=False, log_config=safe_log_config(),
        )
        return 0
    except (StudioError, ValueError):
        print("서버 설정 또는 저장소 연결을 확인하세요.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
