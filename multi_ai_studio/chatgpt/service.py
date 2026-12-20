"""One-time OAuth transactions and protected, serialized ChatGPT sessions."""

import base64
from dataclasses import dataclass
import hashlib
import math
from datetime import datetime
import re
import secrets
import threading
import time
from urllib.parse import urlencode
from uuid import uuid4

from multi_ai_studio.chatgpt.client import OAuthHttp, TokenRequestError
from multi_ai_studio.chatgpt.config import ChatGPTConfig, ISSUER, RESOURCE, SCOPES, USAGE_URL
from multi_ai_studio.chatgpt.errors import ChatGPTError, TERMINAL_REFRESH_ERRORS
from multi_ai_studio.chatgpt.vault import CredentialVault


@dataclass(repr=False)
class PendingSignIn:
    attempt_id: str
    state: str
    nonce: str
    verifier: str
    browser_binding: str
    client_id: str
    account_id: str | None
    host_id: str
    redirect_uri: str
    epoch: int
    expires_at: float
    consent: bool = False
    phase: str = "pending"
    error_code: str | None = None


@dataclass(frozen=True, repr=False)
class AccessGrant:
    account_id: str
    access_token: str
    epoch: int


def _text(value, maximum=64_000):
    return isinstance(value, str) and 0 < len(value) <= maximum and not any(c.isspace() for c in value)


def _refresh_timestamp(value):
    if value is None:
        return None
    try:
        if type(value) in (int, float):
            result = float(value)
        elif isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError
            result = parsed.timestamp()
        else:
            raise ValueError
        if not math.isfinite(result) or result < 0:
            raise ValueError
        return result
    except (ValueError, TypeError, OverflowError):
        raise ChatGPTError("chatgpt_auth_failed", 401) from None


def _tokens(data, *, previous=None):
    if not isinstance(data, dict) or not _text(data.get("access_token")):
        raise ChatGPTError("chatgpt_auth_failed", 401)
    if not isinstance(data.get("token_type"), str) or data["token_type"].lower() != "bearer":
        raise ChatGPTError("chatgpt_auth_failed", 401)
    lifetime = data.get("expires_in")
    if type(lifetime) is not int or not 0 < lifetime <= 86400:
        raise ChatGPTError("chatgpt_auth_failed", 401)
    scope = data.get("scope")
    if scope is None and previous is not None:
        scopes = previous["scopes"]
    elif isinstance(scope, str):
        scopes = list(dict.fromkeys(scope.split()))
    elif scope is None:
        scopes = []
    else:
        raise ChatGPTError("chatgpt_auth_failed", 401)
    refresh = data.get("refresh_token")
    if not _text(refresh) and not (refresh is None and previous is None and "offline_access" not in scopes):
        raise ChatGPTError("chatgpt_auth_failed", 401)
    id_token = data.get("id_token") or (previous or {}).get("id_token")
    if not _text(id_token):
        raise ChatGPTError("chatgpt_auth_failed", 401)
    earliest = data.get("earliest_refresh_at")
    return {
        "access_token": data["access_token"], "refresh_token": refresh,
        "id_token": id_token, "scopes": scopes, "expires_at": time.time() + lifetime,
        "earliest_refresh_at": _refresh_timestamp(earliest),
        "nonce": (previous or {}).get("nonce"),
    }


