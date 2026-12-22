import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatGPTConnectionPanel } from './ChatGPTConnectionPanel';
import { chatgptApi } from '../chatgptApi';
import { account, ACCOUNT_ID, ATTEMPT_ID, catalog, connected, disconnected, loginAttempt } from '../test/chatgptFixtures';

vi.mock('../chatgptApi', () => ({
  chatgptApi: Object.fromEntries(['status', 'models', 'start', 'attempt', 'cancel', 'welcome', 'confirm', 'activate', 'resume', 'disconnect']
    .map((name) => [name, vi.fn()])),
}));

beforeEach(() => {
  vi.mocked(chatgptApi.status).mockReset().mockResolvedValue(disconnected);
  vi.mocked(chatgptApi.models).mockReset().mockResolvedValue(catalog);
  vi.mocked(chatgptApi.start).mockReset().mockImplementation(async () => loginAttempt());
  vi.mocked(chatgptApi.attempt).mockReset().mockResolvedValue({ phase: 'pending', error_code: null });
  vi.mocked(chatgptApi.cancel).mockReset().mockResolvedValue({ phase: 'cancelled', error_code: null });
  vi.mocked(chatgptApi.welcome).mockReset().mockResolvedValue(connected);
  vi.mocked(chatgptApi.confirm).mockReset().mockResolvedValue(connected);
  vi.mocked(chatgptApi.activate).mockReset().mockResolvedValue(connected);
  vi.mocked(chatgptApi.resume).mockReset().mockResolvedValue(connected);
  vi.mocked(chatgptApi.disconnect).mockReset().mockResolvedValue({
    local_tokens_cleared: true, remote_revocation_confirmed: true, message: '연결을 해제했습니다.',
  });
  vi.spyOn(window, 'open').mockReturnValue(null);
});

