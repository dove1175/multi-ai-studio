import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import App from './App';
import { PREVIEW_COURT, type Court } from './hooks/useCourtRoom';
import { account, ACCOUNT_ID, catalog, connected, disconnected } from './test/chatgptFixtures';
import { message, ROOM_ID } from './test/fixtures';
import type { ChatGPTConnection } from './types';

// The real connection panel is used: only HTTP is replaced.
vi.mock('./components/PalaceInterior',()=>({PalaceInterior:()=> <svg aria-label="근정전 픽셀 아트" role="img"/>}));
let stored:Court, connection:ChatGPTConnection, models:()=>Promise<Response>, calls:{url:string;method:string;body:any}[];
const json=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
const count=(part:string)=>calls.filter((call)=>call.url.includes(part)).length;

beforeEach(()=>{
  stored={...structuredClone(PREVIEW_COURT),version:1,execution_order:['yeonguijeong']};
  connection=connected;models=async()=>json(catalog);calls=[];
  history.replaceState(null,'','/?conversation='+ROOM_ID);
  vi.stubGlobal('matchMedia',vi.fn(()=>({matches:true,addEventListener:vi.fn(),removeEventListener:vi.fn()})));
  vi.stubGlobal('fetch',vi.fn(async(url:string,options:RequestInit={})=>{
    const method=options.method||'GET',body=options.body?JSON.parse(options.body as string):null;
    calls.push({url,method,body});
    if(url.endsWith('/health')) return json({status:'ok',storage:'postgres'});
    if(url.endsWith('/chatgpt/status')) return json(connection);
    if(url.includes('/chatgpt/models')) return models();
    if(url.includes('/court/usage')) return json({offices:[],groups:[],timezone:'UTC'});
    if(url.endsWith('/meetings/stream')) {
      const events=[{type:'meeting_started',execution_order:['yeonguijeong']},
        {type:'meeting_completed',conversation_id:ROOM_ID,version:1,warnings:[],
          messages:[message({agent_id:'yeonguijeong',provider_id:'chatgpt',model_name:'test-plan-a'})]}];
      return new Response(events.map((event,i)=>'data: '+JSON.stringify({...event,request_id:body.request_id,sequence:i+1})+'\n\n').join(''),
        {headers:{'Content-Type':'text/event-stream'}});
    }
    if(url.endsWith('/court/plan')) return json({config_version:stored.version,ai_count:stored.execution_order.length,generation_calls:stored.execution_order.length,minimum_http_calls:2});
    if(url.endsWith('/court')) {if(method==='PUT')stored={...body,version:stored.version+1};return json(stored);}
    if(url.includes('/conversations?')) return json({items:[],limit:20,offset:0});
    return json({conversation_id:ROOM_ID,title:'',version:0,created_at:'2026-01-01T00:00:00Z',messages:[]});
  }));
});
function appointed(model='test-plan-a') {stored.appointments[0]={...stored.appointments[0],provider_id:'chatgpt',model_name:model};}
async function open() {
  const user=userEvent.setup();render(<App/>);
  await waitFor(()=>expect(screen.getByLabelText('왕의 명령')).toBeEnabled());
  await user.type(screen.getByLabelText('왕의 명령'),'구독 모델 검토');
  return user;
}
const start=()=>screen.getByRole('button',{name:'회의 시작'});
const help=()=>document.getElementById('command-help')!;

it('저장된 ChatGPT 임명은 설정 창을 열지 않고 새로고침해도 바로 실행할 수 있다',async()=>{
  appointed();
  const user=await open();
  await waitFor(()=>expect(start()).toBeEnabled());
  expect(screen.getByRole('button',{name:'영의정'})).toHaveTextContent('ChatGPT · test-plan-a');
  expect(count('/meetings')).toBe(0);
  await user.click(start());
  await waitFor(()=>expect(count('/meetings')).toBe(1));
  expect(calls.find((call)=>call.url.includes('/meetings'))!.body).toMatchObject({chatgpt_account_id:ACCOUNT_ID});
});

it('신하 설정에서 ChatGPT를 고르면 모델을 선택·저장하고 다시 열어도 복원한다',async()=>{
  const user=await open();
  expect(count('/chatgpt/')).toBe(0);
  await user.click(screen.getByRole('button',{name:'영의정'}));
  const drawer=screen.getByRole('dialog',{name:'영의정 설정'});
  await user.selectOptions(within(drawer).getByLabelText('AI Provider'),'chatgpt');
  await within(drawer).findByRole('option',{name:'테스트 구독 모델 A'});
  expect(screen.getByRole('button',{name:'영의정'})).toHaveTextContent('모델 미선택');
  expect(start()).toBeDisabled();
  expect(help()).toHaveTextContent('영의정의 AI 모델을 선택해 주세요');
  await user.selectOptions(within(drawer).getByLabelText('AI 모델'),'test-plan-a');
  expect(help()).toHaveTextContent('저장하면');
  await user.click(within(drawer).getByRole('button',{name:'임명 설정 저장'}));
  await waitFor(()=>expect(start()).toBeEnabled());
  expect(stored.appointments[0]).toMatchObject({provider_id:'chatgpt',model_name:'test-plan-a'});
  cleanup();
  await open();
  await waitFor(()=>expect(start()).toBeEnabled());
  expect(screen.getByRole('button',{name:'영의정'})).toHaveTextContent('test-plan-a');
});

it.each<[string,ChatGPTConnection,RegExp]>([
  ['미연결',disconnected,/로그인/],
  ['다른 브라우저',{...connected,active_account_id:null},/이 브라우저/],
  ['권한 없음',{...connected,accounts:[{...account,plan_usage_enabled:false}]},/구독 이용 권한/],
  ['크레딧 미확인',{...connected,accounts:[{...account,plan_only_confirmed:false}]},/크레딧 사용/],
  ['한도 도달',{...connected,accounts:[{...account,usage_blocked:true}]},/이용 한도/],
])('%s 상태는 우회하지 않고 이유를 표시한다',async(_,state,reason)=>{
  appointed();connection=state;
  await open();
  await waitFor(()=>expect(help()).toHaveTextContent(reason));
  expect(start()).toBeDisabled();
  expect(count('/chatgpt/models')).toBe(0);
  expect(calls.filter((call)=>call.method!=='GET')).toHaveLength(0);
});

it('모델 목록 오류와 사라진 모델은 재시도 없이 이유를 표시한다',async()=>{
  appointed();models=async()=>json({error:{code:'chatgpt_response_error',message:'목록 오류'}},502);
  await open();
  await waitFor(()=>expect(help()).toHaveTextContent('목록 오류'));
  expect(start()).toBeDisabled();expect(count('/chatgpt/models')).toBe(1);
  cleanup();calls=[];appointed('test-retired');models=async()=>json(catalog);
  await open();
  await waitFor(()=>expect(help()).toHaveTextContent('test-retired'));
  expect(start()).toBeDisabled();expect(count('/chatgpt/models')).toBe(1);
});

it('모델 조회가 끝나기 전에 설정 창을 닫아도 연결 상태를 이어받는다',async()=>{
  const user=await open();
  models=()=>new Promise(()=>undefined);
  await user.click(screen.getByRole('button',{name:'설정'}));
  await waitFor(()=>expect(count('/chatgpt/models')).toBe(1));
  models=async()=>json(catalog);
  await user.keyboard('{Escape}');
  await user.click(screen.getByRole('button',{name:'영의정'}));
  await user.selectOptions(screen.getByLabelText('AI Provider'),'chatgpt');
  expect(await screen.findByRole('option',{name:'테스트 구독 모델 A'})).toBeInTheDocument();
});
