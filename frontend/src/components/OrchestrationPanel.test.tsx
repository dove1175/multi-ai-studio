import {render,screen,waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach,expect,it,vi} from 'vitest';
import {OrchestrationPanel} from './OrchestrationPanel';
import {useOrchestration,type Workflow} from '../hooks/useOrchestration';
import {COURT_CHARACTERS} from '../art/courtSprites';
import type {Court} from '../hooks/useCourtRoom';
import {message,ROOM_ID} from '../test/fixtures';
const court:Court={version:1,auto_summary:false,execution_order:['yeonguijeong','gongjo'],appointments:COURT_CHARACTERS.filter(c=>c.id!=='king').map(c=>({office_id:c.id,provider_id:'mock',model_name:'mock-v1',system_prompt:c.duty}))};
const events=vi.fn(),saved=vi.fn().mockResolvedValue(undefined);
const chatgpt={accountId:null,models:[],ready:false};
let state:Workflow|null=null,fail=false,dependent=false;
let calls:{path:string;body:Record<string,unknown>|null}[]=[];
function Harness(){const flow=useOrchestration(ROOM_ID,chatgpt,events,saved);return <OrchestrationPanel flow={flow} court={court} disabled={false} dirty={false}/>;}
function output(stage:string){return message({message_id:stage,office_name:stage==='reports_review'?'공조판서':'영의정',agent_id:stage==='reports_review'?'gongjo':'yeonguijeong',content:'## 실제 보고\n\n- 배정된 역할\n\n```text\ngongjo는 코드 예시\n```'});}
beforeEach(()=>{
 state=null;fail=false;dependent=false;calls=[];events.mockClear();saved.mockClear();
 vi.stubGlobal('fetch',vi.fn(async(path:string,options:RequestInit={})=>{
  const body=options.body?JSON.parse(options.body as string):null;calls.push({path,body});
  if(!body)return new Response(JSON.stringify({items:state?[state]:[]}));
  if(path.endsWith('/plan')){state={...state!,version:state!.version+1,tasks:Object.fromEntries(body.tasks.map((t:{office_id:string;task:string})=>[t.office_id,t.task])),plan_issues:[]};return new Response(JSON.stringify(state));}
  if(path.endsWith('/reject')){state={...state!,version:state!.version+1,stage:'rejected',rejection_reason:body.reason};return new Response(JSON.stringify(state));}
  if(path.endsWith('/decision')){state={...state!,stage:'decided',version:state!.version+1,king_decision:body.decision};return new Response(JSON.stringify(state));}
  const stage=path.endsWith('/start/stream')?(body.mode==='single'?'single_review':'plan_review'):path.endsWith('/workers/stream')?'reports_review':'final_review';
  const office=stage==='reports_review'?'gongjo':'yeonguijeong';
  const payload=fail?{type:'meeting_failed',error:{code:'provider_timeout',message:'AI 요청 시간이 초과되었습니다.'}}:{type:'meeting_completed',workflow_id:'workflow-test',conversation_id:ROOM_ID,version:1,messages:[output(stage)],warnings:[]};
  if(!fail)state={workflow_id:'workflow-test',created_at:'2026-12-24T06:00:00Z',tasks:{gongjo:dependent?'Gemini의 답변을 검토하세요.':'원래 질문을 독립 분석하세요.'},plan_issues:dependent?[{office_id:'gongjo',code:'missing_peer_output',message:'미생성 답변에 의존합니다.'}]:[],version:(state?.version||0)+1,mode:body.mode||state?.mode||'supervisor',stage,question:body.prompt||state!.question,workers:['gongjo'],appointments:Object.fromEntries(court.appointments.map(a=>[a.office_id,a])),reports:{...state?.reports,[stage]:[output(stage)]},expected_generation_calls:body.mode==='single'?1:3,measurement:{observed_calls:(state?.measurement.observed_calls||0)+1,generation_ms:5,prompt_tokens:null,completion_tokens:null,missing_usage_calls:1},attempts:[]};
  const sequence=[{type:'meeting_started',execution_order:[office]},{type:'agent_started',office_id:office,limit_exceeded:false},{type:'agent_generating',office_id:office,limit_exceeded:false},...(fail?[]:[{type:'agent_completed',office_id:office,limit_exceeded:false}]),payload];
  return new Response(sequence.map((e,i)=>'event: '+e.type+'\ndata: '+JSON.stringify({...e,request_id:body.request_id,sequence:i+1})+'\n\n').join(''),{headers:{'Content-Type':'text/event-stream'}});
 }));
});
it('계층형 각 단계는 왕의 명시적 승인 후에만 실행되고 최종 결정은 추가 생성하지 않는다',async()=>{
 const user=userEvent.setup();render(<Harness/>);
 await waitFor(()=>expect(calls.length).toBe(1));expect(calls[0].body).toBeNull();
 await user.selectOptions(screen.getByLabelText('검증 방식'),'supervisor');await user.type(screen.getByLabelText('검증 질문'),'장애를 분석해 주세요');
 await user.click(screen.getByRole('button',{name:'새 검증 시작'}));
 const workers=await screen.findByRole('button',{name:'배정 승인 · 신하 실행'});expect(workers).toBeDisabled();
 expect(calls.filter(c=>c.body)).toHaveLength(1);
 await user.click(screen.getByRole('checkbox'));await user.click(workers);
 const final=await screen.findByRole('button',{name:'실제 보고 승인 · 최종 종합'});expect(final).toBeDisabled();
 await user.click(screen.getByRole('checkbox'));await user.click(final);
 await screen.findByRole('button',{name:'결정 저장 · AI 호출 없음'});
 expect(calls.filter(c=>c.path.endsWith('/stream'))).toHaveLength(3);
 expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 expect(saved).toHaveBeenCalledTimes(3);
 await user.type(screen.getByLabelText('왕의 최종 결정'),'추가 근거 확인');await user.click(screen.getByRole('button',{name:'결정 저장 · AI 호출 없음'}));
 await waitFor(()=>expect(state?.stage).toBe('decided'));
 expect(calls.filter(c=>c.path.endsWith('/stream'))).toHaveLength(3);
 expect(events.mock.calls.some(([e])=>e.type==='agent_generating'&&e.office_id==='gongjo')).toBe(true);
 expect(screen.getAllByRole('heading',{name:'실제 보고'})).toHaveLength(3);
 expect(screen.getAllByText('gongjo는 코드 예시')[0].tagName).toBe('CODE');
});
it('단일 실행과 저장 결과 재열기는 자동 AI 호출이 없다',async()=>{
 const user=userEvent.setup();const view=render(<Harness/>);
 await user.type(screen.getByLabelText('검증 질문'),'공조 역할 확인');await user.click(screen.getByRole('button',{name:'새 검증 시작'}));
 await screen.findByRole('button',{name:'결정 저장 · AI 호출 없음'});
 expect(calls.find(c=>c.body)?.body).toMatchObject({mode:'single',single_office:'gongjo'});
 expect(screen.getByText(/입력 토큰 미제공/)).toBeInTheDocument();
 view.unmount();render(<Harness/>);await screen.findByRole('button',{name:'결정 저장 · AI 호출 없음'});
 expect(calls.filter(c=>c.path.endsWith('/stream'))).toHaveLength(1);
});
it('실패한 SSE는 읽기 조회만 수행하고 자동 재시도하지 않는다',async()=>{
 fail=true;const user=userEvent.setup();render(<Harness/>);
 await user.type(screen.getByLabelText('검증 질문'),'실패 검증');await user.click(screen.getByRole('button',{name:'새 검증 시작'}));
 expect(await screen.findByRole('alert')).toHaveTextContent('자동 재시도하지 않습니다');
 await waitFor(()=>expect(screen.getByRole('button',{name:'새 검증 시작'})).toBeEnabled());
 expect(calls.filter(c=>c.body)).toHaveLength(1);expect(calls.filter(c=>!c.body).length).toBeGreaterThanOrEqual(2);
});


