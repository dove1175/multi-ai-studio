import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import { CourtPanel } from './CourtPanel';
import { MessageCard } from './MessageCard';
import { message, ROOM_ID } from '../test/fixtures';

const offices = [
  ['yeonguijeong', '영의정'], ['jwauijeong', '좌의정'], ['uuijeong', '우의정'], ['ijo', '이조판서'],
  ['hojo', '호조판서'], ['yejo', '예조판서'], ['byeongjo', '병조판서'], ['hyeongjo', '형조판서'],
  ['gongjo', '공조판서'], ['sagwan', '사관'],
].map(([office_id, name]) => ({ office_id, name, role: '역할' }));
const initial = () => ({ version: 3, execution_order: ['yeonguijeong', 'jwauijeong'],
  appointments: offices.map((office) => ({ office_id: office.office_id, provider_id: 'mock',
    model_name: 'mock-v1', system_prompt: `${office.name} 지침` })) });
let stored = initial();
let calls: { path: string; method: string; body: Record<string, unknown> | null }[];
let failMeeting = false;
const complete = vi.fn().mockResolvedValue(undefined);

beforeEach(() => {
  stored = initial(); calls = []; failMeeting = false;
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit = {}) => {
    const body = options.body ? JSON.parse(options.body as string) : null;
    const method = options.method || 'GET';
    calls.push({ path, method, body });
    let data: unknown;
    if (path.endsWith('/offices')) data = { offices };
    else if (path.includes('/providers/')) data = { models: [{ id: 'test-school-model' }] };
    else if (path.endsWith('/plan')) data = { config_version: stored.version,
      ai_count: stored.execution_order.length, generation_calls: stored.execution_order.length,
      minimum_catalog_calls: 0, minimum_http_calls: 0, catalog_calls_may_paginate: false };
    else if (path.endsWith('/meetings/stream')) {
      if (failMeeting) return new Response(JSON.stringify({ error: { code: 'conversation_conflict', message: '설정 충돌' } }), { status: 409 });
      const events = [
        { type:'meeting_started', execution_order:stored.execution_order },
        ...stored.execution_order.flatMap((office_id) => ['agent_started','agent_generating','agent_completed']
          .map((type) => ({ type, office_id, limit_exceeded:false }))),
        { type:'meeting_completed', conversation_id:ROOM_ID, version:1, messages:[], warnings:[] },
      ];
      const sse = events.map((event, index) => 'event: ' + event.type + '\ndata: ' +
        JSON.stringify({ ...event, request_id:body.request_id, sequence:index + 1 }) + '\n\n').join('');
      return new Response(sse, { headers:{ 'Content-Type':'text/event-stream' } });
    } else if (method === 'PUT') {
      stored = { ...body, version: stored.version + 1 };
      data = stored;
    } else data = stored;
    return new Response(JSON.stringify(data), { status: 200 });
  }));
});

async function openPanel() {
  const user = userEvent.setup();
  render(<CourtPanel conversationId={ROOM_ID} disabled={false}
    chatgpt={{ accountId: null, models: [], ready: false }} onBusy={vi.fn()} onComplete={complete} />);
  await screen.findByText(/저장된 계획: AI 2개/);
  return user;
}

it('설정과 호출 계획을 복원하지만 AI와 원격 목록을 자동 호출하지 않는다', async () => {
  await openPanel();
  expect(screen.getByLabelText('영의정', { selector: 'input' })).toBeChecked();
  expect(screen.getByLabelText('사관', { selector: 'input' })).not.toBeChecked();
  expect(screen.getByText(/왕: 사용자/)).toBeInTheDocument();
  expect(calls).toHaveLength(3);
  expect(calls.every((call) => call.method === 'GET' && !call.path.includes('/providers/'))).toBe(true);
});

