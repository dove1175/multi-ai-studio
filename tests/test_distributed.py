import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock
from multi_ai_studio.services.distributed import fence,ScopedRepository
from multi_ai_studio.domain.exceptions import ExecutionConflictError
class DistributedFenceTests(unittest.TestCase):
 def test_unconfirmed_or_old_owner_cannot_commit(self):
  from psycopg import sql
  repo=SimpleNamespace(_schema=sql.Identifier('test'))
  claim=SimpleNamespace(request_id='test',owner='owner')
  for row in [None,{'state':'interrupted','owner':'owner','live':True},{'state':'running','owner':'other','live':True},{'state':'running','owner':'owner','live':False}]:
   conn=MagicMock();conn.execute.return_value.fetchone.return_value=row
   with self.subTest(row=row),self.assertRaises(ExecutionConflictError):fence(repo,conn,claim)
 def test_live_owner_can_reach_atomic_commit(self):
  from psycopg import sql
  conn=MagicMock();conn.execute.return_value.fetchone.return_value={'state':'running','owner':'owner','live':True}
  fence(SimpleNamespace(_schema=sql.Identifier('test')),conn,SimpleNamespace(request_id='test',owner='owner'))
 def test_scoped_execution_never_writes_another_room(self):
  repo=MagicMock();scoped=ScopedRepository(repo,SimpleNamespace(room='one'))
  with self.assertRaises(ExecutionConflictError):scoped.append_messages('other',(),expected_version=0)
  repo.append_messages.assert_not_called()
