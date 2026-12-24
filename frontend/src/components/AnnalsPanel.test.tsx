import {render,screen,waitFor} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {AnnalsPanel} from './AnnalsPanel';
import {ROOM_ID} from '../test/fixtures';
it('새 회의 저장 버전이 전달되면 최신 실록 목록을 읽어 즉시 갱신한다',async()=>{
 const item=(n:number)=>({annal_id:'annal-'+n,turn_version:n,question:'질문 '+n,summary:'요약',king_decision:'',minister_opinions:[],unresolved_issues:[],follow_up_tasks:[],created_at:'2026-12-24T06:00:0'+n+'Z',historian_provider:'mock',historian_model:'mock-v1',is_truncated:false});
 let records=[item(1)];const fetcher=vi.fn(async(_path:string,_init:RequestInit={})=>new Response(JSON.stringify(records)));
 vi.stubGlobal('fetch',fetcher);const view=render(<AnnalsPanel roomId={ROOM_ID} conversationVersion={1} disabled={false}/>);
 await screen.findByText('회의 1 · 질문 1');records=[item(2),item(1)];view.rerender(<AnnalsPanel roomId={ROOM_ID} conversationVersion={2} disabled={false}/>);
 await screen.findByText('회의 2 · 질문 2');expect(screen.getAllByRole('heading',{level:3})[0]).toHaveTextContent('회의 2');
 await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(2));
 for(const [path,options] of fetcher.mock.calls){expect(path).toContain('/annals');expect(options?.method||'GET').toBe('GET');expect(options?.body).toBeUndefined();}
});
