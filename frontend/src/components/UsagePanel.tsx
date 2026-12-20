import { useEffect, useState } from 'react';
import { request, describeError } from '../api';
import { COURT_CHARACTERS } from '../art/courtSprites';
import { PROVIDER_IDENTITY, type UsageGroup, type UsageTotals } from '../hooks/useCourtRoom';

export function UsageNumbers({value}:{value:UsageTotals}) {
  const token=(name:'prompt_tokens'|'completion_tokens'|'reasoning_tokens')=>
    value[name].toLocaleString()+(value['unknown_'+name as keyof UsageTotals]>0?' + 확인 불가':'');
  return <p className="usage-numbers">호출 {value.calls}회 · 입력 {token('prompt_tokens')} · 출력 {token('completion_tokens')} · 추론 {token('reasoning_tokens')}</p>;
}
export function UsagePanel() {
  const [groups,setGroups]=useState<UsageGroup[]>([]),[error,setError]=useState<string|null>(null),[loading,setLoading]=useState(false);
  const [period,setPeriod]=useState<'daily'|'weekly'|'cumulative'>('daily');
  async function load(signal?:AbortSignal){setLoading(true);try{const result=await request<{groups:UsageGroup[]}>('/usage',{signal});
    if(!Array.isArray(result.groups))throw new Error('사용량 응답 형식을 확인하세요.');
    if(!signal?.aborted){setGroups(result.groups);setError(null);}}
    catch(failure){if(!signal?.aborted)setError(describeError(failure));}finally{if(!signal?.aborted)setLoading(false);}}
  useEffect(()=>{const controller=new AbortController();void load(controller.signal);return()=>controller.abort();},[]);
  return <section aria-label="AI 사용량 관리">
    <p className="drawer-intro">이 앱에서 관측한 사용량입니다. 다른 앱의 사용량·잔여 한도는 확인 불가입니다. Mock은 제외합니다. 일간·주간은 UTC 기준이며 주간은 월요일에 시작합니다. 추론 토큰은 제공자에 따라 출력에 포함될 수 있으므로 합산하지 않습니다.</p>
    <label>집계 기간 <select value={period} onChange={(event)=>setPeriod(event.target.value as typeof period)}>
      <option value="daily">일간</option><option value="weekly">주간</option><option value="cumulative">누적</option></select></label>{' '}
    <button type="button" className="quiet-button" disabled={loading} onClick={()=>void load()}>사용량 새로고침</button>
    {loading&&<p role="status">사용량 조회 중…</p>}{error&&<p role="alert">{error}</p>}
    {!groups.length&&!loading&&<p className="panel-empty">기록된 실제 AI 호출이 없습니다.</p>}
    {groups.map((group)=><article className="usage-entry" key={[group.office_id,group.provider_id,group.model_name,group.account_scope].join(':')}>
      <h3>{COURT_CHARACTERS.find((actor)=>actor.id===group.office_id)?.name||group.office_id} · {PROVIDER_IDENTITY[group.provider_id]?.name||group.provider_id}</h3>
      <small>{group.account_scope.startsWith('school:')?'학교 계정':'개인 계정'} · {group.model_name}
        {group.provider_id==='chatgpt'?' · 계정 '+group.account_scope.split(':').at(-1)?.slice(0,8):''}</small>
      <UsageNumbers value={group[period]}/>
    </article>)}
    <p className="small-note">누락된 토큰은 0으로 추정하지 않습니다. 실패·연결 중단 호출도 횟수에 포함하며, 제공자가 사용량을 반환하지 않으면 확인 불가로 남습니다. 자동 AI 호출·재시도·유료 전환은 하지 않습니다.</p>
  </section>;
}
