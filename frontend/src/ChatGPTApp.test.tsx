import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './ClassicStudio';
import { api } from './api';
import { chatgptApi } from './chatgptApi';
import { account, ACCOUNT_ID, catalog, connected, disconnected } from './test/chatgptFixtures';
import { message, room, ROOM_ID } from './test/fixtures';

vi.mock('./api', async (importOriginal) => ({
  ...await importOriginal<typeof import('./api')>(),
  api: { health: vi.fn(), list: vi.fn(), get: vi.fn(), create: vi.fn(), run: vi.fn() },
}));
vi.mock('./chatgptApi', () => ({
  chatgptApi: Object.fromEntries(['status', 'models', 'start', 'attempt', 'cancel', 'welcome', 'confirm', 'activate', 'resume', 'disconnect']
    .map((name) => [name, vi.fn()])),
}));

beforeEach(() => {
  vi.mocked(api.health).mockResolvedValue({ status: 'ok', storage: 'postgres' });
  vi.mocked(api.list).mockResolvedValue({ items: [], limit: 20, offset: 0 });
  vi.mocked(api.create).mockResolvedValue(room());
  const question = message({ message_id: 'question', role: 'user', content: '검토해 줘', agent_id: null });
  const planner = message({ provider_id: 'chatgpt', model_name: 'test-plan-a', finish_reason: 'completed' });
  const reviewer = message({ message_id: 'review', agent_id: 'reviewer', content: 'Mock 검토' });
  vi.mocked(api.get).mockResolvedValue(room([question, planner, reviewer]));
  vi.mocked(api.run).mockResolvedValue({ conversation_id: ROOM_ID, version: 1, messages: [planner, reviewer], warnings: [] });
  vi.mocked(chatgptApi.status).mockReset().mockResolvedValue(connected);
  vi.mocked(chatgptApi.models).mockReset().mockResolvedValue(catalog);
  vi.mocked(chatgptApi.disconnect).mockResolvedValue({
    local_tokens_cleared: true, remote_revocation_confirmed: true, message: '연결을 해제했습니다.',
  });
  vi.mocked(chatgptApi.activate).mockResolvedValue(connected);
});

async function prepare() {
  const user = userEvent.setup();
  render(<App />);
  await waitFor(() => expect(within(screen.getByLabelText('Planner 모델')).getByRole('option', { name: /ChatGPT · 구독 계정/ })).toBeEnabled());
  await user.click(screen.getByRole('button', { name: '새 대화방 만들기' }));
  await waitFor(() => expect(screen.getByLabelText('질문')).toBeEnabled());
  await user.selectOptions(screen.getByLabelText('Planner 모델'), 'chatgpt');
  await user.selectOptions(screen.getByLabelText('Planner ChatGPT 모델'), 'test-plan-a');
  await user.type(screen.getByLabelText('질문'), '검토해 줘');
  return user;
}

describe('ChatGPT와 기존 에이전트 협업 화면', () => {
  it('선택한 계정·공식 모델만 전송하고 Mock Reviewer를 유지한다', async () => {
    const user = await prepare();
    expect(screen.getByLabelText('Reviewer 모델')).toHaveValue('mock');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(await screen.findByLabelText('Planner 메시지')).toHaveTextContent('test-plan-a');
    expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
      prompt: '검토해 줘', mode: 'collaboration', planner_provider: 'chatgpt',
      reviewer_provider: 'mock', planner_model: 'test-plan-a', chatgpt_account_id: ACCOUNT_ID,
    });
  });

  it('계정 변경 시 이전 모델 선택을 초기화하고 자동 생성하지 않는다', async () => {
    const secondId = '44444444-4444-4444-8444-444444444444';
    const second = { ...account, account_id: secondId, label: 'ChatGPT 계정 2' };
    const all = { ...connected, accounts: [account, second] };
    vi.mocked(chatgptApi.status).mockResolvedValueOnce(all).mockResolvedValue({ ...all, active_account_id: secondId });
    vi.mocked(chatgptApi.models).mockImplementation(async (id) => id === ACCOUNT_ID ? catalog : {
      account_id: secondId, models: [{ slug: 'test-second-account', display_name: '두 번째 계정 모델' }],
    });
    const user = await prepare();
    await user.selectOptions(screen.getByLabelText('저장된 ChatGPT 계정'), secondId);
    await user.click(screen.getByRole('button', { name: '선택 계정 사용' }));
    await waitFor(() => expect(screen.getByLabelText('Planner ChatGPT 모델')).toHaveValue(''));
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.run).not.toHaveBeenCalled();
  });

  it('연결 해제 후 임의의 Provider로 전환하지 않고 전송을 중지한다', async () => {
    vi.mocked(chatgptApi.status).mockResolvedValueOnce(connected).mockResolvedValue(disconnected);
    const user = await prepare();
    await user.click(screen.getByRole('button', { name: '계정 연결 해제' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled());
    expect(screen.getByLabelText('Planner 모델')).toHaveValue('chatgpt');
    expect(api.run).not.toHaveBeenCalled();
  });
});