class ChatGPTSessions:
    def __init__(self, config: ChatGPTConfig, *, vault=None, http=None):
        self.config = config
        self.vault = vault or CredentialVault(config.directory)
        self.http = http or OAuthHttp(timeout_seconds=config.timeout_seconds)
        self._pending = {}
        self._pending_lock = threading.RLock()

    def status(self):
        with self.vault.locked() as store:
            accounts = []
            for account_id, account in store["accounts"].items():
                tokens = account.get("tokens")
                accounts.append({
                    "account_id": account_id, "label": account["label"],
                    "connected": bool(tokens) and not account.get("revoking", False),
                    "plan_usage_enabled": bool(tokens and "chatgpt.tokens.use.direct" in tokens["scopes"]
                                               and "resource.invoke" in tokens["scopes"]),
                    "plan_only_confirmed": bool(account.get("plan_only_confirmed")),
                    "welcome_required": not account.get("welcome_seen", False),
                    "usage_blocked": bool(account.get("usage_blocked")),
                })
            return {"accounts": accounts, "active_account_id": store["active_id"], "usage_url": USAGE_URL}

    def start(self, browser_binding, *, account_id=None, consent=False, retry_attempt_id=None):
        self.http.metadata()  # No registration/inference occurs here.
        with self._pending_lock:
            now = time.time()
            self._pending = {key: value for key, value in self._pending.items() if value.expires_at > now}
            if len(self._pending) >= 16:
                raise ChatGPTError("chatgpt_state_invalid", 429)
            retained_client = None
            if retry_attempt_id is not None:
                previous = self._attempt(retry_attempt_id, browser_binding)
                if previous.phase != "failed" or previous.account_id != account_id:
                    raise ChatGPTError("chatgpt_state_invalid", 400)
                if previous.client_id != "dynamic_agent_client":
                    retained_client = previous.client_id
            with self.vault.locked() as store:
                if account_id is not None and account_id not in store["accounts"]:
                    raise ChatGPTError("chatgpt_authentication_required", 404)
                if not store["host_id"]:
                    store["host_id"] = "urn:uuid:" + str(uuid4())
                account = store["accounts"].get(account_id)
                pending = PendingSignIn(
                    attempt_id=str(uuid4()), state=secrets.token_urlsafe(32),
                    nonce=secrets.token_urlsafe(32), verifier=secrets.token_urlsafe(64),
                    browser_binding=browser_binding,
                    client_id=account["client_id"] if account else retained_client or "dynamic_agent_client",
                    account_id=account_id, host_id=store["host_id"],
                    redirect_uri=self.config.redirect_uri, epoch=store["epoch"],
                    expires_at=now + 600, consent=consent,
                )
            self._pending[pending.attempt_id] = pending
            return {"attempt_id": pending.attempt_id, "expires_at": pending.expires_at,
                    "authorize_path": "/api/chatgpt/auth/authorize/" + pending.attempt_id}

    def _attempt(self, attempt_id, binding):
        pending = self._pending.get(attempt_id)
        if (pending is None or pending.expires_at <= time.time() or not isinstance(binding, str) or not binding.isascii()
                or not secrets.compare_digest(pending.browser_binding, binding)):
            raise ChatGPTError("chatgpt_state_invalid", 400)
        return pending

    def authorize_url(self, attempt_id, binding):
        with self._pending_lock:
            pending = self._attempt(attempt_id, binding)
            if pending.phase != "pending":
                raise ChatGPTError("chatgpt_state_invalid", 400)
            digest = hashlib.sha256(pending.verifier.encode("ascii")).digest()
            params = {
                "client_id": pending.client_id, "ext_agent_host_id": pending.host_id,
                "response_type": "code", "redirect_uri": pending.redirect_uri,
                "scope": SCOPES, "resource": RESOURCE, "state": pending.state, "nonce": pending.nonce,
                "code_challenge_method": "S256",
                "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii"),
            }
            if pending.client_id == "dynamic_agent_client":
                params["agent_name_hint"] = "multi-ai-studio"
            if pending.consent:
                params["prompt"] = "consent"
            # The documented account-selector flow without login hints avoids sending
            # any retained ID token through the browser or an authorization URL.
            return self.http.metadata()["authorization_endpoint"] + "?" + urlencode(params)

    def attempt_status(self, attempt_id, binding):
        with self._pending_lock:
            pending = self._attempt(attempt_id, binding)
            return {"phase": pending.phase, "error_code": pending.error_code}

    def callback(self, parameters, binding):
        state = parameters.get("state")
        if not isinstance(state, str) or not state.isascii() or len(state) > 200:
            raise ChatGPTError("chatgpt_state_invalid", 400)
        with self._pending_lock:
            candidates = [value for value in self._pending.values() if secrets.compare_digest(value.state, state)]
            if len(candidates) != 1:
                raise ChatGPTError("chatgpt_state_invalid", 400)
            pending = self._attempt(candidates[0].attempt_id, binding)
            if pending.phase != "pending":
                raise ChatGPTError("chatgpt_state_invalid", 400)
            pending.phase = "exchanging"  # Atomic single-use consumption.
        try:
            if parameters.get("error"):
                raise ChatGPTError("chatgpt_permission_required", 403)
            if parameters.get("iss") not in (None, ISSUER):
                raise ChatGPTError("chatgpt_auth_failed", 401)
            supplied_id = parameters.get("client_id")
            if pending.client_id == "dynamic_agent_client":
                if not isinstance(supplied_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", supplied_id) or supplied_id == "dynamic_agent_client":
                    raise ChatGPTError("chatgpt_auth_failed", 401)
                client_id = supplied_id
            else:
                if supplied_id not in (None, pending.client_id):
                    raise ChatGPTError("chatgpt_auth_failed", 401)
                client_id = pending.client_id
            code = parameters.get("code")
            if not _text(code, 16000):
                raise ChatGPTError("chatgpt_auth_failed", 401)
            # Retain an issued registration even if this code exchange is invalid.
            # It is not made active until a signed identity is validated.
            pending.client_id = client_id
            response = self.http.token({
                "grant_type": "authorization_code", "client_id": client_id, "code": code,
                "code_verifier": pending.verifier, "redirect_uri": pending.redirect_uri,
            })
            tokens = _tokens(response)
            subject = self.http.validate_id_token(tokens["id_token"], client_id, nonce=pending.nonce)
            tokens["nonce"] = pending.nonce
            with self.vault.locked() as store:
                if store["epoch"] != pending.epoch or pending.phase != "exchanging":
                    raise ChatGPTError("chatgpt_account_changed", 409)
                if pending.account_id:
                    account = store["accounts"].get(pending.account_id)
                    if account is None or account["client_id"] != client_id or account["subject"] != subject:
                        raise ChatGPTError("chatgpt_auth_failed", 401)
                    account_id = pending.account_id
                else:
                    matches = [key for key, account in store["accounts"].items()
                               if account["client_id"] == client_id and account["subject"] == subject]
                    account_id = matches[0] if matches else str(uuid4())
                    if account_id not in store["accounts"]:
                        store["accounts"][account_id] = {
                            "label": "ChatGPT 계정 " + str(len(store["accounts"]) + 1),
                            "issuer": ISSUER, "client_id": client_id, "subject": subject,
                        }
                    account = store["accounts"][account_id]
                account.update(tokens=tokens, plan_only_confirmed=False, usage_blocked=False, revoking=False)
                store["active_id"] = account_id
                store["epoch"] += 1
            pending.phase = "completed"
            return account_id
        except ChatGPTError as error:
            pending.phase, pending.error_code = "failed", error.code
            raise
        finally:
            pending.verifier = ""
            pending.nonce = ""

    def cancel(self, attempt_id, binding):
        with self._pending_lock:
            pending = self._attempt(attempt_id, binding)
            pending.phase = "cancelled"
            pending.verifier = pending.nonce = ""
        return {"phase": "cancelled", "error_code": None}

    def acknowledge_welcome(self, account_id):
        with self.vault.locked() as store:
            self._active(store, account_id)["welcome_seen"] = True
        return self.status()

    def acknowledge_plan_only(self, account_id):
        with self.vault.locked() as store:
            account = self._active(store, account_id)
            if "chatgpt.tokens.use.direct" not in account["tokens"]["scopes"]:
                raise ChatGPTError("chatgpt_permission_required", 403)
            account.update(plan_only_confirmed=True, welcome_seen=True)
        return self.status()

    @staticmethod
    def _active(store, expected=None):
        account_id = store["active_id"]
        if expected is not None and account_id != expected:
            raise ChatGPTError("chatgpt_account_changed", 409)
        account = store["accounts"].get(account_id)
        if account is None or not account.get("tokens") or account.get("revoking"):
            raise ChatGPTError("chatgpt_authentication_required", 401)
        return account

    def activate(self, account_id):
        with self.vault.locked() as store:
            account = store["accounts"].get(account_id)
            if not account or not account.get("tokens") or account.get("revoking"):
                raise ChatGPTError("chatgpt_authentication_required", 401)
            store["active_id"] = account_id
            store["epoch"] += 1
        return self.status()

    def token(self, *, account_id=None, inference=False):
        terminal_error = None
        grant = None
        with self.vault.locked() as store:
            account = self._active(store, account_id)
            tokens = account["tokens"]
            if not {"chatgpt.tokens.use.direct", "resource.invoke"}.issubset(tokens["scopes"]):
                raise ChatGPTError("chatgpt_permission_required", 403)
            if inference and not account.get("plan_only_confirmed"):
                raise ChatGPTError("chatgpt_plan_confirmation_required", 403)
            if inference and account.get("usage_blocked"):
                raise ChatGPTError("subscription_sharing_usage_limit_exceeded", 429)
            if tokens["expires_at"] <= time.time() + 60:
                earliest = tokens.get("earliest_refresh_at")
                if earliest is not None and earliest > time.time():
                    if tokens["expires_at"] <= time.time():
                        raise ChatGPTError("chatgpt_refresh_not_ready", 409)
                else:
                    if not tokens.get("refresh_token"):
                        raise ChatGPTError("chatgpt_authentication_required", 401)
                    try:
                        response = self.http.token({
                            "grant_type": "refresh_token", "client_id": account["client_id"],
                            "refresh_token": tokens["refresh_token"],
                        })
                        replacement = _tokens(response, previous=tokens)
                        if response.get("id_token"):
                            self.http.validate_id_token(
                                replacement["id_token"], account["client_id"], nonce=tokens.get("nonce"),
                                subject=account["subject"], require_nonce=False,
                            )
                        account["tokens"] = tokens = replacement
                    except TokenRequestError as error:
                        if error.oauth_code in TERMINAL_REFRESH_ERRORS:
                            account.update(tokens=None, plan_only_confirmed=False)
                            store["epoch"] += 1
                            terminal_error = error
                        else:
                            raise
            if terminal_error is None:
                if not {"chatgpt.tokens.use.direct", "resource.invoke"}.issubset(tokens["scopes"]):
                    terminal_error = ChatGPTError("chatgpt_permission_required", 403)
                else:
                    grant = AccessGrant(store["active_id"], tokens["access_token"], store["epoch"])
        if terminal_error:
            raise terminal_error
        return grant

    def check_grant(self, grant):
        with self.vault.locked() as store:
            self._active(store, grant.account_id)
            if grant.epoch != store["epoch"]:
                raise ChatGPTError("chatgpt_account_changed", 409)

    def models(self, *, account_id=None):
        grant = self.token(account_id=account_id)
        self.check_grant(grant)
        try:
            models = self.http.models(grant.access_token)
        except ChatGPTError as error:
            self.note_failure(grant.account_id, error)
            raise
        self.check_grant(grant)
        return {"account_id": grant.account_id, "models": models}

    def browser_session(self, account_id, previous=None):
        """An app session cookie is distinct from OpenAI access/refresh/ID tokens."""
        with self.vault.locked() as store:
            known = store.setdefault("browser_sessions", {})
            now = time.time()
            known = {key: value for key, value in known.items() if value["expires_at"] > now}
            store["browser_sessions"] = known
            previous_hash = hashlib.sha256(previous.encode()).hexdigest() if isinstance(previous, str) else None
            session = known.get(previous_hash)
            cookie = previous if session else secrets.token_urlsafe(32)
            if session is None:
                session = {"accounts": [], "expires_at": now + 30 * 86400}
            if account_id not in session["accounts"]:
                session["accounts"].append(account_id)
            session["expires_at"] = now + 30 * 86400
            known[hashlib.sha256(cookie.encode()).hexdigest()] = session
            return cookie

    @staticmethod
    def _browser_accounts(store, cookie):
        if not isinstance(cookie, str) or len(cookie) != 43:
            return set()
        record = store.get("browser_sessions", {}).get(hashlib.sha256(cookie.encode()).hexdigest())
        if not record or record["expires_at"] <= time.time():
            return set()
        return set(record["accounts"])

    def authorize_browser(self, cookie, account_id=None):
        with self.vault.locked() as store:
            selected = account_id or store["active_id"]
            if selected not in self._browser_accounts(store, cookie):
                raise ChatGPTError("chatgpt_authentication_required", 401)
            return selected

    def browser_status(self, cookie):
        result = self.status()
        with self.vault.locked() as store:
            allowed = self._browser_accounts(store, cookie)
        if result["active_account_id"] not in allowed:
            result["active_account_id"] = None
        for account in result["accounts"]:
            if account["account_id"] not in allowed:
                for field in ("connected", "plan_usage_enabled", "plan_only_confirmed", "welcome_required", "usage_blocked"):
                    account[field] = False
        return result

    def note_failure(self, account_id, error):
        if error.code == "subscription_sharing_usage_limit_exceeded":
            with self.vault.locked() as store:
                if account_id in store["accounts"]:
                    store["accounts"][account_id]["usage_blocked"] = True

    def resume(self, account_id):
        with self.vault.locked() as store:
            account = self._active(store, account_id)
            account["usage_blocked"] = False
        return self.status()

    def disconnect(self, account_id):
        with self.vault.locked() as store:
            account = store["accounts"].get(account_id)
            if account is None:
                raise ChatGPTError("chatgpt_authentication_required", 404)
            tokens = account.get("tokens")
            client_id = account["client_id"]
            account["revoking"] = True
            for session in store.get("browser_sessions", {}).values():
                session["accounts"] = [value for value in session["accounts"] if value != account_id]
            store["epoch"] += 1
        confirmed = not tokens
        try:
            if tokens:
                confirmed = self.http.revoke(tokens["refresh_token"], client_id) if tokens.get("refresh_token") else False
        except ChatGPTError:
            confirmed = False
        finally:
            with self.vault.locked() as store:
                store["accounts"][account_id].update(tokens=None, revoking=False, plan_only_confirmed=False)
        return {
            "local_tokens_cleared": True, "remote_revocation_confirmed": confirmed,
            "message": "연결을 해제했습니다." if confirmed else
            "로컬 토큰을 삭제했지만 원격 세션 폐기를 확인하지 못했습니다. ChatGPT 설정에서도 앱 연결을 해제해 주세요.",
        }
