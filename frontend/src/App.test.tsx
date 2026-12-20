import { StrictMode } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './ClassicStudio';
import { api, ApiError } from './api';
import { message, room, ROOM_ID, summary } from './test/fixtures';
import type { TurnResponse } from './types';

vi.mock('./api', async (importOriginal) => ({
  ...await importOriginal<typeof import('./api')>(),
  api: { health: vi.fn(), list: vi.fn(), get: vi.fn(), create: vi.fn(), run: vi.fn(), timelyModels: vi.fn(), timelyClaudeModels: vi.fn(),
    timelyGeminiModels: vi.fn(), timelySolarModels: vi.fn() },
}));

vi.mock('./components/ChatGPTConnectionPanel', () => ({ ChatGPTConnectionPanel: () => null }));

const plannerAnswer = message();
const reviewerAnswer = message({ message_id: 'answer-2', agent_id: 'reviewer', content: '검토를 완료했습니다.' });
const question = message({ message_id: 'question-1', role: 'user', content: '포트폴리오 계획', agent_id: null, provider_id: null, model_name: null });
const result: TurnResponse = { conversation_id: ROOM_ID, version: 1, messages: [plannerAnswer, reviewerAnswer], warnings: [] };

beforeEach(() => {
  vi.mocked(api.health).mockResolvedValue({ status: 'ok', storage: 'postgres' });
  vi.mocked(api.list).mockResolvedValue({ items: [], limit: 20, offset: 0 });
  vi.mocked(api.create).mockResolvedValue(room());
  vi.mocked(api.get).mockResolvedValue(room([question, plannerAnswer, reviewerAnswer]));
  vi.mocked(api.run).mockResolvedValue(result);
  vi.mocked(api.timelyModels).mockResolvedValue({ models: [{ id: 'test-school-plan' }, { id: 'test-school-review' }] });
  vi.mocked(api.timelyClaudeModels).mockResolvedValue({ models: [{ id: 'test-school-claude' }, { id: 'test-school-claude-other' }] });
  vi.mocked(api.timelyGeminiModels).mockResolvedValue({ models: [{ id: 'test-school-gemini' }, { id: 'test-school-gemini-other' }] });
  vi.mocked(api.timelySolarModels).mockResolvedValue({ models: [{ id: 'test-school-solar' }, { id: 'test-school-solar-other' }] });
});

async function createRoom() {
  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole('button', { name: '새 대화방 만들기' }));
  await waitFor(() => expect(screen.getByLabelText('질문')).toBeEnabled());
  return user;
}

