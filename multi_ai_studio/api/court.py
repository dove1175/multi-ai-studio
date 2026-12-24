"""Explicit court configuration, dry-run estimates and selected-only execution."""

from dataclasses import replace
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import Field, model_validator

from multi_ai_studio.api.court_progress import stream_execution
from multi_ai_studio.api.errors import ProviderConfigurationError
from multi_ai_studio.api.schemas import MessageResponse, PublicModel, ProviderName, TurnResponse
from multi_ai_studio.bootstrap import build_service
from multi_ai_studio.domain.court import Appointment, CourtConfig, OFFICES, execution_plan
from multi_ai_studio.domain.exceptions import ConversationConflictError
from multi_ai_studio.domain.usage import account_scope, summarize

OfficeId = Literal["yeonguijeong", "jwauijeong", "uuijeong", "ijo", "hojo", "yejo",
                   "byeongjo", "hyeongjo", "gongjo", "sagwan"]


class AppointmentPayload(PublicModel):
    office_id: OfficeId
    provider_id: ProviderName
    model_name: str = Field(min_length=1, max_length=200, strict=True)
    system_prompt: str = Field(min_length=1, max_length=16000, strict=True)


class CourtPayload(PublicModel):
    appointments: list[AppointmentPayload] = Field(min_length=10, max_length=10)
    execution_order: list[OfficeId] = Field(max_length=10)
    version: int = Field(ge=0, strict=True)
    auto_summary: bool = Field(default=False, strict=True)

    def domain(self) -> CourtConfig:
        return CourtConfig(tuple(Appointment(**item.model_dump()) for item in self.appointments),
                           tuple(self.execution_order), self.version, self.auto_summary)

    @model_validator(mode="after")
    def validate_court(self):
        self.domain()
        return self


class MeetingRequest(PublicModel):
    request_id: UUID | None = None
    prompt: str = Field(min_length=1, max_length=16000, strict=True)
    config_version: int = Field(ge=0, strict=True)
    chatgpt_account_id: UUID | None = None

    @model_validator(mode="after")
    def validate_prompt(self):
        if not self.prompt.strip():
            raise ValueError("prompt must not be blank.")
        return self


class StreamMeetingRequest(MeetingRequest):
    request_id: UUID


class PlanResponse(PublicModel):
    config_version: int
    execution_order: list[OfficeId]
    ai_count: int
    generation_calls: int
    minimum_catalog_calls: int
    minimum_http_calls: int
    catalog_calls_may_paginate: bool


router = APIRouter(tags=["조선 관직 협업"])


def usage_account(request, account_id):
    if account_id is None:
        return None
    return request.app.state.chatgpt_sessions.authorize_browser(
        request.cookies.get("studio_chatgpt_session"), str(account_id))


@router.get("/usage")
def usage_totals(request: Request):
    return {"timezone":"UTC", "week_starts":"Monday", "observed_only":True,
            "groups":summarize(request.app.state.repository.list_usage())}


@router.get("/conversations/{conversation_id}/court/usage")
def court_usage(conversation_id: UUID, request: Request, chatgpt_account_id: UUID | None = None):
    repository = request.app.state.repository
    config = repository.get_court(str(conversation_id))
    account = usage_account(request, chatgpt_account_id)
    return {"offices": [{"office_id":item.office_id,
        "account_scope":account_scope(item.provider_id, account),
        "block":repository.get_usage_block(account_scope(item.provider_id, account)),
        "recovery_check_supported":False} for item in config.appointments],
        "groups":summarize(repository.list_usage()), "timezone":"UTC"}


class ReturnRequest(PublicModel):
    recovery_confirmed: bool = Field(default=False, strict=True)
    chatgpt_account_id: UUID | None = None


@router.post("/conversations/{conversation_id}/court/offices/{office_id}/return")
def return_office(conversation_id: UUID, office_id: OfficeId, payload: ReturnRequest, request: Request):
    repository = request.app.state.repository
    config = repository.get_court(str(conversation_id))
    item = next(item for item in config.appointments if item.office_id == office_id)
    account = usage_account(request, payload.chatgpt_account_id)
    scope = account_scope(item.provider_id, account)
    if not payload.recovery_confirmed:
        return {"returned":False, "message":"공식 사용량 화면에서 한도 회복을 확인한 뒤 직접 복귀를 승인하세요. 확인용 AI 호출은 하지 않습니다."}
    repository.set_usage_block(scope, None)
    return {"returned":True, "message":"사용자 회복 확인으로 복귀했습니다. 회의는 자동 실행하지 않습니다."}


@router.get("/court/offices")
def offices():
    return {"sovereign": {"name": "국왕", "role": "사용자, 최종 의사결정"},
            "offices": [{"office_id": key, "name": name, "role": role}
                        for key, (name, role) in OFFICES.items()]}


