import { useState } from 'react';
import type { ConversationSummary } from '../types';

export function RoomActions({room,disabled,onRename,onDelete}:{room:ConversationSummary;disabled:boolean;
  onRename:(title:string)=>Promise<void>;onDelete:()=>Promise<void>}) {
  const [mode,setMode]=useState<'menu'|'rename'|'delete'|null>(null);
  const [title,setTitle]=useState(room.title||'');
  return <div className="room-actions">
    <button type="button" aria-label={(room.title||'대화 '+room.conversation_id.slice(0,8))+' 메뉴'}
      aria-expanded={mode!==null} disabled={disabled} onClick={()=>setMode(mode?null:'menu')}>⋯</button>
    {mode==='menu'&&<div className="room-action-menu">
      <button type="button" disabled={disabled} onClick={()=>{setTitle(room.title||'');setMode('rename');}}>이름 변경</button>
      <button type="button" disabled={disabled} onClick={()=>setMode('delete')}>삭제</button>
    </div>}
    {mode==='rename'&&<form aria-label="대화방 이름 변경" onSubmit={(event)=>{event.preventDefault();void onRename(title.trim()).then(()=>setMode(null));}}>
      <label>대화방 이름<input autoFocus maxLength={80} value={title} disabled={disabled} onChange={(event)=>setTitle(event.target.value)}/></label>
      <button type="submit" disabled={disabled||!title.trim()}>이름 저장</button>
      <button type="button" disabled={disabled} onClick={()=>setMode(null)}>취소</button>
    </form>}
    {mode==='delete'&&<div role="alertdialog" aria-label="대화방 삭제 확인">
      <p>이 대화방의 메시지·관직 설정·실록을 모두 삭제할까요? 복구할 수 없습니다. 다른 대화방은 유지됩니다.</p>
      <button type="button" disabled={disabled} onClick={()=>void onDelete()}>삭제 확인</button>
      <button type="button" disabled={disabled} onClick={()=>setMode(null)}>취소</button>
    </div>}
  </div>;
}
