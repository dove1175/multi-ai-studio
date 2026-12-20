import { COURT_CHARACTERS } from '../art/courtSprites';
import { FIXED_MODELS, PROVIDER_IDENTITY, type Appointment, type useCourtRoom } from '../hooks/useCourtRoom';
import type { ChatGPTCapabilities, Provider } from '../types';

export function CourtDrawer({ id,room,chatgpt,disabled,onAccounts }: {
  id:string;room:ReturnType<typeof useCourtRoom>;chatgpt:ChatGPTCapabilities;disabled:boolean;onAccounts:()=>void;
}) {
  const actor=COURT_CHARACTERS.find((item)=>item.id===id)!;
  const item:Appointment|undefined=room.court?.appointments.find((entry)=>entry.office_id===id);
  if (!item) return <p className="panel-empty">대화방을 선택하면 저장된 임명을 불러옵니다.</p>;
  const order=room.court!.execution_order.indexOf(id), identity=PROVIDER_IDENTITY[item.provider_id];
  const models=item.provider_id==='chatgpt'?chatgpt.models.map((model)=>({id:model.slug,name:model.display_name}))
    :(room.catalogs[item.provider_id]||[]).map((model)=>({id:model,name:model}));
  if (item.model_name && !models.some((model)=>model.id===item.model_name)) models.unshift({id:item.model_name,name:item.model_name});
  return <>
    <div className="office-heading"><span className="office-seal">{order<0?'대기':String(order+1).padStart(2,'0')}</span>
      <div><span className="overline">{actor.duty}</span><h3>{actor.name}</h3>
        <p>{identity.name} <span>· {identity.account}</span></p></div></div>
    <fieldset disabled={disabled||room.working} className="office-fields">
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
      {item.provider_id==='chatgpt' && <button className="quiet-button" type="button" onClick={onAccounts}>ChatGPT 계정 연결·모델 확인</button>}
      <div className="account-note"><span className={'account-dot '+(item.provider_id.startsWith('timely')?'school':'personal')}/>
        {identity.account}{item.provider_id.startsWith('timely')?' · 학교 사용량·크레딧 정책 적용':item.provider_id==='chatgpt'?' · 연결한 계정의 구독 이용량 사용':''}
      </div>
      <label>역할 프롬프트<textarea rows={4} maxLength={16000} value={item.system_prompt}
        onChange={(event)=>room.appoint(id,{system_prompt:event.target.value})}/></label>
      <label className="participation"><input type="checkbox" aria-label="이번 회의 참여" checked={order>=0}
        onChange={(event)=>room.participate(id,event.target.checked)}/><span>이번 회의 참여</span><small>{order>=0?'임명됨':'대기'}</small></label>
      {id==='sagwan'&&<><label className="participation"><input type="checkbox" checked={room.court?.auto_summary??false}
        onChange={(event)=>room.setAutoSummary(event.target.checked)}/><span>회의 종료 시 자동 요약</span></label>
        <p className="small-note">기본 OFF. 참여를 선택하거나 자동 요약을 켜면 마지막에 1회 실행하여 실록에 저장합니다. 왕의 결정은 실록에서 직접 입력합니다.</p></>}
      <div className="execution-order"><div><span className="overline">EXECUTION ORDER</span><p>{order<0?'미참여':String(order+1).padStart(2,'0')+' / '+room.court!.execution_order.length}</p></div>
        <button type="button" aria-label={actor.name+' 앞으로'} disabled={id==='sagwan'||order<=0} onClick={()=>room.reorder(id,-1)}>↑</button>
        <button type="button" aria-label={actor.name+' 뒤로'} disabled={id==='sagwan'||order<0||order===room.court!.execution_order.length-1||room.court!.execution_order[order+1]==='sagwan'} onClick={()=>room.reorder(id,1)}>↓</button>
      </div>
      <button type="button" className="gold-button save-office" disabled={!room.dirty||!room.valid} onClick={()=>void room.save()}>
        {room.working?'저장 중…':'임명 설정 저장'}</button>
    </fieldset>
    {room.dirty && <p className="small-note">저장하면 관직 전체 설정과 실행 계획에 반영됩니다. AI는 호출하지 않습니다.</p>}
  </>;
}
