"""Public errors contain only fixed messages and allow-listed diagnostics."""

import re

from multi_ai_studio.domain.exceptions import ProviderResponseError

MESSAGES = {
    "chatgpt_authentication_required": "ChatGPT 계정을 먼저 연결해 주세요.",
    "chatgpt_auth_failed": "ChatGPT 인증을 확인하지 못했습니다. 연결을 다시 진행해 주세요.",
    "chatgpt_state_invalid": "로그인 요청이 만료됐거나 일치하지 않습니다. 연결을 다시 시작해 주세요.",
    "chatgpt_account_changed": "활성 ChatGPT 계정이 변경됐습니다. 계정과 모델을 다시 확인해 주세요.",
    "chatgpt_permission_required": "ChatGPT 구독 이용 권한을 허용한 뒤 다시 연결해 주세요.",
    "chatgpt_plan_confirmation_required": "ChatGPT 설정에서 이 앱의 크레딧 사용을 끈 후 구독 이용량만 사용하도록 확인해 주세요.",
    "chatgpt_model_required": "연결된 계정의 공식 모델 목록에서 모델을 선택해 주세요.",
    "chatgpt_model_unavailable": "선택한 모델이 현재 계정의 공식 모델 목록에 없습니다.",
    "chatgpt_storage_unavailable": "보호된 ChatGPT 인증 저장소를 사용할 수 없습니다.",
    "chatgpt_timeout": "ChatGPT 연결 시간이 초과됐습니다. 자동 재요청하지 않습니다.",
    "chatgpt_connection_error": "ChatGPT 서비스에 연결하지 못했습니다. 자동 재요청하지 않습니다.",
    "chatgpt_response_error": "사용 가능한 ChatGPT 응답을 받지 못했습니다.",
    "chatgpt_incomplete_response": "ChatGPT 응답이 완료되지 않았습니다. 이번 턴은 저장하지 않고 자동 이어 쓰기도 하지 않습니다.",
    "chatgpt_refresh_not_ready": "인증 갱신 가능 시각이 아직 되지 않았습니다. 잠시 후 직접 다시 요청해 주세요.",
    "subscription_sharing_user_not_eligible": "이 계정·워크스페이스·지역 정책에서 ChatGPT 구독 연동을 사용할 수 없습니다.",
    "subscription_sharing_usage_limit_exceeded": "ChatGPT 구독 또는 앱 이용 한도에 도달했습니다. ChatGPT 사용량 설정을 확인해 주세요.",
    "subscription_sharing_usage_unavailable": "ChatGPT 구독 사용 가능 여부를 확인하지 못했습니다. 잠시 후 직접 다시 요청해 주세요.",
    "subscription_sharing_unsupported_capability": "현재 ChatGPT 구독 경로에서 지원하지 않는 요청입니다.",
    "subscription_sharing_route_not_supported": "현재 ChatGPT 구독 경로에서 지원하지 않는 API 요청입니다.",
    "subscription_sharing_invalid_user": "ChatGPT 구독 인증을 확인하지 못했습니다. 계정 연결을 확인해 주세요.",
    "chatpass_v2_scope_not_authorized": "현재 ChatGPT 권한이 이 작업을 허용하지 않습니다.",
    "chatpass_v2_invalid_authorization_context": "ChatGPT 클라이언트와 권한 구성을 확인해 주세요.",
    "subscription_sharing_user_unavailable": "ChatGPT 계정 정보를 일시적으로 확인하지 못했습니다.",
}


class ChatGPTError(ProviderResponseError):
    def __init__(self, code="chatgpt_response_error", status=502, *, provider_status=None,
                 request_id=None, shape=None, param=None):
        self.code = code if isinstance(code, str) and code in MESSAGES else "chatgpt_response_error"
        self.status = status if isinstance(status, int) and 400 <= status <= 599 else 502
        self.provider_status = provider_status if isinstance(provider_status, int) else None
        self.request_id = request_id if isinstance(request_id, str) and re.fullmatch(r"req_[A-Za-z0-9_-]{1,128}", request_id) else None
        self.shape = shape if shape in ("error", "detail", "stream", "unknown") else None
        self.param = param if param in ("model", "input", "tools", "service_tier", "store", "stream", "max_output_tokens") else None
        super().__init__(MESSAGES[self.code])


TERMINAL_REFRESH_ERRORS = frozenset({
    "invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
    "refresh_token_invalidated", "refresh_token_reused",
})
