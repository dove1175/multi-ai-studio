import { ApiError } from './api';
import { COURT_CHARACTERS } from './art/courtSprites';
import type { TurnResponse } from './types';

export type AgentExecution = 'waiting' | 'started' | 'generating' | 'completed' | 'error' | 'departed' | 'unknown';
export interface CourtProgress {
  runId: string; order: string[]; agents: Record<string, AgentExecution>;
  phase: 'idle' | 'connecting' | 'running' | 'completed' | 'failed' | 'disconnected';
}
export const EMPTY_PROGRESS: CourtProgress = { runId: '', order: [], agents: {}, phase: 'idle' };
export interface MeetingEvent {
  type: string; request_id?: string; sequence?: number; office_id?: string;
  execution_order?: string[]; limit_exceeded?: boolean;
}
const offices = new Set(COURT_CHARACTERS.filter((actor) => actor.id !== 'king').map((actor) => actor.id));
export function courtProgressReducer(state: CourtProgress, event: MeetingEvent): CourtProgress {
  if (event.type === 'client_clear') return EMPTY_PROGRESS;
  if (event.type === 'client_connect') return { ...EMPTY_PROGRESS, runId: event.request_id!, phase: 'connecting' };
  if (event.request_id !== state.runId) return state;
  if (event.type === 'meeting_started') return { ...state, order: event.execution_order!,
    agents: Object.fromEntries(event.execution_order!.map((id) => [id, 'waiting'])), phase: 'running' };
  if (event.type === 'stream_disconnected') return { ...state, phase: 'disconnected',
    agents: Object.fromEntries(Object.entries(state.agents).map(([id, value]) =>
      [id, value === 'generating' || value === 'started' ? 'unknown' : value])) };
  if (event.type === 'meeting_completed') return { ...state, phase: 'completed' };
  if (event.type === 'meeting_failed') return { ...state, phase: 'failed' };
  if (!event.office_id || !state.order.includes(event.office_id)) return state;
  const status: AgentExecution = event.type === 'agent_started' ? 'started'
    : event.type === 'agent_generating' ? 'generating' : event.type === 'agent_completed' ? 'completed'
    : event.type === 'agent_failed' ? event.limit_exceeded ? 'departed' : 'error' : 'waiting';
  return { ...state, agents: { ...state.agents, [event.office_id]: status } };
}
export const EXECUTION_LABELS: Record<AgentExecution, string> = {
  waiting:'대기', started:'호출됨', generating:'AI 실행 중', completed:'응답 완료',
  error:'실행 오류', departed:'한도 초과 · 퇴청', unknown:'연결 끊김 · 상태 확인 필요',
};

export async function runCourtStream(path: string, payload: Record<string, unknown> & { request_id: string },
  onEvent: (event: MeetingEvent) => void, options: { credentials: RequestCredentials; signal: AbortSignal; endpoint?: string }): Promise<TurnResponse> {
  let terminal = false;
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  try {
    const { endpoint, ...fetchOptions } = options;
    const response = await fetch('/api' + (endpoint || path + '/meetings/stream'), {
      method: 'POST', body: JSON.stringify(payload), ...fetchOptions, redirect: 'error',
      headers: { 'Content-Type':'application/json', Accept:'text/event-stream' },
    });
    if (!response.ok) {
      terminal = true; onEvent({ type:'meeting_failed', request_id:payload.request_id });
      const body = await response.json().catch(() => null);
      throw new ApiError(typeof body?.error?.message === 'string' ? body.error.message : '회의 요청에 실패했습니다.',
        typeof body?.error?.code === 'string' ? body.error.code : 'request_failed', response.status);
    }
    if (response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'text/event-stream' || !response.body)
      throw new ApiError('회의 상태 응답 형식이 올바르지 않습니다.', 'invalid_meeting_stream');
    reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8', { fatal:true });
    let buffer = '', sequence = 0;
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream:!done });
      if (buffer.length > 32_000_000) throw new Error('stream limit');
      let boundary: RegExpExecArray | null;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const block = buffer.slice(0, boundary.index);
        buffer = buffer.slice(boundary.index + boundary[0].length);
        const lines = block.split(/\r?\n/);
        const data = lines.filter((line) => line.startsWith('data:')).map((line) => line.slice(5).replace(/^ /,'')).join('\n');
        if (!data) continue;
        const event = JSON.parse(data);
        const named = lines.find((line) => line.startsWith('event:'))?.slice(6).trim();
        if (!event || event.request_id !== payload.request_id || event.sequence !== sequence + 1 ||
          typeof event.type !== 'string' || (named && named !== event.type)) throw new Error('invalid event');
        sequence++;
        if (event.type === 'meeting_started') {
          if (!Array.isArray(event.execution_order) || event.execution_order.length < 1 ||
            event.execution_order.length > 10 || new Set(event.execution_order).size !== event.execution_order.length ||
            !event.execution_order.every((id: unknown) => typeof id === 'string' && offices.has(id))) throw new Error('invalid order');
        } else if (['agent_started','agent_generating','agent_completed','agent_failed'].includes(event.type)) {
          if (!offices.has(event.office_id) || typeof event.limit_exceeded !== 'boolean') throw new Error('invalid office');
        } else if (!['meeting_completed','meeting_failed'].includes(event.type)) throw new Error('invalid kind');
        if (event.type === 'meeting_failed') {
          if (typeof event.error?.code !== 'string' || typeof event.error?.message !== 'string') throw new Error('invalid error');
          terminal = true; onEvent(event);
          throw new ApiError(event.error.message, event.error.code, event.status);
        }
        if (event.type === 'meeting_completed') {
          if (!Array.isArray(event.messages) || !Array.isArray(event.warnings) ||
            !Number.isInteger(event.version) || typeof event.conversation_id !== 'string') throw new Error('invalid result');
          terminal = true; onEvent(event); return event as TurnResponse;
        }
        onEvent(event);
      }
      if (done) break;
    }
    throw new Error('missing terminal');
  } catch (error) {
    if (!terminal) onEvent({ type:'stream_disconnected', request_id:payload.request_id });
    if (error instanceof ApiError) throw error;
    throw new ApiError('상태 연결이 끊겼습니다. 자동 재실행하지 않습니다. 기록을 새로고침해 저장 여부를 확인하세요.', 'meeting_stream_interrupted');
  } finally {
    if (reader) { await reader.cancel().catch(() => undefined); reader.releaseLock(); }
  }
}
