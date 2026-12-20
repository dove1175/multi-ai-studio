import { request } from './api';
import type { ChatGPTConnection, ChatGPTModelCatalog } from './types';

const authOptions = { credentials: 'same-origin' as const, cache: 'no-store' as const };
function post<T>(path: string, body: object = {}) {
  return request<T>(path, { ...authOptions, method: 'POST', body: JSON.stringify(body) });
}

export interface LoginAttempt {
  attempt_id: string;
  expires_at: number;
  authorize_path: string;
}
export interface AttemptStatus { phase: string; error_code: string | null }

export const chatgptApi = {
  status: (signal?: AbortSignal) => request<ChatGPTConnection>('/chatgpt/status', { ...authOptions, signal }),
  models: (id: string, signal?: AbortSignal) =>
    request<ChatGPTModelCatalog>('/chatgpt/models?account_id=' + encodeURIComponent(id), { ...authOptions, signal }),
  start: (body: { account_id?: string; consent?: boolean; retry_attempt_id?: string }) =>
    post<LoginAttempt>('/chatgpt/auth/start', body),
  attempt: (id: string, signal?: AbortSignal) =>
    request<AttemptStatus>('/chatgpt/auth/attempts/' + encodeURIComponent(id), { ...authOptions, signal }),
  cancel: (id: string) => post<AttemptStatus>('/chatgpt/auth/attempts/' + encodeURIComponent(id) + '/cancel'),
  welcome: (id: string) => post<ChatGPTConnection>('/chatgpt/accounts/' + encodeURIComponent(id) + '/welcome'),
  confirm: (id: string) => post<ChatGPTConnection>('/chatgpt/accounts/' + encodeURIComponent(id) + '/confirm-plan', { confirmed: true }),
  activate: (id: string) => post<ChatGPTConnection>('/chatgpt/accounts/' + encodeURIComponent(id) + '/activate'),
  resume: (id: string) => post<ChatGPTConnection>('/chatgpt/accounts/' + encodeURIComponent(id) + '/resume'),
  disconnect: (id: string) => post<{ local_tokens_cleared: boolean; remote_revocation_confirmed: boolean; message: string }>(
    '/chatgpt/accounts/' + encodeURIComponent(id) + '/disconnect'),
};
