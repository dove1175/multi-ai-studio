import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import App from './App';
import { PREVIEW_COURT, effectiveOrder, type Court } from './hooks/useCourtRoom';
import { ROOM_ID, message } from './test/fixtures';

vi.mock('./components/PalaceInterior',()=>({PalaceInterior:()=> <svg aria-label="근정전 픽셀 아트" role="img"/>}));
vi.mock('./components/ChatGPTConnectionPanel',()=>({ChatGPTConnectionPanel:()=> <section aria-label="ChatGPT 계정">공식 계정 연결</section>}));
let stored:Court, messages:ReturnType<typeof message>[], calls:{url:string;method:string;body:any}[];
let meetingError=false;
let roomTitle='',roomExists=true,annals:any[]=[];
let holdMeeting=false,releaseMeeting:(()=>void)|null=null;
const room=()=>({conversation_id:ROOM_ID,title:roomTitle,version:messages.length?1:0,created_at:'2026-01-01T00:00:00Z',messages});
beforeEach(()=>{
  // Existing-room fixtures retain their saved selection.
  stored={...structuredClone(PREVIEW_COURT),execution_order:['yeonguijeong','jwauijeong']};messages=[];calls=[];meetingError=false;
  roomTitle='';roomExists=true;annals=[];
  holdMeeting=false;releaseMeeting=null;
  vi.stubGlobal('matchMedia',vi.fn(()=>({matches:true,addEventListener:vi.fn(),removeEventListener:vi.fn()})));
  vi.stubGlobal('fetch',vi.fn(async(url:string,options:RequestInit={})=>{
    const method=options.method||'GET',body=options.body?JSON.parse(options.body as string):null;
    calls.push({url,method,body});
    let data:unknown;
    if(url.endsWith('/health')) data={status:'ok',storage:'postgres'};
    else if(url.endsWith('/orchestrations')) data={items:[]};
    else if(url.endsWith('/court/usage')) data={offices:stored.appointments.map((item)=>({office_id:item.office_id,account_scope:'personal:mock:configured',block:null,recovery_check_supported:false})),groups:[],timezone:'UTC'};
    else if(url.endsWith('/usage')) data={groups:[],timezone:'UTC'};
    else if(url.includes('/providers/')) data={models:[{id:'test-school-claude'}]};
    else if(url.endsWith('/meetings/stream')) {
      if(meetingError) return new Response(JSON.stringify({error:{code:'conversation_conflict',message:'설정 충돌'}}),{status:409,headers:{'Content-Type':'application/json'}});
      const reports=stored.execution_order.map((id)=>message({agent_id:id,office_name:id==='yeonguijeong'?'영의정':'좌의정',
        message_id:'report-'+id,provider_id:'mock',model_name:'mock-v1',content:id+'의 Mock 보고'}));
      messages=[message({message_id:'question',role:'user',content:body.prompt}),...reports];
      const events=[{type:'meeting_started',execution_order:stored.execution_order},
        ...stored.execution_order.flatMap((office_id)=>['agent_started','agent_generating','agent_completed'].map((type)=>({type,office_id,limit_exceeded:false}))),
        {type:'meeting_completed',conversation_id:ROOM_ID,version:1,messages:reports,warnings:[]}];
      const blocks=events.map((event,index)=>'data: '+JSON.stringify({...event,request_id:body.request_id,sequence:index+1})+'\n\n');
      if(holdMeeting)return new Response(new ReadableStream({start(controller){
        const encoder=new TextEncoder();controller.enqueue(encoder.encode(blocks[0]));
        releaseMeeting=()=>{controller.enqueue(encoder.encode(blocks.slice(1).join('')));controller.close();};
      }}),{headers:{'Content-Type':'text/event-stream'}});
      return new Response(blocks.join(''),
        {headers:{'Content-Type':'text/event-stream'}});
    } else if(url.endsWith('/court/plan')) data={config_version:stored.version,ai_count:effectiveOrder(stored).length,
      generation_calls:effectiveOrder(stored).length,minimum_http_calls:0};
    else if(url.endsWith('/court')) {
      if(method==='PUT') stored={...body,version:stored.version+1};
      data=stored;
    } else if(url.includes('/annals')) {
      if(method==='PATCH') {annals[0]={...annals[0],king_decision:body.king_decision};data=annals[0];}
      else data=annals;
    } else if(url.includes('/conversations?')) data={items:roomExists?[{...room(),message_count:messages.length}]:[],limit:20,offset:0};
    else if(method==='PATCH') {roomTitle=body.title;data=room();}
    else if(method==='DELETE') {roomExists=false;return new Response(null,{status:204});}
    else data=room();
    return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
  }));
});
async function create(){
  const user=userEvent.setup();render(<App/>);
  await user.click(screen.getByRole('button',{name:'새 대화방 만들기'}));
  await waitFor(()=>expect(screen.getByLabelText('왕의 명령')).toBeEnabled());
  await waitFor(()=>expect(calls.some((call)=>call.url.endsWith('/court/plan'))).toBe(true));
  return user;
}

