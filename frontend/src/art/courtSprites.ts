/** Original 32×40 pixel characters. Integer coordinates are the source artwork. */
export const SPRITE_SIZE = { width: 32, height: 40 } as const;
export type AnimationState = 'idle' | 'walk' | 'work' | 'report' | 'rest';
export type Pixel = readonly [x: number, y: number, width: number, height: number, color: string];
export interface SpriteFrame { durationMs: number; pixels: readonly Pixel[] }
export interface CourtCharacter {
  id: string; name: string; duty: string; outfit: string;
  robe: string; shade: string; highlight: string;
  hat: 'ikseongwan' | 'samo' | 'helmet' | 'scholar';
  beard: 'long' | 'short' | 'none';
  accessory: 'dragon' | 'tablet' | 'scroll' | 'coins' | 'book' | 'sword' | 'seal' | 'hammer' | 'brush';
  animations: Record<AnimationState, readonly SpriteFrame[]>;
}
type CharacterDesign = Omit<CourtCharacter, 'animations'>;
const ink = '#222c35', skin = '#ecc49a', skinShade = '#c98d72', gold = '#efc86b';

function draw(design: CharacterDesign): Pixel[] {
  const p: Pixel[] = [];
  const r = (x: number, y: number, w: number, h: number, c: string) => p.push([x, y, w, h, c]);
  // Ground shadow, shoes and the layered robe silhouette.
  r(7, 38, 19, 2, '#676452'); r(10, 35, 5, 4, ink); r(18, 35, 5, 4, ink);
  r(8, 21, 17, 15, ink); r(6, 22, 4, 9, ink); r(24, 22, 3, 9, ink);
  r(9, 20, 15, 15, design.robe); r(7, 23, 4, 7, design.shade);
  r(23, 23, 3, 7, design.shade); r(10, 23, 2, 10, design.highlight);
  r(21, 23, 3, 12, design.shade); r(9, 33, 14, 3, design.shade);
  r(12, 19, 8, 3, '#f4e7c1'); r(15, 21, 2, 12, design.highlight);
  r(10, 28, 14, 2, ink); r(15, 28, 3, 2, gold);
  r(7, 29, 3, 2, skin); r(24, 29, 2, 2, skin);
  // Hair, ears, face and expression.
  r(10, 9, 13, 10, ink); r(9, 12, 2, 4, skinShade); r(23, 12, 2, 4, skinShade);
  r(12, 10, 10, 8, skin); r(12, 16, 10, 2, skinShade);
  r(13, 12, 2, 1, ink); r(19, 12, 2, 1, ink);
  r(16, 14, 1, 2, skinShade); r(15, 17, 4, 1, '#774f46');
  if (design.beard === 'long') {
    r(13, 17, 8, 3, '#b7bab1'); r(14, 20, 6, 3, '#d7d6bc'); r(16, 23, 2, 2, '#b7bab1');
  } else if (design.beard === 'short') {
    r(14, 17, 6, 2, '#4a4541'); r(16, 19, 2, 2, '#4a4541');
  }
  if (design.hat === 'ikseongwan') {
    r(9, 0, 3, 7, ink); r(21, 0, 3, 7, ink);
    r(10, 4, 13, 7, ink); r(12, 4, 9, 2, '#4b5355'); r(12, 9, 9, 1, '#4b5355');
  } else if (design.hat === 'helmet') {
    r(12, 4, 10, 2, ink); r(10, 6, 14, 5, ink);
    r(12, 6, 10, 3, '#6c8a8c'); r(16, 2, 2, 5, gold); r(24, 9, 2, 8, ink);
  } else if (design.hat === 'scholar') {
    r(11, 3, 11, 7, ink); r(12, 4, 2, 5, '#4e5a58'); r(9, 9, 16, 2, ink);
  } else {
    r(11, 4, 12, 7, ink); r(12, 5, 9, 2, '#465058');
    r(4, 7, 7, 3, ink); r(23, 7, 6, 3, ink);
    r(5, 7, 4, 1, '#56616a'); r(25, 7, 3, 1, '#56616a');
  }
  // Office insignia and recognizable props; never emoji or platform glyphs.
  switch (design.accessory) {
    case 'dragon':
      r(13, 22, 8, 7, '#8b292f');
      for (const [x, y] of [[14,23],[15,22],[17,23],[18,24],[16,25],[15,26],[17,27],[19,26],[19,22]]) r(x,y,1,1,gold);
      r(7, 24, 3, 1, gold); r(24, 24, 2, 1, gold); break;
    case 'tablet': r(14, 23, 5, 9, '#bca675'); r(15, 23, 3, 7, '#f0ddb0'); break;
    case 'scroll': r(11, 24, 12, 6, '#e8d5ac'); r(10, 23, 2, 8, '#a77748'); r(22, 23, 2, 8, '#a77748'); r(14,26,6,1,'#8b795c'); break;
    case 'coins': r(13, 24, 8, 7, '#925d30'); r(14,24,6,2,gold); r(15,28,4,2,gold); break;
    case 'book': r(12,24,10,8,'#2b525b'); r(13,25,8,5,'#f0ddb0'); r(17,25,1,6,'#b69669'); break;
    case 'sword': r(25,18,2,17,'#d3d6c6'); r(23,28,6,2,gold); r(25,30,2,5,'#705449'); break;
    case 'seal': r(14,23,5,3,'#8c383a'); r(12,26,10,5,'#bea46e'); r(13,27,8,2,gold); break;
    case 'hammer': r(24,24,2,12,'#9c6d43'); r(21,22,8,4,'#afc0b5'); r(21,23,2,3,'#758a86'); break;
    case 'brush': r(10,26,11,6,'#ede2bd'); r(20,21,1,11,ink); r(19,20,3,3,'#e8ddc0'); r(12,28,5,1,'#52605b'); break;
  }
  return p;
}

