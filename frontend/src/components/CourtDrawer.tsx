import { COURT_CHARACTERS } from '../art/courtSprites';
import { FIXED_MODELS, PROVIDER_IDENTITY, effectiveOrder, type Appointment, type useCourtRoom } from '../hooks/useCourtRoom';
import type { ChatGPTCapabilities, Provider } from '../types';
import { useState } from 'react';
import { UsageNumbers } from './UsagePanel';

export function CourtDrawer({ id,room,chatgpt,disabled,onAccounts }: {
  id:string;room:ReturnType<typeof useCourtRoom>;chatgpt:ChatGPTCapabilities;disabled:boolean;onAccounts:()=>void;
}) {
  const [recovered,setRecovered]=useState(false),[returnMessage,setReturnMessage]=useState('');
  const actor=COURT_CHARACTERS.find((item)=>item.id===id)!;
  const item:Appointment|undefined=room.court?.appointments.find((entry)=>entry.office_id===id);
  if (!item) return <p className="panel-empty">대화방을 선택하면 저장된 임명을 불러옵니다.</p>;
  const order=effectiveOrder(room.court!).indexOf(id), identity=PROVIDER_IDENTITY[item.provider_id];
  const status=room.usage?.offices.find((entry)=>entry.office_id===id);
  const usage=room.usage?.groups.filter((entry)=>entry.office_id===id&&entry.provider_id===item.provider_id&&entry.account_scope===status?.account_scope)||[];
  const models=item.provider_id==='chatgpt'?chatgpt.models.map((model)=>({id:model.slug,name:model.display_name}))
    :(room.catalogs[item.provider_id]||[]).map((model)=>({id:model,name:model}));
  if (item.model_name && !models.some((model)=>model.id===item.model_name)) models.unshift({id:item.model_name,name:item.model_name});
  return <>
    <div className="office-heading"><span className="office-seal">{order<0?'대기':String(order+1).padStart(2,'0')}</span>
      <div><span className="overline">{actor.duty}</span><h3>{actor.name}</h3>
        <p>{identity.name} <span>· {identity.account}</span></p></div></div>
    <section className="office-usage" aria-label="신하 사용량과 복귀">
      <p>{status?.block?'사용량 소진 · 퇴청 · 회복 확인 전 참여 불가':order>=0?'회의 참여 선택됨':'궁궐 밖 대기'}</p>
      <p className="small-note">초기화: {status?.block?.reset_at?new Date(status.block.reset_at).toLocaleString():'공식 확인 가능한 시간 없음'}</p>
      {usage.map((entry)=><div key={entry.account_scope+entry.model_name}><small>누적 · {identity.account} · {entry.model_name}</small><UsageNumbers value={entry.cumulative}/></div>)}
      {!usage.length&&<p className="small-note">{item.provider_id==='mock'?'Mock · 실제 사용량 집계 제외':'관측된 사용량 없음 · 잔여 한도 확인 불가'}</p>}
      {room.usageError&&<p role="alert">{room.usageError}</p>}
      <button type="button" className="quiet-button" onClick={()=>void room.refreshUsage()}>저장된 한도 상태 확인</button>
      {status?.block&&<><p className="small-note">퇴청 사유: 제공자가 한도 소진을 확인했습니다. 공식 회복 조회 API는 연결되지 않았습니다. 제공자의 공식 사용량 화면에서 회복 여부를 직접 확인해 주세요.</p>
        <label><input type="checkbox" checked={recovered} onChange={(event)=>setRecovered(event.target.checked)}/>공식 화면에서 한도 회복을 확인했습니다</label>
        <button type="button" className="quiet-button" disabled={room.working} onClick={()=>void room.returnOffice(id,recovered).then((result)=>{setReturnMessage(result?.message||'');setRecovered(false);})}>직접 복귀 요청</button>
        {returnMessage&&<p role="status">{returnMessage}</p>}</>}
    </section>
    {room.runningOrder&&<p className="small-note">현재 회의의 참여자는 고정됩니다. 지금 저장하는 변경은 다음 회의부터 적용됩니다.</p>}
    <fieldset disabled={disabled} className="office-fields">
      <label>AI Provider
        <select value={item.provider_id} onChange={(event)=>{
          const provider=event.target.value as Provider;
          room.appoint(id,{provider_id:provider,model_name:FIXED_MODELS[provider]||''});
        }}>
          <optgroup label="연습"><option value="mock">Mock · 외부 호출 없음</option></optgroup>
          <optgroup label="개인 계정">
            <option value="chatgpt">ChatGPT · 개인 구독 OAuth</option>
            <option value="gemini">Gemini · 개인 API</option><option value="groq">GPT-OSS · Groq 개인 API</option>
          </optgroup>
          <optgroup label="학교 계정 · Timely">
            <option value="timely">GPT · 학교</option><option value="timely_claude">Claude · 학교</option>
            <option value="timely_gemini">Gemini · 학교</option><option value="timely_solar">Solar · 학교</option>
          </optgroup>
        </select>
      </label>
      <label>AI 모델
        <select value={item.model_name} disabled={!!FIXED_MODELS[item.provider_id]} onChange={(event)=>room.appoint(id,{model_name:event.target.value})}>
          <option value="">공식 모델 목록에서 선택</option>
          {models.map((model)=><option key={model.id} value={model.id}>{model.name}</option>)}
        </select>
      </label>
      {item.provider_id.startsWith('timely') && <button className="quiet-button" type="button"
        disabled={!!room.catalogLoading} onClick={()=>void room.loadModels(id,item.provider_id)}>
        {room.catalogLoading?'목록 확인 중…':'학교 모델 목록 조회'}</button>}
      {item.provider_id==='chatgpt' && !chatgpt.ready && <p className="small-note" role="status">
        {chatgpt.reason||'ChatGPT 계정과 모델 목록을 확인하고 있습니다.'}</p>}
      {item.provider_id==='chatgpt' && <button className="quiet-button" type="button" onClick={onAccounts}>ChatGPT 계정 연결·모델 확인</button>}
      <div className="account-note"><span className={'account-dot '+(item.provider_id.startsWith('timely')?'school':'personal')}/>
        {identity.account}{item.provider_id.startsWith('timely')?' · 학교 사용량·크레딧 정책 적용':item.provider_id==='chatgpt'?' · 연결한 계정의 구독 이용량 사용':''}
      </div>
      <label>역할 프롬프트<textarea rows={4} maxLength={16000} value={item.system_prompt}
        onChange={(event)=>room.appoint(id,{system_prompt:event.target.value})}/></label>
      <label className="participation"><input type="checkbox" aria-label="이번 회의 참여" checked={order>=0} disabled={!!status?.block&&order<0}
        onChange={(event)=>room.participate(id,event.target.checked)}/><span>이번 회의 참여</span><small>{order>=0?'임명됨':'대기'}</small></label>
      {id==='sagwan'&&<><label className="participation"><input type="checkbox" checked={room.court?.auto_summary??false}
        onChange={(event)=>room.setAutoSummary(event.target.checked)}/><span>회의 종료 시 자동 요약</span></label>
        <p className="small-note">기본 OFF. 직접 시작한 회의에서만 마지막 참여자로 1회 실행합니다. 독립적인 자동 AI 호출은 하지 않습니다.</p></>}
      <div className="execution-order"><div><span className="overline">EXECUTION ORDER</span><p>{order<0?'미참여':String(order+1).padStart(2,'0')+' / '+room.court!.execution_order.length}</p></div>
        <button type="button" aria-label={actor.name+' 앞으로'} disabled={id==='sagwan'||order<=0} onClick={()=>room.reorder(id,-1)}>↑</button>
        <button type="button" aria-label={actor.name+' 뒤로'} disabled={id==='sagwan'||order<0||order===room.court!.execution_order.length-1||room.court!.execution_order[order+1]==='sagwan'} onClick={()=>room.reorder(id,1)}>↓</button>
      </div>
      <button type="button" className="gold-button save-office" disabled={!room.dirty||!room.valid} onClick={()=>void room.save()}>
        {room.working&&!room.runningOrder?'저장 중…':'임명 설정 저장'}</button>
    </fieldset>
    {room.dirty && <p className="small-note">저장하면 관직 전체 설정과 실행 계획에 반영됩니다. AI는 호출하지 않습니다.</p>}
  </>;
}