it('새 대화방은 참여가 기본 OFF이며 빈 선택도 저장할 수 있다',async()=>{
  stored.execution_order=[];
  const user=await create();
  expect(screen.getAllByRole('button',{name:/^(영의정|좌의정|우의정|이조판서|호조판서|예조판서|병조판서|형조판서|공조판서|사관)$/})).toHaveLength(10);
  expect(document.querySelectorAll('[data-presence="outside"]')).toHaveLength(10);
  await user.click(screen.getByRole('button',{name:'영의정'}));
  const drawer=screen.getByRole('dialog',{name:'영의정 설정'});
  expect(within(drawer).getByLabelText('이번 회의 참여')).not.toBeChecked();
  await user.type(screen.getByLabelText('왕의 명령'),'직접 선택 전 호출 금지');
  expect(screen.getByRole('button',{name:'회의 시작'})).toBeDisabled();
  await user.click(within(drawer).getByLabelText('이번 회의 참여'));
  await user.click(within(drawer).getByLabelText('이번 회의 참여'));
  await user.click(within(drawer).getByRole('button',{name:'임명 설정 저장'}));
  await waitFor(()=>expect(stored.version).toBe(1));
  expect(stored.execution_order).toEqual([]);
  expect(calls.some((call)=>call.url.includes('/meetings'))).toBe(false);
});

it('사용량 메뉴는 저장된 집계만 읽고 AI를 호출하지 않는다',async()=>{
  const user=await create();
  await user.click(screen.getByRole('button',{name:'사용량 관리'}));
  const drawer=screen.getByRole('dialog',{name:'사용량 관리'});
  expect(await within(drawer).findByText('기록된 실제 AI 호출이 없습니다.')).toBeInTheDocument();
  await user.selectOptions(within(drawer).getByLabelText('집계 기간'),'weekly');
  await user.click(within(drawer).getByRole('button',{name:'사용량 새로고침'}));
  expect(calls.some((call)=>call.url.includes('/meetings')||call.url.includes('/providers/'))).toBe(false);
});

it('실행 중 저장한 참여 변경은 현재 화면과 실행 목록을 바꾸지 않는다',async()=>{
  const user=await create();holdMeeting=true;
  await user.type(screen.getByLabelText('왕의 명령'),'스냅샷 회의');
  await user.click(screen.getByRole('button',{name:'회의 시작'}));
  await waitFor(()=>expect(releaseMeeting).not.toBeNull());
  await user.click(screen.getByRole('button',{name:'공조판서'}));
  const drawer=screen.getByRole('dialog',{name:'공조판서 설정'});
  await user.click(within(drawer).getByLabelText('이번 회의 참여'));
  await user.selectOptions(within(drawer).getByLabelText('AI Provider'),'timely_claude');
  await user.click(within(drawer).getByRole('button',{name:'학교 모델 목록 조회'}));
  await within(drawer).findByRole('option',{name:'test-school-claude'});
  await user.selectOptions(within(drawer).getByLabelText('AI 모델'),'test-school-claude');
  await user.click(within(drawer).getByRole('button',{name:'임명 설정 저장'}));
  await waitFor(()=>expect(stored.execution_order).toEqual(['yeonguijeong','jwauijeong','gongjo']));
  expect(screen.getByRole('button',{name:'공조판서'})).toHaveAttribute('data-presence','outside');
  expect(screen.getByRole('button',{name:'공조판서'})).toHaveTextContent('Mock');
  releaseMeeting!();
  await waitFor(()=>expect(screen.getByRole('button',{name:'공조판서'})).toHaveAttribute('data-presence','inside'));
  expect(screen.getByRole('button',{name:'공조판서'})).toHaveTextContent('Claude');
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(1);
});

