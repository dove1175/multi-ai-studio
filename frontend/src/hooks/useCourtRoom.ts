import { useEffect, useRef, useState } from 'react';
import { describeError, isAborted, request } from '../api';
import { runCourtStream, type MeetingEvent } from '../courtProgress';
import { COURT_CHARACTERS } from '../art/courtSprites';
import type { ChatGPTCapabilities, Provider } from '../types';

export interface Appointment { office_id:string; provider_id:Provider; model_name:string; system_prompt:string }
export interface Court { version:number; appointments:Appointment[]; execution_order:string[]; auto_summary?:boolean }
export interface UsageTotals { calls:number; prompt_tokens:number; completion_tokens:number; reasoning_tokens:number;
  unknown_calls:number; unknown_prompt_tokens:number; unknown_completion_tokens:number; unknown_reasoning_tokens:number }
export interface UsageGroup { office_id:string; provider_id:Provider; model_name:string; account_scope:string;
  daily:UsageTotals; weekly:UsageTotals; cumulative:UsageTotals }
export interface OfficeUsage { office_id:string; account_scope:string; block:{reason:string; reset_at:string|null}|null; recovery_check_supported:boolean }
interface Usage { offices:OfficeUsage[]; groups:UsageGroup[]; timezone:string }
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
  version:0, execution_order:[],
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
  const [usage,setUsage] = useState<Usage|null>(null);
  const [usageError,setUsageError] = useState<string|null>(null);
  const [runningOrder,setRunningOrder] = useState<string[]|null>(null);
  const [runningAppointments,setRunningAppointments] = useState<Appointment[]|null>(null);
  const meetingActive = useRef(false), saving = useRef(false), context = useRef(''), revision=useRef(0);
  const lock = useRef(false), stream = useRef<AbortController|null>(null);
  const usageSequence=useRef(0);
  const path = '/conversations/' + encodeURIComponent(roomId || '') + '/court';
  const usagePath=path+'/usage'+(chatgpt.accountId?'?chatgpt_account_id='+encodeURIComponent(chatgpt.accountId):'');
  context.current=usagePath;
  async function refreshUsage(signal?:AbortSignal) {
    if(!roomId) return;
    const current=usagePath;
    const sequence=++usageSequence.current;
    try {const next=await request<Usage>(current,{signal,credentials:chatgpt.accountId?'same-origin':'omit'});
      if(!Array.isArray(next.offices)||!Array.isArray(next.groups)) throw new Error('사용량 응답 형식을 확인하세요.');
      if(!signal?.aborted&&context.current===current&&sequence===usageSequence.current){setUsage(next);setUsageError(null);}}
    catch(failure){if(!isAborted(failure)&&context.current===current&&sequence===usageSequence.current)setUsageError(describeError(failure));}
  }
  useEffect(()=>{const controller=new AbortController();setUsage(null);setUsageError(null);
    void refreshUsage(controller.signal);return()=>controller.abort();},[usagePath,roomId]);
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
  function edit(next:Court) { if (lock.current&&!meetingActive.current) return; revision.current++;setCourt(next); setDirty(true); setPlan(null); setError(null); }
  function appoint(id:string,patch:Partial<Appointment>) {
    if (court) edit({...court,appointments:court.appointments.map((item)=>item.office_id===id?{...item,...patch}:item)});
  }
  function participate(id:string,enabled:boolean) {
    if (court) {
      const order=enabled?[...court.execution_order.filter((entry)=>entry!==id),id]:court.execution_order.filter((entry)=>entry!==id);
      edit({...court,...(id==='sagwan'&&!enabled?{auto_summary:false}:{}),execution_order:order.includes('sagwan')?[...order.filter((entry)=>entry!=='sagwan'),'sagwan']:order});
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
  const valid=!!court && court.appointments.every((item)=>item.model_name.trim()&&item.system_prompt.trim());
  const selected=court?.appointments.filter((item)=>effectiveOrder(court).includes(item.office_id)) || [];
  const chatgptValid=selected.every((item)=>item.provider_id!=='chatgpt' ||
    (chatgpt.ready && chatgpt.models.some((model)=>model.slug===item.model_name)));
  const blocked=usage?.offices.filter((item)=>item.block).map((item)=>item.office_id)||[];
  const ready=!!court && !!plan && plan.ai_count>0 && plan.config_version===court.version && !dirty && valid && chatgptValid && !selected.some((item)=>blocked.includes(item.office_id));
  // The first unmet condition of `ready`, in the order the user can fix them.
  function findBlockReason():string|null {
    if(!court) return null;
    const names=(items:Appointment[])=>items.map((item)=>COURT_CHARACTERS.find((actor)=>actor.id===item.office_id)?.name||item.office_id).join(', ');
    const chatgptReason=chatgpt.reason||'ChatGPT 계정과 모델 목록을 확인하고 있습니다.';
    const noModel=court.appointments.filter((item)=>!item.model_name.trim());
    if(noModel.some((item)=>item.provider_id==='chatgpt')&&!chatgpt.ready) return names(noModel)+': '+chatgptReason;
    if(noModel.length) return names(noModel)+'의 AI 모델을 선택해 주세요.';
    const noPrompt=court.appointments.filter((item)=>!item.system_prompt.trim());
    if(noPrompt.length) return names(noPrompt)+'의 역할 프롬프트를 입력해 주세요.';
    const usesChatGPT=selected.filter((item)=>item.provider_id==='chatgpt');
    if(usesChatGPT.length&&!chatgpt.ready) return names(usesChatGPT)+': '+chatgptReason;
    const retired=usesChatGPT.filter((item)=>!chatgpt.models.some((model)=>model.slug===item.model_name));
    if(retired.length) return names(retired)+'에게 저장된 모델('+retired[0].model_name+')이 현재 계정의 공식 목록에 없습니다. 모델을 다시 선택해 주세요.';
    if(dirty) return '변경한 관직 설정을 저장하면 회의를 시작할 수 있습니다.';
    if(!selected.length) return '회의에 참여할 신하를 선택하고 저장해 주세요.';
    const departed=selected.filter((item)=>blocked.includes(item.office_id));
    if(departed.length) return names(departed)+'의 사용량 한도가 소진되어 퇴청했습니다. 신하 설정에서 회복을 확인해 주세요.';
    return ready?null:'회의 호출 계획을 확인하지 못했습니다. 대화방을 다시 열어 주세요.';
  }
  const blockReason=findBlockReason();
  async function save() {
    if (!court||!valid) return;
    if(saving.current) return;
    saving.current=true;
    const savedRevision=revision.current;
    const saveContext=context.current;
    const saveTask=async()=>{
      const saved=await request<Court>(path,{method:'PUT',body:JSON.stringify(court)});
      if(context.current!==saveContext)return saved;
      setCourt((current)=>revision.current===savedRevision?saved:current?{...current,version:saved.version}:current);
      if(revision.current===savedRevision)setDirty(false);
      const estimate=await request<Plan>(path+'/plan');
      if(context.current!==saveContext)return saved;
      if(revision.current===savedRevision)setPlan(estimate);
      if(!meetingActive.current)onEvent({type:'client_clear'});
      void refreshUsage();
      return saved;
    };
    try {return meetingActive.current?await saveTask():await operation(saveTask);}
    catch(failure){setError(describeError(failure));}
    finally{saving.current=false;}
  }
  async function loadModels(id:string,provider:Provider) {
    if (!court || !provider.startsWith('timely') || catalogLoading || (lock.current&&!meetingActive.current)) return;
    // Refresh is explicit. A failed refresh cannot leave a stale selection usable.
    edit({...court,appointments:court.appointments.map((item)=>item.office_id===id?{...item,model_name:''}:item)});
    const load=async()=>{
      setCatalogLoading(provider); setCatalogs((all)=>({...all,[provider]:[]}));
      try {
        const result=await request<{models:{id:string}[]}>('/providers/'+provider+'/models');
        setCatalogs((all)=>({...all,[provider]:result.models.map((model)=>model.id)}));
      } finally { setCatalogLoading(null); }
    };
    try{return meetingActive.current?await load():await operation(load);}
    catch(failure){setError(describeError(failure));}
  }
  async function run(prompt:string) {
    if (!ready||!court||!prompt.trim()) return;
    return operation(async()=>{
      meetingActive.current=true;setRunningOrder(effectiveOrder(court));setRunningAppointments(court.appointments);
      const requestId=crypto.randomUUID(), controller=new AbortController();
      stream.current=controller;
      onEvent({type:'client_connect',request_id:requestId});
      try {
        return await runCourtStream(path,{
          prompt:prompt.trim(),config_version:court.version,request_id:requestId,
          ...(selected.some((item)=>item.provider_id==='chatgpt') && chatgpt.accountId
            ?{chatgpt_account_id:chatgpt.accountId}:{}),
        },onEvent,{credentials:selected.some((item)=>item.provider_id==='chatgpt')?'same-origin':'omit',signal:controller.signal});
      } finally { stream.current=null;meetingActive.current=false;setRunningOrder(null);setRunningAppointments(null);void refreshUsage(); }
    });
  }
  async function returnOffice(id:string,recoveryConfirmed:boolean) {
    return operation(async()=>{const result=await request<{returned:boolean;message:string}>(path+'/offices/'+id+'/return',{
      method:'POST',credentials:chatgpt.accountId?'same-origin':'omit',body:JSON.stringify({recovery_confirmed:recoveryConfirmed,
        ...(chatgpt.accountId?{chatgpt_account_id:chatgpt.accountId}:{})})});if(result.returned)onEvent({type:'client_clear'});await refreshUsage();return result;});
  }
  return { court,plan,dirty,error,loading,working,catalogs,catalogLoading,valid,ready,chatgptValid,blockReason,
    usage,usageError,refreshUsage,blocked,returnOffice,runningOrder,runningAppointments,
    selected,appoint,participate,reorder,save,run,loadModels,
    setAutoSummary:(enabled:boolean)=>{if(court) edit({...court,auto_summary:enabled});} };
}
