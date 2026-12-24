"""Read-only ordering, source rows and turn order stay intact."""
import unittest
from datetime import datetime,UTC,timedelta
from dataclasses import replace
from uuid import uuid4
from multi_ai_studio.services.workflows import WorkflowStore
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.domain.annals import Annal
from multi_ai_studio.domain.models import Message,Role

class OrderingTests(unittest.TestCase):
 def test_memory_lists_use_creation_time_not_insertion_or_turn_version(self):
  repo=InMemoryConversationRepository();room=repo.create().conversation_id;store=WorkflowStore(repo)
  old,new=str(uuid4()),str(uuid4());base=datetime(2026,12,24,tzinfo=UTC)
  store.create(room,new,{'stage':'new'});store.create(room,old,{'stage':'new'})
  repo._workflows[new]['created_at']=base+timedelta(seconds=1);repo._workflows[old]['created_at']=base
  self.assertEqual([w['workflow_id'] for w in WorkflowStore(repo).list(room)],[new,old])
  self.assertEqual(WorkflowStore(repo).get(room,new)['created_at'],base+timedelta(seconds=1))
  def annal(version,date):return Annal(conversation_id=room,turn_version=version,question='q',summary='s',minister_opinions=(),created_at=date)
  newest,older=annal(1,base+timedelta(seconds=1)),annal(2,base)
  repo._annals[room]=(older,newest)
  self.assertEqual(repo.list_annals(room),(newest,older));self.assertEqual(repo._annals[room],(older,newest))
  messages=(Message(role=Role.USER,content='first'),Message(role=Role.ASSISTANT,content='answer'),Message(role=Role.USER,content='second'))
  repo.append_messages(room,messages,expected_version=0)
  self.assertEqual(repo.get(room).messages,messages)
