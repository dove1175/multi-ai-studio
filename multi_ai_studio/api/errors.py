"""Translate application failures without reflecting secrets or raw vendor errors."""

from fastapi import FastAPI, Request
from multi_ai_studio.chatgpt.errors import ChatGPTError
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from multi_ai_studio.domain.exceptions import (
    ConversationConflictError, AssignmentReviewRequiredError, ConversationNotFoundError, ExecutionConflictError,
    ProviderAuthenticationError, ProviderConnectionError, ProviderNotAllowedError,
    ProviderNotFoundError, ProviderOutputLimitError, ProviderRateLimitError,
    ProviderResponseError, InvalidAssignmentError, ProviderTimeoutError, StorageConnectionError,
    StorageTransactionError, StudioError, ProviderQuotaExhaustedError,
)


class ProviderConfigurationError(Exception):
    """The selected provider cannot be configured using the server's settings."""


def error_response(status: int, code: str, message: str, details=None) -> JSONResponse:
    error = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return JSONResponse(status_code=status, content={"error": error})


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ExecutionConflictError)
    async def execution_conflict(request: Request, exc: ExecutionConflictError):
        content={"code":"execution_conflict","message":"수락된 실행 상태를 확인하세요. 자동 재실행하지 않습니다."}
        if exc.request_id:content["request_id"]=exc.request_id
        return JSONResponse(status_code=409,content={"error":content},headers={"Cache-Control":"no-store"})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        allowed = {
            "body", "query", "path", "prompt", "provider", "planner_provider",
            "reviewer_provider", "mode", "conversation_id", "limit", "offset",
            "planner_model", "reviewer_model", "chatgpt_account_id", "account_id", "confirmed", "consent",
            "appointments", "office_id", "provider_id", "model_name", "system_prompt",
            "execution_order", "version", "config_version", "request_id",
            "approved", "notes", "decision", "single_office", "workflow_id", "phase",
        }
        details = [{
            "location": [part if isinstance(part, int) or part in allowed else "unknown"
                         for part in issue["loc"]],
            "type": issue["type"],
        } for issue in exc.errors()]
        return error_response(422, "validation_error", "요청 데이터 형식을 확인하세요.", details)

    @app.exception_handler(ChatGPTError)
    async def chatgpt_error(request: Request, exc: ChatGPTError):
        detail = {"code": exc.code, "message": str(exc)}
        for name, value in (("provider_http_status", exc.provider_status), ("request_id", exc.request_id),
                            ("response_shape", exc.shape), ("param", exc.param)):
            if value is not None:
                detail[name] = value
        return JSONResponse(status_code=exc.status, content={"error": detail},
                            headers={"Cache-Control": "no-store"})

    @app.exception_handler(ProviderConfigurationError)
    async def configuration_error(request: Request, exc: ProviderConfigurationError):
        return error_response(
            503, "provider_configuration_error", "선택한 AI Provider의 서버 설정을 확인하세요."
        )

    @app.exception_handler(StudioError)
    async def application_error(request: Request, exc: StudioError):
        cases = (
            (ConversationNotFoundError, 404, "conversation_not_found", "대화를 찾을 수 없습니다."),
            (AssignmentReviewRequiredError, 409, "assignment_review_required",
             "선행 답변에 의존하는 배정이 감지되었습니다. 독립 업무로 수정하거나 반려하세요. AI를 호출하지 않았습니다."),
            (ConversationConflictError, 409, "conversation_conflict",
             "대화가 변경되었습니다. 기록을 확인한 뒤 직접 다시 요청하세요."),
            (ProviderQuotaExhaustedError, 429, "provider_quota_exhausted",
             "사용량 한도 소진이 확인되어 퇴청했습니다. 회복을 확인한 뒤 직접 복귀를 요청하세요."),
            (ProviderRateLimitError, 429, "provider_rate_limit",
             "일시적 요청 속도 제한입니다. 사용량 소진으로 판단하지 않으며 자동 재시도하지 않습니다."),
            (ProviderTimeoutError, 504, "provider_timeout", "AI 요청 시간이 초과되었습니다."),
            (ProviderAuthenticationError, 502, "provider_authentication_error",
             "AI Provider 인증 또는 권한을 확인하세요."),
            (ProviderConnectionError, 502, "provider_connection_error", "AI Provider 연결에 실패했습니다."),
            (ProviderOutputLimitError, 502, "provider_output_limit",
             "토큰 한도로 응답 본문이 생성되지 않았습니다. 서버 출력 한도를 확인하세요."),
            (ProviderNotAllowedError, 503, "provider_not_allowed", "허용된 AI 모델 설정을 확인하세요."),
            (ProviderNotFoundError, 503, "provider_not_found", "AI Provider 설정을 확인하세요."),
            (InvalidAssignmentError, 502, "invalid_supervisor_assignment",
             "배정안 형식·참여 대상 또는 응답 잘림을 확인하세요. 자동 복구 호출하지 않습니다."),
            (ProviderResponseError, 502, "provider_response_error", "사용 가능한 AI 응답을 받지 못했습니다."),
            (StorageConnectionError, 503, "storage_unavailable", "저장소 연결 상태를 확인하세요."),
            (StorageTransactionError, 503, "storage_transaction_error",
             "저장소 작업에 실패했습니다. 기록을 확인한 뒤 직접 다시 요청하세요."),
        )
        for error_type, status, code, message in cases:
            if isinstance(exc, error_type):
                return error_response(status, code, message)
        return error_response(500, "internal_error", "서버 요청 처리에 실패했습니다.")

    @app.exception_handler(ValueError)
    async def invalid_value(request: Request, exc: ValueError):
        return error_response(400, "invalid_request", "요청 값을 확인하세요.")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 404:
            return error_response(404, "route_not_found", "API 경로를 찾을 수 없습니다.")
        if exc.status_code == 405:
            return error_response(405, "method_not_allowed", "지원하지 않는 HTTP 메서드입니다.")
        return error_response(exc.status_code, "http_error", "HTTP 요청을 처리하지 못했습니다.")
