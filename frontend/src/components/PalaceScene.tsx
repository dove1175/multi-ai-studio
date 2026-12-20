import { useId, useState } from 'react';
import { COURT_CHARACTERS, findCharacter } from '../art/courtSprites';
import { PixelCharacter, SpritePixels } from './PixelCharacter';
import './palace.css';

function Pine({ x, y }: { x: number; y: number }) {
  return <g transform={'translate(' + x + ' ' + y + ')'}>
    <rect x="18" y="16" width="6" height="36" fill="#735b42" />
    <rect x="13" y="44" width="18" height="4" fill="#5d503b" />
    <rect x="6" y="12" width="32" height="8" fill="#3f6654" />
    <rect x="0" y="20" width="44" height="10" fill="#365847" />
    <rect x="6" y="19" width="18" height="4" fill="#68856a" />
    <rect x="4" y="34" width="38" height="7" fill="#3f6654" />
    <rect x="11" y="5" width="23" height="9" fill="#4d725b" />
    <rect x="17" y="0" width="12" height="6" fill="#68856a" />
  </g>;
}

function Hall({ x, y, width, main = false }: { x: number; y: number; width: number; main?: boolean }) {
  const height = main ? 48 : 35;
  return <g transform={'translate(' + x + ' ' + y + ')'}>
    <rect x="4" y="37" width={width - 8} height={height} fill="#6d493d" />
    <rect x="8" y="40" width={width - 16} height={height - 8} fill="#ca9b70" />
    {Array.from({ length: main ? 5 : 3 }, (_, index) => {
      const px = 12 + index * ((width - 36) / (main ? 4 : 2));
      return <g key={index}>
        <rect x={px} y="42" width="22" height={height - 12} fill="#476b60" />
        {[0, 1, 2].map((row) => <rect key={row} x={px + 2} y={46 + row * 7} width="18" height="1" fill="#d5b67b" />)}
        <rect x={px + 7} y="43" width="1" height={height - 14} fill="#d5b67b" />
        <rect x={px + 14} y="43" width="1" height={height - 14} fill="#d5b67b" />
      </g>;
    })}
    {[8, width / 2 - 3, width - 14].map((px) =>
      <g key={px}><rect x={px} y="37" width="6" height={height} fill="#914c43" />
        <rect x={px + 1} y="40" width="2" height={height - 4} fill="#bc6e53" />
        <rect x={px - 2} y={height + 35} width="10" height="5" fill="#d4c6a1" /></g>)}
    <rect x="0" y={height + 37} width={width} height="5" fill="#858a78" />
    <rect x="-4" y={height + 42} width={width + 8} height="5" fill="#c2b89a" />
    <rect x="-8" y={height + 47} width={width + 16} height="4" fill="#e1d3ac" />
    {/* Stepped tiled roof: all corners and coordinates remain on the pixel grid. */}
    {[0, 1, 2, 3, 4].map((row) => <g key={row}>
      <rect x={20 - row * 6} y={7 + row * 6} width={width - 40 + row * 12} height="6" fill={row % 2 ? '#465e63' : '#3c535c'} />
      <rect x={20 - row * 6} y={7 + row * 6} width={width - 40 + row * 12} height="1" fill="#7b9690" />
      {Array.from({ length: Math.floor((width - 40 + row * 12) / 8) }, (_, i) =>
        <rect key={i} x={22 - row * 6 + i * 8} y={9 + row * 6} width="1" height="3" fill="#607c7b" />)}
    </g>)}
    <rect x="12" y="3" width={width - 24} height="4" fill="#7d9990" />
    <rect x="8" y="0" width="6" height="6" fill="#465e63" />
    <rect x={width - 14} y="0" width="6" height="6" fill="#465e63" />
    <rect x="-8" y="31" width={width + 16} height="5" fill="#30484f" />
    <rect x="-12" y="27" width="8" height="5" fill="#30484f" />
    <rect x={width + 4} y="27" width="8" height="5" fill="#30484f" />
    <rect x="-4" y="36" width={width + 8} height="3" fill="#c19264" />
    {main && <g>
      <rect x={width / 2 - 24} y="34" width="48" height="13" fill="#ba9860" />
      <rect x={width / 2 - 22} y="36" width="44" height="9" fill="#2d4c4f" />
      {[-12, 0, 12].map((px) => <g key={px} fill="#e6cb8b">
        <rect x={width / 2 + px - 2} y="38" width="4" height="1" />
        <rect x={width / 2 + px - 1} y="39" width="1" height="4" />
        <rect x={width / 2 + px - 3} y="42" width="6" height="1" />
      </g>)}
      <rect x={width / 2 - 14} y="52" width="28" height="31" fill="#354b46" />
      <rect x={width / 2 - 12} y="54" width="24" height="27" fill="#713f39" />
    </g>}
  </g>;
}

