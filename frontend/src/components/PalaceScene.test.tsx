import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { COURT_CHARACTERS, SPRITE_SIZE, spriteFrame } from '../art/courtSprites';
import { PalaceScene } from './PalaceScene';
import { PixelCharacter } from './PixelCharacter';

it('모든 관직의 고유 도트와 정수 픽셀 격자를 유지한다', () => {
  expect(COURT_CHARACTERS).toHaveLength(11);
  expect(new Set(COURT_CHARACTERS.map((actor) => actor.id)).size).toBe(11);
  expect(new Set(COURT_CHARACTERS.map((actor) => JSON.stringify(actor.animations.idle))).size).toBe(11);
  expect(new Set(COURT_CHARACTERS.map((actor) => actor.robe)).size).toBe(11);
  for (const actor of COURT_CHARACTERS) {
    expect(actor.animations.idle.length).toBeGreaterThan(0);
    for (const frames of Object.values(actor.animations)) for (const frame of frames) {
      expect(frame.durationMs).toBeGreaterThan(0);
      for (const [x, y, width, height] of frame.pixels) {
        expect([x, y, width, height].every(Number.isInteger)).toBe(true);
        expect(x).toBeGreaterThanOrEqual(0); expect(y).toBeGreaterThanOrEqual(0);
        expect(width).toBeGreaterThan(0); expect(height).toBeGreaterThan(0);
        expect(x + width).toBeLessThanOrEqual(SPRITE_SIZE.width);
        expect(y + height).toBeLessThanOrEqual(SPRITE_SIZE.height);
      }
    }
  }
});

it('왕의 복식과 정수 배율 및 선명한 렌더링 속성을 제공한다', () => {
  render(<PixelCharacter id="king" scale={3} />);
  const image = screen.getByRole('img', { name: '왕 · 붉은 곤룡포 · 익선관' });
  expect(image).toHaveAttribute('width', '96');
  expect(image).toHaveAttribute('height', '120');
  expect(image).toHaveAttribute('shape-rendering', 'crispEdges');
  expect(COURT_CHARACTERS[0]).toMatchObject({ hat: 'ikseongwan', accessory: 'dragon' });
});

it('미구현 상태는 대기 프레임을 쓰고 향후 걷기 프레임을 독립적으로 추가할 수 있다', () => {
  const actor = COURT_CHARACTERS[0];
  for (const state of ['walk', 'work', 'rest'] as const) {
    expect(spriteFrame(actor, state).activeState).toBe('idle');
  }
  const walk = [{ durationMs: 100, pixels: [[0, 0, 1, 1, '#000000']] as const },
    { durationMs: 100, pixels: [[1, 0, 1, 1, '#000000']] as const }];
  const animated = { ...actor, animations: { ...actor.animations, walk } };
  expect(spriteFrame(animated, 'walk', 3)).toEqual({ activeState: 'walk', frame: walk[1] });
  expect(spriteFrame(animated, 'walk', -1).frame).toEqual(walk[0]);
});

it('인물 선택과 확대는 로컬 UI만 바꾸며 AI나 설정 API를 호출하지 않는다', async () => {
  const fetch = vi.fn();
  vi.stubGlobal('fetch', fetch);
  try {
    const user = userEvent.setup();
    render(<PalaceScene />);
    expect(screen.getByRole('heading', { name: '왕의 집무실' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '병조판서' }));
    expect(screen.getByRole('button', { name: '병조판서' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('heading', { name: '병조판서' })).toBeInTheDocument();
    expect(screen.getByText('철청색 관복 · 투구 · 장검')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '2×' }));
    expect(screen.getByRole('region', { name: /궁궐 전경/ })).toHaveAttribute('data-zoom', '2');
    expect(fetch).not.toHaveBeenCalled();
  } finally { vi.unstubAllGlobals(); }
});
