import { memo, useId } from 'react';

/** Original pixel construction. No imported game, museum or stock imagery. */
function Flower({x,y,size=1}:{x:number;y:number;size?:number}) {
  return <g transform={'translate('+x+' '+y+') scale('+size+')'}>
    <path d="M-2-6H2V-3H5V-1H7V2H3V5H1V7H-2V3H-5V1H-7V-2H-3Z" fill="#548477"/>
    <path d="M-1-4H1V-1H4V1H1V4H-1V1H-4V-1H-1Z" fill="#c5b776"/>
    <rect x="-1" y="-1" width="2" height="2" fill="#a34939"/>
  </g>;
}
function Band({x,y,width}:{x:number;y:number;width:number}) {
  return <g>
    <rect x={x} y={y} width={width} height="20" fill="#1e5146"/>
    <rect x={x} y={y} width={width} height="2" fill="#b39555"/>
    <rect x={x} y={y+17} width={width} height="3" fill="#873b2d"/>
    <rect x={x} y={y+3} width={width} height="2" fill="#4e8a71"/>
    {Array.from({length:Math.floor(width/28)},(_,i)=><Flower key={i} x={x+14+i*28} y={y+10}/>)}
  </g>;
}
function Lattice({x,y,width,height}:{x:number;y:number;width:number;height:number}) {
  return <g>
    <rect x={x-5} y={y-5} width={width+10} height={height+10} fill="#251e1a"/>
    <rect x={x-3} y={y-3} width={width+6} height={height+6} fill="#7c5035"/>
    <rect x={x} y={y} width={width} height={height} fill="#c5b795"/>
    <rect x={x+3} y={y+3} width={width-6} height={height-6} fill="#a99b7e"/>
    {Array.from({length:Math.floor(width/10)},(_,i)=><rect key={i} x={x+5+i*10} y={y} width="2" height={height} fill="#514638"/>)}
    {Array.from({length:Math.floor(height/12)},(_,i)=><rect key={i} x={x} y={y+5+i*12} width={width} height="2" fill="#514638"/>)}
    <rect x={x} y={y+Math.floor(height/2)-2} width={width} height="4" fill="#8e6847"/>
    <rect x={x+Math.floor(width/2)-2} y={y} width="4" height={height} fill="#8e6847"/>
  </g>;
}
function Column({x,y,height,large=false}:{x:number;y:number;height:number;large?:boolean}) {
  const w=large?28:20;
  return <g>
    <rect x={x-12} y={y+height} width={w+24} height="6" fill="#171e1b"/>
    <rect x={x-9} y={y+height-5} width={w+18} height="6" fill="#65675a"/>
    <rect x={x-6} y={y+height-9} width={w+12} height="4" fill="#9b967c"/>
    <rect x={x} y={y} width={w} height={height-9} fill="#56281f"/>
    <rect x={x+3} y={y} width={w-6} height={height-9} fill="#a14a38"/>
    <rect x={x+5} y={y+4} width="3" height={height-14} fill="#c16b4d"/>
    <rect x={x+w-5} y={y+4} width="3" height={height-14} fill="#713326"/>
    <rect x={x-3} y={y+10} width={w+6} height="4" fill="#b39658"/>
    <rect x={x-3} y={y+17} width={w+6} height="3" fill="#263f38"/>
    <rect x={x-9} y={y-2} width={w+18} height="7" fill="#496658"/>
    <rect x={x-15} y={y-8} width={w+30} height="6" fill="#8c4932"/>
    <rect x={x-11} y={y-13} width={w+22} height="5" fill="#38584c"/>
    <rect x={x-18} y={y-18} width={w+36} height="5" fill="#b09256"/>
    <rect x={x-9} y={y+height-20} width={w+18} height="5" fill="#293f37"/>
    <rect x={x-6} y={y+height-15} width={w+12} height="6" fill="#82583c"/>
  </g>;
}
function Painting() {
  return <g>
    <rect x="326" y="89" width="308" height="136" fill="#1e1d19"/>
    <rect x="330" y="92" width="300" height="128" fill="#b59656"/>
    <rect x="334" y="96" width="292" height="120" fill="#234a50"/>
    <rect x="337" y="99" width="286" height="114" fill="#2a5661"/>
    <g fill="#82999a"><rect x="370" y="108" width="10" height="10"/><rect x="368" y="110" width="14" height="6"/></g>
    <g fill="#c7a479"><rect x="372" y="108" width="6" height="10"/><rect x="370" y="110" width="10" height="6"/></g>
    <g fill="#a65143"><rect x="582" y="108" width="10" height="10"/><rect x="580" y="110" width="14" height="6"/></g>
    {/* Five peaks, red sun and pale moon; two waterfalls and pine banks. */}
    {[{x:346,w:64,h:53},{x:396,w:70,h:71},{x:443,w:76,h:84},{x:500,w:66,h:71},{x:550,w:63,h:53}].map((p,i)=><g key={i}>
      {Array.from({length:Math.floor(p.w/4)},(_,n)=>{
        const h=Math.max(7,p.h-Math.abs(n*4-p.w/2)*2);
        return <g key={n}><rect x={p.x+n*4} y={194-h} width="4" height={h} fill="#1e4c3c"/>
          <rect x={p.x+n*4} y={194-h} width="3" height="3" fill="#91a57b"/>
          <rect x={p.x+n*4+1} y={198-h} width="2" height="3" fill="#426d51"/></g>;
      })}
    </g>)}
    <path d="M406 149H412V159H416V173H413V188H408V173H410V161H406Z M547 149H553V162H550V174H554V189H548V175H546V161H547Z" fill="#b6c5b3"/>
    <rect x="337" y="191" width="286" height="22" fill="#244d59"/>
    {Array.from({length:24},(_,i)=><g key={i} fill={i%2?'#708e83':'#a5b69a'}>
      <rect x={340+i*12} y={196+(i%3)*4} width="8" height="1"/>
      <rect x={342+i*12} y={198+(i%3)*4} width="4" height="1"/>
    </g>)}
    {[346,604].map((x)=><g key={x}><rect x={x} y="158" width="3" height="38" fill="#a48b57"/>
      <path d={'M'+(x-9)+' 157h20v6h-20zM'+(x-13)+' 168h28v6h-28zM'+(x-10)+' 178h23v6h-23z'} fill="#53764b"/>
      <rect x={x-9} y="156" width="12" height="2" fill="#a6ad75"/></g>)}
    {[0,1,2,3,4,5].map((i)=><rect key={i} x={335+i*58} y="96" width="1" height="120" fill="#b69d5e" opacity=".35"/>)}
  </g>;
}

