import type { ChatGPTAccount, ChatGPTConnection, ChatGPTModelCatalog } from '../types';

export const ACCOUNT_ID = '22222222-2222-4222-8222-222222222222';
export const ATTEMPT_ID = '33333333-3333-4333-8333-333333333333';
export const account: ChatGPTAccount = {
  account_id: ACCOUNT_ID, label: 'ChatGPT 계정 1', connected: true,
  plan_usage_enabled: true, plan_only_confirmed: true, welcome_required: false, usage_blocked: false,
};
export const connected: ChatGPTConnection = {
  accounts: [account], active_account_id: ACCOUNT_ID, usage_url: 'https://chatgpt.com/settings/usage',
};
export const disconnected: ChatGPTConnection = { accounts: [], active_account_id: null, usage_url: connected.usage_url };
export const catalog: ChatGPTModelCatalog = {
  account_id: ACCOUNT_ID, models: [
    { slug: 'test-plan-a', display_name: '테스트 구독 모델 A' },
    { slug: 'test-plan-b', display_name: '테스트 구독 모델 B' },
  ],
};
export function loginAttempt() {
  return { attempt_id: ATTEMPT_ID, expires_at: Date.now() / 1000 + 600,
    authorize_path: '/api/chatgpt/auth/authorize/' + ATTEMPT_ID };
}
