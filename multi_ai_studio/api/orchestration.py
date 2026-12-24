"""Explicit HITL phases; legacy sequential endpoints are preserved."""
from dataclasses import asdict
from typing import Literal
from uuid import UUID, uuid5, NAMESPACE_URL
from fastapi import APIRouter, Request, Response
from pydantic import Field, field_validator
from multi_ai_studio.api.schemas import PublicModel, TurnResponse
from multi_ai_studio.api.court import prepare_meeting, MeetingRequest, serialize_turn
from multi_ai_studio.api.executions import begin, replay_stream
from multi_ai_studio.api.court_progress import stream_execution
from multi_ai_studio.domain.court import Appointment, CourtConfig, OFFICES
from multi_ai_studio.domain.models import AgentConfig
from multi_ai_studio.domain.exceptions import ConversationConflictError, AssignmentReviewRequiredError
from multi_ai_studio.services.workflows import WorkflowStore, PhaseRepository, decide, review_plan
from multi_ai_studio.services.orchestration import contexts, role_agents, plan_transform, report_transform, plan_issues, role_conflicts, Plan
router = APIRouter(tags=['단계별 협업 검증'])

class Start(PublicModel):
    request_id: UUID
    prompt: str = Field(min_length=1, max_length=16000)
    config_version: int = Field(ge=0, strict=True)
    mode: Literal['single', 'supervisor'] = 'single'
    single_office: str = 'yeonguijeong'
    chatgpt_account_id: UUID | None = None

class Approval(PublicModel):
    request_id: UUID
    version: int = Field(ge=0, strict=True)
    approved: Literal[True]
    notes: str = Field(default='', max_length=16000)

    @field_validator('approved', mode='before')
    @classmethod
    def explicit_approval(cls, value):
        if value is not True:
            raise ValueError('Explicit approval required')
        return value

class Decision(PublicModel):
    version: int = Field(ge=0, strict=True)
    decision: str = Field(min_length=1, max_length=16000)

class WorkflowResponse(TurnResponse):
    workflow_id: str

def view(store, room, key, *, state=None, snapshot=None):
    state = state if state is not None else store.get(room, key)
    snapshot = snapshot if snapshot is not None else store.repo.get(room)
    by_id = {m.message_id: m for m in snapshot.messages}
    outputs = {stage: [by_id[mid] for mid in ids if mid in by_id] for stage, ids in state.get('outputs', {}).items()}
    obs = [o for attempt in state['attempts'] for o in attempt['observations']]
    return {**state, 'plan_issues':plan_issues(state) if state['mode']=='supervisor' else [], 'role_conflicts':role_conflicts(state) if state['mode']=='supervisor' else [], 'reports': outputs, 'measurement': {'observed_calls': len(obs), 'generation_ms': sum((o['elapsed_ms'] for o in obs)), 'prompt_tokens': sum((o['prompt_tokens'] for o in obs)) if obs and all((o['prompt_tokens'] is not None for o in obs)) else None, 'completion_tokens': sum((o['completion_tokens'] for o in obs)) if obs and all((o['completion_tokens'] is not None for o in obs)) else None, 'missing_usage_calls': sum((o['prompt_tokens'] is None or o['completion_tokens'] is None for o in obs))}}

