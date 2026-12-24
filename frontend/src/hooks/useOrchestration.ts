import {useEffect,useRef,useState} from 'react';
import {request,describeError,isAborted,ApiError} from '../api';
import {runCourtStream,type MeetingEvent} from '../courtProgress';
import type {Message,ChatGPTCapabilities,ExecutionOutcome} from '../types';
import type {Appointment} from './useCourtRoom';
export interface Workflow {
 created_at?:string|null;
 task_dependencies?:Record<string,string[]>;
 plan_issues?:{office_id:string;code:string;message:string}[];
 role_conflicts?:{office_id:string;message:string}[];
 report_outcomes?:Record<string,ExecutionOutcome>;
 rejection_reason?:string;
 plan_reviews?:{action:string;at:string;notes:string}[];
 workflow_id:string;version:number;mode:'single'|'supervisor';stage:string;question:string;
 human_reviews?:Record<string,{approved:boolean;notes:string}>;
 phase_metrics?:Record<string,{server_elapsed_ms:number}>;
 workers:string[];appointments:Record<string,Appointment>;tasks?:Record<string,string>;
 reports:Record<string,Message[]>;king_decision?:string;expected_generation_calls:number;
 measurement:{observed_calls:number;generation_ms:number;prompt_tokens:number|null;completion_tokens:number|null;missing_usage_calls:number};
 attempts:{request_id:string;state:string;observations:{agent_id:string;provider_id:string;model_name:string;elapsed_ms:number;outcome:string}[]}[];
}
async function readWorkflows(base:string,signal?:AbortSignal):Promise<Workflow[]>{
 const data=await request<{items:Workflow[]}>(base,{signal});
 if(!Array.isArray(data.items)||data.items.some(w=>!w||typeof w.workflow_id!=='string'))
  throw new ApiError('저장된 협업 검증 목록 형식을 확인하세요.','invalid_workflow_list');
 return data.items;
}
export function useOrchestration(roomId:string|undefined,chatgpt:ChatGPTCapabilities,onEvent:(event:MeetingEvent)=>void,onSaved:()=>Promise<void>) {
 const [items,setItems]=useState<Workflow[]>([]),[active,setActive]=useState<Workflow|null>(null);
 const [generating,setGenerating]=useState(false);
 const [working,setWorking]=useState(false),[error,setError]=useState<string|null>(null),[order,setOrder]=useState<string[]|null>(null);
 const lock=useRef(false),stream=useRef<AbortController|null>(null),current=useRef(roomId);current.current=roomId;
 const base='/conversations/'+encodeURIComponent(roomId||'')+'/orchestrations';
 useEffect(()=>{const abort=new AbortController();setItems([]);setActive(null);setError(null);
  if(roomId)void readWorkflows(base,abort.signal).then(data=>{if(!abort.signal.aborted){setItems(data);setActive(data[0]||null);}}).catch(f=>{if(!isAborted(f))setError(describeError(f));});
  return ()=>abort.abort();},[base,roomId]);
 useEffect(()=>()=>stream.current?.abort(),[]);
 async function refresh(id?:string){
  const data=await readWorkflows(base);setItems(data);
  setActive(data.find(w=>w.workflow_id===(id||active?.workflow_id))||data[0]||null);
 }
 async function run(endpoint:string,body:Record<string,unknown>){
  if(lock.current||!roomId)return;lock.current=true;setWorking(true);setGenerating(true);setError(null);
  const requestId=crypto.randomUUID(),controller=new AbortController(),context=roomId;stream.current=controller;
  onEvent({type:'client_connect',request_id:requestId});
  try {
   const result=await runCourtStream(base,{...body,request_id:requestId},event=>{if(event.type==='meeting_started')setOrder(event.execution_order||null);onEvent(event);},
    {endpoint,credentials:chatgpt.accountId?'same-origin':'omit',signal:controller.signal}) as Awaited<ReturnType<typeof runCourtStream>>&{workflow_id:string};
   if(current.current!==context)return;
   await refresh(result.workflow_id);await onSaved();
  } catch(failure){if(!isAborted(failure)&&current.current===context){
    setError(describeError(failure));
    // Read status only: an ambiguous stream never triggers generation again.
    await refresh().catch(()=>undefined);
   }}
  finally{lock.current=false;stream.current=null;setWorking(false);setGenerating(false);setOrder(null);}
 }
 async function mutate(suffix:string,body:Record<string,unknown>,method='POST'){
  if(lock.current||!active)return;lock.current=true;setWorking(true);setError(null);
  try{await request(base+'/'+active.workflow_id+suffix,{method,body:JSON.stringify({version:active.version,...body})});await refresh();}
  catch(f){setError(describeError(f));}finally{lock.current=false;setWorking(false);}
 }
 const decide=(text:string)=>mutate('/decision',{decision:text});
 const editPlan=(tasks:Record<string,string>,notes:string)=>mutate('/plan',{tasks:Object.entries(tasks).map(([office_id,task])=>({office_id,task,depends_on:[]})),notes},'PATCH');
 const rejectPlan=(reason:string)=>mutate('/reject',{reason});
 return {items,active,working,generating,error,order,setActive,refresh,decide,editPlan,rejectPlan,
  start:(mode:'single'|'supervisor',prompt:string,version:number,office:string)=>run(base+'/start/stream',{mode,prompt,config_version:version,single_office:office,...(chatgpt.accountId?{chatgpt_account_id:chatgpt.accountId}:{})}),
  advance:(phase:'workers'|'final',notes:string)=>active&&run(base+'/'+active.workflow_id+'/'+phase+'/stream',{version:active.version,approved:true,notes})};
}
