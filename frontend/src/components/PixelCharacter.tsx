import { findCharacter, spriteFrame, SPRITE_SIZE, type AnimationState, type CourtCharacter } from '../art/courtSprites';

export function SpritePixels({ actor, state = 'idle', frameIndex = 0 }: {
  actor: CourtCharacter; state?: AnimationState; frameIndex?: number;
}) {
  const { frame, activeState } = spriteFrame(actor, state, frameIndex);
  return <g data-character={actor.id} data-animation={activeState}>
    {frame.pixels.map(([x, y, width, height, fill], index) =>
      <rect key={index} x={x} y={y} width={width} height={height} fill={fill} />)}
  </g>;
}

export function PixelCharacter({ id, scale = 2, state = 'idle', frameIndex = 0, decorative = false }: {
  id: string; scale?: 1 | 2 | 3 | 4; state?: AnimationState; frameIndex?: number; decorative?: boolean;
}) {
  const actor = findCharacter(id);
  if (!actor) return null;
  return <svg className="pixel-character" viewBox="0 0 32 40"
    width={SPRITE_SIZE.width * scale} height={SPRITE_SIZE.height * scale}
    shapeRendering="crispEdges" focusable="false"
    role={decorative ? undefined : 'img'} aria-hidden={decorative || undefined}
    aria-label={decorative ? undefined : actor.name + ' · ' + actor.outfit}>
    <SpritePixels actor={actor} state={state} frameIndex={frameIndex} />
  </svg>;
}
