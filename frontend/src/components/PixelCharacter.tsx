import { memo, useMemo } from 'react';
import { findCharacter, spriteFrame, spriteFrameAt, SPRITE_SIZE, type AnimationState, type CourtCharacter } from '../art/courtSprites';

export const SpritePixels = memo(function SpritePixels({ actor, state = 'idle', frameIndex = 0, elapsedMs }: {
  actor: CourtCharacter; state?: AnimationState; frameIndex?: number; elapsedMs?: number;
}) {
  const { frame, activeState } = elapsedMs === undefined ? spriteFrame(actor, state, frameIndex) : spriteFrameAt(actor, state, elapsedMs);
  const pixels = useMemo(() => frame.pixels.map(([x, y, width, height, fill], index) =>
    <rect key={index} x={x} y={y} width={width} height={height} fill={fill} />), [frame.pixels]);
  return <g data-character={actor.id} data-animation={activeState}>{pixels}</g>;
});

export const PixelCharacter = memo(function PixelCharacter({ id, scale = 2, state = 'idle', frameIndex = 0, decorative = false, elapsedMs }: {
  id: string; scale?: 1 | 2 | 3 | 4; state?: AnimationState; frameIndex?: number; decorative?: boolean; elapsedMs?: number;
}) {
  const actor = findCharacter(id);
  if (!actor) return null;
  return <svg className="pixel-character" viewBox="0 0 32 40"
    width={SPRITE_SIZE.width * scale} height={SPRITE_SIZE.height * scale}
    shapeRendering="crispEdges" focusable="false"
    role={decorative ? undefined : 'img'} aria-hidden={decorative || undefined}
    aria-label={decorative ? undefined : actor.name + ' · ' + actor.outfit}>
    <SpritePixels actor={actor} state={state} frameIndex={frameIndex} elapsedMs={elapsedMs} />
  </svg>;
});
