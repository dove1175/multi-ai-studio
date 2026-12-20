"""Local OAuth controls expose labels/status only, never OpenAI credentials."""

import html
import re
import secrets
from uuid import UUID

from fastapi import APIRouter, Body, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import Field, field_validator

from multi_ai_studio.api.schemas import CreateConversationRequest, PublicModel
from multi_ai_studio.chatgpt.errors import ChatGPTError

router = APIRouter(tags=["ChatGPT 계정"])
COOKIE = "studio_chatgpt_oauth"
SESSION_COOKIE = "studio_chatgpt_session"
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class AccountStatus(PublicModel):
    account_id: str
    label: str
    connected: bool
    plan_usage_enabled: bool
    plan_only_confirmed: bool
    welcome_required: bool
    usage_blocked: bool


class ConnectionStatus(PublicModel):
    accounts: list[AccountStatus]
    active_account_id: str | None
    usage_url: str


class StartRequest(PublicModel):
    account_id: UUID | None = None
    consent: bool = Field(default=False, strict=True)
    retry_attempt_id: UUID | None = None


class StartResponse(PublicModel):
    attempt_id: str
    expires_at: float
    authorize_path: str


class AttemptResponse(PublicModel):
    phase: str
    error_code: str | None


class ConfirmationRequest(PublicModel):
    confirmed: bool = Field(strict=True)

    @field_validator("confirmed")
    @classmethod
    def require_confirmation(cls, value):
        if not value:
            raise ValueError("Explicit confirmation is required.")
        return value


class ModelChoice(PublicModel):
    slug: str
    display_name: str


class ModelCatalog(PublicModel):
    account_id: str
    models: list[ModelChoice]


class DisconnectResponse(PublicModel):
    local_tokens_cleared: bool
    remote_revocation_confirmed: bool
    message: str


def sessions(request):
    return request.app.state.chatgpt_sessions


@router.get("/chatgpt/status", response_model=ConnectionStatus)
def connection_status(request: Request, response: Response):
    response.headers.update(NO_STORE)
    return sessions(request).browser_status(request.cookies.get(SESSION_COOKIE))


