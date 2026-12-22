"""Durable claims with no automatic takeover; expiry fences later persistence."""
import hashlib,json
from threading import Event,Thread
from uuid import uuid4
from psycopg import sql
from multi_ai_studio.domain.exceptions import ExecutionConflictError,ConversationNotFoundError

LEASE_SECONDS=30

def fence(repo,conn,claim):
    row=conn.execute(sql.SQL("SELECT state,owner,lease_until>clock_timestamp() AS live FROM {}.executions WHERE request_id=%s FOR UPDATE").format(repo._schema),(claim.request_id,)).fetchone()
    if not row or row['state']!='running' or str(row['owner'])!=claim.owner or not row['live']:
        raise ExecutionConflictError('실행 권한이 만료되었습니다. 자동 재실행하지 말고 요청 상태와 기록을 확인하세요.')

class ScopedRepository:
    def __init__(self,repo,claim):self.repo,self.claim=repo,claim
    def __getattr__(self,name):return getattr(self.repo,name)
    def append_messages(self,*args,**kwargs):
        room=args[0] if args else kwargs.get('conversation_id')
        if str(room)!=self.claim.room:raise ExecutionConflictError('실행 대화가 일치하지 않습니다.')
        return self.repo.append_messages(*args,**kwargs,execution=self.claim)

class Claim:
    def __init__(self,repo,room,request_id):
        self.repo,self.room,self.request_id,self.owner=repo,room,str(request_id),str(uuid4())
        self.stop,self.lost=Event(),Event()
        self.scoped=ScopedRepository(repo,self)
    def start(self):
        def beat():
            while not self.stop.wait(5):
                try:
                    with self.repo._transaction() as c:
                        row=c.execute(sql.SQL("UPDATE {}.executions SET lease_until=clock_timestamp()+interval '30 seconds' WHERE request_id=%s AND owner=%s AND state='running' AND lease_until>clock_timestamp() RETURNING request_id").format(self.repo._schema),(self.request_id,self.owner)).fetchone()
                    if not row:self.lost.set();break
                except Exception:self.lost.set();break
        self.thread=Thread(target=beat,daemon=True,name='execution-lease');self.thread.start()
    def finish(self,*_):
        self.stop.set();self.thread.join(timeout=6)
        try:
            with self.repo._transaction() as c:
                c.execute(sql.SQL("UPDATE {}.executions SET state='failed' WHERE request_id=%s AND owner=%s AND state='running'").format(self.repo._schema),(self.request_id,self.owner))
        except Exception:self.lost.set() # Ambiguous DB outcome stays unavailable; never rerun.

def acquire(repo,room,request_id,payload,path):
    from multi_ai_studio.repositories.postgres import PostgresConversationRepository
    if not isinstance(repo,PostgresConversationRepository):return None,None
    data=payload.model_dump(mode='json');data.pop('request_id',None)
    digest=hashlib.sha256(json.dumps([path,data],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    claim=Claim(repo,room,request_id)
    with repo._transaction() as c:
        parent=c.execute(sql.SQL("SELECT conversation_id FROM {}.conversations WHERE conversation_id=%s FOR UPDATE").format(repo._schema),(room,)).fetchone()
        if parent is None:raise ConversationNotFoundError('Conversation does not exist.')
        old=c.execute(sql.SQL("SELECT * FROM {}.executions WHERE request_id=%s").format(repo._schema),(str(request_id),)).fetchone()
        if old:
            if old['conversation_id']!=room or old['fingerprint']!=digest:raise ExecutionConflictError('동일 요청 ID의 내용이 다릅니다.')
            if old['state']=='completed':return None,old
            raise ExecutionConflictError('요청이 이미 수락되었습니다. 자동 재실행하지 말고 요청 상태와 기록을 확인하세요.')
        active=c.execute(sql.SQL("SELECT request_id FROM {}.executions WHERE conversation_id=%s AND state='running'").format(repo._schema),(room,)).fetchone()
        if active:raise ExecutionConflictError('이 대화에 미확정 실행이 있습니다.',request_id=str(active['request_id']))
        row=c.execute(sql.SQL("INSERT INTO {}.executions(request_id,conversation_id,fingerprint,owner,state,lease_until) VALUES(%s,%s,%s,%s,'running',clock_timestamp()+interval '30 seconds') ON CONFLICT(request_id) DO NOTHING RETURNING request_id").format(repo._schema),(str(request_id),room,digest,claim.owner)).fetchone()
        if not row:raise ExecutionConflictError('동일 요청 ID가 이미 수락되었습니다.')
    claim.start();return claim,None

def replay(repo,room,row):
    from multi_ai_studio.api.schemas import TurnResponse,MessageResponse
    snapshot=repo.get(room);ids=set(row['message_ids'])
    messages=[MessageResponse.model_validate(m) for m in snapshot.messages if m.message_id in ids]
    return TurnResponse(conversation_id=room,version=row['result_version'],messages=messages,
        warnings=['토큰 한도로 일부 응답이 잘렸습니다.'] if any(m.is_truncated for m in messages) else [])

def status(repo,room,request_id):
    with repo._transaction() as c:
        row=c.execute(sql.SQL("SELECT request_id,state,result_version,lease_until>clock_timestamp() AS live FROM {}.executions WHERE request_id=%s AND conversation_id=%s").format(repo._schema),(str(request_id),room)).fetchone()
    if not row:raise ConversationNotFoundError('Request does not exist.')
    return {'request_id':str(row['request_id']),'status':'unknown' if row['state']=='running' and not row['live'] else row['state'],'result_version':row['result_version']}

def interrupt(repo,room,request_id):
    with repo._transaction() as c:
        c.execute(sql.SQL("SELECT conversation_id FROM {}.conversations WHERE conversation_id=%s FOR UPDATE").format(repo._schema),(room,))
        row=c.execute(sql.SQL("UPDATE {}.executions SET state='interrupted' WHERE request_id=%s AND conversation_id=%s AND state='running' AND lease_until<=clock_timestamp() RETURNING request_id").format(repo._schema),(str(request_id),room)).fetchone()
    if not row:raise ExecutionConflictError('실행 중이거나 이미 확정된 요청은 중단 확정할 수 없습니다.')
    return status(repo,room,request_id)