export const PalaceInterior = memo(function PalaceInterior() {
  const id=useId(), floor=id+'-floor', coffer=id+'-coffer', rug=id+'-rug';
  return <svg className="palace-interior" viewBox="0 0 960 480" shapeRendering="crispEdges" role="img"
    aria-label="직접 그린 근정전 내부 픽셀 아트. 일월오봉도, 어좌, 단청, 붉은 기둥과 전통 창호.">
    <defs>
      <pattern id={floor} width="48" height="24" patternUnits="userSpaceOnUse">
        <rect width="48" height="24" fill="#4b392e"/><rect width="48" height="1" fill="#352a25"/>
        <rect width="1" height="24" fill="#332b25"/><rect x="2" y="2" width="43" height="1" fill="#685040"/>
        <rect x="35" y="10" width="9" height="1" fill="#594332"/><rect x="7" y="18" width="16" height="1" fill="#483329"/>
        <rect x="5" y="6" width="4" height="1" fill="#554133"/>
      </pattern>
      <pattern id={coffer} width="48" height="28" patternUnits="userSpaceOnUse">
        <rect width="48" height="28" fill="#242b25"/><rect x="3" y="3" width="42" height="22" fill="#34513b"/>
        <rect x="6" y="5" width="36" height="18" fill="#263d33"/><rect x="8" y="7" width="32" height="14" fill="#91513b"/>
        <rect x="11" y="9" width="26" height="10" fill="#304a3a"/><Flower x={24} y={14}/>
      </pattern>
      <pattern id={rug} width="24" height="24" patternUnits="userSpaceOnUse">
        <rect width="24" height="24" fill="#82372f"/><path d="M9 5h6v3h3v3h-3v3H9v-3H6V8h3Z" fill="#964537"/>
        <rect x="11" y="8" width="2" height="3" fill="#b16a43"/>
      </pattern>
    </defs>
    <rect width="960" height="480" fill="#29251f"/>
    <rect y="194" width="960" height="286" fill={'url(#'+floor+')'}/>
    <path d="M80 196H880L960 480H0Z" fill={'url(#'+floor+')'}/>
    <path d="M438 232H522L568 480H392Z" fill="#2a2820"/>
    <path d="M446 232H514L554 480H406Z" fill="#b19353"/>
    <path d="M450 232H510L548 480H412Z" fill={'url(#'+rug+')'}/>
    <path d="M455 232H458L426 480H422Z M502 232H505L538 480H534Z" fill="#c29d55"/>
    <rect x="56" y="65" width="848" height="140" fill="#5a392a"/>
    <rect x="60" y="72" width="840" height="124" fill="#9b7550"/>
    <rect x="68" y="78" width="824" height="117" fill="#514a34"/>
    {[92,184,696,788].map((x)=><Lattice key={x} x={x} y={87} width={72} height={98}/>)}
    <rect x="280" y="75" width="400" height="144" fill="#352e26"/>
    <rect x="286" y="81" width="388" height="132" fill="#664531"/>
    <Painting/>
    {/* Elevated royal dais and side balustrades. */}
    <rect x="310" y="215" width="340" height="17" fill="#653124"/>
    <rect x="306" y="215" width="348" height="3" fill="#bb9452"/>
    <rect x="302" y="230" width="356" height="6" fill="#8e4730"/>
    <rect x="298" y="236" width="364" height="3" fill="#392a20"/>
    {[0,1,2,3].map((row)=><g key={row}>
      <rect x={420-row*6} y={232+row*7} width={120+row*12} height="7" fill="#7b3d2c"/>
      <rect x={420-row*6} y={232+row*7} width={120+row*12} height="2" fill="#be9a5f"/>
      <rect x={451-row*2} y={234+row*7} width={58+row*4} height="5" fill="#8f3a30"/>
    </g>)}
    {[310,610].map((x)=><g key={x}><rect x={x} y="198" width="40" height="4" fill="#d0aa64"/>
      {[0,1,2,3].map((n)=><g key={n}><rect x={x+n*12} y="194" width="4" height="32" fill="#9b7440"/>
        <rect x={x-1+n*12} y="191" width="6" height="5" fill="#d0aa64"/><rect x={x+n*12} y="209" width="4" height="3" fill="#e1c07b"/></g>)}
      <rect x={x} y="220" width="40" height="4" fill="#bf9e62"/></g>)}
    {/* Throne: stepped gilt crest, dragon-like fretwork, red seat and footrest. */}
    <rect x="438" y="164" width="84" height="60" fill="#221e19"/>
    <rect x="441" y="162" width="78" height="58" fill="#b68b43"/>
    <rect x="447" y="167" width="66" height="47" fill="#823e2c"/>
    <rect x="451" y="169" width="58" height="40" fill="#a25534"/>
    <rect x="454" y="172" width="52" height="34" fill="#724431"/>
    <path d="M445 161v-6h8v-5h10v-4h34v4h10v5h8v6Z" fill="#bd9752"/>
    <path d="M455 157v-3h10v-4h30v4h10v3Z" fill="#e2bc69"/>
    {[448,504].map((x)=><g key={x}>
      <rect x={x} y="171" width="7" height="30" fill="#ddb56b"/>
      <rect x={x+2} y="174" width="2" height="23" fill="#9c6c35"/>
      <rect x={x-3} y="199" width="13" height="6" fill="#d2aa63"/>
    </g>)}
    {[455,493].map((x)=><g key={x} fill="#ca9d54">
      <rect x={x} y="177" width="8" height="2"/><rect x={x+6} y="179" width="3" height="6"/>
      <rect x={x+3} y="184" width="6" height="2"/><rect x={x+1} y="186" width="3" height="6"/>
      <rect x={x} y="192" width="8" height="2"/>
    </g>)}
    <rect x="436" y="207" width="88" height="7" fill="#9c6337"/>
    <rect x="435" y="206" width="90" height="2" fill="#e0b76c"/>
    <rect x="442" y="214" width="6" height="12" fill="#bd904a"/><rect x="512" y="214" width="6" height="12" fill="#bd904a"/>
    <rect x="450" y="226" width="60" height="5" fill="#b38c50"/>
    <rect x="453" y="226" width="54" height="2" fill="#d6b374"/>
    {/* Layered dancheong canopy (닫집), not an exterior pagoda roof. */}
    <rect x="304" y="48" width="352" height="9" fill="#201e1a"/>
    <Band x={308} y={55} width={344}/>
    <rect x="316" y="75" width="328" height="7" fill="#aa6743"/>
    <rect x="320" y="82" width="320" height="3" fill="#c7a367"/>
    {Array.from({length:20},(_,i)=><g key={i}>
      <rect x={323+i*16} y="84" width="7" height="8" fill="#2c5a4b"/>
      <rect x={325+i*16} y="85" width="3" height="10" fill="#c08c4e"/>
      <rect x={322+i*16} y="92" width="9" height="3" fill="#9b4b32"/>
    </g>)}
    <Column x={278} y={96} height={150}/><Column x={662} y={96} height={150}/>
    {/* Tall interior pillars, projecting brackets and coffered ceiling. */}
    <rect width="960" height="44" fill={'url(#'+coffer+')'}/>
    <Band x={0} y={42} width={960}/>
    <rect y="62" width="960" height="6" fill="#794533"/><rect y="68" width="960" height="3" fill="#b28b51"/>
    <Column x={52} y={76} height={270} large/><Column x={880} y={76} height={270} large/>
    <Column x={140} y={84} height={176}/><Column x={800} y={84} height={176}/>
    <g fill="#211e1b"><path d="M0 75H25L76 480H0Z"/><path d="M935 75H960V480H884Z"/></g>
    <g fill="#4d3227"><path d="M0 81H17L61 480H42Z"/><path d="M943 81H960L918 480H899Z"/></g>
    {/* Low writing tables and warm reflections on the central aisle. */}
    {[232,344,616,728].map((x)=><g key={x}><rect x={x-25} y="453" width="50" height="3" fill="#211f1a"/>
      <rect x={x-24} y="449" width="48" height="3" fill="#83573a"/>
      <rect x={x-20} y="456" width="3" height="8" fill="#2c241c"/><rect x={x+17} y="456" width="3" height="8" fill="#2c241c"/>
      <rect x={x-7} y="447" width="14" height="3" fill="#d4c19b"/></g>)}
    <rect y="474" width="960" height="6" fill="#211f1b"/>
  </svg>;
});