@router.post("/chatgpt/auth/start", response_model=StartResponse)
def start_sign_in(payload: StartRequest, request: Request, response: Response):
    # OAuth's documented loopback host and this app's pre-login cookie must agree.
    if request.url.hostname != "127.0.0.1":
        raise ChatGPTError("chatgpt_state_invalid", 400)
    binding = request.cookies.get(COOKIE)
    if not isinstance(binding, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", binding):
        binding = secrets.token_urlsafe(32)
    result = sessions(request).start(binding, account_id=str(payload.account_id) if payload.account_id else None,
                                     consent=payload.consent,
                                     retry_attempt_id=str(payload.retry_attempt_id) if payload.retry_attempt_id else None)
    response.set_cookie(COOKIE, binding, max_age=600, httponly=True, samesite="lax", secure=False, path="/")
    response.headers.update(NO_STORE)
    return result


@router.get("/chatgpt/auth/authorize/{attempt_id}", include_in_schema=False)
def open_authorization(attempt_id: UUID, request: Request):
    url = sessions(request).authorize_url(str(attempt_id), request.cookies.get(COOKIE))
    return RedirectResponse(url, status_code=302, headers=NO_STORE)


@router.get("/chatgpt/auth/attempts/{attempt_id}", response_model=AttemptResponse)
def attempt_status(attempt_id: UUID, request: Request, response: Response):
    response.headers.update(NO_STORE)
    return sessions(request).attempt_status(str(attempt_id), request.cookies.get(COOKIE))


@router.post("/chatgpt/auth/attempts/{attempt_id}/cancel", response_model=AttemptResponse)
def cancel_attempt(attempt_id: UUID, request: Request, response: Response,
                   payload: CreateConversationRequest | None = Body(default=None)):
    response.headers.update(NO_STORE)
    return sessions(request).cancel(str(attempt_id), request.cookies.get(COOKIE))


@router.post("/chatgpt/accounts/{account_id}/welcome", response_model=ConnectionStatus)
def acknowledge_welcome(account_id: UUID, request: Request, response: Response,
                        payload: CreateConversationRequest | None = Body(default=None)):
    response.headers.update(NO_STORE)
    sessions(request).authorize_browser(request.cookies.get(SESSION_COOKIE), str(account_id))
    sessions(request).acknowledge_welcome(str(account_id))
    return sessions(request).browser_status(request.cookies.get(SESSION_COOKIE))


@router.get("/auth/callback", include_in_schema=False)
def authorization_callback(request: Request):
    outcome = "failed"
    session_cookie = None
    try:
        pairs = list(request.query_params.multi_items())
        allowed = {"code", "state", "client_id", "scope", "error", "error_description", "iss"}
        if (len(pairs) > 7 or len({key for key, _ in pairs}) != len(pairs)
                or any(key not in allowed or len(value) > 16000 for key, value in pairs)):
            raise ChatGPTError("chatgpt_state_invalid", 400)
        account_id = sessions(request).callback(dict(pairs), request.cookies.get(COOKIE))
        session_cookie = sessions(request).browser_session(account_id, request.cookies.get(SESSION_COOKIE))
        outcome = "completed"
    except ChatGPTError:
        pass
    response = RedirectResponse("/auth/result?outcome=" + outcome, status_code=303, headers=NO_STORE)
    if session_cookie:
        response.set_cookie(SESSION_COOKIE, session_cookie, max_age=30 * 86400, httponly=True,
                            samesite="lax", secure=False, path="/")
    return response


@router.get("/auth/result", include_in_schema=False)
def authorization_result(request: Request):
    success = request.query_params.get("outcome") == "completed"
    message = "ChatGPT 계정 연결을 확인했습니다." if success else "ChatGPT 계정 연결을 완료하지 못했습니다."
    body = (
        '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
        '<title>ChatGPT 연결 결과</title><main><h1>' + html.escape(message) +
        '</h1><p>이 창을 닫고 기존 스튜디오 창에서 계정 상태를 새로고침하세요.</p>'
        '<p>연결 후에는 ChatGPT 설정에서 이 앱의 크레딧 사용을 끄고 구독 이용량만 사용하도록 확인하세요.</p></main></html>'
    )
    return HTMLResponse(body, headers={
        **NO_STORE, "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/chatgpt/models", response_model=ModelCatalog)
def model_catalog(request: Request, response: Response, account_id: UUID | None = None):
    response.headers.update(NO_STORE)
    selected = sessions(request).authorize_browser(request.cookies.get(SESSION_COOKIE), str(account_id) if account_id else None)
    return sessions(request).models(account_id=selected)


@router.post("/chatgpt/accounts/{account_id}/confirm-plan", response_model=ConnectionStatus)
def confirm_plan(account_id: UUID, payload: ConfirmationRequest, request: Request, response: Response):
    response.headers.update(NO_STORE)
    sessions(request).authorize_browser(request.cookies.get(SESSION_COOKIE), str(account_id))
    sessions(request).acknowledge_plan_only(str(account_id))
    return sessions(request).browser_status(request.cookies.get(SESSION_COOKIE))


@router.post("/chatgpt/accounts/{account_id}/activate", response_model=ConnectionStatus)
def activate_account(account_id: UUID, request: Request, response: Response,
                     payload: CreateConversationRequest | None = Body(default=None)):
    response.headers.update(NO_STORE)
    sessions(request).authorize_browser(request.cookies.get(SESSION_COOKIE), str(account_id))
    sessions(request).activate(str(account_id))
    return sessions(request).browser_status(request.cookies.get(SESSION_COOKIE))


@router.post("/chatgpt/accounts/{account_id}/resume", response_model=ConnectionStatus)
def resume_after_usage_check(account_id: UUID, request: Request, response: Response,
                             payload: CreateConversationRequest | None = Body(default=None)):
    response.headers.update(NO_STORE)
    sessions(request).authorize_browser(request.cookies.get(SESSION_COOKIE), str(account_id))
    sessions(request).resume(str(account_id))
    return sessions(request).browser_status(request.cookies.get(SESSION_COOKIE))


@router.post("/chatgpt/accounts/{account_id}/disconnect", response_model=DisconnectResponse)
def disconnect_account(account_id: UUID, request: Request, response: Response,
                       payload: CreateConversationRequest | None = Body(default=None)):
    response.headers.update(NO_STORE)
    sessions(request).authorize_browser(request.cookies.get(SESSION_COOKIE), str(account_id))
    return sessions(request).disconnect(str(account_id))
