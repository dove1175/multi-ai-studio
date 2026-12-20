import { memo, useMemo } from 'react';
import { spriteFrameAt, type CourtCharacter, type AnimationState, type Pixel } from '../art/courtSprites';
import { SpritePixels } from './PixelCharacter';

export const CourtFigure = memo(function CourtFigure({actor,state='idle',clock=0,facing='back'}:{
  actor:CourtCharacter;state?:AnimationState;clock?:number;facing?:'back'|'front'|'seated';
}) {
  const sample=spriteFrameAt(actor,state,clock);
  const frameIndex=actor.animations[state].indexOf(sample.frame);
  const pixels=useMemo(()=>{
    const ink='#202b2b', p:Pixel[]=[];
    const r=(x:number,y:number,w:number,h:number,c:string)=>p.push([x,y,w,h,c]);
    if (facing==='seated') {
      const base=sample.frame.pixels.filter((_,index)=>index!==0&&index!==1&&index!==2);
      return [...base,[7,30,20,5,actor.shade],[9,30,16,3,actor.robe],
        [10,34,5,2,ink],[19,34,5,2,ink]] as Pixel[];
    }
    r(7,38,19,2,'#302d25');
    r(10,35-(state==='walk'&&frameIndex===0?1:0),5,4,ink);
    r(18,35-(state==='walk'&&frameIndex===1?1:0),5,4,ink);
    r(8,20,17,16,ink); r(9,20,15,15,actor.robe);
    r(7,23,4,8,actor.shade);r(23,23,3,8,actor.shade);
    r(10,22,2,11,actor.highlight);r(21,22,3,13,actor.shade);
    r(9,33,15,3,actor.shade);r(10,29,14,2,ink);
    r(11,9,12,11,ink);r(10,12,2,4,'#c38b6b');r(23,12,1,4,'#c38b6b');
    r(12,17,10,3,'#343e38');r(12,20,10,2,'#dfd5b6');
    r(11,4,12,7,ink);r(12,5,9,2,'#46534b');
    r(4,7,7,3,ink);r(23,7,6,3,ink);
    r(13,23,8,6,'#304950');
    if(actor.id==='byeongjo') {
      r(14,24,6,4,'#c8a26e');r(15,24,1,2,ink);r(18,24,1,2,ink);
      r(16,26,2,1,ink);r(15,28,4,1,'#e9d4a0');
    } else {
      r(14,24,6,4,'#e2cf9d');r(14,25,2,1,'#f2e5c3');r(18,25,2,1,'#f2e5c3');
      r(16,24,1,3,'#587260');
    }
    if (state==='work') {
      r(24,23,5,8,'#e4d6b4');r(25,24,3,1,'#98744e');
      r(22+(frameIndex%2),23,1,8,ink);r(21,28,3,2,'#dbb38a');
    }
    if (state==='report') {
      r(8,19+(frameIndex%2),18,5,'#d8c296');r(9,23,3,2,'#dbb38a');r(22,23,3,2,'#dbb38a');
    }
    return p;
  },[actor,sample.frame,frameIndex,state,facing]);
  return <svg className="pixel-character court-figure" viewBox="0 0 32 40" width="64" height="80"
    shapeRendering="crispEdges" aria-hidden="true" focusable="false">
    {facing==='front'?<><SpritePixels actor={actor} state={state} elapsedMs={clock}/>
      <g data-detail="samo-face-and-rank-badge">
        <path d="M5 7h4M25 7h3M13 5h7" stroke="#75847c" strokeWidth="1"/>
        <path d="M13 11h2M19 11h2" stroke="#6b5146" strokeWidth="1"/>
        <rect x="13" y="13" width="1" height="1" fill="#fff0d1"/>
        <rect x="20" y="13" width="1" height="1" fill="#fff0d1"/>
        <path d="M11 22v9M22 22v10" stroke={actor.highlight} strokeWidth="1"/>
        <rect x="12" y="22" width="10" height="8" fill="#202e34"/>
        <rect x="13" y="23" width="8" height="6" fill="#dbc38c"/>
        <rect x="14" y="24" width="6" height="4" fill={actor.id==='byeongjo'?'#8a6247':'#355d62'}/>
        <path d="M14 25h2v1h2v-1h2M16 24h2M16 27h3" stroke="#fff0cb" strokeWidth="1"/>
        <rect x="10" y="30" width="14" height="1" fill="#252d30"/>
        <path d="M12 30h1M16 30h1M20 30h1" stroke="#d8be79" strokeWidth="1"/>
      </g></>:
      <g data-character={actor.id} data-animation={state} data-facing={facing}>
        {pixels.map(([x,y,width,height,fill],index)=><rect key={index} x={x} y={y} width={width} height={height} fill={fill}/>)}
      </g>}
  </svg>;
});
