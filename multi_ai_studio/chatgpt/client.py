"""Pinned official OAuth/OIDC endpoints; public clients have no API key/secret."""

import re
import secrets
import threading
import time

import httpx
import jwt

from multi_ai_studio.chatgpt.config import (
    AUTHORIZE_URL, DISCOVERY_URL, ISSUER, JWKS_URL, RESOURCE, REVOKE_URL, TOKEN_URL,
)
from multi_ai_studio.chatgpt.errors import ChatGPTError, MESSAGES, TERMINAL_REFRESH_ERRORS

MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}")


class TokenRequestError(ChatGPTError):
    def __init__(self, oauth_code, status):
        self.oauth_code = oauth_code if isinstance(oauth_code, str) and oauth_code in TERMINAL_REFRESH_ERRORS | {"invalid_client"} else None
        super().__init__("chatgpt_auth_failed", 401, provider_status=status, shape="error")


def response_error(data, status, *, request_id=None, shape=None):
    error = data.get("error") if isinstance(data, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    param = error.get("param") if isinstance(error, dict) else None
    selected = code if isinstance(code, str) and code in MESSAGES else (
        "chatgpt_auth_failed" if status in (401, 403) else
        "subscription_sharing_usage_limit_exceeded" if status == 429 else "chatgpt_response_error"
    )
    semantic = 429 if selected == "subscription_sharing_usage_limit_exceeded" else status
    if not 400 <= semantic <= 599:
        # An SSE error travels inside HTTP 200. Preserve that source status,
        # while using the documented error's semantic status for our API.
        semantic = {
            "subscription_sharing_user_not_eligible": 403,
            "subscription_sharing_usage_limit_exceeded": 429,
            "subscription_sharing_usage_unavailable": 503,
            "subscription_sharing_unsupported_capability": 400,
            "subscription_sharing_route_not_supported": 403,
            "subscription_sharing_invalid_user": 401,
            "chatpass_v2_scope_not_authorized": 403,
            "chatpass_v2_invalid_authorization_context": 403,
            "subscription_sharing_user_unavailable": 503,
        }.get(selected, 503 if selected.endswith("_unavailable") else 502)
    return ChatGPTError(selected, semantic, provider_status=status, request_id=request_id,
                        shape=shape or ("error" if isinstance(data, dict) and "error" in data
                                        else "detail" if isinstance(data, dict) and "detail" in data else "unknown"),
                        param=param)


class OAuthHttp:
    def __init__(self, *, timeout_seconds=120.0, transport=None):
        self.timeout_seconds = timeout_seconds
        self.transport = transport
        self._metadata = None
        self._metadata_time = 0.0
        self._lock = threading.Lock()

    def client(self, *, auth=False):
        return httpx.Client(
            timeout=min(self.timeout_seconds, 15) if auth else self.timeout_seconds,
            transport=self.transport, follow_redirects=False, trust_env=False,
        )

    def _request(self, method, url, **kwargs):
        try:
            with self.client(auth=True) as client:
                response = client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            raise ChatGPTError("chatgpt_timeout", 504) from None
        except httpx.HTTPError:
            raise ChatGPTError("chatgpt_connection_error", 502) from None
        if len(response.content) > 1_000_000:
            raise ChatGPTError("chatgpt_response_error", 502)
        return response

    @staticmethod
    def json_body(response):
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, TypeError):
            raise ChatGPTError("chatgpt_response_error", 502, provider_status=response.status_code) from None

    def metadata(self):
        with self._lock:
            if self._metadata is not None and time.monotonic() - self._metadata_time < 300:
                return self._metadata
            response = self._request("GET", DISCOVERY_URL)
            data = self.json_body(response)
            expected = {
                "issuer": ISSUER, "authorization_endpoint": AUTHORIZE_URL,
                "token_endpoint": TOKEN_URL, "jwks_uri": JWKS_URL, "revocation_endpoint": REVOKE_URL,
            }
            if response.status_code != 200 or any(data.get(key) != value for key, value in expected.items()):
                raise ChatGPTError("chatgpt_auth_failed", 502)
            self._metadata = expected
            self._metadata_time = time.monotonic()
            return expected

    def token(self, form):
        response = self._request("POST", self.metadata()["token_endpoint"], data={**form, "resource": RESOURCE})
        data = self.json_body(response)
        if response.status_code != 200:
            raise TokenRequestError(data.get("error"), response.status_code)
        return data

    def validate_id_token(self, token, client_id, *, nonce=None, subject=None, require_nonce=True):
        try:
            if not isinstance(token, str) or len(token) > 64_000:
                raise ValueError
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
                raise ValueError
            response = self._request("GET", self.metadata()["jwks_uri"])
            jwks = self.json_body(response)
            if response.status_code != 200:
                raise ValueError
            keys = [key for key in jwks.get("keys", []) if isinstance(key, dict)
                    and key.get("kid") == header["kid"] and key.get("kty") == "RSA"
                    and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"]
            if len(keys) != 1:
                raise ValueError
            claims = jwt.decode(
                token, jwt.PyJWK.from_dict(keys[0]).key, algorithms=["RS256"],
                audience=client_id, issuer=ISSUER, leeway=15,
                options={"require": ["iss", "aud", "exp", "iat", "sub"] + (["nonce"] if require_nonce else [])},
            )
            if not isinstance(claims.get("sub"), str) or not claims["sub"]:
                raise ValueError
            if claims.get("azp", client_id) != client_id:
                raise ValueError
            if isinstance(claims["aud"], list) and len(claims["aud"]) > 1 and claims.get("azp") != client_id:
                raise ValueError
            if require_nonce or "nonce" in claims:
                if not isinstance(claims.get("nonce"), str) or not isinstance(nonce, str) or not secrets.compare_digest(claims["nonce"], nonce):
                    raise ValueError
            if subject is not None and claims["sub"] != subject:
                raise ValueError
            return claims["sub"]
        except ChatGPTError:
            raise
        except (jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError):
            raise ChatGPTError("chatgpt_auth_failed", 401) from None

    def models(self, access_token):
        response = self._request("GET", RESOURCE + "/models",
                                 headers={"Authorization": "Bearer " + access_token})
        data = self.json_body(response)
        if response.status_code != 200:
            raise response_error(data, response.status_code, request_id=response.headers.get("x-request-id"))
        try:
            if not isinstance(data["models"], list):
                raise ValueError
            result = []
            seen = set()
            for model in data["models"]:
                if not isinstance(model, dict):
                    raise ValueError
                if model.get("visibility") != "list":
                    continue
                slug, name = model["slug"], model["display_name"]
                if (not isinstance(slug, str) or not MODEL_PATTERN.fullmatch(slug)
                        or not isinstance(name, str) or not name.strip() or len(name) > 200):
                    raise ValueError
                if slug not in seen:
                    result.append({"slug": slug, "display_name": name.strip()})
                    seen.add(slug)
            return result
        except (KeyError, TypeError, ValueError):
            raise ChatGPTError("chatgpt_response_error", 502) from None

    def revoke(self, refresh_token, client_id):
        response = self._request("POST", self.metadata()["revocation_endpoint"], data={
            "token": refresh_token, "token_type_hint": "refresh_token", "client_id": client_id,
        })
        return response.status_code == 200