it('궁궐이 기본 화면이고 긴 관직·계정 설정을 자동으로 열거나 AI를 호출하지 않는다',async()=>{
  render(<App/>);
  expect(screen.getByRole('heading',{name:/조선 AI 조정/})).toBeInTheDocument();
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('AI Provider')).not.toBeInTheDocument();
  await waitFor(()=>expect(screen.getByText('서버 연결됨')).toBeInTheDocument());
  expect(calls.every((call)=>call.method==='GET'&&!call.url.includes('/providers/')&&!call.url.includes('/chatgpt/'))).toBe(true);
});

it('신하를 클릭해야 한 명의 설정을 열고 닫으면 궁궐 화면으로 돌아온다',async()=>{
  const user=await create();
  await user.click(screen.getByRole('button',{name:'영의정'}));
  const drawer=screen.getByRole('dialog',{name:'영의정 설정'});
  expect(within(drawer).getByLabelText('AI Provider')).toHaveValue('mock');
  expect(screen.getAllByLabelText('AI Provider')).toHaveLength(1);
  await user.click(within(drawer).getByRole('button',{name:'영의정 설정 닫기'}));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(screen.getByRole('button',{name:'영의정'})).toHaveFocus();
});

it('학교 Provider와 모델은 명시적으로 조회하고 저장된 역할과 이름표를 갱신한다',async()=>{
  const user=await create();
  await user.click(screen.getByRole('button',{name:'영의정'}));
  const drawer=screen.getByRole('dialog',{name:'영의정 설정'});
  await user.selectOptions(within(drawer).getByLabelText('AI Provider'),'timely_claude');
  expect(calls.some((call)=>call.url.includes('/providers/'))).toBe(false);
  await user.click(within(drawer).getByRole('button',{name:'학교 모델 목록 조회'}));
  await user.selectOptions(within(drawer).getByLabelText('AI 모델'),'test-school-claude');
  const prompt=within(drawer).getByLabelText('역할 프롬프트');
  await user.clear(prompt);await user.type(prompt,'검토 및 분석');
  await user.click(within(drawer).getByRole('button',{name:'임명 설정 저장'}));
  await waitFor(()=>expect(stored.version).toBe(1));
  expect(stored.appointments[0]).toMatchObject({provider_id:'timely_claude',model_name:'test-school-claude',system_prompt:'검토 및 분석'});
  expect(screen.getByRole('button',{name:'영의정'})).toHaveTextContent('Claude · test-school-claude학교');
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(0);
});

it('참여와 실행 순서를 편집하고 저장 전에는 회의 실행을 막는다',async()=>{
  const user=await create();
  await user.click(screen.getByRole('button',{name:'공조판서'}));
  const drawer=screen.getByRole('dialog',{name:'공조판서 설정'});
  await user.click(within(drawer).getByLabelText('이번 회의 참여'));
  await user.click(within(drawer).getByRole('button',{name:'공조판서 앞으로'}));
  await user.type(screen.getByLabelText('왕의 명령'),'계획 검토');
  expect(screen.getByRole('button',{name:'회의 시작'})).toBeDisabled();
  await user.click(within(drawer).getByRole('button',{name:'임명 설정 저장'}));
  await waitFor(()=>expect(screen.getByRole('button',{name:'회의 시작'})).toBeEnabled());
  expect(stored.execution_order).toEqual(['yeonguijeong','gongjo','jwauijeong']);
});