describe('협업 화면', () => {
  it.each([['Gemini', 'Solar'], ['Solar', 'Gemini']] as const)(
    '학교 %s Planner와 %s Reviewer는 수동 조회 후에만 실행한다', async (left, right) => {
      const user = await createRoom();
      const planner = `timely_${left.toLowerCase()}`;
      const reviewer = `timely_${right.toLowerCase()}`;
      await user.selectOptions(screen.getByLabelText('Planner 모델'), planner);
      await user.selectOptions(screen.getByLabelText('Reviewer 모델'), reviewer);
      await user.type(screen.getByLabelText('질문'), '학교 협업');
      expect(api.timelyGeminiModels).not.toHaveBeenCalled();
      expect(api.timelySolarModels).not.toHaveBeenCalled();
      await user.click(screen.getByRole('button', { name: `Timely ${left} 학교 모델 목록 조회` }));
      await user.click(screen.getByRole('button', { name: `Timely ${right} 학교 모델 목록 조회` }));
      expect(screen.getByLabelText(`Planner Timely ${left} 모델`)).toHaveValue('');
      expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
      await user.selectOptions(screen.getByLabelText(`Planner Timely ${left} 모델`), `test-school-${left.toLowerCase()}`);
      expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
      await user.selectOptions(screen.getByLabelText(`Reviewer Timely ${right} 모델`), `test-school-${right.toLowerCase()}`);
      await user.click(screen.getByRole('button', { name: '협업 실행' }));
      expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
        prompt: '학교 협업', mode: 'collaboration', planner_provider: planner, reviewer_provider: reviewer,
        planner_model: `test-school-${left.toLowerCase()}`, reviewer_model: `test-school-${right.toLowerCase()}`,
      });
    },
  );

  it.each(['Gemini', 'Solar'] as const)('학교 %s의 두 에이전트에 별도 모델을 보내고 사용량·잘림을 표시한다', async (name) => {
    const user = await createRoom();
    const provider = name === 'Gemini' ? 'timely_gemini' : 'timely_solar';
    const model = `test-school-${name.toLowerCase()}`;
    await user.selectOptions(screen.getByLabelText('Planner 모델'), provider);
    await user.selectOptions(screen.getByLabelText('Reviewer 모델'), provider);
    await user.click(screen.getByRole('button', { name: `Timely ${name} 학교 모델 목록 조회` }));
    await user.selectOptions(screen.getByLabelText(`Planner Timely ${name} 모델`), model);
    await user.selectOptions(screen.getByLabelText(`Reviewer Timely ${name} 모델`), model + '-other');
    const reason = name === 'Gemini' ? 'MAX_TOKENS' : 'length';
    const answer = message({ provider_id: provider, model_name: model, finish_reason: reason,
      is_truncated: true, output_token_limit: 2048, prompt_tokens: 31, completion_tokens: 17,
      reasoning_tokens: name === 'Gemini' ? 5 : null });
    vi.mocked(api.run).mockResolvedValue({ ...result, messages: [answer, reviewerAnswer], warnings: ['응답 잘림'] });
    vi.mocked(api.get).mockResolvedValue(room([question, answer, reviewerAnswer]));
    await user.type(screen.getByLabelText('질문'), 'q');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, { prompt: 'q', mode: 'collaboration',
      planner_provider: provider, reviewer_provider: provider, planner_model: model, reviewer_model: model + '-other' });
    expect(await screen.findByText(reason)).toBeInTheDocument();
    expect(screen.getByLabelText('Planner 메시지')).toHaveTextContent('31');
    expect(screen.getByText(/응답 잘림 · 토큰 한도/)).toBeInTheDocument();
  });

  it.each(['Gemini', 'Solar'] as const)('학교 %s 재조회 오류는 해당 선택만 비운다', async (name) => {
    const user = await createRoom();
    const provider = name === 'Gemini' ? 'timely_gemini' : 'timely_solar';
    const fetchModels = name === 'Gemini' ? api.timelyGeminiModels : api.timelySolarModels;
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely');
    await user.selectOptions(screen.getByLabelText('Reviewer 모델'), provider);
    await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
    await user.selectOptions(screen.getByLabelText('Planner Timely 모델'), 'test-school-plan');
    await user.click(screen.getByRole('button', { name: `Timely ${name} 학교 모델 목록 조회` }));
    await user.selectOptions(screen.getByLabelText(`Reviewer Timely ${name} 모델`), `test-school-${name.toLowerCase()}`);
    for (const [code, status] of [['provider_authentication_error', 502], ['provider_rate_limit', 429], ['provider_timeout', 504]] as const) {
      vi.mocked(fetchModels).mockRejectedValueOnce(new ApiError('학교 모델 조회 실패', code, status));
      await user.click(screen.getByRole('button', { name: `Timely ${name} 학교 모델 목록 조회` }));
      expect(await screen.findByRole('alert')).toHaveTextContent(code);
      expect(screen.getByLabelText(`Reviewer Timely ${name} 모델`)).toHaveValue('');
      expect(screen.getByLabelText('Planner Timely 모델')).toHaveValue('test-school-plan');
    }
    expect(fetchModels).toHaveBeenCalledTimes(4);
    expect(api.run).not.toHaveBeenCalled();
  });

  it.each(['Gemini', 'Solar'] as const)('빈 학교 %s 목록은 실행을 막는다', async (name) => {
    const fetchModels = name === 'Gemini' ? api.timelyGeminiModels : api.timelySolarModels;
    vi.mocked(fetchModels).mockResolvedValueOnce({ models: [] });
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), name === 'Gemini' ? 'timely_gemini' : 'timely_solar');
    await user.click(screen.getByRole('button', { name: `Timely ${name} 학교 모델 목록 조회` }));
    expect(await screen.findByText(new RegExp(`${name} 목록을 직접 조회`))).toBeInTheDocument();
    await user.type(screen.getByLabelText('질문'), 'q');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.run).not.toHaveBeenCalled();
  });

  it.each(['Gemini', 'Solar'] as const)('학교 %s 조회 중 중복 클릭을 막는다', async (name) => {
    const fetchModels = name === 'Gemini' ? api.timelyGeminiModels : api.timelySolarModels;
    let resolve!: (value: { models: { id: string }[] }) => void;
    vi.mocked(fetchModels).mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), name === 'Gemini' ? 'timely_gemini' : 'timely_solar');
    await user.dblClick(screen.getByRole('button', { name: `Timely ${name} 학교 모델 목록 조회` }));
    expect(fetchModels).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: `학교 ${name} 모델 조회 중…` })).toBeDisabled();
    await act(async () => resolve({ models: [{ id: `test-school-${name.toLowerCase()}` }] }));
    expect(screen.getByLabelText(`Planner Timely ${name} 모델`)).toHaveValue('');
    expect(api.run).not.toHaveBeenCalled();
  });

  it('직접 Gemini와 학교 Gemini·Solar의 모델 선택을 섞어 보내지 않는다', async () => {
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'gemini');
    await user.type(screen.getByLabelText('질문'), 'q');
    expect(api.timelyGeminiModels).not.toHaveBeenCalled();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely_gemini');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Timely Gemini 학교 모델 목록 조회' }));
    await user.selectOptions(screen.getByLabelText('Planner Timely Gemini 모델'), 'test-school-gemini');
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely_solar');
    expect(screen.getByLabelText('Planner Timely Solar 모델')).toHaveValue('');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.timelySolarModels).not.toHaveBeenCalled();
    expect(api.run).not.toHaveBeenCalled();
  });

  it.each([['timely', 'timely_claude'], ['timely_claude', 'timely']] as const)(
    'Planner %s와 Reviewer %s를 별도 목록에서 선택한다', async (planner, reviewer) => {
      const user = await createRoom();
      await user.selectOptions(screen.getByLabelText('Planner 모델'), planner);
      await user.selectOptions(screen.getByLabelText('Reviewer 모델'), reviewer);
      await user.type(screen.getByLabelText('질문'), '학교 모델 협업');
      expect(api.timelyModels).not.toHaveBeenCalled();
      expect(api.timelyClaudeModels).not.toHaveBeenCalled();
      await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
      await user.click(screen.getByRole('button', { name: 'Timely Claude 학교 모델 목록 조회' }));
      expect(api.run).not.toHaveBeenCalled();
      const gptAgent = planner === 'timely' ? 'Planner' : 'Reviewer';
      const claudeAgent = planner === 'timely_claude' ? 'Planner' : 'Reviewer';
      expect(screen.getByLabelText(`${claudeAgent} Timely Claude 모델`)).toHaveValue('');
      await user.selectOptions(screen.getByLabelText(`${gptAgent} Timely 모델`), 'test-school-plan');
      expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
      await user.selectOptions(screen.getByLabelText(`${claudeAgent} Timely Claude 모델`), 'test-school-claude');
      await user.click(screen.getByRole('button', { name: '협업 실행' }));
      expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
        prompt: '학교 모델 협업', mode: 'collaboration', planner_provider: planner, reviewer_provider: reviewer,
        planner_model: planner === 'timely' ? 'test-school-plan' : 'test-school-claude',
        reviewer_model: reviewer === 'timely' ? 'test-school-plan' : 'test-school-claude',
      });
    },
  );

  it('두 Claude 에이전트에 서로 다른 모델을 지정하고 잘림·토큰 메타데이터를 표시한다', async () => {
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely_claude');
    await user.selectOptions(screen.getByLabelText('Reviewer 모델'), 'timely_claude');
    await user.click(screen.getByRole('button', { name: 'Timely Claude 학교 모델 목록 조회' }));
    await user.selectOptions(screen.getByLabelText('Planner Timely Claude 모델'), 'test-school-claude');
    await user.selectOptions(screen.getByLabelText('Reviewer Timely Claude 모델'), 'test-school-claude-other');
    const claude = message({ provider_id: 'timely_claude', model_name: 'test-school-claude',
      finish_reason: 'max_tokens', is_truncated: true, output_token_limit: 2048,
      prompt_tokens: 21, completion_tokens: 13, reasoning_tokens: null });
    vi.mocked(api.run).mockResolvedValue({ ...result, messages: [claude, reviewerAnswer], warnings: ['토큰 한도로 일부 응답이 잘렸습니다.'] });
    vi.mocked(api.get).mockResolvedValue(room([question, claude, reviewerAnswer]));
    await user.type(screen.getByLabelText('질문'), '검토');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(await screen.findByText('max_tokens')).toBeInTheDocument();
    expect(screen.getByText(/응답 잘림 · 토큰 한도/)).toBeInTheDocument();
    expect(screen.getByLabelText('Planner 메시지')).toHaveTextContent('21');
    expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
      prompt: '검토', mode: 'collaboration', planner_provider: 'timely_claude', reviewer_provider: 'timely_claude',
      planner_model: 'test-school-claude', reviewer_model: 'test-school-claude-other',
    });
  });

  it('GPT 선택에서 Claude로 바꾸면 GPT 모델을 Claude로 보내지 않는다', async () => {
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely');
    await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
    await user.selectOptions(screen.getByLabelText('Planner Timely 모델'), 'test-school-plan');
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely_claude');
    await user.type(screen.getByLabelText('질문'), 'q');
    expect(screen.getByLabelText('Planner Timely Claude 모델')).toHaveValue('');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.timelyClaudeModels).not.toHaveBeenCalled();
    expect(api.run).not.toHaveBeenCalled();
  });

  it.each([['provider_authentication_error', 502], ['provider_rate_limit', 429], ['provider_timeout', 504], ['provider_response_error', 502]])(
    'Claude 조회 오류 %s는 선택을 초기화하지만 GPT 목록과 선택은 유지한다', async (code, status) => {
      const user = await createRoom();
      await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely');
      await user.selectOptions(screen.getByLabelText('Reviewer 모델'), 'timely_claude');
      await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
      await user.selectOptions(screen.getByLabelText('Planner Timely 모델'), 'test-school-plan');
      await user.click(screen.getByRole('button', { name: 'Timely Claude 학교 모델 목록 조회' }));
      await user.selectOptions(screen.getByLabelText('Reviewer Timely Claude 모델'), 'test-school-claude');
      vi.mocked(api.timelyClaudeModels).mockRejectedValueOnce(new ApiError('학교 Claude 조회 실패', code, status));
      await user.click(screen.getByRole('button', { name: 'Timely Claude 학교 모델 목록 조회' }));
      expect(await screen.findByRole('alert')).toHaveTextContent(code);
      expect(screen.getByLabelText('Reviewer Timely Claude 모델')).toHaveValue('');
      expect(screen.getByLabelText('Planner Timely 모델')).toHaveValue('test-school-plan');
      expect(api.timelyClaudeModels).toHaveBeenCalledTimes(2);
      expect(api.timelyModels).toHaveBeenCalledTimes(1);
      expect(api.run).not.toHaveBeenCalled();
    },
  );

  it('빈 Claude 목록은 생성하지 않고 관리자에게 안내한다', async () => {
    vi.mocked(api.timelyClaudeModels).mockResolvedValueOnce({ models: [] });
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely_claude');
    await user.click(screen.getByRole('button', { name: 'Timely Claude 학교 모델 목록 조회' }));
    expect(await screen.findByText(/Claude 목록을 직접 조회/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('질문'), 'q');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.run).not.toHaveBeenCalled();
  });

  it('학교 모델 목록이 비어 있으면 생성하지 않고 관리자 안내를 표시한다', async () => {
    vi.mocked(api.timelyModels).mockResolvedValueOnce({ models: [] });
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely');
    await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
    expect(await screen.findByText(/사용 가능한 모델이 없으면 학교 관리자/)).toBeInTheDocument();
    await user.type(screen.getByLabelText('질문'), '학교 질문');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.run).not.toHaveBeenCalled();
    expect(api.timelyModels).toHaveBeenCalledTimes(1);
  });

  it('Timely는 수동 조회 후 두 학교 모델을 별도로 선택하며 생성은 명시적으로 한 번만 실행한다', async () => {
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely');
    await user.selectOptions(screen.getByLabelText('Reviewer 모델'), 'timely');
    await user.type(screen.getByLabelText('질문'), '학교 모델 검토');
    expect(api.timelyModels).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
    expect(api.run).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Planner Timely 모델')).toHaveValue('');
    await user.selectOptions(screen.getByLabelText('Planner Timely 모델'), 'test-school-plan');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    await user.selectOptions(screen.getByLabelText('Reviewer Timely 모델'), 'test-school-review');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
      prompt: '학교 모델 검토', mode: 'collaboration', planner_provider: 'timely', reviewer_provider: 'timely',
      planner_model: 'test-school-plan', reviewer_model: 'test-school-review',
    });
  });

  it.each([['provider_authentication_error', 502], ['provider_rate_limit', 429], ['provider_timeout', 504], ['provider_response_error', 502]])(
    'Timely 목록 오류 %s 후 자동 재조회하지 않고 이전 선택을 무효화한다', async (code, status) => {
      const user = await createRoom();
      await user.selectOptions(screen.getByLabelText('Planner 모델'), 'timely');
      await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
      await user.selectOptions(screen.getByLabelText('Planner Timely 모델'), 'test-school-plan');
      vi.mocked(api.timelyModels).mockRejectedValueOnce(new ApiError('학교 모델 조회 실패', code, status));
      await user.click(screen.getByRole('button', { name: 'Timely 학교 모델 목록 조회' }));
      expect(await screen.findByRole('alert')).toHaveTextContent(code);
      expect(screen.getByLabelText('Planner Timely 모델')).toHaveValue('');
      expect(api.timelyModels).toHaveBeenCalledTimes(2);
      expect(api.run).not.toHaveBeenCalled();
    },
  );

  it('Mock을 기본으로 두고 페이지 진입만으로 AI를 실행하거나 방을 만들지 않는다', async () => {
    render(<App />);
    expect(await screen.findByText('백엔드 연결됨 · PostgreSQL')).toBeInTheDocument();
    expect(screen.getByLabelText('Planner 모델')).toHaveValue('mock');
    expect(screen.getByLabelText('Reviewer 모델')).toHaveValue('mock');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.run).not.toHaveBeenCalled();
    expect(api.create).not.toHaveBeenCalled();
  });

  it('대화방 생성 후 Mock 협업을 한 번 실행하고 서버 기록과 모델명을 표시한다', async () => {
    const user = await createRoom();
    await user.type(screen.getByLabelText('질문'), '포트폴리오 계획');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(await screen.findByLabelText('Reviewer 메시지')).toHaveTextContent('검토를 완료했습니다.');
    expect(screen.getByLabelText('Planner 메시지')).toHaveTextContent('mock-v1');
    expect(screen.getAllByText('포트폴리오 계획')).toHaveLength(1);
    expect(screen.getByLabelText('질문')).toHaveValue('');
    expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
      prompt: '포트폴리오 계획', mode: 'collaboration', planner_provider: 'mock', reviewer_provider: 'mock',
    });
    expect(new URLSearchParams(window.location.search).get('conversation')).toBe(ROOM_ID);
  });

  it('각 에이전트의 Gemini·GPT-OSS 선택을 정확한 Provider ID로 전송한다', async () => {
    const user = await createRoom();
    await user.selectOptions(screen.getByLabelText('Planner 모델'), 'gemini');
    await user.selectOptions(screen.getByLabelText('Reviewer 모델'), 'groq');
    const gemini = message({ provider_id: 'gemini', model_name: 'gemini-3.1-flash-lite' });
    const groq = message({ ...reviewerAnswer, provider_id: 'groq', model_name: 'openai/gpt-oss-120b' });
    vi.mocked(api.run).mockResolvedValue({ ...result, messages: [gemini, groq] });
    vi.mocked(api.get).mockResolvedValue(room([question, gemini, groq]));
    await user.type(screen.getByLabelText('질문'), '서로 검토해 줘');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    await screen.findByText('openai/gpt-oss-120b', { selector: 'code' });
    expect(screen.getByLabelText('Planner 메시지')).toHaveTextContent('gemini-3.1-flash-lite');
    expect(api.run).toHaveBeenCalledExactlyOnceWith(ROOM_ID, {
      prompt: '서로 검토해 줘', mode: 'collaboration', planner_provider: 'gemini', reviewer_provider: 'groq',
    });
  });

  it('저장된 대화를 목록에서 열고 같은 ID로 질문을 이어간다', async () => {
    vi.mocked(api.list).mockResolvedValue({ items: [summary()], limit: 20, offset: 0 });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: /대화 11111111/ }));
    expect(await screen.findByText('포트폴리오 계획')).toBeInTheDocument();
    await user.type(screen.getByLabelText('질문'), '다음 단계');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    await waitFor(() => expect(api.run).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.run).mock.calls[0][0]).toBe(ROOM_ID);
    await waitFor(() => expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled());
    expect(api.create).not.toHaveBeenCalled();
  });

  it('페이지 새로고침 시 URL의 대화 ID를 StrictMode에서도 복원한다', async () => {
    window.history.replaceState(null, '', '/?conversation=' + ROOM_ID);
    render(<StrictMode><App /></StrictMode>);
    expect(await screen.findByText('포트폴리오 계획')).toBeInTheDocument();
    expect(api.get).toHaveBeenCalledExactlyOnceWith(ROOM_ID, expect.any(AbortSignal));
    expect(screen.getByLabelText('Reviewer 모델')).toHaveValue('mock');
    expect(api.run).not.toHaveBeenCalled();
    expect(api.create).not.toHaveBeenCalled();
  });

  it('협업 중에는 중복 전송과 모델 변경을 막고 로딩을 표시한다', async () => {
    let complete!: (value: TurnResponse) => void;
    vi.mocked(api.run).mockReturnValue(new Promise((resolve) => { complete = resolve; }));
    const user = await createRoom();
    await user.type(screen.getByLabelText('질문'), '포트폴리오 계획');
    await user.dblClick(screen.getByRole('button', { name: '협업 실행' }));
    expect(screen.getByText(/Planner → Reviewer 협업 실행 중/)).toBeInTheDocument();
    expect(screen.getByLabelText('Planner 모델')).toBeDisabled();
    expect(screen.getByLabelText('질문')).toBeDisabled();
    expect(api.run).toHaveBeenCalledTimes(1);
    await act(async () => { complete(result); });
    await waitFor(() => expect(screen.getByLabelText('질문')).toBeEnabled());
  });

  it.each([
    ['provider_rate_limit', 429, '요청 한도를 초과했습니다.'],
    ['provider_authentication_error', 502, '인증에 실패했습니다.'],
    ['provider_timeout', 504, '요청 시간이 초과됐습니다.'],
  ])('%s 오류를 표시하고 입력을 보존하며 자동 재호출하지 않는다', async (code, status, text) => {
    vi.mocked(api.run).mockRejectedValue(new ApiError(text, code, status));
    const user = await createRoom();
    await user.type(screen.getByLabelText('질문'), '보존할 질문');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(text);
    expect(screen.getByLabelText('질문')).toHaveValue('보존할 질문');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: '기록 새로고침' }));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(api.run).toHaveBeenCalledTimes(1);
  });

  it('저장 후 기록 조회가 실패해도 반환된 답변을 보여주며 AI를 다시 호출하지 않는다', async () => {
    const user = await createRoom();
    vi.mocked(api.get).mockRejectedValueOnce(new ApiError('조회 실패', 'network_error'));
    await user.type(screen.getByLabelText('질문'), '포트폴리오 계획');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('history_refresh_failed');
    expect(screen.getByLabelText('Reviewer 메시지')).toHaveTextContent('검토를 완료했습니다.');
    expect(screen.getByLabelText('질문')).toHaveValue('');
    expect(api.run).toHaveBeenCalledTimes(1);
  });

  it('토큰 제한으로 잘린 답변과 서버 경고를 표시한다', async () => {
    const truncated = message({ ...reviewerAnswer, content: '미완성 답변', finish_reason: 'length', output_token_limit: 2048, completion_tokens: 2048, is_truncated: true });
    const user = await createRoom();
    vi.mocked(api.run).mockResolvedValue({ ...result, messages: [plannerAnswer, truncated], warnings: ['토큰 한도로 일부 응답이 잘렸습니다.'] });
    vi.mocked(api.get).mockResolvedValue(room([question, plannerAnswer, truncated]));
    await user.type(screen.getByLabelText('질문'), '길게 설명해 줘');
    await user.click(screen.getByRole('button', { name: '협업 실행' }));
    expect(await screen.findByText(/응답 잘림 · 토큰 한도/)).toBeInTheDocument();
    expect(screen.getByText('토큰 한도로 일부 응답이 잘렸습니다.')).toBeInTheDocument();
    expect(screen.getByLabelText('Reviewer 메시지')).toHaveTextContent('length');
    expect(api.run).toHaveBeenCalledTimes(1);
  });

  it('목록 페이지를 추가 조회하고 기존 목록을 유지한다', async () => {
    const items = Array.from({ length: 20 }, (_, i) => summary(`room-${i}`));
    vi.mocked(api.list).mockResolvedValueOnce({ items, limit: 20, offset: 0 })
      .mockResolvedValueOnce({ items: [summary('older-room')], limit: 20, offset: 20 });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: '이전 대화 더 불러오기' }));
    expect(await screen.findByRole('button', { name: /대화 older-ro/ })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /메시지 0개/ })).toHaveLength(21);
    expect(api.list).toHaveBeenLastCalledWith(20, undefined);
  });

  it('공백 질문은 전송할 수 없다', async () => {
    const user = await createRoom();
    await user.type(screen.getByLabelText('질문'), '   ');
    expect(screen.getByRole('button', { name: '협업 실행' })).toBeDisabled();
    expect(api.run).not.toHaveBeenCalled();
  });
});
