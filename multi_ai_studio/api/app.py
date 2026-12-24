"""FastAPI app factory; importing the module never opens DB or AI connections."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from multi_ai_studio.api.court_progress import MeetingGate
from multi_ai_studio.api.errors import register_error_handlers
from multi_ai_studio.api.middleware import LocalOnlyMiddleware
from multi_ai_studio.api.orchestration import router as orchestration_router
from multi_ai_studio.api.executions import router as execution_router
from multi_ai_studio.api.routes import router
from multi_ai_studio.api.chatgpt import router as chatgpt_router
from multi_ai_studio.api.court import router as court_router
from multi_ai_studio.chatgpt.config import ChatGPTConfig
from multi_ai_studio.chatgpt.service import ChatGPTSessions
from multi_ai_studio.bootstrap import build_repository
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.ports import ConversationRepository
from multi_ai_studio.monitoring import RequestMetricsMiddleware, StudioMetrics


def create_app(
    settings: Settings | None = None, repository: ConversationRepository | None = None,
    *, trusted_proxy_host: str | None = None, chatgpt_sessions: ChatGPTSessions | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        selected = settings if settings is not None else Settings.from_env(
            require_provider_keys=False
        )
        application.state.settings = selected
        application.state.meeting_gate = MeetingGate()
        application.state.repository = (
            repository if repository is not None
            else await run_in_threadpool(build_repository, selected, pool_size=10)
        )
        try:
            from multi_ai_studio.chatgpt.shared import build_sessions
            application.state.chatgpt_sessions = chatgpt_sessions or await run_in_threadpool(
                build_sessions, ChatGPTConfig.from_env(api_port=selected.api_port), application.state.repository)
            yield
        finally:
            if repository is None and hasattr(application.state.repository, "close"):
                await run_in_threadpool(application.state.repository.close)

    application = FastAPI(
        title="Multi AI Studio 로컬 API", version="0.1.0", debug=False,
        description="로컬 개발용 멀티 AI 협업 및 대화 기록 API. 인증 정보는 서버에서만 관리합니다.",
        lifespan=lifespan, docs_url="/docs", redoc_url=None,
    )
    register_error_handlers(application)
    application.add_middleware(LocalOnlyMiddleware, trusted_proxy_host=trusted_proxy_host)
    application.include_router(router)
    application.include_router(execution_router)
    application.include_router(orchestration_router)
    application.include_router(chatgpt_router)
    application.include_router(court_router)
    application.state.metrics = StudioMetrics()
    # Include source route tables too: newer FastAPI versions include routers lazily.
    application.add_middleware(RequestMetricsMiddleware, metrics=application.state.metrics,
                               routes=[*application.routes, *router.routes,
                                       *chatgpt_router.routes, *court_router.routes,
                                       *orchestration_router.routes, *execution_router.routes])
    return application


app = create_app()
