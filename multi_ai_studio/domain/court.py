"""Joseon offices: the king is always the user, never an AI participant."""

from dataclasses import dataclass

from multi_ai_studio.domain.models import AgentConfig
from multi_ai_studio.domain.annals import HISTORIAN_PROMPT

OFFICES = {
    "yeonguijeong": ("영의정", "총괄 기획"),
    "jwauijeong": ("좌의정", "분석 및 검토"),
    "uuijeong": ("우의정", "대안 제시"),
    "ijo": ("이조판서", "인사 및 일정 관리"),
    "hojo": ("호조판서", "경제 및 재무 분석"),
    "yejo": ("예조판서", "교육 및 문서 작성"),
    "byeongjo": ("병조판서", "보안 및 전략"),
    "hyeongjo": ("형조판서", "규칙 및 리스크 검토"),
    "gongjo": ("공조판서", "개발 및 인프라 구축"),
    "sagwan": ("사관", "대화 기록 및 요약"),
}
FIXED_MODELS = {
    "mock": "mock-v1", "gemini": "gemini-3.1-flash-lite",
    "groq": "openai/gpt-oss-120b",
}
PROVIDERS = (*FIXED_MODELS, "chatgpt", "timely", "timely_claude", "timely_gemini", "timely_solar")


@dataclass(frozen=True, slots=True)
class Appointment:
    office_id: str
    provider_id: str
    model_name: str
    system_prompt: str

    def __post_init__(self):
        if self.office_id not in OFFICES or self.provider_id not in PROVIDERS:
            raise ValueError("Unknown office or provider.")
        for value, maximum in ((self.model_name, 200), (self.system_prompt, 16000)):
            if not isinstance(value, str) or not value.strip() or len(value) > maximum:
                raise ValueError("Invalid appointment text.")
        if self.provider_id in FIXED_MODELS and self.model_name != FIXED_MODELS[self.provider_id]:
            raise ValueError("This provider only supports its established model.")

    def agent(self) -> AgentConfig:
        prompt = self.system_prompt + (HISTORIAN_PROMPT if self.office_id == "sagwan" else "")
        return AgentConfig(self.office_id, prompt, self.provider_id,
                           self.model_name, office_name=OFFICES[self.office_id][0])


@dataclass(frozen=True, slots=True)
class CourtConfig:
    appointments: tuple[Appointment, ...]
    execution_order: tuple[str, ...]
    version: int = 0
    auto_summary: bool = False

    def __post_init__(self):
        object.__setattr__(self, "appointments", tuple(self.appointments))
        object.__setattr__(self, "execution_order", tuple(self.execution_order))
        ids = [item.office_id for item in self.appointments]
        if len(ids) != len(OFFICES) or set(ids) != set(OFFICES):
            raise ValueError("Exactly one appointment per office is required.")
        if (not self.execution_order or len(set(self.execution_order)) != len(self.execution_order)
                or not set(self.execution_order) <= set(OFFICES)):
            raise ValueError("Select unique offices in execution order.")
        if type(self.version) is not int or self.version < 0:
            raise ValueError("Invalid configuration version.")
        if type(self.auto_summary) is not bool:
            raise ValueError("Invalid automatic summary setting.")
        if "sagwan" in self.execution_order:
            object.__setattr__(self, "execution_order", tuple(
                office for office in self.execution_order if office != "sagwan") + ("sagwan",))

    def selected(self) -> tuple[Appointment, ...]:
        by_id = {item.office_id: item for item in self.appointments}
        order = [office for office in self.execution_order if office != "sagwan"]
        if self.auto_summary or "sagwan" in self.execution_order:
            order.append("sagwan")
        return tuple(by_id[office] for office in order)


def default_court() -> CourtConfig:
    return CourtConfig(tuple(
        Appointment(office, "mock", "mock-v1",
                    f"당신은 {name}입니다. 담당 역할: {role}. 앞선 논의와 사용자 요구를 반영하고 최종 결정은 국왕인 사용자에게 맡기세요.")
        for office, (name, role) in OFFICES.items()
    ), ("yeonguijeong", "jwauijeong"))


def execution_plan(config: CourtConfig) -> dict:
    selected = config.selected()
    # Subscription/school catalogs are revalidated before every generation.
    catalog_minimum = sum(item.provider_id.startswith("timely") or item.provider_id == "chatgpt"
                          for item in selected)
    return {
        "config_version": config.version,
        "execution_order": tuple(item.office_id for item in selected),
        "ai_count": len(selected),
        "generation_calls": len(selected),
        "minimum_catalog_calls": catalog_minimum,
        "minimum_http_calls": sum(item.provider_id != "mock" for item in selected) + catalog_minimum,
        "catalog_calls_may_paginate": any(item.provider_id in ("timely_claude", "timely_gemini") for item in selected),
    }
