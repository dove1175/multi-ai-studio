"""Synchronous endpoints run existing blocking services in FastAPI's thread pool."""

from dataclasses import replace
from uuid import UUID

from fastapi import APIRouter, Body, Query, Request

from multi_ai_studio.api.errors import ProviderConfigurationError
from multi_ai_studio.api.schemas import (
    ConversationPageResponse, ConversationResponse, ConversationSummaryResponse,
    CreateConversationRequest, ErrorResponse, HealthResponse, MessageResponse,
    TurnRequest, TurnResponse,
)
from multi_ai_studio.bootstrap import build_agents, build_service

router = APIRouter(responses={
    status: {"model": ErrorResponse} for status in (400, 403, 404, 409, 422, 429, 500, 502, 503, 504)
})


@router.get("/health", response_model=HealthResponse, tags=["상태"])
def health(request: Request):
    request.app.state.repository.check_connection()
    return HealthResponse(status="ok", storage=request.app.state.settings.storage_id)


@router.post("/conversations", response_model=ConversationResponse, status_code=201, tags=["대화"])
def create_conversation(
    request: Request, payload: CreateConversationRequest | None = Body(default=None),
):
    return ConversationResponse.model_validate(request.app.state.repository.create())


@router.get("/conversations", response_model=ConversationPageResponse, tags=["대화"])
def list_conversations(
    request: Request, limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    conversations = request.app.state.repository.list_conversations(limit=limit, offset=offset)
    return ConversationPageResponse(
        items=[ConversationSummaryResponse.model_validate(item) for item in conversations],
        limit=limit, offset=offset,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse, tags=["대화"])
def get_conversation(conversation_id: UUID, request: Request):
    return ConversationResponse.model_validate(
        request.app.state.repository.get(str(conversation_id))
    )


@router.post(
    "/conversations/{conversation_id}/messages", response_model=TurnResponse, tags=["AI 실행"],
    summary="질문하거나 Planner·Reviewer 협업을 실행하고 같은 대화에 저장",
)
def run_turn(conversation_id: UUID, payload: TurnRequest, request: Request):
    base = request.app.state.settings
    planner = payload.planner_provider or payload.provider or base.planner_provider
    reviewer = (
        planner if payload.mode == "single"
        else payload.reviewer_provider or payload.provider or base.reviewer_provider
    )
    try:
        selected = replace(
            base, planner_provider_id=planner, reviewer_provider_id=reviewer,
            require_provider_keys=True,
        )
    except ValueError:
        raise ProviderConfigurationError() from None
    service = build_service(selected, repository=request.app.state.repository)
    agents = build_agents(selected)
    if payload.mode == "single":
        agents = agents[:1]
    result = service.run_turn(str(conversation_id), payload.prompt, agents)
    return TurnResponse(
        conversation_id=result.conversation_id, version=result.version,
        messages=[MessageResponse.model_validate(message) for message in result.messages],
        warnings=["토큰 한도로 일부 응답이 잘렸습니다."]
        if any(message.is_truncated for message in result.messages) else [],
    )
