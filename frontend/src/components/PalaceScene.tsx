import { memo, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { COURT_CHARACTERS } from '../art/courtSprites';
import { actorPose, homePosition, useCourtMotion, useReducedMotion } from '../courtAnimation';
import { EMPTY_PROGRESS, EXECUTION_LABELS, type CourtProgress } from '../courtProgress';
import { PREVIEW_COURT, PROVIDER_IDENTITY, type Appointment } from '../hooks/useCourtRoom';
import { PalaceInterior } from './PalaceInterior';
import { CourtFigure } from './CourtFigure';
import { alongPath, routeAround, type Rect } from '../courtPaths';

function CourtActors({progress,appointments,order,blocked,selected,onSelect,reduced}:{
  progress:CourtProgress;appointments:Appointment[];order:string[];selected:string|null;
  onSelect:(id:string)=>void;reduced:boolean;blocked:string[];
}) {
  const {visual,clock}=useCourtMotion(progress,reduced);
  const presence=useRef<Record<string,{inside:boolean;at:number}>>({});
  const doorway=useRef(0);
  const cast=useRef<HTMLDivElement>(null);
  for(const actor of COURT_CHARACTERS.slice(1)) {
    const inside=order.includes(actor.id)&&!blocked.includes(actor.id)&&progress.agents[actor.id]!=='departed';
    const previous=presence.current[actor.id];
    if(!previous||previous.inside!==inside){
      const at=!previous?clock-2000:reduced?clock:Math.max(clock,doorway.current);
      presence.current[actor.id]={inside,at};
      if(previous&&!reduced)doorway.current=at+1400;
    }
  }
  const presenceKey=JSON.stringify(presence.current);
  const [layout,setLayout]=useState<{width:number;height:number;unit:number;actorHeight:number;spriteWidth:number;spriteHeight:number;labelHeight:number;courtyard:number;king:Rect}|null>(null);
  useLayoutEffect(()=>{
    if(typeof ResizeObserver==='undefined')return;
    const element=cast.current!;
    const measure=()=>{
      const box=element.getBoundingClientRect(),actor=element.querySelector('.court-actor')!,sprite=actor.querySelector('svg')!.getBoundingClientRect();
      const king=element.querySelector('.king-seat')!.getBoundingClientRect();
      const label=actor.querySelector('.actor-nameplate')!.getBoundingClientRect().height;
      setLayout((old)=>({width:box.width,height:box.height,unit:Math.min(box.width/960,box.height/480),
        actorHeight:sprite.height+(label||old?.labelHeight||0),
        spriteWidth:sprite.width,spriteHeight:sprite.height,labelHeight:label||old?.labelHeight||0,
        courtyard:parseFloat(getComputedStyle(element.parentElement!).getPropertyValue('--courtyard-height')),
        king:{left:king.left-box.left,top:king.top-box.top,right:king.right-box.left,bottom:king.bottom-box.top+22}}));
    };
    measure();const observer=new ResizeObserver(measure);observer.observe(element);return()=>observer.disconnect();
  },[]);
  const routes=useMemo(()=>{
    if(!layout)return [];
    const {width,height,unit,actorHeight,spriteWidth,spriteHeight,labelHeight,courtyard,king}=layout;
    const homes=COURT_CHARACTERS.slice(1).map((_,i)=>({x:width/2+(homePosition(i).x-480)*unit,y:height/2+(homePosition(i).y-240)*unit}));
    const outside=homes.map((_,i)=>({x:(i+.5)*width/10,y:height-6}));
    return homes.map((home,index)=>{
      const own=presence.current[COURT_CHARACTERS[index+1].id];
      const obstaclesFor=(reporting:boolean)=>[king,...homes.flatMap((p,i)=>{
        if(i===index)return [];
        const other=presence.current[COURT_CHARACTERS[i+1].id];
        const inside=reporting||other.at+1400<=own.at?other.inside:!other.inside;
        const v=inside?p:outside[i];
        return [{left:v.x-spriteWidth/2,right:v.x+spriteWidth/2,top:v.y-actorHeight,bottom:v.y-labelHeight}];
      })];
      const obstacles=obstaclesFor(false);
      const size={x:spriteWidth,y:spriteHeight},bounds={x:width,y:height};
      const start={x:outside[index].x,y:outside[index].y-labelHeight},end={x:home.x,y:home.y-labelHeight};
      const gate={x:width/2,y:height-courtyard+25-labelHeight};
      const first=routeAround(start,gate,obstacles,size,bounds),second=routeAround(gate,end,obstacles,size,bounds);
      return {entrance:first.length&&second.length?[...first,...second.slice(1)]:[],
        report:routeAround(end,{x:width/2,y:height/2+115*unit-labelHeight},obstaclesFor(true),size,bounds)};
    });
  },[layout,presenceKey]);
  return <div className="court-cast" ref={cast}>
    <div className="king-seat" data-king-position="480,198" title="왕 · 붉은 곤룡포 · 익선관">
      <CourtFigure actor={COURT_CHARACTERS[0]} facing="seated" clock={clock}/>
      <span className="king-name">왕<span>최종 의사결정</span></span>
    </div>
    {COURT_CHARACTERS.slice(1).map((actor,index)=>{
      const executionPose=actorPose(index,actor.id,progress,visual,reduced||clock<doorway.current);
      const actual=blocked.includes(actor.id)?'departed':progress.agents[actor.id]||'waiting';
      const item=appointments.find((entry)=>entry.office_id===actor.id);
      const identity=PROVIDER_IDENTITY[item?.provider_id||'mock'], number=order.indexOf(actor.id);
      const inside=number>=0&&actual!=='departed';
      const pose=actual==='departed'?{...homePosition(index),state:'rest' as const}:executionPose;
      const movement=presence.current[actor.id];
      const elapsed=reduced?1:Math.max(0,Math.min(1,(clock-movement.at)/1400));
      const outsideX=(index+.5)*10;
      const homeLeft=`calc(50% + ${pose.x-480} * var(--court-unit))`;
      const homeTop=`calc(50% + ${pose.y-240} * var(--court-unit))`;
      const outsideLeft=outsideX+'%', outsideTop='calc(100% - 6px)';
      let left=inside?homeLeft:outsideLeft, top=inside?homeTop:outsideTop;
      const pending=elapsed<1&&clock<movement.at;
      if(pending){left=inside?outsideLeft:homeLeft;top=inside?outsideTop:homeTop;}
      const moving=!pending&&elapsed<1&&!!routes[index]?.entrance.length;
      const reporting=elapsed>=1&&!reduced&&clock>=doorway.current&&visual.actor===actor.id&&['walk','return'].includes(visual.phase)&&!!routes[index]?.report.length;
      if(moving||reporting) {
        const fraction=moving?(inside?elapsed:1-elapsed):visual.phase==='return'?1-Math.min(1,visual.elapsed/600):Math.min(1,visual.elapsed/600);
        const point=alongPath(moving?routes[index].entrance:routes[index].report,fraction)!;
        left=point.x+'px';top=point.y+'px';
      }
      const stateLabel=actual==='departed'?'한도 소진 · 퇴청':moving?(inside?'입청 중':'퇴청 중'):!inside?'궁궐 밖 대기':actual==='waiting'?'회의 참여 대기':EXECUTION_LABELS[actual];
      return <button type="button" key={actor.id} className={'court-actor '+(selected===actor.id?'selected ':'')+
        (number>=0?'appointed ':'')+actual} data-office={actor.id} data-execution-state={actual}
        data-position={inside?pose.x+','+pose.y:(48+index*96)+',610'} data-presence={inside?'inside':'outside'} data-travelling={moving||reporting?'true':'false'} data-motion={moving?(inside?'entering':'leaving'):'settled'} aria-label={actor.name}
        aria-description={identity.name+' · '+identity.account+' · '+stateLabel}
        aria-pressed={selected===actor.id}
        style={{left,top,zIndex:moving?12:5}} onClick={()=>onSelect(actor.id)}
        title={actor.name+' · '+identity.name+' · '+identity.account+'\n'+(item?.model_name||'모델 미선택')}>
        <span className="actor-sprite"><CourtFigure actor={actor} state={moving?'walk':!inside?'rest':pose.state} clock={clock}
          facing={moving&&inside?'back':visual.actor===actor.id&&visual.phase!=='return'?'back':'front'}/></span>
        <span className="actor-nameplate"><span className="actor-office">{number>=0&&<b>{String(number+1).padStart(2,'0')}</b>}{actor.name}
          {(actual==='error'||actual==='departed')&&<i aria-hidden="true">!</i>}</span>
          <span className="actor-model" title={item?.model_name}>{identity.name} · {item?.model_name||'모델 미선택'}<em className={item?.provider_id.startsWith('timely')?'school-tag':'personal-tag'}>
            {item?.provider_id.startsWith('timely')?'학교':item?.provider_id==='mock'?'연습':'개인'}</em></span>
          <span className="actor-state">{stateLabel}</span>
        </span>
      </button>;
    })}
  </div>;
}
export const PalaceScene=memo(function PalaceScene({progress=EMPTY_PROGRESS,appointments=PREVIEW_COURT.appointments,blocked=[],
  order=PREVIEW_COURT.execution_order,selectedOffice=null,onSelectOffice=()=>undefined,manualReduced=false}:{
  progress?:CourtProgress;appointments?:Appointment[];order?:string[];selectedOffice?:string|null;onSelectOffice?:(id:string)=>void;blocked?:string[];manualReduced?:boolean;
}) {
  const systemReduced=useReducedMotion(),reduced=systemReduced||manualReduced;
  return <section className="throne-room" aria-label="근정전 조정">
    <div className="room-location"><span className="location-line"/><span>경복궁 · 근정전</span><small>GEUNJEONGJEON HALL</small></div>
    <div className="room-frame">
      <PalaceInterior/>
    </div>
    <div className="palace-courtyard" aria-label="궁궐 밖 대기 공간"><span>궁궐 밖 · 대기 / 퇴청</span></div>
    <CourtActors progress={progress} appointments={appointments} order={order} blocked={blocked} selected={selectedOffice}
      onSelect={onSelectOffice} reduced={reduced}/>
    <div className="room-help"><span className="pixel-cursor"/><span>신하를 선택하여 관직과 AI를 임명하세요</span></div>

  </section>;
});
