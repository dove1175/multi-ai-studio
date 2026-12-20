import { useEffect, useRef, useState } from 'react';
import { describeError, isAborted, request } from '../api';
import { runCourtStream, type MeetingEvent } from '../courtProgress';
import { COURT_CHARACTERS } from '../art/courtSprites';
import type { ChatGPTCapabilities, Provider } from '../types';

export interface Appointment { office_id:string; provider_id:Provider; model_name:string; system_prompt:string }
export interface Court { version:number; appointments:Appointment[]; execution_order:string[]; auto_summary?:boolean }
export function effectiveOrder(court:Court) {
  return [...court.execution_order.filter((id)=>id!=='sagwan'),
    ...(court.auto_summary||court.execution_order.includes('sagwan')?['sagwan']:[])];
}
interface Plan { config_version:number; ai_count:number; generation_calls:number; minimum_http_calls:number }
export const FIXED_MODELS: Partial<Record<Provider,string>> = {
  mock:'mock-v1', gemini:'gemini-3.1-flash-lite', groq:'openai/gpt-oss-120b',
};
export const PROVIDER_IDENTITY: Record<Provider,{name:string; account:string}> = {
  mock:{name:'Mock',account:'연습 모델'}, chatgpt:{name:'ChatGPT',account:'개인 구독'},
  gemini:{name:'Gemini',account:'개인 API'}, groq:{name:'GPT-OSS',account:'개인 API'},
  timely:{name:'GPT',account:'학교 계정'}, timely_claude:{name:'Claude',account:'학교 계정'},
  timely_gemini:{name:'Gemini',account:'학교 계정'}, timely_solar:{name:'Solar',account:'학교 계정'},
};
export const PREVIEW_COURT: Court = {
  version:0, execution_order:['yeonguijeong','jwauijeong'],
  appointments:COURT_CHARACTERS.filter((actor) => actor.id !== 'king').map((actor) => ({
    office_id:actor.id,provider_id:'mock',model_name:'mock-v1',
    system_prompt:'당신은 ' + actor.name + '입니다. ' + actor.duty + '을 담당하고 왕의 판단을 돕습니다.',
  })),
};

export function useCourtRoom(roomId: string | undefined, chatgpt: ChatGPTCapabilities,
  onEvent: (event:MeetingEvent)=>void) {
  const [court,setCourt] = useState<Court|null>(null);
  const [plan,setPlan] = useState<Plan|null>(null);
  const [loading,setLoading] = useState(false);
  const [working,setWorking] = useState(false);
  const [dirty,setDirty] = useState(false);
  const [error,setError] = useState<string|null>(null);
  const [catalogs,setCatalogs] = useState<Partial<Record<Provider,string[]>>>({});
  const [catalogLoading,setCatalogLoading] = useState<Provider|null>(null);
  const lock = useRef(false), stream = useRef<AbortController|null>(null);
  const path = '/conversations/' + encodeURIComponent(roomId || '') + '/court';
  useEffect(() => {
    const controller = new AbortController();
    setCourt(null); setPlan(null); setDirty(false); setError(null);
    setLoading(!!roomId);
    if (roomId) void Promise.all([
      request<Court>(path,{signal:controller.signal}),request<Plan>(path+'/plan',{signal:controller.signal}),
    ]).then(([config,estimate]) => {
      if (!controller.signal.aborted) { setCourt(config); setPlan(estimate); }
    }).catch((failure) => {
      if (!isAborted(failure) && !controller.signal.aborted) setError(describeError(failure));
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => { controller.abort(); };
  },[path,roomId]);
  useEffect(() => () => stream.current?.abort(),[]);
  function edit(next:Court) { if (lock.current) return; setCourt(next); setDirty(true); setPlan(null); setError(null); }
  function appoint(id:string,patch:Partial<Appointment>) {
    if (court) edit({...court,appointments:court.appointments.map((item)=>item.office_id===id?{...item,...patch}:item)});
  }
  function participate(id:string,enabled:boolean) {
    if (court) {
      const order=enabled?[...court.execution_order.filter((entry)=>entry!==id),id]:court.execution_order.filter((entry)=>entry!==id);
      edit({...court,execution_order:order.includes('sagwan')?[...order.filter((entry)=>entry!=='sagwan'),'sagwan']:order});
    }
  }
  function reorder(id:string,direction:number) {
    if (!court) return;
    const order=[...court.execution_order], index=order.indexOf(id), next=index+direction;
    if (id==='sagwan'||index<0||next<0||next>=order.length||order[next]==='sagwan') return;
    [order[index],order[next]]=[order[next],order[index]];
    edit({...court,execution_order:order});
  }
  async function operation<T>(task:()=>Promise<T>) {
    if (lock.current) return;
    lock.current=true; setWorking(true); setError(null);
    try { return await task(); } catch (failure) { setError(describeError(failure)); }
    finally { lock.current=false; setWorking(false); }
  }
  const valid=!!court && court.execution_order.length>0 && court.appointments.every((item)=>item.model_name.trim()&&item.system_prompt.trim());
  const selected=court?.appointments.filter((item)=>effectiveOrder(court).includes(item.office_id)) || [];
  const chatgptValid=selected.every((item)=>item.provider_id!=='chatgpt' ||
    (chatgpt.ready && chatgpt.models.some((model)=>model.slug===item.model_name)));
  const ready=!!court && !!plan && plan.config_version===court.version && !dirty && valid && chatgptValid;
  async function save() {
    if (!court||!valid) return;
    return operation(async()=>{
      const saved=await request<Court>(path,{method:'PUT',body:JSON.stringify(court)});
      setCourt(saved); setDirty(false);
      setPlan(await request<Plan>(path+'/plan'));
      return saved;
    });
  }
  async function loadModels(id:string,provider:Provider) {
    if (!court || !provider.startsWith('timely')) return;
    // Refresh is explicit. A failed refresh cannot leave a stale selection usable.
    edit({...court,appointments:court.appointments.map((item)=>item.office_id===id?{...item,model_name:''}:item)});
    return operation(async()=>{
      setCatalogLoading(provider); setCatalogs((all)=>({...all,[provider]:[]}));
      try {
        const result=await request<{models:{id:string}[]}>('/providers/'+provider+'/models');
        setCatalogs((all)=>({...all,[provider]:result.models.map((model)=>model.id)}));
      } finally { setCatalogLoading(null); }
    });
  }
  async function run(prompt:string) {
    if (!ready||!court||!prompt.trim()) return;
    return operation(async()=>{
      const requestId=crypto.randomUUID(), controller=new AbortController();
      stream.current=controller;
      onEvent({type:'client_connect',request_id:requestId});
      try {
        return await runCourtStream(path,{
          prompt:prompt.trim(),config_version:court.version,request_id:requestId,
          ...(selected.some((item)=>item.provider_id==='chatgpt') && chatgpt.accountId
            ?{chatgpt_account_id:chatgpt.accountId}:{}),
        },onEvent,{credentials:selected.some((item)=>item.provider_id==='chatgpt')?'same-origin':'omit',signal:controller.signal});
      } finally { stream.current=null; }
    });
  }
  return { court,plan,dirty,error,loading,working,catalogs,catalogLoading,valid,ready,chatgptValid,
    selected,appoint,participate,reorder,save,run,loadModels,
    setAutoSummary:(enabled:boolean)=>{if(court) edit({...court,auto_summary:enabled});} };
}
