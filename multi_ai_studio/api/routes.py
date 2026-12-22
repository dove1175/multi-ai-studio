"""Synchronous endpoints run existing blocking services in FastAPI's thread pool."""

from dataclasses import replace
from uuid import UUID

from fastapi import APIRouter, Body, Query, Request, Response

from multi_ai_studio.api.errors import ProviderConfigurationError
from multi_ai_studio.domain.annals import Annal
from multi_ai_studio.api.schemas import RenameConversationRequest, AnnalDecisionRequest
from multi_ai_studio.api.schemas import (
    ConversationPageResponse, ConversationResponse, ConversationSummaryResponse,
    CreateConversationRequest, ErrorResponse, HealthResponse, MessageResponse,
    TurnRequest, TurnResponse, TimelyModelCatalog,
)
from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.providers.timely import TimelyProvider
from multi_ai_studio.providers.timely_claude import TimelyClaudeProvider
from multi_ai_studio.providers.timely_gemini import TimelyGeminiProvider
from multi_ai_studio.providers.timely_solar import TimelySolarProvider

router = APIRouter(responses={
    status: {"model": ErrorResponse} for status in (400, 403, 404, 409, 422, 429, 500, 502, 503, 504)
})


@router.get("/health", response_model=HealthResponse, tags=["상태"])
def health(request: Request):
    request.app.state.repository.check_connection()
    return HealthResponse(status="ok", storage=request.app.state.settings.storage_id)


@router.get("/providers/timely/models", response_model=TimelyModelCatalog, tags=["AI 실행"])
def timely_models(request: Request, response: Response):
    settings = request.app.state.settings
    if not settings.timely_api_key.strip():
        raise ProviderConfigurationError()
    response.headers["Cache-Control"] = "no-store"
    provider = TimelyProvider(settings.timely_api_key,
                              timeout_seconds=settings.timely_timeout_seconds)
    return {"models": provider.list_models()}


@router.get("/providers/timely_claude/models", response_model=TimelyModelCatalog, tags=["AI 실행"])
def timely_claude_models(request: Request, response: Response):
    settings = request.app.state.settings
    if not settings.timely_api_key.strip():
        raise ProviderConfigurationError()
    response.headers["Cache-Control"] = "no-store"
    provider = TimelyClaudeProvider(settings.timely_api_key,
                                    timeout_seconds=settings.timely_timeout_seconds,
                                    max_tokens=settings.timely_claude_max_tokens)
    return {"models": provider.list_models()}


@router.get("/providers/timely_gemini/models", response_model=TimelyModelCatalog, tags=["AI 실행"])
def timely_gemini_models(request: Request, response: Response):
    settings = request.app.state.settings
    if not settings.timely_api_key.strip():
        raise ProviderConfigurationError()
    response.headers["Cache-Control"] = "no-store"
    provider = TimelyGeminiProvider(settings.timely_api_key,
                                    timeout_seconds=settings.timely_timeout_seconds,
                                    max_output_tokens=settings.timely_gemini_max_output_tokens)
    return {"models": provider.list_models()}


@router.get("/providers/timely_solar/models", response_model=TimelyModelCatalog, tags=["AI 실행"])
def timely_solar_models(request: Request, response: Response):
    settings = request.app.state.settings
    if not settings.timely_api_key.strip():
        raise ProviderConfigurationError()
    response.headers["Cache-Control"] = "no-store"
    provider = TimelySolarProvider(settings.timely_api_key,
                                   timeout_seconds=settings.timely_timeout_seconds,
                                   max_tokens=settings.timely_solar_max_tokens)
    return {"models": provider.list_models()}


@router.post("/conversations", response_model=ConversationResponse, status_code=201, tags=["대화"])
def create_conversation(
    request: Request, payload: CreateConversationRequest | None = Body(default=None),
):
    return ConversationResponse.model_validate(request.app.state.repository.create())


@router.patch("/conversations/{conversation_id}", response_model=ConversationResponse, tags=["대화"])
def rename_conversation(conversation_id: UUID, payload: RenameConversationRequest, request: Request):
    return request.app.state.repository.rename(str(conversation_id), payload.title)


@router.delete("/conversations/{conversation_id}", status_code=204, tags=["대화"])
def delete_conversation(conversation_id: UUID, request: Request):
    request.app.state.repository.delete(str(conversation_id))
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/annals", response_model=list[Annal], tags=["실록"])
def list_annals(conversation_id: UUID, request: Request):
    return request.app.state.repository.list_annals(str(conversation_id))


@router.patch("/conversations/{conversation_id}/annals/{annal_id}", response_model=Annal, tags=["실록"])
def decide_annal(conversation_id: UUID, annal_id: UUID, payload: AnnalDecisionRequest, request: Request):
    return request.app.state.repository.decide_annal(str(conversation_id), str(annal_id), payload.king_decision)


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
def run_turn(conversation_id: UUID, payload: TurnRequest, request: Request, response: Response):
    from multi_ai_studio.api.executions import begin
    from multi_ai_studio.services.distributed import replay
    room=str(conversation_id)
    claim,old,_=begin(request,room,payload,'messages',response)
    if old:return replay(request.app.state.repository,room,old)
    try:return _run_turn(conversation_id,payload,request,claim)
    finally:
        if claim:claim.finish()

def _run_turn(conversation_id: UUID, payload: TurnRequest, request: Request, claim=None):
    base = request.app.state.settings
    planner = payload.planner_provider or payload.provider or base.planner_provider
    reviewer = (
        planner if payload.mode == "single"
        else payload.reviewer_provider or payload.provider or base.reviewer_provider
    )
    try:
        selected = replace(
            base, planner_provider_id=planner, reviewer_provider_id=reviewer,
            require_provider_keys=True, planner_model_name=payload.planner_model,
            reviewer_model_name=payload.reviewer_model,
            chatgpt_account_id=str(payload.chatgpt_account_id) if payload.chatgpt_account_id else None,
        )
    except ValueError:
        raise ProviderConfigurationError() from None
    selectable_models = ("chatgpt", "timely", "timely_claude", "timely_gemini", "timely_solar")
    if ((payload.planner_model is not None and planner not in selectable_models)
            or (payload.reviewer_model is not None and reviewer not in selectable_models)):
        raise ValueError("Model overrides require ChatGPT or Timely.")
    if "chatgpt" in selected.required_provider_ids:
        account_id = request.app.state.chatgpt_sessions.authorize_browser(
            request.cookies.get("studio_chatgpt_session"), selected.chatgpt_account_id
        )
        selected = replace(selected, chatgpt_account_id=account_id, require_provider_keys=True)
    service = build_service(selected, repository=claim.scoped if claim else request.app.state.repository,
                            chatgpt_sessions=request.app.state.chatgpt_sessions,
                            metrics=request.app.state.metrics)
    agents = build_agents(selected)
    if payload.mode == "single":
        agents = agents[:1]
    result = service.run_turn(str(conversation_id), payload.prompt, agents, **({"cancelled":claim.lost.is_set} if claim else {}))
    return TurnResponse(
        conversation_id=result.conversation_id, version=result.version,
        messages=[MessageResponse.model_validate(message) for message in result.messages],
        warnings=["토큰 한도로 일부 응답이 잘렸습니다."]
        if any(message.is_truncated for message in result.messages) else [],
    )
