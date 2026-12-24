import {render,screen,within} from '@testing-library/react';
import {expect,it} from 'vitest';
import {meetingGroups,MeetingHistory} from './MeetingHistory';
import {MessageCard} from './MessageCard';
import {message} from '../test/fixtures';
it('회의 묶음은 생성 시간 DESC이고 내부 질문과 답변은 기존 ASC 순서다',()=>{
 const records=[message({message_id:'q1',role:'user',content:'이전 질문',created_at:'2026-12-24T06:00:00Z'}),message({message_id:'a1',content:'이전 답변',created_at:'2026-12-24T06:00:01Z'}),message({message_id:'q2',role:'user',content:'최신 질문',created_at:'2026-12-24T07:00:00Z'}),message({message_id:'a2',content:'최신 답변',created_at:'2026-12-24T07:00:01Z'})];
 const before=JSON.stringify(records);expect(meetingGroups(records).map(g=>g.id)).toEqual(['q2','q1']);expect(JSON.stringify(records)).toBe(before);
 const view=render(<MeetingHistory messages={records}/>);
 let groups=screen.getAllByRole('region');expect(groups[0]).toHaveAccessibleName('회의 2');expect(within(groups[0]).getAllByRole('article').map(e=>e.textContent)).toEqual([expect.stringContaining('최신 질문'),expect.stringContaining('최신 답변')]);
 view.unmount();render(<MeetingHistory messages={records}/>);groups=screen.getAllByRole('region');expect(groups[0]).toHaveAccessibleName('회의 2');
});
it('신규 회의가 저장되면 바로 위에 추가되고 기존 메시지는 변경하지 않는다',()=>{
 const q1=message({role:'user',message_id:'q1',content:'첫 질문',created_at:'2026-12-24T06:00:00Z'});
 const view=render(<MeetingHistory messages={[q1]}/>);view.rerender(<MeetingHistory messages={[q1,message({role:'user',message_id:'q2',content:'새 질문',created_at:'2026-12-24T07:00:00Z'})]}/>);
 expect(screen.getAllByRole('region')[0]).toHaveTextContent('새 질문');
});
it('미수행과 확인 필요를 완료 자기신고와 구분한다',()=>{
 const view=render(<MessageCard message={message()} executionStatus={{status:'not_performed',basis:'self_report',reason:'필수 입력 누락'}}/>);
 expect(screen.getByRole('status')).toHaveTextContent('업무 미수행');
 view.rerender(<MessageCard message={message()} executionStatus={{status:'needs_review',basis:'unstructured',reason:'상태 미제공'}}/>);expect(screen.getByRole('status')).toHaveTextContent('수행 상태 확인 필요');
 view.rerender(<MessageCard message={message()} executionStatus={{status:'completed',basis:'self_report',reason:''}}/>);expect(screen.getByRole('status')).toHaveTextContent('완료 보고 · 자기신고');
});
