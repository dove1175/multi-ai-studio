import { memo, useState } from 'react';
import { COURT_CHARACTERS } from '../art/courtSprites';
import { actorPose, useCourtMotion, useReducedMotion } from '../courtAnimation';
import { EMPTY_PROGRESS, EXECUTION_LABELS, type CourtProgress } from '../courtProgress';
import { PREVIEW_COURT, PROVIDER_IDENTITY, type Appointment } from '../hooks/useCourtRoom';
import { PalaceInterior } from './PalaceInterior';
import { CourtFigure } from './CourtFigure';

function CourtActors({progress,appointments,order,selected,onSelect,reduced}:{
  progress:CourtProgress;appointments:Appointment[];order:string[];selected:string|null;
  onSelect:(id:string)=>void;reduced:boolean;
}) {
  const {visual,clock}=useCourtMotion(progress,reduced);
  return <div className="court-cast">
    <div className="king-seat" data-king-position="480,198" title="왕 · 붉은 곤룡포 · 익선관">
      <CourtFigure actor={COURT_CHARACTERS[0]} facing="seated" clock={clock}/>
      <span className="king-name">왕<span>최종 의사결정</span></span>
    </div>
    {COURT_CHARACTERS.slice(1).map((actor,index)=>{
      const pose=actorPose(index,actor.id,progress,visual,reduced), actual=progress.agents[actor.id]||'waiting';
      const item=appointments.find((entry)=>entry.office_id===actor.id);
      const identity=PROVIDER_IDENTITY[item?.provider_id||'mock'], number=order.indexOf(actor.id);
      return <button type="button" key={actor.id} className={'court-actor '+(selected===actor.id?'selected ':'')+
        (number>=0?'appointed ':'')+actual} data-office={actor.id} data-execution-state={actual}
        data-position={pose.x+','+pose.y} aria-label={actor.name}
        aria-description={identity.name+' · '+identity.account+' · '+EXECUTION_LABELS[actual]}
        aria-pressed={selected===actor.id}
        style={{left:(pose.x/960*100)+'%',top:(pose.y/480*100)+'%'}} onClick={()=>onSelect(actor.id)}
        title={actor.name+' · '+identity.name+' · '+identity.account+'\n'+(item?.model_name||'mock-v1')}>
        <span className="actor-sprite"><CourtFigure actor={actor} state={pose.state} clock={clock}
          facing={visual.actor===actor.id&&visual.phase==='return'?'front':'back'}/></span>
        <span className="actor-nameplate"><span className="actor-office">{number>=0&&<b>{String(number+1).padStart(2,'0')}</b>}{actor.name}
          {(actual==='error'||actual==='departed')&&<i aria-hidden="true">!</i>}</span>
          <span className="actor-model">{identity.name}<em className={item?.provider_id.startsWith('timely')?'school-tag':'personal-tag'}>
            {item?.provider_id.startsWith('timely')?'학교':item?.provider_id==='mock'?'연습':'개인'}</em></span>
          {actual!=='waiting'&&<span className="actor-state">{EXECUTION_LABELS[actual]}</span>}
        </span>
      </button>;
    })}
  </div>;
}
export const PalaceScene=memo(function PalaceScene({progress=EMPTY_PROGRESS,appointments=PREVIEW_COURT.appointments,
  order=PREVIEW_COURT.execution_order,selectedOffice=null,onSelectOffice=()=>undefined}:{
  progress?:CourtProgress;appointments?:Appointment[];order?:string[];selectedOffice?:string|null;onSelectOffice?:(id:string)=>void;
}) {
  const systemReduced=useReducedMotion(),[manualReduced,setManualReduced]=useState(false),reduced=systemReduced||manualReduced;
  return <section className="throne-room" aria-label="근정전 조정">
    <div className="room-location"><span className="location-line"/><span>경복궁 · 근정전</span><small>GEUNJEONGJEON HALL</small></div>
    <div className="room-frame">
      <PalaceInterior/>
      <CourtActors progress={progress} appointments={appointments} order={order} selected={selectedOffice}
        onSelect={onSelectOffice} reduced={reduced}/>
    </div>
    <div className="room-help"><span className="pixel-cursor"/><span>신하를 선택하여 관직과 AI를 임명하세요</span></div>
    <label className="motion-setting"><input type="checkbox" checked={reduced} disabled={systemReduced}
      onChange={(event)=>setManualReduced(event.target.checked)}/>모션 줄이기{systemReduced&&' · 시스템 설정'}</label>
  </section>;
});
