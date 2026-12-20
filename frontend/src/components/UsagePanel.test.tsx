import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { UsageNumbers, UsagePanel } from './UsagePanel';
import type { UsageTotals } from '../hooks/useCourtRoom';

const totals:UsageTotals={calls:2,prompt_tokens:10,completion_tokens:5,reasoning_tokens:0,
  unknown_calls:1,unknown_prompt_tokens:0,unknown_completion_tokens:0,unknown_reasoning_tokens:1};
it('반환되지 않은 토큰을 0으로 단정하지 않는다',()=>{
  render(<UsageNumbers value={totals}/>);
  expect(screen.getByText(/추론 0 \+ 확인 불가/)).toBeInTheDocument();
});
it('개인과 학교 AI의 관측 집계 및 일간·주간·누적을 구분한다',async()=>{
  const fetch=vi.fn(async()=>new Response(JSON.stringify({groups:[
    {office_id:'ijo',provider_id:'gemini',model_name:'personal-model',account_scope:'personal:gemini:configured',daily:totals,weekly:{...totals,calls:4},cumulative:{...totals,calls:10}},
    {office_id:'hojo',provider_id:'timely_gemini',model_name:'school-model',account_scope:'school:timely',daily:totals,weekly:totals,cumulative:totals},
  ]}),{headers:{'Content-Type':'application/json'}}));
  vi.stubGlobal('fetch',fetch);
  try{
    render(<UsagePanel/>);
    expect(await screen.findByText(/개인 계정 · personal-model/)).toBeInTheDocument();
    expect(screen.getByText(/학교 계정 · school-model/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('집계 기간'),{target:{value:'weekly'}});
    expect(screen.getByText(/호출 4회/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('집계 기간'),{target:{value:'cumulative'}});
    expect(screen.getByText(/호출 10회/)).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(1);
  }finally{vi.unstubAllGlobals();}
});
