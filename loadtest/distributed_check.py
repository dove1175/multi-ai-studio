"""Two real backends, disposable DB, generated test key, offline OAuth only."""
import json,tempfile,time,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from cryptography.fernet import Fernet
from loadtest import run as base
from loadtest.scale import configure
ROOT=base.ROOT

def main():
 root=base.RESULTS/('distributed-'+time.strftime('%Y%m%d-%H%M%S'));root.mkdir(parents=True)
 report={}
 with tempfile.TemporaryDirectory(prefix='studio-test-oauth-key-') as secret_dir:
  key=Path(secret_dir)/'oauth.key';key.write_bytes(Fernet.generate_key());key.chmod(0o400)
  try:
   base.compose('build','backend','frontend',capture_output=True)
   names,_=configure(2,'added',root)
   cfg=json.loads((root/'override.json').read_text())
   for name,node in zip(names,['a','b']):
    service=cfg['services'][name]
    service['command']=['python','-m','tests.distributed_app']
    service['environment'].update(PYTHONPATH='/support',TEST_NODE=node,STUDIO_OAUTH_STORAGE='postgres',STUDIO_OAUTH_KEY_FILE='/run/secrets/test-oauth')
    service['volumes']=[{'type':'bind','source':str(ROOT/'tests'),'target':'/support/tests','read_only':True},{'type':'bind','source':str(key),'target':'/run/secrets/test-oauth','read_only':True}]
   (root/'override.json').write_text(json.dumps(cfg))
   nginx=(root/'nginx.conf').read_text()
   nginx=nginx.replace('    upstream api_backend {','    map $http_x_test_node $test_upstream { default api_backend; a backend:8000; b backend2:8000; }\n    upstream api_backend {')
   nginx=nginx.replace('proxy_pass http://api_backend/;','rewrite ^/api/(.*)$ /$1 break;\n            proxy_pass http://$test_upstream;')
   (root/'nginx.conf').write_text(nginx)
   base.compose('down','--remove-orphans',capture_output=True)
   base.compose('up','-d','--wait','--wait-timeout','120',capture_output=True)
   source=(ROOT/'loadtest/distributed_probe.py').read_text(encoding='utf-8')
   helper=source.replace("if __name__=='__main__':main()",'')
   def execute(code):
    import subprocess
    try:return json.loads(base.compose('exec','-T','resources','python','-',input=code,capture_output=True).stdout)
    except subprocess.CalledProcessError as error:
     (root/'assertion.log').write_text(error.stderr or '',encoding='utf-8')
     raise RuntimeError('Isolated assertion failed; see assertion.log') from None
   def probe(code):return execute(helper+'\n'+code)
   report['regression']=execute(source)
   print('PASS: two-node execution and offline OAuth regression',flush=True)
   room=probe('print(json.dumps({"room":create()}))')['room'];request_id=str(__import__('uuid').uuid4())
   with ThreadPoolExecutor(1) as pool:
    future=pool.submit(probe,"print(json.dumps({'status':send('b',"+repr(room)+","+repr(request_id)+",'slow-killed')[0]}))")
    deadline=time.monotonic()+10
    while probe("print(json.dumps({'count':counts('slow-killed')}))")['count']==0:
     if time.monotonic()>deadline:raise RuntimeError('Mock start deadline')
     time.sleep(.2)
    base.compose('kill','-s','SIGKILL','backend2',capture_output=True)
    response=future.result()
   state=probe("print(json.dumps(execution('a',"+repr(room)+","+repr(request_id)+")[1]))")
   assert state['status'] in ['running','unknown']
   assert probe("print(json.dumps({'status':send('a',"+repr(room)+","+repr(request_id)+",'slow-killed')[0]}))")['status']==409
   assert probe("print(json.dumps({'status':send('a',"+repr(room)+",str(uuid.uuid4()),'must-not-auto-run')[0]}))")['status']==409
   deadline=time.monotonic()+45
   while state['status']!='unknown':
    if time.monotonic()>deadline:raise RuntimeError('Lease expiry deadline')
    time.sleep(3)
    state=probe("print(json.dumps(execution('a',"+repr(room)+","+repr(request_id)+")[1]))")
   confirm=probe("print(json.dumps(call('a','/conversations/"+room+"/executions/"+request_id+"/interrupt',{} )[0]))")
   assert confirm==200
   base.compose('up','-d','--wait','--wait-timeout','120',capture_output=True)
   assert probe("print(json.dumps({'status':send('b',"+repr(room)+","+repr(request_id)+",'slow-killed')[0]}))")['status']==409
   final=probe("s,d,_,_=send('b',"+repr(room)+",str(uuid.uuid4()),'manual-recovery');print(json.dumps({'status':s,'version':d.get('version'),'old_calls':counts('slow-killed'),'automatic_calls':counts('must-not-auto-run')}))")
   assert final=={'status':200,'version':1,'old_calls':1,'automatic_calls':0}
   report['crash']={'inflight_http_status':response['status'],'expiry_status':state['status'],'explicit_interrupt':confirm,'restart_and_manual_new_id':final}
   print('PASS: killed worker, unknown state, no replay/takeover, explicit interruption, restart',flush=True)
   # The app wrapper has process-local objects; DB fencing is independently exercised.
   code=(ROOT/'loadtest/distributed_storage_check.py').read_text(encoding='utf-8')
   report['storage']=json.loads(base.compose('exec','-T','backend','python','-',input=code,capture_output=True).stdout)
  finally:
   try:
    (root/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    (root/'services.log').write_text(base.compose('logs','--no-color','--tail','80',capture_output=True).stdout,encoding='utf-8')
   finally:
    base.compose('down','--remove-orphans',capture_output=True)
    print('Removed isolated test resources:',root,flush=True)
if __name__=='__main__':main()
