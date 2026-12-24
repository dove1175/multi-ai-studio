import { useEffect, useState } from 'react';
import { request, describeError, isAborted } from '../api';

interface Annal {
  annal_id:string;turn_version:number;question:string;summary:string;king_decision:string;
  minister_opinions:{office_id:string;office_name:string;opinion:string}[];
  unresolved_issues:string[];follow_up_tasks:string[];created_at:string;
  historian_provider:string;historian_model:string;is_truncated:boolean;
}
function Decision({record,disabled,onSave}:{record:Annal;disabled:boolean;onSave:(value:string)=>Promise<void>}) {
  const [value,setValue]=useState(record.king_decision);
  return <form onSubmit={(event)=>{event.preventDefault();void onSave(value);}}>
    <label>왕의 최종 결정<textarea maxLength={16000} rows={3} value={value} disabled={disabled} onChange={(event)=>setValue(event.target.value)}/></label>
    <p>{record.king_decision?'사용자가 기록한 결정':'아직 결정하지 않았습니다. AI는 왕의 결정을 대신하지 않습니다.'}</p>
    <button type="submit" className="quiet-button" disabled={disabled||value===record.king_decision}>결정 저장</button>
  </form>;
}
export function AnnalsPanel({roomId,disabled,conversationVersion}:{roomId?:string;disabled:boolean;conversationVersion?:number}) {
  const [records,setRecords]=useState<Annal[]>([]),[error,setError]=useState<string|null>(null);
  const [loading,setLoading]=useState(false),[saving,setSaving]=useState(false),[revision,setRevision]=useState(0);
  const path='/conversations/'+encodeURIComponent(roomId||'')+'/annals';
  useEffect(()=>{
    const controller=new AbortController();setRecords([]);setError(null);setLoading(!!roomId);
    if(roomId) void request<Annal[]>(path,{signal:controller.signal}).then((items)=>{if(!controller.signal.aborted)setRecords(items);})
      .catch((failure)=>{if(!isAborted(failure))setError(describeError(failure));})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return ()=>controller.abort();
  },[path,roomId,revision,conversationVersion]);
  async function save(record:Annal,value:string) {
    if(saving||disabled) return;
    setSaving(true);setError(null);
    try {
      const updated=await request<Annal>(path+'/'+record.annal_id,{method:'PATCH',body:JSON.stringify({king_decision:value})});
      setRecords((items)=>items.map((item)=>item.annal_id===updated.annal_id?updated:item));
    } catch(failure) {setError(describeError(failure));}
    finally {setSaving(false);}
  }
  return <section className="annals-panel" aria-label="대화방 실록">
    <p className="drawer-intro">선택한 대화방의 사관 기록입니다. 사관 참여 또는 자동 요약을 켠 회의만 보관합니다.</p>
    <button type="button" className="quiet-button" disabled={!roomId||disabled||loading||saving} onClick={()=>setRevision((v)=>v+1)}>실록 새로고침</button>
    {error&&<p role="alert">{error}</p>}{loading&&<p role="status">실록 불러오는 중…</p>}
    {!loading&&!records.length&&<p>{roomId?'저장된 실록이 없습니다. 사관 설정에서 참여 또는 자동 요약을 선택하세요.':'대화방을 선택해 주세요.'}</p>}
    {records.map((record)=><article className="annal-record" key={record.annal_id}>
      <h3>회의 {record.turn_version} · {record.question}</h3>
      <small>{new Date(record.created_at).toLocaleString('ko-KR')} · {record.historian_provider} / {record.historian_model}</small>
      {record.is_truncated&&<p role="status">토큰 한도로 요약이 잘렸습니다. 원본 보고를 함께 확인하세요.</p>}
      <h4>사관 요약</h4><p className="annal-text">{record.summary}</p>
      <Decision record={record} disabled={disabled||saving} onSave={(value)=>save(record,value)}/>
      <h4>각 신하의 의견</h4>{record.minister_opinions.map((opinion)=><details key={opinion.office_id}><summary>{opinion.office_name}</summary><p className="annal-text">{opinion.opinion}</p></details>)}
      <h4>미해결 쟁점</h4><ul>{record.unresolved_issues.length?record.unresolved_issues.map((text,index)=><li key={index}>{text}</li>):<li>별도 구조화된 기록 없음 — 요약과 원문을 확인하세요.</li>}</ul>
      <h4>후속 과제</h4><ul>{record.follow_up_tasks.length?record.follow_up_tasks.map((text,index)=><li key={index}>{text}</li>):<li>별도 구조화된 기록 없음 — 요약과 원문을 확인하세요.</li>}</ul>
    </article>)}
  </section>;
}