it('참여자와 순서를 바꾸면 저장 전 실행을 차단하고 저장 버전으로만 실행한다', async () => {
  const user = await openPanel();
  await user.type(screen.getByLabelText('왕의 질문'), '개발 계획');
  await user.click(screen.getByLabelText('좌의정', { selector: 'input' }));
  await user.click(screen.getByLabelText('공조판서', { selector: 'input' }));
  await user.click(screen.getByRole('button', { name: '공조판서 앞으로' }));
  const order = screen.getByRole('list', { name: '신하 실행 순서' });
  expect(within(order).getAllByRole('listitem')[0]).toHaveTextContent('공조판서');
  expect(screen.getByRole('button', { name: '관직 회의 실행' })).toBeDisabled();
  await user.click(screen.getByRole('button', { name: '관직 설정 저장 및 호출 계획 확인' }));
  await waitFor(() => expect(screen.getByRole('button', { name: '관직 회의 실행' })).toBeEnabled());
  expect(stored.execution_order).toEqual(['gongjo', 'yeonguijeong']);
  await user.click(screen.getByRole('button', { name: '관직 회의 실행' }));
  await waitFor(() => expect(complete).toHaveBeenCalled());
  const meeting = calls.filter((call) => call.path.endsWith('/meetings/stream'));
  expect(meeting).toHaveLength(1);
  expect(meeting[0].body).toEqual({ prompt: '개발 계획', config_version: 4, request_id:expect.any(String) });
  expect(calls.some((call) => call.path.includes('/messages'))).toBe(false);
});

it('관직별 Provider와 역할을 설정하고 학교 모델은 수동 조회·선택한다', async () => {
  const user = await openPanel();
  await user.click(screen.getByText(/^영의정 · 역할/));
  await user.selectOptions(screen.getByLabelText('영의정 Provider'), 'timely');
  expect(calls.some((call) => call.path.includes('/providers/'))).toBe(false);
  expect(screen.getByLabelText('영의정 모델')).toHaveValue('');
  await user.click(screen.getByRole('button', { name: '영의정 공식 모델 목록 조회' }));
  await screen.findByRole('option', { name: 'test-school-model' });
  await user.selectOptions(screen.getByLabelText('영의정 모델'), 'test-school-model');
  await user.clear(screen.getByLabelText('영의정 역할 프롬프트'));
  await user.type(screen.getByLabelText('영의정 역할 프롬프트'), '사용자 지정 기획 지침');
  await user.click(screen.getByRole('button', { name: '관직 설정 저장 및 호출 계획 확인' }));
  await waitFor(() => expect(stored.version).toBe(4));
  expect(stored.appointments[0]).toMatchObject({ provider_id: 'timely', model_name: 'test-school-model', system_prompt: '사용자 지정 기획 지침' });
  expect(calls.filter((call) => call.method === 'POST')).toHaveLength(0);
});

it('참여자가 없으면 저장과 실행을 차단한다', async () => {
  const user = await openPanel();
  await user.click(screen.getByLabelText('영의정', { selector: 'input' }));
  await user.click(screen.getByLabelText('좌의정', { selector: 'input' }));
  expect(screen.getByRole('button', { name: '관직 설정 저장 및 호출 계획 확인' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '관직 회의 실행' })).toBeDisabled();
  expect(screen.getByText(/선택 AI 0개/)).toBeInTheDocument();
});

it('설정 충돌을 표시하고 자동 재시도하지 않는다', async () => {
  const user = await openPanel();
  failMeeting = true;
  await user.type(screen.getByLabelText('왕의 질문'), '질문');
  await user.click(screen.getByRole('button', { name: '관직 회의 실행' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('설정 충돌');
  expect(calls.filter((call) => call.path.endsWith('/meetings/stream'))).toHaveLength(1);
  expect(screen.getByLabelText('왕의 질문')).toHaveValue('질문');
});

it('과거 답변은 현재 임명과 무관하게 당시 관직과 실제 출처를 표시한다', () => {
  render(<MessageCard message={message({ agent_id: 'gongjo', office_name: '공조판서', provider_id: 'mock', model_name: 'mock-v1' })} />);
  expect(screen.getByRole('article', { name: '공조판서 메시지' })).toHaveTextContent('mock-v1');
});


it('실행 중 중복 클릭은 동일한 회의를 재전송하지 않는다', async () => {
  const user = await openPanel();
  let finish!: () => void;
  complete.mockImplementationOnce(() => new Promise<void>((resolve) => { finish = resolve; }));
  await user.type(screen.getByLabelText('왕의 질문'), '중복 방지');
  await user.dblClick(screen.getByRole('button', { name:'관직 회의 실행' }));
  await waitFor(() => expect(complete).toHaveBeenCalled());
  expect(calls.filter((call) => call.path.endsWith('/meetings/stream'))).toHaveLength(1);
  finish();
});