it('회의를 한 번만 실행하고 보고와 기록을 별도 패널에서 복원한다',async()=>{
  const user=await create();
  await user.type(screen.getByLabelText('왕의 명령'),'Mock 정무 회의');
  await user.dblClick(screen.getByRole('button',{name:'회의 시작'}));
  await waitFor(()=>expect(screen.getByText(/신하 2명의 보고/)).toBeInTheDocument());
  expect(calls.filter((call)=>call.url.endsWith('/meetings/stream'))).toHaveLength(1);
  expect(screen.queryByText('yeonguijeong의 Mock 보고')).not.toBeInTheDocument();
  await user.click(screen.getByRole('button',{name:'회의록'}));
  const history=screen.getByRole('dialog',{name:'회의록'});
  expect(within(history).getByText('Mock 정무 회의')).toBeInTheDocument();
  expect(within(history).getByText('yeonguijeong의 Mock 보고')).toBeInTheDocument();
  await user.click(within(history).getByRole('button',{name:'기록 새로고침'}));
  await waitFor(()=>expect(within(history).getByText('jwauijeong의 Mock 보고')).toBeInTheDocument());
});

it('기존 대화방 선택 시 대화와 관직 임명을 함께 복원한다',async()=>{
  stored.appointments[0].provider_id='groq';stored.appointments[0].model_name='openai/gpt-oss-120b';
  const user=userEvent.setup();render(<App/>);
  await user.click(screen.getByRole('button',{name:'대화방'}));
  await user.click(await screen.findByRole('button',{name:/^대화 11111111.*개의 기록/}));
  await waitFor(()=>expect(screen.getByRole('button',{name:'영의정'})).toHaveTextContent('GPT-OSS · openai/gpt-oss-120b개인'));
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(0);
});

