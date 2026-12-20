import type { Conversation, ConversationPage, Health, TurnRequest, TurnResponse } from './types';

export class ApiError extends Error {
  constructor(message: string, readonly code: string, readonly status = 0) {
    super(message);
    this.name = 'ApiError';
  }
}

function isErrorBody(value: unknown): value is { error: { code: string; message: string } } {
  if (!value || typeof value !== 'object' || !('error' in value)) return false;
  const error = value.error;
  return !!error && typeof error === 'object' && 'code' in error && 'message' in error
    && typeof error.code === 'string' && typeof error.message === 'string';
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch('/api' + path, {
      ...options,
      credentials: options.credentials ?? 'omit',
      redirect: 'error',
      headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
    });
  } catch (error) {
    if (isAborted(error)) throw error;
    throw new ApiError('백엔드에 연결하지 못했습니다. 서버와 프록시 포트를 확인해 주세요.', 'network_error');
  }
  if (response.status === 204 && response.ok) return undefined as T;
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new ApiError('서버 응답을 읽지 못했습니다. 백엔드 실행 상태를 확인해 주세요.', 'invalid_response', response.status);
  }
  if (!response.ok) {
    if (isErrorBody(data)) throw new ApiError(data.error.message, data.error.code, response.status);
    throw new ApiError('요청을 처리하지 못했습니다.', 'request_failed', response.status);
  }
  return data as T;
}

// All requests stay on the local frontend origin. No retries or provider fallback.
export const api = {
  timelyModels: () => request<{ models: { id: string }[] }>('/providers/timely/models'),
  timelyClaudeModels: () => request<{ models: { id: string }[] }>('/providers/timely_claude/models'),
  timelyGeminiModels: () => request<{ models: { id: string }[] }>('/providers/timely_gemini/models'),
  timelySolarModels: () => request<{ models: { id: string }[] }>('/providers/timely_solar/models'),
  health: (signal?: AbortSignal) => request<Health>('/health', { signal }),
  list: (offset = 0, signal?: AbortSignal) =>
    request<ConversationPage>(`/conversations?limit=20&offset=${offset}`, { signal }),
  get: (id: string, signal?: AbortSignal) =>
    request<Conversation>(`/conversations/${encodeURIComponent(id)}`, { signal }),
  create: () => request<Conversation>('/conversations', { method: 'POST', body: '{}' }),
  run: (id: string, turn: TurnRequest) =>
    request<TurnResponse>(`/conversations/${encodeURIComponent(id)}/messages`, {
      method: 'POST', body: JSON.stringify(turn),
      credentials: turn.planner_provider === 'chatgpt' || turn.reviewer_provider === 'chatgpt' ? 'same-origin' : 'omit',
    }),
};

export function describeError(error: unknown): string {
  if (error instanceof ApiError) return `${error.message} (${error.code})`;
  return '요청 처리 중 문제가 발생했습니다. 서버 상태를 확인해 주세요.';
}

export function isAborted(error: unknown): boolean {
  return error !== null && typeof error === 'object' && 'name' in error && error.name === 'AbortError';
}
