import { lazy, Suspense, useCallback, useEffect, useReducer, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { api, request, describeError, isAborted } from './api';
import { courtProgressReducer, EMPTY_PROGRESS } from './courtProgress';
import { loadChatGPT } from './chatgptCapabilities';
import { useCourtRoom, PREVIEW_COURT, effectiveOrder } from './hooks/useCourtRoom';
import { MeetingHistory } from './components/MeetingHistory';
import { AnnalsPanel } from './components/AnnalsPanel';
import { RoomActions } from './components/RoomActions';
import { COURT_CHARACTERS } from './art/courtSprites';
import { PalaceScene } from './components/PalaceScene';
import { CourtDrawer } from './components/CourtDrawer';
import { UsagePanel } from './components/UsagePanel';
import { ChatGPTConnectionPanel } from './components/ChatGPTConnectionPanel';
import { formatTime } from './components/MessageCard';
import type { ChatGPTCapabilities, Conversation, ConversationSummary, Health } from './types';
import './royal.css';
import { useOrchestration } from './hooks/useOrchestration';
import { OrchestrationPanel } from './components/OrchestrationPanel';
import { useReducedMotion } from './courtAnimation';

const ClassicStudio=lazy(()=>import('./ClassicStudio'));
type Panel='rooms'|'history'|'annals'|'usage'|'settings'|'orchestration'|null;
function Icon({kind}:{kind:'rooms'|'history'|'settings'|'plus'|'close'|'arrow'}) {
  const paths={rooms:'M3 3h6v6H3zM13 3h6v6h-6zM3 13h6v6H3zM13 13h6v6h-6z',
    history:'M5 3h12v16H5zM8 7h6M8 11h6M8 15h4',settings:'M8 3h6v3l3 2 3 1v6l-3 1-3 2v3H8v-3l-3-2-3-1V9l3-1 3-2zM8 12h6',
    plus:'M11 4v14M4 11h14',close:'M5 5l12 12M17 5L5 17',arrow:'M4 11h14M12 5l6 6-6 6'};
  return <svg viewBox="0 0 22 22" width="22" height="22" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.5"><path d={paths[kind]}/></svg>;
}
function Drawer({title,side='left',onClose,children,wide=false}:{title:string;side?:'left'|'right';onClose:()=>void;children:ReactNode;wide?:boolean}) {
  const ref=useRef<HTMLElement>(null);
  useEffect(()=>{
    const previous=document.activeElement as HTMLElement|null;
    ref.current?.querySelector<HTMLButtonElement>('button')?.focus();
    return ()=>{if(previous?.isConnected) previous.focus();};
  },[]);
  return <aside ref={ref} role="dialog" aria-label={title} className={'royal-drawer '+side+(wide?' wide':'')}
    onKeyDown={(event)=>{if(event.key==='Escape'&&!(event.target as Element).closest('dialog[open]')) {event.preventDefault();onClose();}}}>
    <header className="drawer-heading"><div><span className="overline">ROYAL COURT</span><h2>{title}</h2></div>
      <button className="icon-button" type="button" aria-label={title+' 닫기'} onClick={onClose}><Icon kind="close"/></button></header>
    <div className="drawer-body">{children}</div>
  </aside>;
}
function remember(id:string) { const url=new URL(location.href);url.searchParams.set('conversation',id);history.replaceState(null,'',url); }

export default function App() {
  const systemReduced=useReducedMotion();
  const [manualReduced,setManualReduced]=useState(false);
  const [panel,setPanel]=useState<Panel>(null),[office,setOffice]=useState<string|null>(null);
  const [rooms,setRooms]=useState<ConversationSummary[]>([]),[nextOffset,setNextOffset]=useState(0),[hasMore,setHasMore]=useState(false);
  const [conversation,setConversation]=useState<Conversation|null>(null);
  const [health,setHealth]=useState<Health|null>(null),[healthError,setHealthError]=useState(false);
  const [listLoading,setListLoading]=useState(false),[listError,setListError]=useState<string|null>(null);
  const [pending,setPending]=useState(false),[error,setError]=useState<string|null>(null),[notice,setNotice]=useState<string|null>(null);
  const [prompt,setPrompt]=useState(''),[advanced,setAdvanced]=useState(false);
  const [chatgpt,setChatgpt]=useState<ChatGPTCapabilities>({accountId:null,models:[],ready:false});
  const [progress,dispatch]=useReducer(courtProgressReducer,EMPTY_PROGRESS);
  const onChatGPTChange=useCallback((next:ChatGPTCapabilities)=>setChatgpt(next),[]);
  const room=useCourtRoom(conversation?.conversation_id,chatgpt,dispatch);
  // The connection panel reports only while it is open. A saved or newly chosen
  // ChatGPT appointment needs the same status and catalog on the palace screen.
  const needsChatGPT=!!room.court?.appointments.some((item)=>item.provider_id==='chatgpt');
  const settingsOpen=panel==='settings', chatgptReady=useRef(false);
  chatgptReady.current=chatgpt.ready;
  useEffect(()=>{
    if(!needsChatGPT||settingsOpen||chatgptReady.current) return;
    const controller=new AbortController();
    loadChatGPT(controller.signal).then(({capabilities})=>{if(!controller.signal.aborted)setChatgpt(capabilities);})
      .catch((failure)=>{if(!isAborted(failure)&&!controller.signal.aborted)
        setChatgpt({accountId:null,models:[],ready:false,reason:describeError(failure)});});
    return ()=>controller.abort();
  },[needsChatGPT,settingsOpen]);
  const flow=useOrchestration(conversation?.conversation_id,chatgpt,dispatch,async()=>{
    if(conversation){setConversation(await api.get(conversation.conversation_id));await refreshList();}
  });
  const lock=useRef(false),listSequence=useRef(0);
  const busy=pending||room.working||room.loading||flow.working;
  const court=room.court||PREVIEW_COURT;
  const order=effectiveOrder(court);
  const selected=COURT_CHARACTERS.find((actor)=>actor.id===office);
  async function refreshList(offset=0,signal?:AbortSignal) {
    const sequence=++listSequence.current;setListLoading(true);setListError(null);
    try {
      const page=await api.list(offset,signal);
      if(sequence!==listSequence.current||signal?.aborted) return;
      setRooms((current)=>offset? [...current,...page.items.filter((item)=>!current.some((old)=>old.conversation_id===item.conversation_id))]:page.items);
      setNextOffset(offset+page.items.length);setHasMore(page.items.length===page.limit);
    } catch(failure) {if(!isAborted(failure)&&sequence===listSequence.current) setListError(describeError(failure));}
    finally {if(sequence===listSequence.current) setListLoading(false);}
  }
  async function checkHealth(signal?:AbortSignal) {
    try {setHealth(await api.health(signal));setHealthError(false);}
    catch(failure) {if(!isAborted(failure)) {setHealth(null);setHealthError(true);}}
  }
  async function openRoom(id:string,signal?:AbortSignal) {
    if(lock.current||room.working) return;
    lock.current=true;setPending(true);setError(null);
    try {
      const restored=await api.get(id,signal);
      if(signal?.aborted) return;
      setConversation(restored);remember(id);setPrompt('');setNotice(null);dispatch({type:'client_clear'});setOffice(null);
    } catch(failure) {if(!isAborted(failure))setError(describeError(failure));}
    finally {lock.current=false;setPending(false);}
  }
  useEffect(()=>{
    const controller=new AbortController();
    void checkHealth(controller.signal);void refreshList(0,controller.signal);
    const id=new URLSearchParams(location.search).get('conversation');
    if(id) void Promise.resolve().then(()=>{if(!controller.signal.aborted) void openRoom(id,controller.signal);});
    return ()=>controller.abort();
  },[]);
  async function createRoom() {
    if(lock.current||busy) return;
    lock.current=true;setPending(true);setError(null);
    try {
      const created=await api.create();setConversation(created);remember(created.conversation_id);
      setPrompt('');setNotice('새 대화방이 준비되었습니다. 왕의 명령을 내려 주세요.');dispatch({type:'client_clear'});setOffice(null);setPanel(null);
      await refreshList();
    } catch(failure) {setError(describeError(failure));}
    finally {lock.current=false;setPending(false);}
  }
  async function manageRoom(id:string,title?:string) {
    if(lock.current||busy) return;
    lock.current=true;setPending(true);setError(null);
    try {
      if(title!==undefined) {
        const updated=await request<Conversation>('/conversations/'+encodeURIComponent(id),{method:'PATCH',body:JSON.stringify({title})});
        ++listSequence.current;setListLoading(false);
        setRooms((items)=>items.map((item)=>item.conversation_id===id?{...item,title:updated.title}:item));
        setConversation((current)=>current?.conversation_id===id?{...current,title:updated.title}:current);
      } else {
        await request<void>('/conversations/'+encodeURIComponent(id),{method:'DELETE'});
        ++listSequence.current;setListLoading(false);
        setRooms((items)=>items.filter((item)=>item.conversation_id!==id));
        if(conversation?.conversation_id===id) {
          setConversation(null);setOffice(null);setPrompt('');dispatch({type:'client_clear'});
          const url=new URL(location.href);url.searchParams.delete('conversation');history.replaceState(null,'',url);
        }
        await refreshList();
      }
    } catch(failure) {setError(describeError(failure));}
    finally {lock.current=false;setPending(false);}
  }
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(busy||lock.current||!conversation||!room.ready||!prompt.trim()) return;
    lock.current=true;setError(null);setNotice(null);
    const current=conversation,question=prompt.trim();
    try {
      const result=await room.run(question);
      if(!result) return;
      setPending(true);setPrompt('');
      setConversation({...current,version:result.version,messages:[...current.messages,{
        message_id:'local-'+crypto.randomUUID(),role:'user',content:question,created_at:new Date().toISOString(),
        agent_id:null,provider_id:null,model_name:null,finish_reason:null,output_token_limit:null,
        prompt_tokens:null,completion_tokens:null,reasoning_tokens:null,is_truncated:false,
      },...result.messages]});
      setNotice(result.warnings.join(' ')||'신하 '+result.messages.length+'명의 보고가 회의록에 저장되었습니다.');
      try {setConversation(await api.get(current.conversation_id));}
      catch {setError('응답은 저장됐지만 기록 조회에 실패했습니다. 회의록에서 기록 새로고침을 눌러 주세요.');}
      await refreshList();
    } finally {lock.current=false;setPending(false);}
  }
  function openPanel(next:Exclude<Panel,null>) {setPanel(panel===next?null:next);setOffice(null);setAdvanced(false);}
  function closeSettings() {
    setPanel(null);setAdvanced(false);
    const id=new URLSearchParams(location.search).get('conversation');
    if(id && id!==conversation?.conversation_id) {void openRoom(id);void refreshList();}
  }
  const active=Object.entries(progress.agents).find(([,status])=>status==='generating');
  const activeName=COURT_CHARACTERS.find((actor)=>actor.id===active?.[0])?.name;
  const workLabel=(room.working||flow.generating)?(activeName?activeName+' · AI 실행 중':'회의 처리 중')
    :progress.phase==='completed'?'보고 저장 완료':progress.phase==='failed'?'회의 중단':progress.phase==='disconnected'?'연결 확인 필요':'왕의 명령 대기';
  const allMock=court.appointments.filter((item)=>order.includes(item.office_id)).every((item)=>item.provider_id==='mock');
  const blockReason=conversation&&!busy?room.blockReason:null;
  const commandHelp=!conversation?'왼쪽 + 버튼으로 대화방을 만들거나 기존 대화를 선택하세요.'
    :room.loading?'관직 설정을 불러오고 있습니다.'
    :'선택한 신하만 순서대로 응답합니다. Ctrl + Enter로 시작';
  return <div className="royal-app">
    <header className="royal-header">
      <div className="royal-brand"><span className="brand-seal" aria-hidden="true"><i/><i/><i/></span>
        <div><span className="overline">MULTI AI STUDIO</span><h1>조선 AI 조정 <span>왕의 집무실</span></h1></div></div>
      <div className="meeting-summary"><span className={'mode-badge '+(allMock?'mock':'live')}>{allMock?'MOCK · 연습 회의':'연결 모델 회의'}</span>
        <span className="attendance">참여 신하 <b>{String(order.length).padStart(2,'0')}</b><small>/ 10</small></span></div>
      <div className="royal-health" role="status"><span className={health?'signal ok':healthError?'signal error':'signal'}/>
        <span>{health?'서버 연결됨':healthError?'서버 연결 확인 필요':'서버 확인 중'}<small>{health?.storage==='postgres'?'PostgreSQL · 기록 보관':health?'메모리 · 임시 기록':'로컬 서버'}</small></span></div>
    </header>
    <div className="royal-body">
      <nav className="royal-rail" aria-label="조정 메뉴">
        <button type="button" className="new-room" aria-label="새 대화방 만들기" disabled={busy} onClick={()=>void createRoom()}><Icon kind="plus"/><span>새 대화</span></button>
        {([['rooms','대화방'],['history','회의록'],['annals','실록'],['usage','사용량 관리'],['orchestration','협업 검증'],['settings','설정']] as const).map(([id,name])=><button type="button" key={id}
          aria-label={name} aria-pressed={panel===id} onClick={()=>openPanel(id)}><Icon kind={id==='annals'||id==='usage'||id==='orchestration'?'history':id}/><span>{name}</span></button>)}
        <span className="rail-bottom">LOCAL<br/>COURT</span>
      </nav>
      <main className="royal-stage" aria-label="궁궐 작업 공간">
        <PalaceScene manualReduced={manualReduced} progress={progress} appointments={flow.generating&&flow.active?Object.values(flow.active.appointments):room.runningAppointments||court.appointments} order={flow.order||room.runningOrder||order} blocked={room.blocked}
          selectedOffice={office} onSelectOffice={(id)=>{setOffice(id);setPanel(null);}}/>
        <div className={'court-work-status '+progress.phase} role="status"><span className={room.working||flow.generating?'work-indicator running':'work-indicator'}/>{workLabel}</div>
        {panel==='rooms'&&<Drawer title="대화방" onClose={()=>setPanel(null)}>
          <p className="drawer-intro">이전의 논의를 다시 이어갑니다.</p>
          <button type="button" className="gold-button full-width" disabled={busy} onClick={()=>void createRoom()}>새 대화방 만들기</button>
          <button type="button" className="quiet-button" disabled={busy||listLoading} onClick={()=>{void refreshList();void checkHealth();}}>목록 새로고침</button>
          {listLoading&&<p role="status">목록 불러오는 중…</p>}
          {listError&&<p role="alert" className="royal-error">{listError}</p>}
          {!rooms.length&&!listLoading&&<p className="panel-empty">아직 저장된 대화가 없습니다.</p>}
          <nav className="royal-room-list" aria-label="저장된 대화 목록">
            {rooms.map((item)=><div className="room-entry" key={item.conversation_id}><button type="button" disabled={busy}
              aria-current={conversation?.conversation_id===item.conversation_id?'page':undefined}
              onClick={()=>void openRoom(item.conversation_id)}>
              <span className="room-number">{item.title||'대화 '+item.conversation_id.slice(0,8)}</span><small>{formatTime(item.created_at)}</small>
              <span>{item.message_count}개의 기록 <i>버전 {item.version}</i></span>
            </button><RoomActions room={item} disabled={busy} onRename={(title)=>manageRoom(item.conversation_id,title)} onDelete={()=>manageRoom(item.conversation_id)}/></div>)}
          </nav>
          {hasMore&&<button className="quiet-button" type="button" disabled={busy||listLoading} onClick={()=>void refreshList(nextOffset)}>이전 대화 더 불러오기</button>}
        </Drawer>}
        {panel==='annals'&&<Drawer title="실록" wide onClose={()=>setPanel(null)}>
          <AnnalsPanel key={conversation?.conversation_id||'none'} roomId={conversation?.conversation_id} conversationVersion={conversation?.version} disabled={busy}/>
        </Drawer>}
        {panel==='orchestration'&&<Drawer title="협업 검증" wide onClose={()=>setPanel(null)}><OrchestrationPanel flow={flow} court={court} dirty={room.dirty} disabled={!conversation||pending||room.working||room.loading}/></Drawer>}
        {panel==='usage'&&<Drawer title="사용량 관리" wide onClose={()=>setPanel(null)}><UsagePanel/></Drawer>}
        {panel==='history'&&<Drawer title="회의록" wide onClose={()=>setPanel(null)}>
          <div className="history-toolbar"><p>{conversation?'대화 '+conversation.conversation_id.slice(0,8)+' · 버전 '+conversation.version:'대화방을 선택해 주세요.'}</p>
            <button type="button" className="quiet-button" disabled={!conversation||busy} onClick={()=>conversation&&void openRoom(conversation.conversation_id)}>기록 새로고침</button></div>
          {!conversation?.messages.length&&<p className="panel-empty">왕의 명령과 신하의 보고는 회의가 완료된 뒤 이곳에 기록됩니다.</p>}
          <div className="royal-history" aria-label="질문과 AI 답변">{conversation&&<MeetingHistory messages={conversation.messages} outcomes={Object.assign({},...flow.items.map(w=>w.report_outcomes||{}))}/>}</div>
        </Drawer>}
        {panel==='settings'&&<Drawer title="설정" wide onClose={closeSettings}>
          <div className="settings-note motion-preference"><h3>화면과 동작</h3><label><input type="checkbox" checked={systemReduced||manualReduced} disabled={systemReduced} onChange={(event)=>setManualReduced(event.target.checked)}/> 모션 줄이기{systemReduced&&" · 시스템 설정"}</label><p>이동과 도트 동작을 줄여도 실제 AI 진행 상태는 계속 표시합니다.</p></div>
          <div className="settings-tabs"><button type="button" aria-pressed={!advanced} onClick={()=>setAdvanced(false)}>계정 연결</button>
            <button type="button" aria-pressed={advanced} onClick={()=>{setAdvanced(true);setChatgpt({accountId:null,models:[],ready:false});}}>기존 2모델 협업 도구</button></div>
          {advanced?<div className="classic-console"><Suspense fallback={<p>협업 도구 불러오는 중…</p>}><ClassicStudio/></Suspense></div>:<>
            <p className="drawer-intro">개인 구독과 학교 모델을 구분해 신하에게 임명하세요. API 키는 서버에서만 관리합니다.</p>
            <ChatGPTConnectionPanel onChange={onChatGPTChange} disabled={busy}/>
            <div className="settings-note"><h3>학교 계정 · Timely</h3><p>GPT · Claude · Gemini · Solar를 지원합니다. 신하를 선택한 뒤 학교 Provider와 모델 목록을 직접 선택하세요.</p>
              <p>학교 계정에는 학교의 사용량·크레딧 정책이 적용됩니다. 자동 모델 조회·생성·재시도는 하지 않습니다.</p></div>
            <div className="settings-note"><h3>관직과 역할 설정</h3><p>궁궐의 신하를 선택하면 오른쪽에서 Provider·모델·역할·참여·실행 순서를 편집할 수 있습니다.</p></div>
          </>}
        </Drawer>}
        {office&&selected&&<Drawer title={selected.name+' 설정'} side="right" onClose={()=>setOffice(null)}>
          <CourtDrawer key={office} id={office} room={room} chatgpt={chatgpt} disabled={pending||room.loading} onAccounts={()=>{setOffice(null);setPanel('settings');setAdvanced(false);}}/>
        </Drawer>}
      </main>
    </div>
    <footer className="royal-command">
      <div className="command-heading"><div><span className="command-mark" aria-hidden="true"/><label htmlFor="royal-prompt">왕의 명령</label>
        <span className="current-room">{conversation?(conversation.title||'대화 '+conversation.conversation_id.slice(0,8)):'대화방 선택 전'}</span></div>
        <button className="history-shortcut" type="button" onClick={()=>openPanel('history')}>회의록 보기 <span>↗</span></button></div>
      <form onSubmit={(event)=>void submit(event)} className="command-form">
        <textarea id="royal-prompt" maxLength={16000} rows={2} value={prompt} disabled={!conversation||busy}
          onChange={(event)=>setPrompt(event.target.value)} aria-describedby="command-help"
          onKeyDown={(event)=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();event.currentTarget.form?.requestSubmit();}}}
          placeholder="어떤 일을 논의할까요? 왕의 명령을 내려 주세요."/>
        {room.dirty&&<button className="quiet-button" type="button" disabled={busy||!room.valid} onClick={()=>void room.save()}>설정 저장</button>}
        <button type="submit" className="start-meeting" title={blockReason||undefined} aria-describedby="command-help" disabled={busy||!room.ready||!prompt.trim()}>
          <span>{room.working?'회의 진행 중':'회의 시작'}</span><Icon kind="arrow"/></button>
      </form>
      <div className="command-bottom"><p id="command-help">{error||room.error?<span role="alert" className="command-error">{error||room.error}</span>
        :<>{notice&&<span role="status" className="command-notice">{notice} </span>}
          {blockReason?<span role="status" className="command-reason">{blockReason}</span>:!notice&&commandHelp}</>}</p>
        <span>{prompt.length.toLocaleString('ko-KR')} / 16,000 <i>·</i> {room.plan?'예상 생성 '+room.plan.generation_calls+'회':'명시적 실행만 허용'}</span></div>
    </footer>
  </div>;
}
