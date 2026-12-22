"""Isolated multi-node test server. Never a production entry point."""
import json,os,time
from pathlib import Path
from fastapi import Request
import httpx,uvicorn
from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.logging import safe_log_config
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.domain.models import Role
from multi_ai_studio.chatgpt.shared import PostgresCredentialVault,SharedChatGPTSessions
from multi_ai_studio.chatgpt.client import OAuthHttp
from multi_ai_studio.chatgpt.config import ChatGPTConfig
from multi_ai_studio.chatgpt.errors import ChatGPTError
from tests.chatgpt_fakes import FakeOpenAI

repo=PostgresConversationRepository(PostgresSettings.from_env(environ=os.environ),pool_size=10)
repo.initialize_schema()
with repo._transaction() as c:
 c.execute("CREATE TABLE IF NOT EXISTS loadtest.probe_events(node TEXT,kind TEXT,label TEXT)")
node=os.environ['TEST_NODE']
def event(kind,label=''):
 with repo._transaction() as c:c.execute("INSERT INTO loadtest.probe_events VALUES(%s,%s,%s)",(node,kind,label))
old=MockProvider.generate
def generate(self,request):
 label=next(m.content for m in reversed(request.messages) if m.role is Role.USER)
 event('generate',label)
 if label.startswith('slow'):time.sleep(6)
 if label.startswith('fail'):raise RuntimeError('test only')
 return old(self,request)
MockProvider.generate=generate
fake=FakeOpenAI();vault=PostgresCredentialVault(repo,os.environ['STUDIO_OAUTH_KEY_FILE'])
class TestHttp(OAuthHttp):
 def __init__(self):
  super().__init__(transport=httpx.MockTransport(fake.handler));self.fail_refresh=False
 def token(self,payload):
  event('oauth_'+payload['grant_type'])
  store=vault.local.store
  if payload['grant_type']=='authorization_code':
   # Current pending objects are the authoritative in-method claim.
   fake.nonce=next(p.nonce for p in sessions._pending.values() if p.phase=='exchanging')
  else:
   fake.nonce=store['accounts'][store['active_id']]['tokens']['nonce']
   if self.fail_refresh:raise ChatGPTError('chatgpt_timeout',504)
  return super().token(payload)
 def revoke(self,*args):event('oauth_revoke');return super().revoke(*args)
http=TestHttp()
sessions=SharedChatGPTSessions(ChatGPTConfig(Path('/tmp/test-auth'),'http://127.0.0.1:18080/auth/callback'),vault=vault,http=http)
app=create_app(Settings(storage_id='postgres'),repository=repo,chatgpt_sessions=sessions,trusted_proxy_host='frontend')
@app.post('/__test/expire')
def expire(request:Request):
 with vault.locked() as store:store['accounts'][store['active_id']]['tokens']['expires_at']=0
 http.fail_refresh=request.headers.get('X-Test-Fail')=='yes'
 return {'ok':True}
@app.get('/__test/grant')
def grant(request:Request):
 account=sessions.authorize_browser(request.cookies.get('studio_chatgpt_session'))
 sessions.token(account_id=account)
 return {'ok':True}
@app.get('/__test/events')
def events():
 with repo._transaction() as c:rows=c.execute('SELECT node,kind,label,count(*) AS count FROM loadtest.probe_events GROUP BY node,kind,label').fetchall()
 return {'events':rows}
@app.get('/__test/ciphertext')
def ciphertext():
 with repo._transaction() as c:rows=c.execute('SELECT ciphertext FROM loadtest.oauth_state').fetchall()
 # Only booleans, never return ciphertext, credentials or keys.
 return {'encrypted':bool(rows) and all(b'test-access-token' not in bytes(r['ciphertext']) and b'test-refresh-token' not in bytes(r['ciphertext']) for r in rows)}
try:uvicorn.run(app,host='0.0.0.0',port=8000,root_path='/api',proxy_headers=False,access_log=False,log_config=safe_log_config())
finally:repo.close()