function PalaceArtwork() {
  const id = useId();
  const paving = id + '-paving', grass = id + '-grass';
  return <svg className="palace-art" viewBox="0 0 576 240" width="576" height="240"
    shapeRendering="crispEdges" role="img" aria-label="픽셀 아트 궁궐 전경. 정전의 왕과 뜰에 모인 열 명의 신하." focusable="false">
    <defs>
      <pattern id={paving} width="24" height="12" patternUnits="userSpaceOnUse">
        <rect width="24" height="12" fill="#c7bc9b" />
        <rect width="24" height="1" fill="#ada88b" /><rect width="1" height="12" fill="#b3ac8d" />
        <rect x="3" y="3" width="4" height="1" fill="#d5caab" />
      </pattern>
      <pattern id={grass} width="16" height="16" patternUnits="userSpaceOnUse">
        <rect width="16" height="16" fill="#8d9e75" />
        <rect x="3" y="4" width="2" height="1" fill="#afba83" />
        <rect x="11" y="12" width="2" height="2" fill="#748b65" />
      </pattern>
    </defs>
    <rect width="576" height="240" fill="#b5c7b1" />
    <g fill="#98af9c"><rect y="16" width="110" height="48" /><rect x="25" y="9" width="45" height="8" />
      <rect x="438" y="22" width="138" height="42" /><rect x="480" y="10" width="56" height="12" /></g>
    <g fill="#dfe1bd"><rect x="60" y="24" width="46" height="4" /><rect x="72" y="21" width="20" height="3" />
      <rect x="442" y="32" width="32" height="4" /></g>
    <rect y="76" width="576" height="164" fill={'url(#' + grass + ')'} />
    <rect x="129" y="109" width="318" height="131" fill="#8b8b72" />
    <rect x="133" y="113" width="310" height="127" fill={'url(#' + paving + ')'} />
    <rect x="270" y="112" width="36" height="128" fill="#dcd0ae" />
    {/* Enclosing palace walls and small tiled roof caps. */}
    <rect x="0" y="78" width="576" height="25" fill="#d6c5a1" />
    {Array.from({ length: 48 }, (_, i) => <rect key={i} x={i * 12} y="90" width="10" height="1" fill="#bdaf90" />)}
    <rect y="74" width="576" height="5" fill="#465e63" />
    <rect y="73" width="576" height="1" fill="#84988b" />
    <Hall x={26} y={55} width={112} /><Hall x={438} y={55} width={112} />
    <Hall x={176} y={16} width={224} main />
    {/* Throne dais, gold rails and the red central carpet. */}
    <rect x="255" y="108" width="66" height="4" fill="#a79f85" />
    <rect x="251" y="112" width="74" height="4" fill="#e2d3ab" />
    <rect x="247" y="116" width="82" height="4" fill="#b4ac8f" />
    <rect x="278" y="109" width="20" height="13" fill="#a7594e" />
    <g fill="#d3b77b"><rect x="258" y="98" width="3" height="10" /><rect x="315" y="98" width="3" height="10" />
      <rect x="258" y="99" width="60" height="2" /></g>
    <g transform="translate(272 76)"><SpritePixels actor={COURT_CHARACTERS[0]} /></g>
    <Pine x={46} y={120} /><Pine x={484} y={120} />
    {/* Rectangular lotus pond and garden beds. */}
    <rect x="20" y="190" width="88" height="36" fill="#747f6d" />
    <rect x="24" y="194" width="80" height="28" fill="#558f8b" />
    {[0, 1, 2].map((i) => <g key={i}>
      <rect x={31 + i * 21} y={200 + (i % 2) * 10} width="12" height="1" fill="#9ac1a7" />
      <rect x={35 + i * 19} y={208 - (i % 2) * 8} width="8" height="3" fill="#759d69" />
      <rect x={38 + i * 19} y={206 - (i % 2) * 8} width="2" height="2" fill="#d1a795" />
    </g>)}
    <g fill="#506e53"><rect x="476" y="190" width="76" height="28" /><rect x="480" y="186" width="68" height="4" /></g>
    {Array.from({ length: 12 }, (_, i) => <rect key={i} x={482 + (i % 6) * 11} y={194 + Math.floor(i / 6) * 11}
      width="3" height="3" fill={i % 2 ? '#d6bb79' : '#cd8d77'} />)}
    {COURT_CHARACTERS.slice(1).map((actor, index) =>
      <g key={actor.id} transform={'translate(' + (150 + (index % 5) * 60) + ' ' + (130 + Math.floor(index / 5) * 52) + ')'}>
        <SpritePixels actor={actor} />
      </g>)}
  </svg>;
}

export function PalaceScene() {
  const [selected, setSelected] = useState('king');
  const [zoom, setZoom] = useState<'auto' | '1' | '2'>('auto');
  const actor = findCharacter(selected)!;
  return <section className="palace-panel" aria-labelledby="palace-title">
    <div className="palace-topbar">
      <div><p className="palace-kicker">THE ROYAL AI COURT</p><h2 id="palace-title">왕의 집무실</h2></div>
      <p className="palace-caption">생각을 모으고, 왕이 결정합니다.</p>
      <div className="palace-zoom" role="group" aria-label="궁궐 확대 배율">
        {(['auto', '1', '2'] as const).map((value) =>
          <button type="button" key={value} aria-pressed={zoom === value} onClick={() => setZoom(value)}>
            {value === 'auto' ? '자동' : value + '×'}
          </button>)}
      </div>
    </div>
    <div className="palace-viewport" data-zoom={zoom} tabIndex={0}
      role="region" aria-label="궁궐 전경 · 좁은 화면에서는 좌우로 스크롤하세요">
      <PalaceArtwork />
    </div>
    <div className="palace-bottom">
      <div className="palace-inspector" aria-live="polite">
        <PixelCharacter id={actor.id} />
        <div><span className="palace-kicker">{actor.id === 'king' ? 'PLAYER' : 'COURT OFFICIAL'}</span>
          <h3>{actor.name}</h3><p>{actor.duty}</p><small>{actor.outfit}</small>
        </div>
      </div>
      <div className="palace-roster" role="group" aria-label="왕과 신하 외형 살펴보기">
        {COURT_CHARACTERS.map((item) => <button type="button" key={item.id}
          aria-pressed={selected === item.id} onClick={() => setSelected(item.id)}>
          <PixelCharacter id={item.id} scale={1} decorative /><span>{item.name}</span>
        </button>)}
      </div>
    </div>
    <p className="palace-footnote">인물 선택은 외형 보기입니다. 회의 참여와 AI 모델은 아래 협업 설정에서 지정하세요.</p>
  </section>;
}
