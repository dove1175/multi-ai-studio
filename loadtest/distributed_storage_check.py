import json,os,uuid,tempfile
from pathlib import Path
from cryptography.fernet import Fernet
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.services.distributed import acquire,interrupt,status
from multi_ai_studio.api.schemas import TurnRequest
from multi_ai_studio.domain.models import Message,Role
from multi_ai_studio.domain.exceptions import ExecutionConflictError
from multi_ai_studio.chatgpt.shared import PostgresCredentialVault
from multi_ai_studio.chatgpt.errors import ChatGPTError
r=PostgresConversationRepository(PostgresSettings.from_env(environ=os.environ),pool_size=4)
try:
 room=r.create().conversation_id;first,old=acquire(r,room,uuid.uuid4(),TurnRequest(prompt='fence'),'messages')
 first.stop.set();first.thread.join()
 with r._transaction() as c:c.execute("UPDATE loadtest.executions SET lease_until=clock_timestamp()-interval '1 second' WHERE request_id=%s",(first.request_id,))
 interrupt(r,room,first.request_id)
 second,_=acquire(r,room,uuid.uuid4(),TurnRequest(prompt='manual'),'messages')
 try:first.scoped.append_messages(room,(Message(role=Role.USER,content='old'),),expected_version=0)
 except ExecutionConflictError:pass
 else:raise AssertionError('Unfenced old owner')
 second.scoped.append_messages(room,(Message(role=Role.USER,content='new'),),expected_version=0)
 first.finish();second.finish();assert r.get(room).messages[0].content=='new'
 with tempfile.TemporaryDirectory() as d:
  key=Path(d)/'wrong-key';key.write_bytes(Fernet.generate_key())
  try:
   with PostgresCredentialVault(r,key).locked():pass
  except ChatGPTError as e:assert e.code=='chatgpt_storage_unavailable'
  else:raise AssertionError('Wrong key accepted')
 with r._transaction() as c:
  assert c.execute("SELECT max(version) AS v FROM loadtest.schema_migrations").fetchone()['v']==5
 print(json.dumps({'old_owner_fenced':True,'manual_new_owner_committed':True,'wrong_key_failed_closed':True,'schema':5}))
finally:r.close()
