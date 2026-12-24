import type {Message,ExecutionOutcome} from '../types';
import {MessageCard,formatTime} from './MessageCard';

// Display groups DESC; preserve each stored turn's ordinal ASC and the source array.
export function meetingGroups(messages:readonly Message[]) {
 const groups:{id:string;created_at:string;ordinal:number;messages:Message[]}[]=[];
 for(const message of messages){
  if(message.role==='user'||!groups.length)groups.push({id:message.message_id,created_at:message.created_at,ordinal:groups.length,messages:[]});
  groups[groups.length-1].messages.push(message);
 }
 return groups.sort((a,b)=>(Date.parse(b.created_at)-Date.parse(a.created_at))||b.ordinal-a.ordinal);
}
export function MeetingHistory({messages,outcomes={}}:{messages:readonly Message[];outcomes?:Record<string,ExecutionOutcome>}) {
 return <>{meetingGroups(messages).map(group=><section className="meeting-history-group" key={group.id} aria-label={'회의 '+(group.ordinal+1)}>
  <h3>회의 {group.ordinal+1} · {formatTime(group.created_at)}</h3>
  {group.messages.map(message=><MessageCard key={message.message_id} message={message} executionStatus={outcomes[message.message_id]}/>)}
 </section>)}</>;
}
