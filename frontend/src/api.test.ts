import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from './api';
import { room, ROOM_ID } from './test/fixtures';

const fetchMock = vi.fn<typeof fetch>();
function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
}
beforeEach(() => { fetchMock.mockReset(); vi.stubGlobal('fetch', fetchMock); });

describe('FastAPI 클라이언트', () => {
  it.each(['Gemini', 'Solar'] as const)('학교 %s 목록은 키·쿠키 없이 로컬 API로 요청한다', async (name) => {
    const catalog = { models: [{ id: 'test-school-model' }] };
    fetchMock.mockResolvedValue(json(catalog));
    const fetchModels = name === 'Gemini' ? api.timelyGeminiModels : api.timelySolarModels;
    expect(await fetchModels()).toEqual(catalog);
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(`/api/providers/timely_${name.toLowerCase()}/models`, expect.objectContaining({
      credentials: 'omit', redirect: 'error',
    }));
    expect(fetchMock.mock.calls[0][1]?.headers).toBeUndefined();
    expect(fetchMock.mock.calls[0][1]?.body).toBeUndefined();
  });

  it('Claude 목록도 키와 쿠키 없이 로컬 백엔드로만 요청한다', async () => {
    const catalog = { models: [{ id: 'test-school-claude' }] };
    fetchMock.mockResolvedValue(json(catalog));
    expect(await api.timelyClaudeModels()).toEqual(catalog);
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/providers/timely_claude/models', expect.objectContaining({
      credentials: 'omit', redirect: 'error',
    }));
    expect(fetchMock.mock.calls[0][1]?.headers).toBeUndefined();
    expect(fetchMock.mock.calls[0][1]?.body).toBeUndefined();
  });

  it('Timely 목록은 키·인증 헤더 없이 로컬 백엔드에서만 조회한다', async () => {
    const catalog = { models: [{ id: 'test-school-model' }] };
    fetchMock.mockResolvedValue(json(catalog));
    expect(await api.timelyModels()).toEqual(catalog);
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/providers/timely/models', expect.objectContaining({
      credentials: 'omit', redirect: 'error',
    }));
    expect(fetchMock.mock.calls[0][1]?.headers).toBeUndefined();
    expect(fetchMock.mock.calls[0][1]?.body).toBeUndefined();
  });

  it('상대 /api 경로로 조회하고 쿠키·인증 정보나 리다이렉트를 사용하지 않는다', async () => {
    fetchMock.mockResolvedValue(json(room()));
    expect(await api.get(ROOM_ID)).toEqual(room());
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/conversations/' + ROOM_ID, expect.objectContaining({
      credentials: 'omit', redirect: 'error',
    }));
    expect(fetchMock.mock.calls[0][1]?.headers).toBeUndefined();
  });

  it('백엔드 TurnRequest 규격대로 선택한 두 Provider만 보낸다', async () => {
    fetchMock.mockResolvedValue(json({ conversation_id: ROOM_ID, version: 1, messages: [], warnings: [] }));
    const turn = { prompt: '계획', mode: 'collaboration' as const, planner_provider: 'mock' as const, reviewer_provider: 'groq' as const };
    await api.run(ROOM_ID, turn);
    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/conversations/' + ROOM_ID + '/messages');
    expect(options?.method).toBe('POST');
    expect(JSON.parse(options?.body as string)).toEqual(turn);
    expect(Object.keys(options?.headers || {})).toEqual(['Content-Type']);
  });

  it('429 오류를 변환하고 한 번만 호출한다', async () => {
    fetchMock.mockResolvedValue(json({ error: { code: 'provider_rate_limit', message: '한도 초과' } }, 429));
    await expect(api.run(ROOM_ID, { prompt: '계획', mode: 'collaboration', planner_provider: 'mock', reviewer_provider: 'mock' }))
      .rejects.toMatchObject({ code: 'provider_rate_limit', status: 429 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('네트워크 내부 오류를 노출하지 않는다', async () => {
    fetchMock.mockRejectedValue(new Error('internal diagnostic must stay private'));
    await expect(api.health()).rejects.toMatchObject({ code: 'network_error' });
    await expect(api.health()).rejects.not.toThrow('internal diagnostic');
  });

  it('프록시 HTML 오류를 본문 노출 없이 처리한다', async () => {
    fetchMock.mockResolvedValue(new Response('<html>private diagnostic</html>', { status: 502 }));
    await expect(api.list()).rejects.toMatchObject({ code: 'invalid_response', status: 502 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('취소된 조회는 일반 오류로 바꾸지 않는다', async () => {
    const cancelled = new DOMException('cancelled', 'AbortError');
    fetchMock.mockRejectedValue(cancelled);
    await expect(api.get(ROOM_ID, new AbortController().signal)).rejects.toBe(cancelled);
  });

  it('대화 ID를 경로 세그먼트로 인코딩한다', async () => {
    fetchMock.mockResolvedValue(json(room()));
    await api.get('bad/id?value=1');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/conversations/bad%2Fid%3Fvalue%3D1');
  });
});