it('오류 시 명령을 유지하며 자동 재시도나 임의 Provider 전환을 하지 않는다',async()=>{
  const user=await create();meetingError=true;
  await user.type(screen.getByLabelText('왕의 명령'),'오류 검증');
  await user.click(screen.getByRole('button',{name:'회의 시작'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('설정 충돌');
  expect(screen.getByLabelText('왕의 명령')).toHaveValue('오류 검증');
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(1);
});

it('설정은 메뉴를 열 때만 표시하고 Escape로 닫을 수 있다',async()=>{
  const user=userEvent.setup();render(<App/>);
  expect(screen.queryByLabelText('ChatGPT 계정')).not.toBeInTheDocument();
  await user.click(screen.getByRole('button',{name:'설정'}));
  expect(screen.getByLabelText('ChatGPT 계정')).toBeInTheDocument();
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

it('대화 이름 변경을 즉시 반영하고 삭제는 취소 또는 확인을 요구한다',async()=>{
  const user=await create();
  await user.click(screen.getByRole('button',{name:'대화방'}));
  await user.click(screen.getByRole('button',{name:/메뉴$/}));
  await user.click(screen.getByRole('button',{name:'이름 변경'}));
  await user.type(screen.getByLabelText('대화방 이름'),'정무 회의');
  await user.click(screen.getByRole('button',{name:'이름 저장'}));
  await waitFor(()=>expect(roomTitle).toBe('정무 회의'));
  expect(screen.getByRole('button',{name:/^정무 회의.*개의 기록/})).toBeInTheDocument();
  expect(document.querySelector('.current-room')).toHaveTextContent('정무 회의');
  await user.click(screen.getByRole('button',{name:'정무 회의 메뉴'}));
  await user.click(screen.getByRole('button',{name:'삭제'}));
  expect(screen.getByRole('alertdialog',{name:'대화방 삭제 확인'})).toBeInTheDocument();
  expect(calls.filter((call)=>call.method==='DELETE')).toHaveLength(0);
  await user.click(screen.getByRole('button',{name:'취소'}));
  expect(calls.filter((call)=>call.method==='DELETE')).toHaveLength(0);
  await user.click(screen.getByRole('button',{name:'정무 회의 메뉴'}));
  await user.click(screen.getByRole('button',{name:'삭제'}));
  await user.click(screen.getByRole('button',{name:'삭제 확인'}));
  await waitFor(()=>expect(screen.queryByRole('button',{name:'정무 회의 메뉴'})).not.toBeInTheDocument());
  expect(screen.getByLabelText('왕의 명령')).toBeDisabled();
  expect(location.search).not.toContain(ROOM_ID);
  expect(calls.filter((call)=>call.method==='DELETE')).toHaveLength(1);
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(0);
});

it('사관 자동 요약은 기본 OFF이며 저장 후에만 예상 호출을 한 번 늘린다',async()=>{
  const user=await create();
  await user.click(screen.getByRole('button',{name:'사관'}));
  const automatic=screen.getByLabelText('회의 종료 시 자동 요약');
  expect(automatic).not.toBeChecked();
  await user.click(automatic);
  await user.type(screen.getByLabelText('왕의 명령'),'요약 검증');
  expect(screen.getByRole('button',{name:'회의 시작'})).toBeDisabled();
  await user.click(screen.getByRole('button',{name:'임명 설정 저장'}));
  await waitFor(()=>expect(stored.auto_summary).toBe(true));
  await waitFor(()=>expect(screen.getByText(/예상 생성 3회/)).toBeInTheDocument());
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(0);
});

it('실록을 대화방별 조회하고 왕의 결정을 AI 호출 없이 저장한다',async()=>{
  annals=[{annal_id:'annal-test',turn_version:1,question:'예산 검토',summary:'합의와 쟁점 요약',king_decision:'',
    minister_opinions:[{office_id:'hojo',office_name:'호조판서',opinion:'지출을 검토합니다.'}],
    unresolved_issues:['추가 예산'],follow_up_tasks:['자료 확인'],created_at:'2026-01-01T00:00:00Z',
    historian_provider:'mock',historian_model:'mock-v1',is_truncated:false}];
  const user=await create();
  await user.click(screen.getByRole('button',{name:'실록'}));
  expect(await screen.findByText('합의와 쟁점 요약')).toBeInTheDocument();
  expect(screen.getByText('추가 예산')).toBeInTheDocument();
  expect(screen.getByLabelText('왕의 최종 결정')).toHaveValue('');
  await user.type(screen.getByLabelText('왕의 최종 결정'),'검토 후 승인');
  await user.click(screen.getByRole('button',{name:'결정 저장'}));
  await waitFor(()=>expect(annals[0].king_decision).toBe('검토 후 승인'));
  await user.click(screen.getByRole('button',{name:'실록 닫기'}));
  await user.click(screen.getByRole('button',{name:'실록'}));
  expect(await screen.findByLabelText('왕의 최종 결정')).toHaveValue('검토 후 승인');
  expect(calls.some((call)=>call.url===`/api/conversations/${ROOM_ID}/annals`)).toBe(true);
  expect(calls.filter((call)=>call.url.includes('/meetings'))).toHaveLength(0);
});

it('모션 줄이기는 궁궐이 아닌 설정 패널에만 표시된다',async()=>{
  const user=userEvent.setup();render(<App/>);
  expect(screen.queryByRole('checkbox',{name:/모션 줄이기/})).not.toBeInTheDocument();
  await user.click(screen.getByRole('button',{name:'설정'}));
  expect(within(screen.getByRole('dialog',{name:'설정'})).getByRole('checkbox',{name:/모션 줄이기/})).toBeChecked();
});
it('사관 미참여와 자동 요약 OFF에서도 신하 보고를 기록하고 복원한다',async()=>{
  const user=await create();
  expect(stored.execution_order).not.toContain('sagwan');
  expect(stored.auto_summary).toBeFalsy();
  await user.type(screen.getByLabelText('왕의 명령'),'사관 없이 Mock 검토');
  await user.click(screen.getByRole('button',{name:'회의 시작'}));
  await waitFor(()=>expect(screen.getByText(/신하 2명의 보고/)).toBeInTheDocument());
  await user.click(screen.getByRole('button',{name:'회의록'}));
  const history=screen.getByRole('dialog',{name:'회의록'});
  expect(within(history).getByText('yeonguijeong의 Mock 보고')).toBeInTheDocument();
  expect(within(history).getByText('jwauijeong의 Mock 보고')).toBeInTheDocument();
  await user.click(within(history).getByRole('button',{name:'기록 새로고침'}));
  await waitFor(()=>expect(within(history).getByText('jwauijeong의 Mock 보고')).toBeInTheDocument());
  expect(calls.filter(c=>c.url.endsWith('/meetings/stream'))).toHaveLength(1);
});