@router.get('/conversations/{conversation_id}/orchestrations')
def listing(conversation_id: UUID, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    store = WorkflowStore(request.app.state.repository)
    room = str(conversation_id)
    snapshot = store.repo.get(room)
    return {'items': [view(store, room, w['workflow_id'], state=w, snapshot=snapshot) for w in store.list(room)]}

@router.get('/conversations/{conversation_id}/orchestrations/{workflow_id}')
def get_workflow(conversation_id: UUID, workflow_id: UUID, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return view(WorkflowStore(request.app.state.repository), str(conversation_id), str(workflow_id))

@router.post('/conversations/{conversation_id}/orchestrations/{workflow_id}/decision')
def king_decision(conversation_id: UUID, workflow_id: UUID, payload: Decision, request: Request):
    if not payload.decision.strip():
        raise ValueError('Decision must not be blank')
    store = WorkflowStore(request.app.state.repository)
    decide(store, str(conversation_id), str(workflow_id), payload.version, payload.decision)
    return view(store, str(conversation_id), str(workflow_id))

def run_phase(room, key, payload, request, phase, claim, store, state):
    data = {k: v for k, v in state.items() if k not in ('workflow_id', 'version', 'attempts', 'created_at')}
    if phase in ('workers', 'final'):
        data.setdefault('human_reviews', {})[phase] = {'approved': True, 'notes': payload.notes}
    ids = ['yeonguijeong'] if phase in ['plan', 'final'] else [data['single_office']] if phase == 'single' else data['workers']
    config = CourtConfig(tuple((Appointment(**a) for a in data['appointments'].values())), tuple(ids), data['config_version'], False)
    next_stage = {'plan': 'plan_review', 'workers': 'reports_review', 'final': 'final_review', 'single': 'single_review'}[phase]
    repo = PhaseRepository(store, key, room, state['version'], data, next_stage, claim.scoped if claim else request.app.state.repository, config)
    service, _ = prepare_meeting(UUID(room), MeetingRequest(prompt=data['question'], config_version=data['config_version'], chatgpt_account_id=data.get('account_id')), request, repo)
    agents = role_agents(tuple((AgentConfig(i, data['appointments'][i]['system_prompt'], data['appointments'][i]['provider_id'], data['appointments'][i]['model_name'], office_name=OFFICES[i][0]) for i in ids)), phase)
    reports = None
    if phase == 'final':
        actual = view(store, room, key)['reports'].get('reports_review', [])
        if len(actual) != len(data['workers']) or {m.agent_id for m in actual} != set(data['workers']):
            raise ConversationConflictError('실제 보고가 완전하지 않습니다.')
        reports = [{'office_name': m.office_name, 'message_id': m.message_id, 'assigned_task': data['tasks'][m.agent_id], 'provider': m.provider_id, 'model': m.model_name, 'content': m.content, 'is_truncated': m.is_truncated, 'execution_status':data.get('report_outcomes',{}).get(m.message_id,{'status':'needs_review','basis':'legacy','reason':'이전 보고의 수행 상태를 확인하세요.'})} for m in actual]
    store.attach(key, claim)

    def serialize(result):
        return WorkflowResponse(**serialize_turn(result).model_dump(), workflow_id=key)
    gate = claim or request.app.state.meeting_gate
    if not claim:
        gate.begin(room, payload.request_id)
    try:
        if not claim and store.get(room,key)['version']!=state['version']:
            raise ConversationConflictError('Workflow changed before execution')
        return stream_execution(request, room, payload.request_id, service, agents, data['question'] if phase in ['single', 'plan'] else '왕이 ' + ('신하 업무 실행' if phase == 'workers' else '최종 종합') + '을 승인했습니다.', gate, serialize, run_options={'contexts': contexts(data, phase, agents, reports, getattr(payload, 'notes', '')), 'transform': plan_transform(data, data['workers']) if phase == 'plan' else report_transform(data) if phase == 'workers' else None, 'on_generation': lambda observation: store.observe(key, claim, observation)})
    except Exception:
        gate.finish(room)
        raise

@router.post('/conversations/{conversation_id}/orchestrations/start/stream')
def start(conversation_id: UUID, payload: Start, request: Request):
    room = str(conversation_id)
    key = str(uuid5(NAMESPACE_URL, room + ':' + str(payload.request_id)))
    claim, old, _ = begin(request, room, payload, 'orchestration/start')
    if old:
        return replay_stream(request.app.state.repository, room, old, payload.request_id, {'workflow_id': key})
    try:
        if not payload.prompt.strip() or payload.single_office not in OFFICES:
            raise ValueError('Invalid office or question')
        config = request.app.state.repository.get_court(room)
        if config.version != payload.config_version:
            raise ConversationConflictError('관직 설정을 다시 확인하세요.')
        workers = [a.office_id for a in config.selected() if a.office_id != 'yeonguijeong']
        if payload.mode == 'supervisor' and (not workers):
            raise ValueError('Select a worker')
        selected = [a for a in config.appointments if a.office_id in (['yeonguijeong'] + workers if payload.mode == 'supervisor' else [payload.single_office])]
        account = None
        if any((a.provider_id == 'chatgpt' for a in selected)):
            account = request.app.state.chatgpt_sessions.authorize_browser(request.cookies.get('studio_chatgpt_session'), str(payload.chatgpt_account_id) if payload.chatgpt_account_id else None)
        record = {'mode': payload.mode, 'question': payload.prompt.strip(), 'stage': 'new', 'workers': workers, 'single_office': payload.single_office, 'config_version': config.version, 'account_id': account, 'appointments': {a.office_id: asdict(a) for a in config.appointments}, 'outputs': {}, 'expected_generation_calls': 1 if payload.mode == 'single' else len(workers) + 2}
        store = WorkflowStore(request.app.state.repository)
        state = store.create(room, key, record)
        return run_phase(room, key, payload, request, 'single' if payload.mode == 'single' else 'plan', claim, store, state)
    except Exception:
        if claim:
            claim.finish()
        raise

@router.post('/conversations/{conversation_id}/orchestrations/{workflow_id}/{phase}/stream')
def approved_phase(conversation_id: UUID, workflow_id: UUID, phase: Literal['workers', 'final'], payload: Approval, request: Request):
    room, key = (str(conversation_id), str(workflow_id))
    claim, old, _ = begin(request, room, payload, 'orchestration/' + key + '/' + phase)
    if old:
        return replay_stream(request.app.state.repository, room, old, payload.request_id, {'workflow_id': key})
    try:
        store = WorkflowStore(request.app.state.repository)
        state = store.get(room, key)
        if state['version'] != payload.version or state['stage'] != ('plan_review' if phase == 'workers' else 'reports_review'):
            raise ConversationConflictError('현재 결과를 검토하고 승인하세요.')
        if phase=='workers' and plan_issues(state):
            raise AssignmentReviewRequiredError()
        return run_phase(room, key, payload, request, phase, claim, store, state)
    except Exception:
        if claim:
            claim.finish()
        raise


class EditPlan(Plan):
    version: int = Field(ge=0, strict=True)
    notes: str = Field(default='', max_length=16000)


class RejectPlan(PublicModel):
    version: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1,max_length=16000)


def human_plan_update(request, room, key, version, **changes):
    store=WorkflowStore(request.app.state.repository)
    gate=None if store.pg else request.app.state.meeting_gate
    if gate:gate.begin(room)
    try:review_plan(store,room,key,version,**changes)
    finally:
        if gate:gate.finish(room)
    return view(store,room,key)


@router.patch('/conversations/{conversation_id}/orchestrations/{workflow_id}/plan')
def edit_plan(conversation_id:UUID,workflow_id:UUID,payload:EditPlan,request:Request):
    return human_plan_update(request,str(conversation_id),str(workflow_id),payload.version,tasks=payload.tasks,note=payload.notes)


@router.post('/conversations/{conversation_id}/orchestrations/{workflow_id}/reject')
def reject_plan(conversation_id:UUID,workflow_id:UUID,payload:RejectPlan,request:Request):
    return human_plan_update(request,str(conversation_id),str(workflow_id),payload.version,rejection=payload.reason)
