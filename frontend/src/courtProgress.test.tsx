import { afterEach, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import { advanceVisual, actorPose, EMPTY_VISUAL } from './courtAnimation';
import { courtProgressReducer, EMPTY_PROGRESS, runCourtStream, type CourtProgress } from './courtProgress';
import { COURT_CHARACTERS, spriteFrameAt } from './art/courtSprites';
import { PalaceScene } from './components/PalaceScene';

afterEach(() => vi.unstubAllGlobals());
const id = 'test-meeting';
function start(): CourtProgress {
  return courtProgressReducer(courtProgressReducer(EMPTY_PROGRESS, {type:'client_connect',request_id:id}),
    {type:'meeting_started',request_id:id,execution_order:['yeonguijeong','jwauijeong']});
}
function update(state: CourtProgress, type: string, office_id='yeonguijeong', limit_exceeded=false) {
  return courtProgressReducer(state,{type,request_id:id,office_id,limit_exceeded});
}
function encoded(events: object[], requestId=id) {
  return events.map((event, index) => {
    const data = { ...event, request_id:requestId, sequence:index+1 };
    return 'data: ' + JSON.stringify(data) + '\r\n\r\n';
  }).join('');
}
const terminal = { type:'meeting_completed',conversation_id:'test-room', version:1,messages:[],warnings:[] };
const events = [
  {type:'meeting_started',execution_order:['yeonguijeong']},
  {type:'agent_started',office_id:'yeonguijeong',limit_exceeded:false},
  {type:'agent_generating',office_id:'yeonguijeong',limit_exceeded:false},
  {type:'agent_completed',office_id:'yeonguijeong',limit_exceeded:false},
  terminal,
];
function streamResponse(text: string, split=false) {
  const bytes = new TextEncoder().encode(text);
  return new Response(new ReadableStream({
    start(controller) {
      if (split) for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      else controller.enqueue(bytes);
      controller.close();
    },
  }), {headers:{'Content-Type':'text/event-stream'}});
}

it('AI 생성 중은 시간으로 완료되지 않으며 서버 완료 후에만 보고·복귀한다', () => {
  let truth=update(start(),'agent_generating');
  let visual=advanceVisual(EMPTY_VISUAL,truth,0);
  expect(visual.phase).toBe('walk');
  visual=advanceVisual(visual,truth,600);
  expect(visual.phase).toBe('work');
  visual=advanceVisual(visual,truth,99999);
  expect(visual.phase).toBe('work');
  expect(truth.agents.yeonguijeong).toBe('generating');
  truth=update(truth,'agent_completed');
  visual=advanceVisual(visual,truth,1);
  expect(visual.phase).toBe('report');
  visual=advanceVisual(visual,truth,700);
  expect(visual.phase).toBe('return');
  visual=advanceVisual(visual,truth,600);
  expect(visual.actor).toBeNull();
  expect(actorPose(0,'yeonguijeong',truth,visual,false)).toMatchObject({x:180,y:265,state:'idle'});
  expect(actorPose(9,'sagwan',truth,visual,false)).toMatchObject({x:870,y:350,state:'idle'});
});

it('빠른 Mock 완료는 생성 중 연출을 꾸미지 않고 실행 순서대로 보고한다', () => {
  const truth=update(update(start(),'agent_completed'),'agent_completed','jwauijeong');
  let visual=advanceVisual(EMPTY_VISUAL,truth,0);
  expect(visual.actor).toBe('yeonguijeong');
  const runningSecond=update(truth,'agent_generating','jwauijeong');
  expect(actorPose(1,'jwauijeong',runningSecond,visual,false).state).toBe('work');
  visual=advanceVisual(visual,truth,600);
  expect(visual.phase).toBe('report');
  visual=advanceVisual(visual,truth,700);
  visual=advanceVisual(visual,truth,600);
  visual=advanceVisual(visual,truth,0);
  expect(visual.actor).toBe('jwauijeong');
});

it('한도 이벤트만 해당 신하를 퇴청시키고 일반 오류·연결 끊김을 구분한다', () => {
  let truth=update(start(),'agent_failed','jwauijeong',true);
  expect(truth.agents.jwauijeong).toBe('departed');
  expect(truth.agents.yeonguijeong).toBe('waiting');
  expect(actorPose(1,'jwauijeong',truth,EMPTY_VISUAL,false)).toMatchObject({state:'rest',x:144});
  truth=update(start(),'agent_failed','jwauijeong');
  expect(truth.agents.jwauijeong).toBe('error');
  truth=update(start(),'agent_generating');
  truth=courtProgressReducer(truth,{type:'stream_disconnected',request_id:id});
  expect(truth.agents.yeonguijeong).toBe('unknown');
  expect(truth.agents.jwauijeong).toBe('waiting');
  expect(courtProgressReducer(truth,{type:'agent_completed',request_id:'stale',office_id:'yeonguijeong'})).toBe(truth);
});

it('모든 캐릭터가 대기·걷기·업무·보고·휴식 프레임을 갖고 재생 시간을 따른다', () => {
  for (const actor of COURT_CHARACTERS) {
    for (const state of ['idle','walk','work','report','rest'] as const) expect(actor.animations[state].length).toBeGreaterThan(0);
    expect(spriteFrameAt(actor,'walk',0).frame).not.toBe(spriteFrameAt(actor,'walk',160).frame);
  }
});

it('시스템 모션 감소에서는 이동·프레임 반복 없이 실제 생성 상태를 표시한다', () => {
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches:true,addEventListener:vi.fn(),removeEventListener:vi.fn() })));
  const raf=vi.fn(); vi.stubGlobal('requestAnimationFrame',raf);
  const progress=update(start(),'agent_generating');
  const {container}=render(<PalaceScene progress={progress} order={progress.order}/>);
  const actor=container.querySelector('[data-office="yeonguijeong"]')!;
  expect(actor).toHaveAttribute('data-position','180,265');
  expect(actor.querySelector('[data-animation]')).toHaveAttribute('data-animation','work');
  expect(raf).not.toHaveBeenCalled();
  expect(container.querySelector('.motion-setting')).toBeNull();
});