it('의존 배정은 승인해도 차단되고 사람 수정 저장 후 다시 승인한다',async()=>{
 dependent=true;const user=userEvent.setup();render(<Harness/>);
 await user.selectOptions(screen.getByLabelText('검증 방식'),'supervisor');await user.type(screen.getByLabelText('검증 질문'),'배포 검증');await user.click(screen.getByRole('button',{name:'새 검증 시작'}));
 expect(await screen.findByRole('alert')).toHaveTextContent('실행이 차단되었습니다');
 await user.click(screen.getByRole('checkbox'));expect(screen.getByRole('button',{name:'배정 승인 · 신하 실행'})).toBeDisabled();
 const task=screen.getByLabelText('공조판서 배정 업무');await user.clear(task);await user.type(task,'원래 질문의 인프라 위험을 독립 분석');
 expect(screen.getByRole('button',{name:'배정 승인 · 신하 실행'})).toBeDisabled();
 await user.click(screen.getByRole('button',{name:'배정 수정 저장 · AI 호출 없음'}));
 await waitFor(()=>expect(screen.queryByRole('alert')).not.toBeInTheDocument());
 expect(screen.getByRole('checkbox')).not.toBeChecked();expect(calls.filter(c=>c.path.endsWith('/stream'))).toHaveLength(1);
 expect(saved).toHaveBeenCalledTimes(1);expect(screen.getByRole('button',{name:'배정 승인 · 신하 실행'})).toBeDisabled();
});
it('배정 반려는 사유를 남기고 작업자를 실행하지 않는다',async()=>{
 dependent=true;const user=userEvent.setup();render(<Harness/>);
 await user.selectOptions(screen.getByLabelText('검증 방식'),'supervisor');await user.type(screen.getByLabelText('검증 질문'),'배포 검증');await user.click(screen.getByRole('button',{name:'새 검증 시작'}));
 await screen.findByRole('button',{name:'배정 반려 · AI 호출 없음'});
 await user.type(screen.getByLabelText('반려 사유'),'선행 답변 미제공');await user.click(screen.getByRole('button',{name:'배정 반려 · AI 호출 없음'}));
 await screen.findByText(/배정이 반려되었습니다/);
 expect(screen.queryByRole('button',{name:'배정 승인 · 신하 실행'})).not.toBeInTheDocument();expect(calls.filter(c=>c.path.endsWith('/stream'))).toHaveLength(1);
});

it('잘못된 목록 응답은 안전한 오류로 표시하며 기존 회의 화면 데이터를 훼손하지 않는다',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({wrong:'shape'}))));
 render(<Harness/>);expect(await screen.findByRole('alert')).toHaveTextContent('목록 형식');expect(screen.getByRole('button',{name:'새 검증 시작'})).toBeInTheDocument();
});
