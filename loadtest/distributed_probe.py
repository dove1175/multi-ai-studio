"""In-container HTTP assertions; print outcomes only, never auth values."""
import json,time,uuid,http.client
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from http.cookies import SimpleCookie
from urllib.parse import urlsplit,parse_qs,urlencode
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
cookies={}
class NoRedirect:
 pass
from urllib.request import HTTPRedirectHandler,build_opener
class Redirect(HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
opener=build_opener(Redirect)
def call(node,path,body=None,method=None,extra=None):
 headers={'Host':'127.0.0.1','Content-Type':'application/json','X-Test-Node':node}
 if cookies:headers['Cookie']='; '.join(k+'='+v for k,v in cookies.items())
 headers.update(extra or {})
 req=Request('http://frontend:8080/api'+path,data=json.dumps(body).encode() if body is not None else None,headers=headers,method=method)
 try:r=opener.open(req,timeout=20)
 except HTTPError as e:r=e
 with r:
  for value in r.headers.get_all('Set-Cookie',[]):
   jar=SimpleCookie();jar.load(value)
   for key,item in jar.items():cookies[key]=item.value
  raw=r.read().decode();status=r.status;location=r.headers.get('Location');upstream=r.headers.get('X-Scale-Upstream')
 try:data=json.loads(raw)
 except ValueError:data=raw
 return status,data,location,upstream

def create():
 s,d,_,_=call('a','/conversations',{});assert s==201;return d['conversation_id']
def send(node,room,key,label):return call(node,'/conversations/'+room+'/messages',{'request_id':key,'prompt':label,'provider':'mock','mode':'single'})
def counts(label):
 s,d,_,_=call('a','/__test/events');assert s==200
 return sum(r['count'] for r in d['events'] if r['kind']=='generate' and r['label']==label)
def execution(node,room,key):return call(node,'/conversations/'+room+'/executions/'+key)

def workflow_checks():
 """Bounded Mock-only HITL phases routed to different backend processes."""
 room=create();path='/conversations/'+room+'/orchestrations'
 s,config,_,_=call('a','/conversations/'+room+'/court');assert s==200
 config.update(execution_order=['yeonguijeong','jwauijeong','gongjo'],auto_summary=False)
 s,config,_,_=call('a','/conversations/'+room+'/court',config,method='PUT');assert s==200
 def generations():
  rows=call('a','/__test/events')[1]['events'];total=0
  for row in rows:
   if row['kind']!='generate':continue
   try:data=json.loads(row['label'])
   except ValueError:continue
   if isinstance(data,dict) and data.get('question')=='workflow-provenance-check':total+=row['count']
  return total
 def terminal(response):
  assert response[0]==200,response[0]
  event=[json.loads(line[6:]) for line in response[1].splitlines() if line.startswith('data: ')][-1]
  assert event['type']=='meeting_completed',event
  return event
 body={'request_id':str(uuid.uuid4()),'prompt':'workflow-provenance-check','mode':'supervisor','config_version':config['version']}
 first=terminal(call('a',path+'/start/stream',body));key=first['workflow_id']
 replay=terminal(call('b',path+'/start/stream',body));assert replay['messages']==first['messages']
 assert generations()==1
 state=call('b',path+'/'+key)[1];assert state['stage']=='plan_review' and state['measurement']['observed_calls']==1
 wrong=call('b',path+'/'+key+'/final/stream',{'request_id':str(uuid.uuid4()),'version':1,'approved':True});assert wrong[0]==409
 # Human editing is shared and does not invoke providers. Inject a declared
 # dependency to verify enforcement before restoring an independent plan.
 tasks=[{'office_id':office,'task':'원래 질문만으로 독립 분석','depends_on':['jwauijeong'] if office=='gongjo' else []} for office in state['workers']]
 edited=call('b',path+'/'+key+'/plan',{'version':1,'tasks':tasks},method='PATCH');assert edited[0]==200 and edited[1]['plan_issues']
 assert call('a',path+'/'+key+'/workers/stream',{'request_id':str(uuid.uuid4()),'version':2,'approved':True})[0]==409
 assert generations()==1
 for task in tasks:task['depends_on']=[]
 edited=call('a',path+'/'+key+'/plan',{'version':2,'tasks':tasks},method='PATCH');assert edited[0]==200 and not edited[1]['plan_issues']
 assert generations()==1
 approval={'request_id':str(uuid.uuid4()),'version':3,'approved':True}
 workers=terminal(call('b',path+'/'+key+'/workers/stream',approval))
 assert terminal(call('a',path+'/'+key+'/workers/stream',approval))['messages']==workers['messages']
 assert generations()==3
 assert call('a',path+'/'+key+'/workers/stream',{**approval,'request_id':str(uuid.uuid4())})[0]==409
 terminal(call('a',path+'/'+key+'/final/stream',{'request_id':str(uuid.uuid4()),'version':4,'approved':True}))
 state=call('b',path+'/'+key)[1]
 assert state['stage']=='final_review' and state['measurement']['observed_calls']==4 and generations()==4
 assert state['measurement']['prompt_tokens'] is None
 reports=state['reports']['reports_review'];assert {r['agent_id'] for r in reports}=={'jwauijeong','gongjo'}
 assert {r['message_id'] for r in reports}==set(state['outputs']['reports_review'])
 assert {outcome['status'] for outcome in state['report_outcomes'].values()}=={'completed'}
 assert call('b',path+'/'+key+'/decision',{'version':5,'decision':'Mock 확인 완료; 실제 AI 품질은 미검증'})[0]==200
 assert call('a',path+'/'+key)[1]['stage']=='decided' and generations()==4
 return {'nodes':2,'workers':2,'observed_calls':4,'max_supervisor_calls':2,'tokens':'not provided by mock','cross_node_replay_no_generation':True,'stale_approval_blocked':True,'human_decision_no_generation':True,'human_edit_cross_node_no_generation':True,'dependent_assignment_blocked_before_generation':True}

def main():
 report={'workflow':workflow_checks()};room=create();key=str(uuid.uuid4());gate=Barrier(2)
 def run(node):gate.wait();return send(node,room,key,'slow-concurrent')
 with ThreadPoolExecutor(2) as pool:responses=list(pool.map(run,['a','b']))
 assert sorted(r[0] for r in responses)==[200,409]
 assert counts('slow-concurrent')==1
 good=next(r[1] for r in responses if r[0]==200)
 s,data,_,_=send('b',room,key,'slow-concurrent');assert s==200 and data==good
 assert counts('slow-concurrent')==1
 assert send('a',room,key,'different-content')[0]==409
 report['same_id_concurrency_replay']='one generation; 200/409; cached response; changed body 409'
 room2=create();barrier=Barrier(2)
 def other(node):barrier.wait();return send(node,room2,str(uuid.uuid4()),'slow-room-lock')
 with ThreadPoolExecutor(2) as pool:responses=list(pool.map(other,['a','b']))
 assert sorted(r[0] for r in responses)==[200,409] and counts('slow-room-lock')==1
 report['different_ids_same_room']='one generation; 200/409'
 # Failures are terminal for that ID, not implicit permission to regenerate.
 failed_room=create();failed_id=str(uuid.uuid4());assert send('a',failed_room,failed_id,'fail-controlled')[0]==502
 assert send('b',failed_room,failed_id,'fail-controlled')[0]==409 and counts('fail-controlled')==1
 report['provider_error']='failed ID blocked; no retry'
 # SSE replays use the same event contract and stored message IDs.
 stream_room=create();s,config,_,_=call('a','/conversations/'+stream_room+'/court');assert s==200
 config['execution_order']=['yeonguijeong'];s,config,_,_=call('a','/conversations/'+stream_room+'/court',config,method='PUT');assert s==200
 stream_id=str(uuid.uuid4());body={'request_id':stream_id,'prompt':'sse-replay','config_version':config['version']}
 first=call('a','/conversations/'+stream_room+'/court/meetings/stream',body)
 second=call('b','/conversations/'+stream_room+'/court/meetings/stream',body)
 assert first[0]==second[0]==200
 terminal=lambda response:[json.loads(line[6:]) for line in response[1].splitlines() if line.startswith('data: ')][-1]
 assert terminal(first)['messages']==terminal(second)['messages'] and terminal(second)['type']=='meeting_completed'
 assert counts('sse-replay')==1
 report['sse_replay']='stored messages; compatible terminal event; one generation'

 # Actual signed test OAuth via MockTransport. Start on A, callback on B.
 s,started,_,_=call('a','/chatgpt/auth/start',{});assert s==200
 s,_,url,_=call('b',started['authorize_path'].removeprefix('/api'));assert s==302
 params={k:v[0] for k,v in parse_qs(urlsplit(url).query).items()}
 query=urlencode({'state':params['state'],'code':'test-code-'+str(uuid.uuid4()),'client_id':'oaiapp_test_registration'})
 s,_,location,_=call('b','/auth/callback?'+query);assert s==303 and 'outcome=completed' in location
 s,state,_,_=call('a','/chatgpt/status');assert s==200 and state['active_account_id']
 account=state['active_account_id']
 assert call('a','/auth/callback?'+query)[2].endswith('outcome=failed')
 assert call('a','/__test/ciphertext')[1]['encrypted']
 report['oauth_cross_node']='start A; authorize/callback B; session A; signed fake identity; callback replay rejected; encrypted DB'
 assert call('a','/__test/expire',{})[0]==200
 with ThreadPoolExecutor(2) as pool:grants=list(pool.map(lambda n:call(n,'/__test/grant'),['a','b']))
 assert all(g[0]==200 for g in grants)
 events=call('b','/__test/events')[1]['events'];refresh=sum(r['count'] for r in events if r['kind']=='oauth_refresh_token');assert refresh==1
 report['oauth_refresh']='one fake refresh across concurrent nodes'
 assert call('a','/__test/expire',{},extra={'X-Test-Fail':'yes'})[0]==200
 assert call('a','/__test/grant')[0]==504
 assert call('b','/__test/grant')[0]==401
 events=call('b','/__test/events')[1]['events'];assert sum(r['count'] for r in events if r['kind']=='oauth_refresh_token')==2
 report['ambiguous_refresh']='timeout not re-exchanged by another node; login required'
 assert call('b','/chatgpt/accounts/'+account+'/disconnect',{})[0]==200
 assert call('a','/chatgpt/status')[1]['active_account_id'] is None
 report['oauth_disconnect']='cleared on both nodes'
 # Simulated response loss: consume no result bytes, then use original ID on B.
 lost_room=create();lost_id=str(uuid.uuid4());payload={'request_id':lost_id,'prompt':'response-lost','provider':'mock','mode':'single'}
 connection=http.client.HTTPConnection('frontend',8080,timeout=12)
 connection.request('POST','/api/conversations/'+lost_room+'/messages',body=json.dumps(payload),headers={'Host':'127.0.0.1','Content-Type':'application/json','X-Test-Node':'a'})
 response=connection.getresponse();assert response.status==200;connection.close()
 assert send('b',lost_room,lost_id,'response-lost')[0]==200 and counts('response-lost')==1
 report['response_loss']='stored response replayed; one generation'
 print(json.dumps(report))
if __name__=='__main__':main()
