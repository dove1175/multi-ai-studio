"""Public HTTP models deliberately exclude credentials and internal settings."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ProviderName = Literal["mock", "gemini", "groq", "chatgpt", "timely", "timely_claude", "timely_gemini", "timely_solar"]


class PublicModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class CreateConversationRequest(PublicModel):
    pass


class TimelyModel(PublicModel):
    id: str


class TimelyModelCatalog(PublicModel):
    models: list[TimelyModel]


class TurnRequest(PublicModel):
    request_id: UUID | None = None
    prompt: str = Field(min_length=1, max_length=16000, strict=True)
    provider: ProviderName | None = None
    planner_provider: ProviderName | None = None
    reviewer_provider: ProviderName | None = None
    mode: Literal["collaboration", "single"] = "collaboration"
    planner_model: str | None = Field(default=None, min_length=1, max_length=200, strict=True)
    reviewer_model: str | None = Field(default=None, min_length=1, max_length=200, strict=True)
    chatgpt_account_id: UUID | None = None

    @field_validator("prompt")
    @classmethod
    def reject_blank_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("prompt must not be blank.")
        return value

    @model_validator(mode="after")
    def check_single_selection(self) -> "TurnRequest":
        if self.mode == "single" and (self.reviewer_provider is not None or self.reviewer_model is not None):
            raise ValueError("single mode does not use a reviewer.")
        return self


class MessageResponse(PublicModel):
    message_id: str
    role: str
    content: str
    agent_id: str | None
    provider_id: str | None
    model_name: str | None
    created_at: datetime
    finish_reason: str | None
    output_token_limit: int | None
    prompt_tokens: int | None
    completion_tokens: int | None
    reasoning_tokens: int | None
    is_truncated: bool
    office_name: str | None = None


class ConversationResponse(PublicModel):
    conversation_id: str
    version: int
    created_at: datetime
    messages: list[MessageResponse]
    title: str = ""


class ConversationSummaryResponse(PublicModel):
    conversation_id: str
    version: int
    created_at: datetime
    message_count: int
    title: str = ""


class RenameConversationRequest(PublicModel):
    title: str = Field(min_length=1, max_length=80, strict=True)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value):
        if not value.strip():
            raise ValueError("title must not be blank.")
        return value.strip()


class AnnalDecisionRequest(PublicModel):
    king_decision: str = Field(max_length=16000, strict=True)


class ConversationPageResponse(PublicModel):
    items: list[ConversationSummaryResponse]
    limit: int
    offset: int


class TurnResponse(PublicModel):
    conversation_id: str
    version: int
    messages: list[MessageResponse]
    warnings: list[str]


class HealthResponse(PublicModel):
    status: Literal["ok"]
    storage: Literal["memory", "postgres"]


class ValidationIssue(PublicModel):
    location: list[str | int]
    type: str


class ErrorDetail(PublicModel):
    code: str
    message: str
    details: list[ValidationIssue] | None = None
    provider_http_status: int | None = None
    request_id: str | None = None
    response_shape: str | None = None
    param: str | None = None


class ErrorResponse(PublicModel):
    error: ErrorDetail
