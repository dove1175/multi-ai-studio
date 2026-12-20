"""Explicit court configuration, dry-run estimates and selected-only execution."""

from dataclasses import replace
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field, model_validator

from multi_ai_studio.api.court_progress import stream_execution
from multi_ai_studio.api.errors import ProviderConfigurationError
from multi_ai_studio.api.schemas import MessageResponse, PublicModel, ProviderName, TurnResponse
from multi_ai_studio.bootstrap import build_service
from multi_ai_studio.domain.court import Appointment, CourtConfig, OFFICES, execution_plan
from multi_ai_studio.domain.exceptions import ConversationConflictError

OfficeId = Literal["yeonguijeong", "jwauijeong", "uuijeong", "ijo", "hojo", "yejo",
                   "byeongjo", "hyeongjo", "gongjo", "sagwan"]


class AppointmentPayload(PublicModel):
    office_id: OfficeId
    provider_id: ProviderName
    model_name: str = Field(min_length=1, max_length=200, strict=True)
    system_prompt: str = Field(min_length=1, max_length=16000, strict=True)


class CourtPayload(PublicModel):
    appointments: list[AppointmentPayload] = Field(min_length=10, max_length=10)
    execution_order: list[OfficeId] = Field(min_length=1, max_length=10)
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


def prepare_meeting(conversation_id: UUID, payload: MeetingRequest, request: Request):
    config = request.app.state.repository.get_court(str(conversation_id))
    if config.version != payload.config_version:
        raise ConversationConflictError("Court configuration changed; reload before running.")
    selected = config.selected()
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
    service = build_service(settings, repository=request.app.state.repository,
                            chatgpt_sessions=request.app.state.chatgpt_sessions,
                            provider_ids=providers)
    return service, tuple(item.agent() for item in selected)


def serialize_turn(result):
    return TurnResponse(
        conversation_id=result.conversation_id, version=result.version,
        messages=[MessageResponse.model_validate(item) for item in result.messages],
        warnings=["토큰 한도로 일부 응답이 잘렸습니다."] if any(item.is_truncated for item in result.messages) else [],
    )


@router.post("/conversations/{conversation_id}/court/meetings", response_model=TurnResponse)
def meeting(conversation_id: UUID, payload: MeetingRequest, request: Request):
    room = str(conversation_id)
    gate = request.app.state.meeting_gate
    gate.begin(room)
    try:
        service, agents = prepare_meeting(conversation_id, payload, request)
        return serialize_turn(service.run_turn(room, payload.prompt, agents))
    finally:
        gate.finish(room)


@router.post("/conversations/{conversation_id}/court/meetings/stream",
             responses={200: {"content": {"text/event-stream": {}}}})
def meeting_stream(conversation_id: UUID, payload: StreamMeetingRequest, request: Request):
    room = str(conversation_id)
    gate = request.app.state.meeting_gate
    gate.begin(room, payload.request_id)
    try:
        service, agents = prepare_meeting(conversation_id, payload, request)
        return stream_execution(request, room, payload.request_id, service, agents,
                                payload.prompt, gate, serialize_turn)
    except Exception:
        gate.finish(room)
        raise
