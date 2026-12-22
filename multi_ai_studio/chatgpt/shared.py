"""Opt-in encrypted PostgreSQL OAuth state. No plaintext credentials in DB/logs."""
import copy,hashlib,json,os,threading
from contextlib import contextmanager
from dataclasses import asdict
from functools import wraps
from pathlib import Path
from cryptography.fernet import Fernet,InvalidToken
import psycopg
from psycopg import sql
from multi_ai_studio.chatgpt.errors import ChatGPTError
from multi_ai_studio.chatgpt.service import ChatGPTSessions,PendingSignIn
from multi_ai_studio.domain.exceptions import StudioError

class PostgresCredentialVault:
    def __init__(self,repo,key_file):
        self.repo=repo;self.local=threading.local()
        try:
            path=Path(key_file)
            if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_size>1024:raise ValueError()
            from multi_ai_studio.chatgpt.config import PROJECT_ROOT
            if path.resolve().is_relative_to(PROJECT_ROOT):raise ValueError()
            self.cipher=Fernet(path.read_bytes().strip())
        except (OSError,ValueError,TypeError):raise ChatGPTError('chatgpt_storage_unavailable',503) from None
    @contextmanager
    def locked(self):
        if getattr(self.local,'store',None) is not None:
            yield self.local.store;return
        try:
            with self.repo._transaction() as c:
                empty={'version':1,'host_id':None,'active_id':None,'epoch':0,'accounts':{}}
                c.execute(sql.SQL("INSERT INTO {}.oauth_state(name,ciphertext) VALUES('chatgpt',%s) ON CONFLICT DO NOTHING").format(self.repo._schema),(self.cipher.encrypt(json.dumps(empty).encode()),))
                row=c.execute(sql.SQL("SELECT ciphertext FROM {}.oauth_state WHERE name='chatgpt' FOR UPDATE").format(self.repo._schema)).fetchone()
                store=json.loads(self.cipher.decrypt(bytes(row['ciphertext'])))
                if store.get('version')!=1 or not isinstance(store.get('accounts'),dict):raise ValueError()
                previous=copy.deepcopy(store);self.local.store=store
                try:yield store
                finally:self.local.store=None
                if store!=previous:
                    c.execute(sql.SQL("UPDATE {}.oauth_state SET ciphertext=%s WHERE name='chatgpt'").format(self.repo._schema),(self.cipher.encrypt(json.dumps(store).encode()),))
        except ChatGPTError:raise
        except (OSError,ValueError,TypeError,KeyError,InvalidToken,psycopg.Error,StudioError):
            raise ChatGPTError('chatgpt_storage_unavailable',503) from None
    def _fingerprint(self,payload):
        store=getattr(self.local,'store',{})
        generation=[]
        if payload.get('grant_type')=='refresh_token':
            generation=[a['tokens']['access_token'] for a in store.get('accounts',{}).values() if a.get('tokens') and a['tokens'].get('refresh_token')==payload.get('refresh_token')]
        return hashlib.sha256(json.dumps([payload,generation],sort_keys=True).encode()).hexdigest()
    def was_revoked(self,account):
        token=(account.get('tokens') or {}).get('refresh_token')
        if not token:return False
        digest=self._fingerprint({'grant_type':'revoke','token':token,'client_id':account['client_id']})
        try:
            with self.repo._transaction() as c:
                return c.execute(sql.SQL("SELECT fingerprint FROM {}.oauth_exchanges WHERE fingerprint=%s").format(self.repo._schema),(digest,)).fetchone() is not None
        except (psycopg.Error,StudioError):raise ChatGPTError('chatgpt_storage_unavailable',503) from None
    def guard_exchange(self,payload):
        # Separate durable transaction: a killed code/refresh exchange is not retried.
        digest=self._fingerprint(payload)
        try:
            with self.repo._transaction() as c:
                row=c.execute(sql.SQL("INSERT INTO {}.oauth_exchanges(fingerprint) VALUES(%s) ON CONFLICT DO NOTHING RETURNING fingerprint").format(self.repo._schema),(digest,)).fetchone()
            if not row:raise ChatGPTError('chatgpt_authentication_required',401)
        except ChatGPTError:raise
        except (psycopg.Error,StudioError):raise ChatGPTError('chatgpt_storage_unavailable',503) from None

class GuardedOAuthHttp:
    def __init__(self,http,vault):self.http,self.vault=http,vault
    def __getattr__(self,name):return getattr(self.http,name)
    def token(self,payload):
        self.vault.guard_exchange(payload)
        return self.http.token(payload)
    def revoke(self,token,client_id):
        try:self.vault.guard_exchange({'grant_type':'revoke','token':token,'client_id':client_id})
        except ChatGPTError as error:
            if error.code=='chatgpt_authentication_required':return False
            raise
        return self.http.revoke(token,client_id)

class SharedChatGPTSessions(ChatGPTSessions):
    def __init__(self,config,*,vault,http=None):
        super().__init__(config,vault=vault,http=http)
        self.http=GuardedOAuthHttp(self.http,vault)
        self.shared_local=threading.local()

def shared_method(name):
    method=getattr(ChatGPTSessions,name)
    @wraps(method)
    def call(self,*args,**kwargs):
        if getattr(self.shared_local,'inside',False):return method(self,*args,**kwargs)
        failure=None;result=None
        with self._pending_lock:
            with self.vault.locked() as store:
                for account_id,account in store['accounts'].items():
                    if account.get('tokens') and self.vault.was_revoked(account):
                        account.update(tokens=None,revoking=False,plan_only_confirmed=False)
                        store['epoch']+=1
                        for session in store.get('browser_sessions',{}).values():
                            session['accounts']=[key for key in session['accounts'] if key!=account_id]
                self.shared_local.inside=True
                try:
                    self._pending={key:PendingSignIn(**value) for key,value in store.get('pending',{}).items()}
                    try:result=method(self,*args,**kwargs)
                    except ChatGPTError as error:failure=error
                    store['pending']={key:asdict(value) for key,value in self._pending.items()}
                finally:
                    self._pending={};self.shared_local.inside=False
        if failure is not None:raise failure
        return result
    return call

for _name in ('status','start','authorize_url','attempt_status','callback','cancel','acknowledge_welcome','acknowledge_plan_only','activate','token','check_grant','models','browser_session','authorize_browser','browser_status','note_failure','resume','disconnect'):
    setattr(SharedChatGPTSessions,_name,shared_method(_name))

def build_sessions(config,repo):
    mode=os.environ.get('STUDIO_OAUTH_STORAGE','file')
    if mode=='file':return ChatGPTSessions(config)
    if mode!='postgres':raise ChatGPTError('chatgpt_storage_unavailable',503)
    from multi_ai_studio.repositories.postgres import PostgresConversationRepository
    if not isinstance(repo,PostgresConversationRepository):raise ChatGPTError('chatgpt_storage_unavailable',503)
    return SharedChatGPTSessions(config,vault=PostgresCredentialVault(repo,os.environ.get('STUDIO_OAUTH_KEY_FILE','')))