function character(design: CharacterDesign): CourtCharacter {
  const base = draw(design);
  const blink = base.map(([x,y,w,h,c]): Pixel =>
    [x,y,w,h,y === 12 && (x === 13 || x === 19) && w === 2 ? skinShade : c]);
  const walk = [-1, 1].map((step) => ({ durationMs:160, pixels:base.map(
    ([x,y,w,h,c], index): Pixel => [x, y - (index === (step < 0 ? 1 : 2) ? 1 : 0), w,h,c]) }));
  const work = [0, 1].map((step) => ({ durationMs:220, pixels:[...base,
    [10,24,13,9,'#efe1bb'], [11,25,10,1,'#c4b58b'], [12,28,5 + step*2,1,'#59675e'],
    [19 + step,23,1,9,ink], [18 + step,23,3,3,skin]] as Pixel[] }));
  const report = [0, 1].map((step) => ({ durationMs:350, pixels:[
    ...base.map(([x,y,w,h,c]): Pixel => [x,y + (y < 19 ? step : 0),w,h,c]),
    [10,20,14,6,'#e3c994'], [9,19,2,8,'#98734f'], [23,19,2,8,'#98734f'],
    [11,25,3,2,skin], [20,25,3,2,skin]] as Pixel[] }));
  return { ...design, animations: {
    idle:[{ durationMs:1800,pixels:base },{ durationMs:160,pixels:blink }],
    walk, work, report, rest:[{ durationMs:1200,pixels:blink }],
  } };
}

// A game palette, not a reconstruction of historical rank regulations.
export const COURT_CHARACTERS: readonly CourtCharacter[] = [
  character({ id:'king', name:'왕', duty:'사용자 · 최종 의사결정', outfit:'붉은 곤룡포 · 익선관', robe:'#bc3d43', shade:'#7e2836', highlight:'#e96052', hat:'ikseongwan', beard:'short', accessory:'dragon' }),
  character({ id:'yeonguijeong', name:'영의정', duty:'총괄 기획', outfit:'자주색 관복 · 긴 수염 · 홀', robe:'#96506c', shade:'#603852', highlight:'#bc7690', hat:'samo', beard:'long', accessory:'tablet' }),
  character({ id:'jwauijeong', name:'좌의정', duty:'분석 및 검토', outfit:'남색 관복 · 문서 두루마리', robe:'#4e6598', shade:'#354467', highlight:'#7e96c0', hat:'samo', beard:'short', accessory:'scroll' }),
  character({ id:'uuijeong', name:'우의정', duty:'대안 제시', outfit:'청록색 관복 · 서책', robe:'#368c88', shade:'#285c66', highlight:'#69b9a4', hat:'samo', beard:'none', accessory:'book' }),
  character({ id:'ijo', name:'이조판서', duty:'인사 및 일정 관리', outfit:'녹색 관복 · 임명 두루마리', robe:'#66854e', shade:'#40583c', highlight:'#9bb36b', hat:'samo', beard:'short', accessory:'scroll' }),
  character({ id:'hojo', name:'호조판서', duty:'경제 및 재무 분석', outfit:'황토색 관복 · 동전 주머니', robe:'#b38c42', shade:'#7a5d36', highlight:'#d8b866', hat:'samo', beard:'short', accessory:'coins' }),
  character({ id:'yejo', name:'예조판서', duty:'교육 및 문서 작성', outfit:'산호색 관복 · 펼친 서책', robe:'#c77a69', shade:'#8a4c4f', highlight:'#e9a58b', hat:'samo', beard:'none', accessory:'book' }),
  character({ id:'byeongjo', name:'병조판서', duty:'보안 및 전략', outfit:'철청색 관복 · 사모 · 무관 흉배', robe:'#536b80', shade:'#314956', highlight:'#8da8b0', hat:'samo', beard:'short', accessory:'sword' }),
  character({ id:'hyeongjo', name:'형조판서', duty:'규칙 및 리스크 검토', outfit:'보라색 관복 · 인장', robe:'#805b94', shade:'#523d67', highlight:'#b185b1', hat:'samo', beard:'long', accessory:'seal' }),
  character({ id:'gongjo', name:'공조판서', duty:'개발 및 인프라 구축', outfit:'옥색 관복 · 작업 망치', robe:'#459e83', shade:'#306c66', highlight:'#85c7a0', hat:'samo', beard:'none', accessory:'hammer' }),
  character({ id:'sagwan', name:'사관', duty:'대화 기록 및 요약', outfit:'연회색 관복 · 사모 · 붓', robe:'#a4ad9c', shade:'#6e8077', highlight:'#d3d6bb', hat:'samo', beard:'none', accessory:'brush' }),
];

export function findCharacter(id: string) {
  return COURT_CHARACTERS.find((actor) => actor.id === id);
}

export function spriteFrame(actor: CourtCharacter, state: AnimationState = 'idle', frameIndex = 0) {
  const activeState = actor.animations[state].length ? state : 'idle';
  const frames = actor.animations[activeState];
  const index = Number.isFinite(frameIndex) ? Math.max(0, Math.floor(frameIndex)) % frames.length : 0;
  return { frame: frames[index], activeState };
}

export function spriteFrameAt(actor: CourtCharacter, state: AnimationState, elapsedMs: number) {
  const activeState = actor.animations[state].length ? state : 'idle';
  const frames = actor.animations[activeState];
  const duration = frames.reduce((sum, frame) => sum + frame.durationMs, 0);
  let time = Math.max(0, elapsedMs) % duration;
  for (const frame of frames) {
    if (time < frame.durationMs) return { frame, activeState };
    time -= frame.durationMs;
  }
  return { frame:frames[0], activeState };
}
