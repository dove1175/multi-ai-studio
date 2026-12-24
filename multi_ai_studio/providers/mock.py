"""Deterministic provider that performs no network or filesystem I/O."""

import json
from multi_ai_studio.domain.court import OFFICES

from multi_ai_studio.domain.models import (
    GenerationRequest,
    GenerationResult,
    ProviderCost,
    ProviderMetadata,
    Role,
)


class MockProvider:
    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata(provider_id="mock", cost=ProviderCost.FREE, model_name="mock-v1")

    def generate(self, request: GenerationRequest) -> GenerationResult:
        latest_user = next(
            (message for message in reversed(request.messages) if message.role is Role.USER),
            None,
        )
        if latest_user is None:
            raise ValueError("MockProvider requires a user message.")
        if 'STUDIO_SUPERVISOR_PLAN_V1' in request.agent.system_prompt:
            data=json.loads(latest_user.content)
            return GenerationResult(content=json.dumps({'tasks':[{'office_id':a['office_id'],'task':'원래 질문만으로 '+OFFICES[a['office_id']][1]+' 관점의 독립 분석을 작성하세요.','depends_on':[]} for a in data['assignable_offices']]},ensure_ascii=False),provider_id='mock',model_name='mock-v1',finish_reason='stop')
        if 'STUDIO_ROLE_CONTEXT_V1' in request.agent.system_prompt:
            data=json.loads(latest_user.content);name=request.agent.office_name or '담당자'
            text='## '+name+' 검토\n\n배정된 범위에서 질문을 검토했습니다.\n\n- 확인 대상: '+data.get('assigned_task',data['question'])
            if 'STUDIO_INDEPENDENT_WORKER_V2' in request.agent.system_prompt:
                text=json.dumps({'status':'completed','content':text,'reason':''},ensure_ascii=False)
            if 'actual_reports' in data:
                text='## 영의정 최종 검토 보고\n\n'+'\n'.join('- '+r['office_name']+': '+('업무 미수행 또는 확인 필요로 분류합니다.' if r.get('execution_status',{}).get('status')!='completed' else '실제 저장 보고를 비교했습니다.') for r in data['actual_reports'])+'\n\n모순·누락은 왕의 추가 검토가 필요합니다. 최종 결정은 왕에게 맡깁니다.'
            return GenerationResult(content=text,provider_id='mock',model_name='mock-v1',finish_reason='stop')
        previous_agents = [
            message.agent_id or "assistant"
            for message in request.messages
            if message.role is Role.ASSISTANT
        ]
        content = (
            f"[Mock:{request.agent.agent_id}] "
            f"user={latest_user.content[:160]} | "
            f"previous_agents={','.join(previous_agents) or 'none'} | "
            f"context_messages={len(request.messages)}"
        )
        if request.agent.agent_id == "sagwan" and request.agent.office_name:
            last_question = max(index for index, message in enumerate(request.messages) if message.role is Role.USER)
            reports = [message for message in request.messages[last_question + 1:] if message.role is Role.ASSISTANT]
            content = json.dumps({
                "summary": "[Mock 사관] " + latest_user.content[:160] + " — " + (
                    ", ".join(message.office_name or message.agent_id or "신하" for message in reports) + " 보고 기록"
                    if reports else "신하 보고 없음"),
                "unresolved_issues": [], "follow_up_tasks": [],
            }, ensure_ascii=False)
        return GenerationResult(
            content=content, provider_id=self.metadata.provider_id,
            model_name=self.metadata.model_name, finish_reason="stop"
        )
