"""Bounded Mock consistency/replay/failure probes in the isolated scale project."""
import json,time,uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from loadtest import run as base
from loadtest.scale import configure

CLIENT="""
import json,sys,time
from urllib.request import Request,urlopen
from urllib.error import HTTPError
def call(path,body=None):
 r=Request('http://frontend:8080/api'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Host':'localhost','Content-Type':'application/json'})
 try:
  with urlopen(r,timeout=12) as out:return {'status':out.status,'upstream':out.headers.get('X-Scale-Upstream'),'body':out.read().decode()}
 except HTTPError as out:return {'status':out.code,'body':out.read().decode(),'upstream':out.headers.get('X-Scale-Upstream')}
"""
def probe(code):
 return json.loads(base.compose('exec','-T','resources','python','-',input=CLIENT+'\n'+code,capture_output=True).stdout)
def main():
 root=base.RESULTS/('scale-fault-'+time.strftime('%Y%m%d-%H%M%S'));root.mkdir()
 results={}
 try:
  names,quota=configure(3,'added',root)
  # Only this fault experiment has delayed Mock generation, not the benchmarks.
  cfg=json.loads((root/'override.json').read_text())
  program="import time; from multi_ai_studio.providers.mock import MockProvider; old=MockProvider.generate; MockProvider.generate=lambda self,request:(print('MOCK_FAULT_STARTED',flush=True),time.sleep(5),old(self,request))[2]; from multi_ai_studio.api.container import main; raise SystemExit(main())"
  for name in names:cfg['services'][name]['command']=['python','-c',program]
  (root/'override.json').write_text(json.dumps(cfg))
  base.compose('down','--remove-orphans',capture_output=True)
  base.compose('up','-d','--wait','--wait-timeout','120',capture_output=True)
  results['cross_node']=probe("""
room=json.loads(call('/conversations',{})['body'])['conversation_id']
reads=[call('/conversations/'+room) for _ in range(9)]
assert all(r['status']==200 for r in reads)
config=json.loads(call('/conversations/'+room+'/court')['body']);config['execution_order']=['yeonguijeong']
r=call('/conversations/'+room+'/court',config)
# PUT, not POST
""".replace("r=call('/conversations/'+room+'/court',config)","""req=Request('http://frontend:8080/api/conversations/'+room+'/court',data=json.dumps(config).encode(),method='PUT',headers={'Host':'localhost','Content-Type':'application/json'})
with urlopen(req,timeout=8) as out:config=json.load(out)
request_id='11111111-1111-4111-8111-111111111111'
responses=[call('/conversations/'+room+'/court/meetings/stream',{'prompt':'Mock replay check','config_version':config['version'],'request_id':request_id}) for _ in range(4)]
history=json.loads(call('/conversations/'+room)['body'])
print(json.dumps({'room':room,'read_upstreams':sorted(set(r['upstream'] for r in reads)),'replay_statuses':[r['status'] for r in responses],'replay_upstreams':[r.get('upstream') for r in responses],'persisted_version':history['version'],'message_count':len(history['messages'])}))"""))
  results['concurrent']=probe("""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
room=json.loads(call('/conversations',{})['body'])['conversation_id']
gate=Barrier(2)
def work(_):
 gate.wait()
 return call('/conversations/'+room+'/messages',{'prompt':'Mock concurrent write','provider':'mock','mode':'collaboration'})
with ThreadPoolExecutor(2) as ex:responses=list(ex.map(work,range(2)))
history=json.loads(call('/conversations/'+room)['body'])
assert sorted(r['status'] for r in responses)==[200,409]
assert len(history['messages'])==3 and history['version']==1
print(json.dumps({'statuses':[r['status'] for r in responses],'upstreams':[r['upstream'] for r in responses],'version':history['version'],'message_count':len(history['messages'])}))
""")
  # In-flight JSON collaboration; record which worker enters Mock, then kill that worker.
  results['db_connections_before']=base.compose('exec','-T','postgres','psql','-U','loadtest','-d','studio_loadtest','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='studio_loadtest'",capture_output=True).stdout.strip()
  room=probe("print(json.dumps(json.loads(call('/conversations',{})['body'])))")['conversation_id']
  before={n:base.compose('logs','--no-color',n,capture_output=True).stdout.count('MOCK_FAULT_STARTED') for n in names}
  # Marker added via test-only Mock wrapper below before startup.
  with ThreadPoolExecutor(1) as ex:
   future=ex.submit(probe,"print(json.dumps(call('/conversations/"+room+"/messages',{'prompt':'Mock in-flight failure','provider':'mock','planner_provider':'mock','reviewer_provider':'mock','mode':'collaboration'})))")
   victim=None;deadline=time.monotonic()+8
   while victim is None and time.monotonic()<deadline:
    for n in names:
     if base.compose('logs','--no-color',n,capture_output=True).stdout.count('MOCK_FAULT_STARTED')>before[n]:victim=n;break
    if victim is None:time.sleep(.1)
   if victim is None:
    results['probe_without_marker']=future.result()
    raise RuntimeError('No active worker marker; refusing arbitrary fault')
   base.compose('kill','-s','SIGKILL',victim,capture_output=True)
   results['inflight']={'victim':victim,'room':room,'response':future.result()}
  # Driver cannot be the stopped backend. Use a remaining worker as the client.
  driver='resources'
  def other(code):
   return json.loads(base.compose('exec','-T',driver,'python','-',input=CLIENT+'\n'+code,capture_output=True).stdout)
  results['post_failure']=other("""checks=[call('/health') for _ in range(30)]
room=call('/conversations',{})
id=json.loads(room['body'])['conversation_id']
turn=call('/conversations/'+id+'/messages',{'prompt':'Mock after worker loss','provider':'mock','mode':'collaboration'})
history=call('/conversations/'+id)
print(json.dumps({'health_statuses':[r['status'] for r in checks],'surviving_upstreams':sorted(set(r.get('upstream','') for r in checks)),'create_status':room['status'],'collaboration_status':turn['status'],'history_messages':len(json.loads(history['body'])['messages'])}))""")
  lost=other("print(json.dumps(call('/conversations/"+room+"')))")
  results['interrupted_room']={'status':lost['status']}
  if lost['status']==200:
   snapshot=json.loads(lost['body']);results['interrupted_room'].update(version=snapshot['version'],message_count=len(snapshot['messages']))
  # Read directly from a survivor with the trusted frontend peer identity.
  survivor=next(n for n in names if n!=victim)
  raw=base.compose('exec','-T','frontend','wget','-q','-O','-','--header=Host: localhost','http://'+survivor+':8000/conversations/'+room,capture_output=True).stdout
  snap=json.loads(raw)
  results['interrupted_room_direct']={'version':snap['version'],'message_count':len(snap['messages'])}
  assert snap['version']==0 and not snap['messages']
  assert results['post_failure']['collaboration_status']==200
  assert results['post_failure']['history_messages']==3
 finally:
  try:
   (root/'fault.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
   (root/'services.log').write_text(base.compose('logs','--no-color','--tail','100',capture_output=True).stdout,encoding='utf-8')
  finally:
   base.compose('down','--remove-orphans',capture_output=True)
   print(root,flush=True)
if __name__=='__main__':main()
