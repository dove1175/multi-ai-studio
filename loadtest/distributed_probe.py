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

def main():
 report={};room=create();key=str(uuid.uuid4());gate=Barrier(2)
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
