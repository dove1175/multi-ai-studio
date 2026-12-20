"""Non-secret runtime configuration. Tokens are never environment variables."""

import math
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

ISSUER = "https://auth.openai.com"
DISCOVERY_URL = ISSUER + "/.well-known/openid-configuration"
AUTHORIZE_URL = ISSUER + "/api/accounts/authorize"
TOKEN_URL = ISSUER + "/api/accounts/oauth/token"
JWKS_URL = ISSUER + "/.well-known/jwks.json"
REVOKE_URL = ISSUER + "/api/accounts/oauth/revoke"
RESOURCE = "https://api.openai.com/v1"
USAGE_URL = "https://chatgpt.com/settings/usage"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def default_auth_directory() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "multi-ai-studio/chatgpt-auth"
    return Path.home() / ".config/multi-ai-studio/chatgpt-auth"


@dataclass(frozen=True)
class ChatGPTConfig:
    directory: Path
    redirect_uri: str
    timeout_seconds: float = 120.0

    def __post_init__(self):
        try:
            uri = urlsplit(self.redirect_uri)
            valid = (uri.scheme == "http" and uri.hostname == "127.0.0.1"
                     and uri.port is not None and 1 <= uri.port <= 65535
                     and uri.path == "/auth/callback" and not uri.query and not uri.fragment
                     and not uri.username and not uri.password)
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ValueError("CHATGPT_REDIRECT_URI must be http://127.0.0.1:<port>/auth/callback.")
        if (type(self.timeout_seconds) not in (int, float)
                or not math.isfinite(self.timeout_seconds) or not 1 <= self.timeout_seconds <= 180):
            raise ValueError("CHATGPT_TIMEOUT_SECONDS must be between 1 and 180.")
        directory = Path(self.directory).expanduser().absolute()
        if directory.resolve().is_relative_to(PROJECT_ROOT):
            raise ValueError("ChatGPT 인증 저장소는 프로젝트 폴더 밖에 두어야 합니다.")
        object.__setattr__(self, "directory", directory)

    @classmethod
    def from_env(cls, *, api_port=8000, environ=None):
        values = {}
        if environ is None:
            values.update({k: v for k, v in dotenv_values(PROJECT_ROOT / ".env", interpolate=False,
                                                        encoding="utf-8-sig").items() if v is not None})
        values.update(os.environ if environ is None else environ)
        try:
            timeout = float(values.get("CHATGPT_TIMEOUT_SECONDS", "120"))
        except (TypeError, ValueError):
            raise ValueError("CHATGPT_TIMEOUT_SECONDS must be between 1 and 180.") from None
        return cls(
            directory=Path(values.get("CHATGPT_AUTH_DIR") or default_auth_directory()),
            redirect_uri=values.get("CHATGPT_REDIRECT_URI") or f"http://127.0.0.1:{api_port}/auth/callback",
            timeout_seconds=timeout,
        )