@router.get("/conversations/{conversation_id}/court", response_model=CourtPayload)
def get_court(conversation_id: UUID, request: Request):
    return request.app.state.repository.get_court(str(conversation_id))


@router.put("/conversations/{conversation_id}/court", response_model=CourtPayload)
def save_court(conversation_id: UUID, payload: CourtPayload, request: Request):
    return request.app.state.repository.save_court(str(conversation_id), payload.domain())


@router.get("/conversations/{conversation_id}/court/plan", response_model=PlanResponse)
def plan(conversation_id: UUID, request: Request):
    return execution_plan(request.app.state.repository.get_court(str(conversation_id)))


def prepare_meeting(conversation_id: UUID, payload: MeetingRequest, request: Request, repository=None):
    source = repository if repository is not None else request.app.state.repository
    config = source.get_court(str(conversation_id))
    if config.version != payload.config_version:
        raise ConversationConflictError("Court configuration changed; reload before running.")
    selected = config.selected()
    if not selected:
        raise ConversationConflictError("회의에 참여할 신하를 먼저 선택하고 저장하세요.")
    providers = tuple(dict.fromkeys(item.provider_id for item in selected))
    base = request.app.state.settings
    # Remove legacy planner/reviewer selection from this execution entirely.
    settings = replace(base, provider_id="mock", planner_provider_id="mock",
                       reviewer_provider_id="mock", require_provider_keys=False,
                       gemini_model="gemini-3.1-flash-lite", groq_model="openai/gpt-oss-120b",
                       chatgpt_account_id=None)
    try:
        for provider in providers:
            replace(settings, planner_provider_id=provider, reviewer_provider_id=provider,
                    require_provider_keys=True)
    except ValueError:
        raise ProviderConfigurationError() from None
    if "chatgpt" in providers:
        account = request.app.state.chatgpt_sessions.authorize_browser(
            request.cookies.get("studio_chatgpt_session"),
            str(payload.chatgpt_account_id) if payload.chatgpt_account_id else None,
        )
        settings = replace(settings, chatgpt_account_id=account, require_provider_keys=False)
    service = build_service(settings, repository=repository if repository is not None else request.app.state.repository,
                            chatgpt_sessions=request.app.state.chatgpt_sessions,
                            provider_ids=providers, metrics=request.app.state.metrics)
    service.usage_account_id = settings.chatgpt_account_id
    for item in selected:
        if request.app.state.repository.get_usage_block(account_scope(item.provider_id, settings.chatgpt_account_id)):
            raise ConversationConflictError("사용량 한도로 퇴청한 신하가 있습니다. 한도 회복을 확인한 뒤 복귀를 요청하세요.")
    return service, tuple(item.agent() for item in selected)


def serialize_turn(result):
    return TurnResponse(
        conversation_id=result.conversation_id, version=result.version,
        messages=[MessageResponse.model_validate(item) for item in result.messages],
        warnings=["토큰 한도로 일부 응답이 잘렸습니다."] if any(item.is_truncated for item in result.messages) else [],
    )


@router.post("/conversations/{conversation_id}/court/meetings", response_model=TurnResponse)
def meeting(conversation_id: UUID, payload: MeetingRequest, request: Request, response:Response):
    from multi_ai_studio.api.executions import begin
    from multi_ai_studio.services.distributed import replay
    room=str(conversation_id);claim,old,_=begin(request,room,payload,'court',response)
    if old:return replay(request.app.state.repository,room,old)
    gate=claim or request.app.state.meeting_gate
    if not claim:gate.begin(room)
    try:
        service,agents=prepare_meeting(conversation_id,payload,request,claim.scoped if claim else None)
        return serialize_turn(service.run_turn(room,payload.prompt,agents,**({"cancelled":claim.lost.is_set} if claim else {})))
    finally:gate.finish(room)

@router.post("/conversations/{conversation_id}/court/meetings/stream",responses={200:{"content":{"text/event-stream":{}}}})
def meeting_stream(conversation_id: UUID, payload: StreamMeetingRequest, request: Request):
    from multi_ai_studio.api.executions import begin,replay_stream
    room=str(conversation_id);claim,old,request_id=begin(request,room,payload,'court')
    if old:return replay_stream(request.app.state.repository,room,old,request_id)
    gate=claim or request.app.state.meeting_gate
    if not claim:gate.begin(room,payload.request_id)
    try:
        service,agents=prepare_meeting(conversation_id,payload,request,claim.scoped if claim else None)
        return stream_execution(request,room,payload.request_id,service,agents,payload.prompt,gate,serialize_turn)
    except Exception:
        gate.finish(room);raise
