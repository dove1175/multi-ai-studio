import { useEffect, useRef, useState } from 'react';
import type { CourtProgress } from './courtProgress';
import type { AnimationState } from './art/courtSprites';

export interface CourtVisual { runId: string; actor: string | null; phase: 'walk' | 'work' | 'report' | 'return'; elapsed: number; done: string[] }
export const EMPTY_VISUAL: CourtVisual = { runId:'', actor:null, phase:'walk', elapsed:0, done:[] };
// Time advances artwork only. A timer can never complete/fail an AI operation.
export function advanceVisual(previous: CourtVisual, truth: CourtProgress, milliseconds: number): CourtVisual {
  let visual = previous.runId === truth.runId ? previous : { ...EMPTY_VISUAL, runId:truth.runId };
  if (!visual.actor) {
    const actor = truth.order.find((id) => !visual.done.includes(id) && truth.agents[id] !== 'waiting');
    if (!actor) return visual;
    visual = { ...visual, actor, phase:'walk', elapsed:0 };
  }
  const actual = truth.agents[visual.actor!];
  if (['error','departed','unknown'].includes(actual)) return { ...visual, actor:null, done:[...visual.done, visual.actor!] };
  const elapsed = visual.elapsed + milliseconds;
  if (visual.phase === 'walk' && elapsed >= 600)
    return { ...visual, phase:actual === 'completed' ? 'report' : 'work', elapsed:0 };
  if (visual.phase === 'work' && actual === 'completed') return { ...visual, phase:'report', elapsed:0 };
  if (visual.phase === 'report' && elapsed >= 700) return { ...visual, phase:'return', elapsed:0 };
  if (visual.phase === 'return' && elapsed >= 600)
    return { ...visual, actor:null, elapsed:0, done:[...visual.done, visual.actor!] };
  return { ...visual, elapsed };
}
export function homePosition(index: number) {
  // Two ranks leave room for 1.5x officials, nameplates and the central reporting aisle.
  const seats = [[180,265],[315,265],[645,265],[780,265],
    [90,350],[235,350],[375,350],[585,350],[725,350],[870,350]];
  const [x,y] = seats[index] || seats[0];
  return {x,y};
}
export function actorPose(index: number, id: string, truth: CourtProgress, visual: CourtVisual, reduced: boolean) {
  const home = homePosition(index), actual = truth.agents[id] || 'waiting';
  let x = home.x, y = home.y, state: AnimationState = actual === 'generating' ? 'work' : 'idle';
  if (actual === 'departed') return { x:48+index*96, y:610, state:'rest' as AnimationState };
  if (reduced) return { ...home, state:actual === 'generating' ? 'work' as AnimationState : 'idle' as AnimationState };
  if (visual.runId === truth.runId && visual.actor === id && !['error','unknown'].includes(actual)) {
    const target = { x:480, y:355 };
    const fraction = Math.min(1, visual.elapsed / 600);
    if (visual.phase === 'walk' || visual.phase === 'return') {
      const t = visual.phase === 'return' ? 1 - fraction : fraction;
      x = Math.round(home.x + (target.x - home.x) * t); y = Math.round(home.y + (target.y - home.y) * t);
      state = 'walk';
    } else {
      x = target.x; y = target.y;
      state = visual.phase === 'report' ? 'report' : actual === 'generating' ? 'work' : 'idle';
    }
  }
  return { x, y, state };
}

export function useReducedMotion() {
  const [reduced, setReduced] = useState(() => typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    const update = () => setReduced(media.matches);
    media.addEventListener('change', update); update();
    return () => media.removeEventListener('change', update);
  }, []);
  return reduced;
}
export function useCourtMotion(truth: CourtProgress, reduced: boolean) {
  const truthRef = useRef(truth); truthRef.current = truth;
  const [motion, setMotion] = useState({ visual:EMPTY_VISUAL, clock:0 });
  useEffect(() => {
    if (reduced) return;
    let raf = 0, last = 0;
    const tick = (now: number) => {
      if (!document.hidden && (!last || now - last >= 100)) {
        const dt = last ? Math.min(now - last, 250) : 0; last = now;
        setMotion((current) => ({ visual:advanceVisual(current.visual, truthRef.current, dt), clock:current.clock + dt }));
      } else if (document.hidden) last = 0;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [reduced]);
  return { visual:motion.visual, clock:reduced ? 0 : motion.clock };
}
