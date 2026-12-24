import {useEffect,useState} from 'react';
import type {useOrchestration} from '../hooks/useOrchestration';
import type {Court} from '../hooks/useCourtRoom';
import {COURT_CHARACTERS} from '../art/courtSprites';
import {MessageCard} from './MessageCard';
const stages:Record<string,string>={new:'실행 확인 필요',plan_review:'배정안 검토',reports_review:'신하 보고 검토',final_review:'최종 보고 검토',single_review:'단일 역할 검토',decided:'왕의 결정 기록',rejected:'배정 반려'};
export const officeName=(id:string)=>COURT_CHARACTERS.find(a=>a.id===id)?.name||'담당 신하';
export function OrchestrationPanel({flow,court,disabled,dirty}:{flow:ReturnType<typeof useOrchestration>;court:Court;disabled:boolean;dirty:boolean}){
 const [question,setQuestion]=useState(''),[mode,setMode]=useState<'single'|'supervisor'>('single'),[office,setOffice]=useState('gongjo');
 const [approve,setApprove]=useState(false),[notes,setNotes]=useState(''),[decision,setDecision]=useState('');
 const [editedTasks,setEditedTasks]=useState<Record<string,string>>({}),[rejectReason,setRejectReason]=useState('');
 const state=flow.active;
 useEffect(()=>{setApprove(false);setNotes('');setDecision(state?.king_decision||'');setEditedTasks({...state?.tasks});setRejectReason('');},[state?.workflow_id,state?.version]);
 const planDirty=!!state&&JSON.stringify(editedTasks)!==JSON.stringify(state.tasks||{});
 const planBlocked=!!state?.plan_issues?.length;
 const canSavePlan=planDirty||!!Object.values(state?.task_dependencies||{}).some(deps=>deps.length);
 const awaiting=state?.stage==='plan_review'?'workers':state?.stage==='reports_review'?'final':null;
 const workers=[...new Set([...court.execution_order,...(court.auto_summary?['sagwan']:[])])].filter(id=>id!=='yeonguijeong');
 const reports=state?['plan_review','single_review','reports_review','final_review'].flatMap(stage=>(state.reports[stage]||[]).map(message=>({stage,message}))):[];
 return <section className="orchestration-panel" aria-label="단계별 협업 검증">
  <p className="drawer-intro">단일 역할을 먼저 확인한 뒤 영의정의 업무 배정과 실제 보고 비교를 검증합니다. 기존 하단 회의 시작은 순차 비교 모드로 유지됩니다.</p>
  <fieldset className="office-fields" disabled={disabled||flow.working}>
   <label>검증 방식<select value={mode} onChange={e=>setMode(e.target.value as typeof mode)}><option value="single">단일 에이전트</option><option value="supervisor">Supervisor · 계층형</option></select></label>
   {mode==='single'?<label>검증할 신하<select value={office} onChange={e=>setOffice(e.target.value)}>{COURT_CHARACTERS.filter(a=>a.id!=='king').map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></label>:<p>영의정: {court.appointments.find(a=>a.office_id==='yeonguijeong')?.provider_id} · 신하 {workers.length}명 · 정상 완료 기준 생성 {workers.length+2}회. 배정 후와 최종 종합 전에 왕의 승인이 필요합니다.</p>}
   <label>검증 질문<textarea value={question} maxLength={16000} onChange={e=>setQuestion(e.target.value)}/></label>
   {dirty&&<p role="status">관직 설정을 먼저 저장해 주세요. 기존 검증은 시작 시점의 임명을 사용합니다.</p>}
   <button type="button" className="gold-button" disabled={dirty||!question.trim()||(mode==='supervisor'&&!workers.length)} onClick={()=>void flow.start(mode,question,court.version,office)}>새 검증 시작</button>
  </fieldset>
  {flow.error&&<p className="royal-error" role="alert">{flow.error} 자동 재시도하지 않습니다. 회의록과 실행 상태를 확인해 주세요.</p>}
  {flow.items.length>0&&<label className="workflow-picker">저장된 검증<select disabled={flow.working} value={state?.workflow_id||''} onChange={e=>flow.setActive(flow.items.find(w=>w.workflow_id===e.target.value)||null)}>{flow.items.map((w,i)=><option key={w.workflow_id} value={w.workflow_id}>{i+1}. {w.created_at?new Date(w.created_at).toLocaleString('ko-KR')+' · ':''}{w.mode==='single'?'단일':'계층형'} · {stages[w.stage]} · {w.question.slice(0,24)}</option>)}</select></label>}
  {state&&<>
   <h3>{stages[state.stage]||'상태 확인'}</h3><p>{state.question}</p>
   <p className="workflow-measurement">관측 생성 {state.measurement.observed_calls} / 예상 {state.expected_generation_calls}회 · 모델 호출 시간 합계 {state.measurement.generation_ms.toFixed(1)}ms<br/>입력 토큰 {state.measurement.prompt_tokens??'미제공'} · 출력 토큰 {state.measurement.completion_tokens??'미제공'}</p>
   {state.attempts.some(a=>a.state==='running'||a.state==='failed'||a.state==='interrupted')&&<p className="small-note">실패·미확정 시 자동으로 다음 단계를 실행하지 않습니다. 요청 ID와 상태는 아래 실행 메타데이터에서 확인하세요.</p>}
   <div className="royal-history">{reports.map(({stage,message})=><div key={message.message_id}><p className="overline">{stage==='plan_review'?'영의정 원본 배정안':stages[stage]}</p><MessageCard message={message} executionStatus={state.report_outcomes?.[message.message_id]||(stage==='reports_review'?{status:'needs_review',basis:'legacy',reason:'이전 보고의 수행 상태를 확인하세요.'}:undefined)}/></div>)}</div>
   {state.mode==='supervisor'&&state.stage!=='plan_review'&&state.tasks&&<details><summary>{state.stage==='rejected'?'반려한 배정 업무':'적용한 배정 업무'}</summary>{state.workers.map(id=><p key={id}><strong>{officeName(id)}</strong> · {state.tasks?.[id]}</p>)}</details>}
   {!!state.role_conflicts?.length&&<details><summary>역할 프롬프트 충돌 주의</summary>{state.role_conflicts.map(item=><p key={item.office_id}>{officeName(item.office_id)} · {item.message}</p>)}</details>}
   {state.stage==='plan_review'&&<fieldset className="office-fields hitl-approval" disabled={disabled||flow.working}>
    <h3>현재 실행할 업무 배정</h3><p>원본 배정 보고는 보존됩니다. 다른 신하의 답변은 제공되지 않습니다. 수정 저장과 반려는 AI를 호출하지 않습니다.</p>
    {state.workers.map(id=><label key={id}>{officeName(id)} 배정 업무<textarea maxLength={4000} value={editedTasks[id]||''} onChange={e=>{setEditedTasks({...editedTasks,[id]:e.target.value});setApprove(false);}}/></label>)}
    {planBlocked&&<div role="alert">{state.plan_issues?.map(item=><p key={item.office_id}>{officeName(item.office_id)} · {item.message}</p>)}실행이 차단되었습니다. 수정 저장 후 다시 검토하세요.</div>}
    {planDirty&&<p role="status">저장하지 않은 배정 수정이 있습니다.</p>}
    <button className="quiet-button" type="button" disabled={!canSavePlan||state.workers.some(id=>!editedTasks[id]?.trim())} onClick={()=>void flow.editPlan(editedTasks,notes)}>배정 수정 저장 · AI 호출 없음</button>
    <label>반려 사유<textarea maxLength={16000} value={rejectReason} onChange={e=>setRejectReason(e.target.value)}/></label>
    <button className="quiet-button" type="button" disabled={!rejectReason.trim()} onClick={()=>void flow.rejectPlan(rejectReason)}>배정 반려 · AI 호출 없음</button>
   </fieldset>}
   {state.stage==='rejected'&&<p role="status">배정이 반려되었습니다. 사유: {state.rejection_reason} · 작업자를 호출하지 않습니다.</p>}
   {awaiting&&<fieldset className="office-fields hitl-approval" disabled={disabled||flow.working}>
    <label>왕의 검토 의견<textarea value={notes} maxLength={16000} onChange={e=>setNotes(e.target.value)}/></label>
    <label className="participation"><input type="checkbox" checked={approve} onChange={e=>setApprove(e.target.checked)}/> 표시된 결과를 검토했고 다음 단계 실행을 승인합니다.</label>
    <button type="button" className="gold-button" disabled={!approve||(awaiting==='workers'&&(planDirty||planBlocked))} onClick={()=>void flow.advance(awaiting,notes)}>{awaiting==='workers'?'배정 승인 · 신하 실행':'실제 보고 승인 · 최종 종합'}</button>
   </fieldset>}
   {['single_review','final_review','decided'].includes(state.stage)&&<fieldset className="office-fields hitl-approval" disabled={disabled||flow.working||state.stage==='decided'}><label>왕의 최종 결정<textarea maxLength={16000} value={decision} onChange={e=>setDecision(e.target.value)}/></label><button type="button" className="quiet-button" disabled={!decision.trim()} onClick={()=>void flow.decide(decision)}>결정 저장 · AI 호출 없음</button></fieldset>}
   <details><summary>실행 메타데이터</summary>{state.plan_reviews?.map((review,i)=><p key={i}>{review.action==='reject'?'배정 반려':'배정 수정'} · {new Date(review.at).toLocaleString('ko-KR')} · {review.notes}</p>)}{Object.entries(state.human_reviews||{}).map(([phase,review])=><p key={phase}>{phase==='workers'?'신하 실행 승인':'최종 종합 승인'} · 왕의 검토: {review.notes||'추가 의견 없음'}</p>)}{Object.entries(state.phase_metrics||{}).map(([stage,metric])=><p key={stage}>{stages[stage]} · 서버 단계 소요 {metric.server_elapsed_ms.toFixed(1)}ms</p>)}{state.attempts.map((a,i)=><div key={i}><p>{a.request_id} · {a.state}</p>{a.observations.map((o,j)=><p key={j}>{officeName(o.agent_id)} · {o.provider_id} · {o.model_name} · {o.elapsed_ms.toFixed(1)}ms</p>)}</div>)}</details>
  </>}
 </section>;
}