describe('ChatGPT 계정 연결 UI', () => {
  it('진입만으로 로그인하거나 모델·AI 요청을 실행하지 않는다', async () => {
    const onChange = vi.fn();
    render(<ChatGPTConnectionPanel disabled={false} onChange={onChange} />);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ accountId: null, models: [], ready: false })));
    expect(chatgptApi.start).not.toHaveBeenCalled();
    expect(chatgptApi.models).not.toHaveBeenCalled();
    expect(window.open).not.toHaveBeenCalled();
  });

  it('명시적인 클릭으로 로컬 OAuth 경로를 준비하고 사용자가 공식 화면을 열도록 한다', async () => {
    const user = userEvent.setup();
    render(<ChatGPTConnectionPanel disabled={false} onChange={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Continue with ChatGPT' }));
    const link = await screen.findByRole('link', { name: '공식 로그인 화면 열기' });
    expect(link).toHaveAttribute('href', '/api/chatgpt/auth/authorize/' + ATTEMPT_ID);
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(chatgptApi.start).toHaveBeenCalledExactlyOnceWith({});
    expect(screen.getByRole('button', { name: 'Continue with ChatGPT' })).toBeDisabled();
    expect(screen.getByText(/열린 OpenAI 공식 화면에서 직접 로그인/)).toBeInTheDocument();
  });

  it('로그인 대기를 취소하고 자동 재로그인을 하지 않는다', async () => {
    const user = userEvent.setup();
    render(<ChatGPTConnectionPanel disabled={false} onChange={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Continue with ChatGPT' }));
    await user.click(await screen.findByRole('button', { name: '로그인 대기 취소' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: '로그인 대기 취소' })).not.toBeInTheDocument());
    expect(chatgptApi.cancel).toHaveBeenCalledExactlyOnceWith(ATTEMPT_ID);
    expect(chatgptApi.start).toHaveBeenCalledTimes(1);
  });

  it('보호된 연결에서 공식 계정 모델 목록을 그대로 전달한다', async () => {
    vi.mocked(chatgptApi.status).mockResolvedValue(connected);
    const onChange = vi.fn();
    render(<ChatGPTConnectionPanel disabled={false} onChange={onChange} />);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith({
      accountId: ACCOUNT_ID, models: catalog.models, ready: true,
    }));
    expect(screen.getByText('활성 계정:')).toHaveTextContent('ChatGPT 계정 1');
    expect(chatgptApi.models).toHaveBeenCalledWith(ACCOUNT_ID, expect.any(AbortSignal));
  });

  it('최초 구독 안내와 크레딧 사용 차단 확인을 분리하고 확인 전에는 모델을 조회하지 않는다', async () => {
    const initial = { ...connected, accounts: [{ ...account, welcome_required: true, plan_only_confirmed: false }] };
    const welcomed = { ...connected, accounts: [{ ...account, plan_only_confirmed: false }] };
    vi.mocked(chatgptApi.status).mockResolvedValueOnce(initial).mockResolvedValueOnce(welcomed).mockResolvedValue(connected);
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ChatGPTConnectionPanel disabled={false} onChange={onChange} />);
    expect(await screen.findByRole('dialog')).toHaveTextContent('ChatGPT 구독을 사용합니다');
    expect(chatgptApi.models).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: '확인했어요' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const confirm = screen.getByRole('button', { name: '구독 이용 설정 확인' });
    expect(confirm).toBeDisabled();
    await user.click(screen.getByRole('checkbox'));
    await user.click(confirm);
    await waitFor(() => expect(chatgptApi.confirm).toHaveBeenCalledExactlyOnceWith(ACCOUNT_ID));
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith({
      accountId: ACCOUNT_ID, models: catalog.models, ready: true,
    }));
  });

  it('연결 해제 실패의 원격 폐기 미확인 안내를 보존하고 모델을 비활성화한다', async () => {
    vi.mocked(chatgptApi.status).mockResolvedValueOnce(connected).mockResolvedValue(disconnected);
    vi.mocked(chatgptApi.disconnect).mockResolvedValue({
      local_tokens_cleared: true, remote_revocation_confirmed: false,
      message: '원격 세션 폐기를 확인하지 못했습니다. ChatGPT 설정에서도 앱 연결을 해제해 주세요.',
    });
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ChatGPTConnectionPanel disabled={false} onChange={onChange} />);
    await user.click(await screen.findByRole('button', { name: '계정 연결 해제' }));
    expect(await screen.findByText(/원격 세션 폐기를 확인하지 못했습니다/)).toBeInTheDocument();
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ accountId: null, models: [], ready: false })));
    expect(chatgptApi.disconnect).toHaveBeenCalledExactlyOnceWith(ACCOUNT_ID);
  });

  it('이용 한도 오류 후 사용자의 명시적인 재허용 전에는 새 모델 요청도 하지 않는다', async () => {
    const blocked = { ...connected, accounts: [{ ...account, usage_blocked: true }] };
    vi.mocked(chatgptApi.status).mockResolvedValueOnce(blocked).mockResolvedValue(connected);
    const user = userEvent.setup();
    render(<ChatGPTConnectionPanel disabled={false} onChange={vi.fn()} />);
    const resume = await screen.findByRole('button', { name: '한도 확인 후 요청 다시 허용' });
    expect(chatgptApi.models).not.toHaveBeenCalled();
    expect(chatgptApi.resume).not.toHaveBeenCalled();
    await user.click(resume);
    await waitFor(() => expect(chatgptApi.resume).toHaveBeenCalledExactlyOnceWith(ACCOUNT_ID));
    await waitFor(() => expect(chatgptApi.models).toHaveBeenCalledTimes(1));
  });

  it('공식 모델 목록이 비어 있으면 안내하고 기본 모델을 임의로 고르지 않는다', async () => {
    vi.mocked(chatgptApi.status).mockResolvedValue(connected);
    vi.mocked(chatgptApi.models).mockResolvedValue({ account_id: ACCOUNT_ID, models: [] });
    const onChange = vi.fn();
    render(<ChatGPTConnectionPanel disabled={false} onChange={onChange} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('표시할 수 있는 ChatGPT 모델이 없습니다');
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ accountId: ACCOUNT_ID, models: [], ready: false }));
    expect(chatgptApi.start).not.toHaveBeenCalled();
  });

  it('임의의 외부 인증 URL은 열지 않는다', async () => {
    vi.mocked(chatgptApi.start).mockResolvedValue({ ...loginAttempt(), authorize_path: 'https://untrusted.example/' });
    const user = userEvent.setup();
    render(<ChatGPTConnectionPanel disabled={false} onChange={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Continue with ChatGPT' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: '공식 로그인 화면 열기' })).not.toBeInTheDocument();
    expect(chatgptApi.attempt).not.toHaveBeenCalled();
  });
});
