"""Opt-in isolated DB tests, discovered by the existing CI PostgreSQL harness."""
import os,tempfile,unittest,uuid
from pathlib import Path
from psycopg import sql
from cryptography.fernet import Fernet
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.services.distributed import acquire,interrupt,replay,status
from multi_ai_studio.api.schemas import TurnRequest
from multi_ai_studio.domain.models import Message,Role
from multi_ai_studio.domain.exceptions import ExecutionConflictError
from multi_ai_studio.chatgpt.shared import PostgresCredentialVault
from multi_ai_studio.chatgpt.errors import ChatGPTError

@unittest.skipUnless(os.environ.get('STUDIO_COURT_TEST_PORT'),'requires disposable test DB port')
class DistributedPostgresTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.schema='distributed_test_'+uuid.uuid4().hex
  cls.settings=PostgresSettings(host='127.0.0.1',port=int(os.environ['STUDIO_COURT_TEST_PORT']),database='court_test',user='court_test',password='court_test_only',schema_name=cls.schema)
  cls.repo=PostgresConversationRepository(cls.settings,pool_size=4)
  with cls.repo._transaction() as c:c.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(cls.schema)))
  cls.owns=True;cls.addClassCleanup(cls.cleanup);cls.repo.initialize_schema()
 @classmethod
 def cleanup(cls):
  assert cls.owns and cls.schema.startswith('distributed_test_') and len(cls.schema)==49
  with cls.repo._transaction() as c:c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(cls.schema)))
  cls.repo.close()
 def claim(self,label='test'):
  room=self.repo.create().conversation_id;key=uuid.uuid4();payload=TurnRequest(prompt=label)
  claim,_=acquire(self.repo,room,key,payload,'messages');return room,key,payload,claim
 def test_live_claim_cannot_be_interrupted_or_duplicated(self):
  room,key,payload,claim=self.claim()
  try:
   with self.assertRaises(ExecutionConflictError):interrupt(self.repo,room,key)
   with self.assertRaises(ExecutionConflictError):acquire(self.repo,room,uuid.uuid4(),payload,'messages')
  finally:claim.finish()
 def test_completion_is_atomic_and_replayed_from_second_repository(self):
  room,key,payload,claim=self.claim()
  other=PostgresConversationRepository(self.settings,pool_size=2)
  try:
   messages=(Message(role=Role.USER,content='test'),Message(role=Role.ASSISTANT,content='mock result',agent_id='planner',provider_id='mock'))
   claim.scoped.append_messages(room,messages,expected_version=0)
   again,row=acquire(other,room,key,payload,'messages');self.assertIsNone(again)
   self.assertEqual(replay(other,room,row).messages[0].content,'mock result')
   self.assertEqual(status(other,room,key)['status'],'completed')
   with self.assertRaises(ExecutionConflictError):acquire(other,room,key,TurnRequest(prompt='changed'),'messages')
  finally:claim.finish();other.close()
 def test_expired_owner_never_commits_after_manual_release(self):
  room,key,payload,claim=self.claim();claim.stop.set();claim.thread.join()
  with self.repo._transaction() as c:c.execute(sql.SQL("UPDATE {}.executions SET lease_until=clock_timestamp()-interval '1 second' WHERE request_id=%s").format(self.repo._schema),(str(key),))
  self.assertEqual(status(self.repo,room,key)['status'],'unknown');interrupt(self.repo,room,key)
  successor,_=acquire(self.repo,room,uuid.uuid4(),payload,'messages')
  try:
   with self.assertRaises(ExecutionConflictError):claim.scoped.append_messages(room,(Message(role=Role.USER,content='stale'),),expected_version=0)
   successor.scoped.append_messages(room,(Message(role=Role.USER,content='manual'),),expected_version=0)
   self.assertEqual(self.repo.get(room).messages[0].content,'manual')
  finally:claim.finish();successor.finish()
 def test_ciphertext_shared_and_wrong_key_rejected(self):
  with tempfile.TemporaryDirectory() as folder:
   key=Path(folder)/'key';key.write_bytes(Fernet.generate_key())
   vault=PostgresCredentialVault(self.repo,key)
   with vault.locked() as store:store['test-marker']='fake-auth-only'
   with PostgresCredentialVault(self.repo,key).locked() as store:self.assertEqual(store['test-marker'],'fake-auth-only')
   with self.repo._transaction() as c:
    data=c.execute(sql.SQL("SELECT ciphertext FROM {}.oauth_state").format(self.repo._schema)).fetchone()['ciphertext']
    self.assertNotIn(b'fake-auth-only',bytes(data))
   key.write_bytes(Fernet.generate_key())
   with self.assertRaises(ChatGPTError):
    with PostgresCredentialVault(self.repo,key).locked():pass
   # Each auth test owns a fresh namespace row so another key is never adopted.
   with self.repo._transaction() as c:c.execute(sql.SQL('DELETE FROM {}.oauth_state').format(self.repo._schema))
 def test_exchange_claim_survives_outer_state_rollback(self):
  with tempfile.TemporaryDirectory() as folder:
   key=Path(folder)/'key';key.write_bytes(Fernet.generate_key());vault=PostgresCredentialVault(self.repo,key)
   payload={'grant_type':'authorization_code','code':'fake-code-'+uuid.uuid4().hex}
   try:
    with vault.locked():vault.guard_exchange(payload);raise RuntimeError('simulated lost response')
   except RuntimeError:pass
   with self.assertRaises(ChatGPTError):
    with vault.locked():vault.guard_exchange(payload)