it('POST 한 번으로 조각난 SSE와 최종 답변을 받고 재연결하지 않는다', async () => {
  const fetch=vi.fn().mockResolvedValue(streamResponse(encoded(events),true));
  vi.stubGlobal('fetch',fetch);
  const observe=vi.fn();
  const result=await runCourtStream('/room',{request_id:id},observe,{credentials:'omit',signal:new AbortController().signal});
  expect(result.version).toBe(1);
  expect(observe.mock.calls.map(([event]) => event.type)).toEqual(events.map((event) => event.type));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toBe('/api/room/meetings/stream');
  expect(fetch.mock.calls[0][1]).toMatchObject({method:'POST',credentials:'omit',redirect:'error'});
});

it('SSE가 완료 없이 끊기면 완료나 퇴청을 만들지 않고 재호출하지 않는다', async () => {
  const fetch=vi.fn().mockResolvedValue(streamResponse(encoded(events.slice(0,3))));
  vi.stubGlobal('fetch',fetch);
  const observe=vi.fn();
  await expect(runCourtStream('/room',{request_id:id},observe,{credentials:'omit',signal:new AbortController().signal}))
    .rejects.toMatchObject({code:'meeting_stream_interrupted'});
  expect(observe.mock.calls.at(-1)![0].type).toBe('stream_disconnected');
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('서버 실패는 안전한 오류로 전달하고 중복 이벤트·다른 실행 ID를 거부한다', async () => {
  for (const text of [
    encoded([{type:'meeting_failed',status:504,error:{code:'provider_timeout',message:'시간 초과'}}]),
    encoded(events,'other-request'),
    encoded(events.slice(0,2)) + encoded(events.slice(2)),
  ]) {
    const fetch=vi.fn().mockResolvedValue(streamResponse(text)); vi.stubGlobal('fetch',fetch);
    await expect(runCourtStream('/room',{request_id:id},vi.fn(),{credentials:'same-origin',signal:new AbortController().signal})).rejects.toBeDefined();
    expect(fetch).toHaveBeenCalledTimes(1);
  }
});
