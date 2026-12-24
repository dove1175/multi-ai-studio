"""Workflow phases across independent repositories on a disposable database."""
import os
import unittest
from dataclasses import replace
from uuid import uuid4
from fastapi.testclient import TestClient
from psycopg import sql
from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.services.workflows import WorkflowStore
from tests import test_orchestration as shared

@unittest.skipUnless(os.environ.get('STUDIO_COURT_TEST_PORT'), 'requires disposable test DB port')
class WorkflowPostgresTests(shared.OrchestrationTests):

    def setUp(self):
        settings = PostgresSettings(host='127.0.0.1', port=int(os.environ['STUDIO_COURT_TEST_PORT']), database='court_test', user='court_test', password='court_test_only', schema_name='workflow_test_' + uuid4().hex)
        self.repo = PostgresConversationRepository(settings, pool_size=4)
        self.repo.initialize_schema()
        self.other = PostgresConversationRepository(settings, pool_size=4)

        def cleanup():
            with self.repo._transaction() as c:
                c.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(self.repo._schema))
            self.other.close()
            self.repo.close()
        self.addCleanup(cleanup)
        from unittest.mock import patch
        from multi_ai_studio.providers.mock import MockProvider
        self.client = TestClient(create_app(Settings(), self.repo, chatgpt_sessions=object()), base_url='http://127.0.0.1', client=('127.0.0.1', 50000))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.second = TestClient(create_app(Settings(), self.other, chatgpt_sessions=object()), base_url='http://127.0.0.1', client=('127.0.0.1', 50001))
        self.second.__enter__()
        self.addCleanup(self.second.__exit__, None, None, None)
        self.room = self.repo.create().conversation_id
        self.path = '/conversations/' + self.room + '/orchestrations'
        self.repo.save_court(self.room, replace(self.repo.get_court(self.room), execution_order=('yeonguijeong', 'jwauijeong', 'gongjo')))
        self.requests = []
        old = MockProvider.generate

        def record(provider, request):
            self.requests.append(request)
            return old(provider, request)
        patcher = patch.object(MockProvider, 'generate', record)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cross_repository_phase_replay_and_restore(self):
        body = {'request_id': str(uuid4()), 'prompt': '동일 질문', 'config_version': 1, 'mode': 'supervisor'}
        result = self.stream(self.path + '/start/stream', body)
        key = result['workflow_id']
        replay = self.second.post(self.path + '/start/stream', json=body)
        self.assertEqual(replay.status_code, 200)
        self.assertIn(key, replay.text)
        self.assertEqual(len(self.requests), 1)
        restored = self.second.get(self.path + '/' + key).json()
        self.assertEqual(restored['stage'], 'plan_review')
        self.repo.save_court(self.room, replace(self.repo.get_court(self.room), execution_order=('ijo',)))
        approved = {'request_id': str(uuid4()), 'version': 1, 'approved': True}
        response = self.second.post(self.path + '/' + key + '/workers/stream', json=approved)
        self.assertIn('meeting_completed', response.text)
        after = self.get(key)
        self.assertEqual(after['stage'], 'reports_review')
        self.assertEqual(after['workers'], ['jwauijeong', 'gongjo'])
        self.assertEqual(len(self.requests), 3)
        replay = self.client.post(self.path + '/' + key + '/workers/stream', json=approved)
        self.assertIn('meeting_completed', replay.text)
        self.assertEqual(len(self.requests), 3)
        stale = self.client.post(self.path + '/' + key + '/workers/stream', json={**approved, 'request_id': str(uuid4())})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(len(self.requests), 3)
        self.phase(key, 'final', 2)
        self.assertEqual(len(self.requests), 4)
        self.assertEqual(self.second.get(self.path + '/' + key).json()['measurement']['observed_calls'], 4)
        self.assertEqual(self.repo.get(self.room), self.other.get(self.room))
        self.assertEqual(self.client.post(self.path + '/' + key + '/decision', json={'version': 3, 'decision': '검토 보류'}).status_code, 200)
        self.assertEqual(WorkflowStore(self.other).get(self.room, key)['king_decision'], '검토 보류')

    def test_workflow_and_messages_rollback_together(self):
        from unittest.mock import patch
        from multi_ai_studio.services.workflows import PhaseRepository
        with patch.object(PhaseRepository, 'commit', side_effect=RuntimeError('test transaction failure')):
            response = self.client.post(self.path + '/start/stream', json={'request_id': str(uuid4()), 'prompt': 'rollback', 'config_version': 1, 'mode': 'single', 'single_office': 'gongjo'})
        self.assertIn('meeting_failed', response.text)
        self.assertEqual(self.repo.get(self.room).messages, ())
        state = self.client.get(self.path).json()['items'][0]
        self.assertEqual(state['stage'], 'new')
        self.assertEqual(state['version'], 0)
        self.assertEqual(state['measurement']['observed_calls'], 1)
        self.assertEqual(state['attempts'][0]['state'], 'failed')


    def test_created_time_sort_survives_repository_restart_and_preserves_turn_order(self):
        from datetime import datetime,UTC,timedelta
        from multi_ai_studio.domain.models import Message,Role
        first=self.start('single',single_office='gongjo')['workflow_id']
        second=self.start('single',single_office='gongjo')['workflow_id']
        base=datetime(2026,12,24,tzinfo=UTC)
        # Invert insertion and version to prove the SELECT orders creation time.
        with self.repo._transaction() as c:
            c.execute(sql.SQL('UPDATE {}.workflows SET created_at=%s WHERE workflow_id=%s').format(self.repo._schema),(base+timedelta(seconds=1),first))
            c.execute(sql.SQL('UPDATE {}.workflows SET created_at=%s WHERE workflow_id=%s').format(self.repo._schema),(base,second))
        before=self.repo.get(self.room)
        self.assertEqual([w['workflow_id'] for w in self.second.get(self.path).json()['items']],[first,second])
        for question in ['q1','q2']:
            snapshot=self.repo.get(self.room)
            self.repo.append_messages(self.room,(Message(role=Role.USER,content=question),Message(role=Role.ASSISTANT,content='summary',agent_id='sagwan',office_name='사관',provider_id='mock')),expected_version=snapshot.version)
        records=self.repo.list_annals(self.room);newer,older=records[1],records[0]
        with self.repo._transaction() as c:
            for record,date in [(newer,base+timedelta(seconds=1)),(older,base)]:
                c.execute(sql.SQL('UPDATE {}.annals SET created_at=%s WHERE annal_id=%s').format(self.repo._schema),(date,record.annal_id))
        snapshot=self.repo.get(self.room)
        restarted=PostgresConversationRepository(self.repo._settings,pool_size=2)
        try:
            restarted.initialize_schema()
            self.assertEqual([a.annal_id for a in restarted.list_annals(self.room)],[newer.annal_id,older.annal_id])
            self.assertEqual([w['workflow_id'] for w in WorkflowStore(restarted).list(self.room)],[first,second])
            self.assertEqual(restarted.get(self.room),snapshot)
            self.assertEqual(snapshot.messages[:len(before.messages)],before.messages)
        finally:restarted.close()

    def test_active_execution_prevents_human_edit_on_other_instance(self):
        from multi_ai_studio.services.distributed import acquire
        from multi_ai_studio.api.schemas import TurnRequest
        key=self.start()['workflow_id'];claim,_=acquire(self.repo,self.room,uuid4(),TurnRequest(prompt='guard only'),'test')
        try:
            blocked=self.second.post(self.path+'/'+key+'/reject',json={'version':1,'reason':'concurrent edit'})
            self.assertEqual(blocked.status_code,409)
            self.assertEqual(self.get(key)['version'],1)
        finally:claim.finish()

    def test_two_human_edits_use_compare_and_swap(self):
        from concurrent.futures import ThreadPoolExecutor
        key=self.start()['workflow_id'];body={'version':1,'tasks':[{'office_id':i,'task':'질문만으로 독립 분석','depends_on':[]} for i in ['jwauijeong','gongjo']]}
        with ThreadPoolExecutor(2) as pool:
            responses=list(pool.map(lambda client:client.patch(self.path+'/'+key+'/plan',json=body),[self.client,self.second]))
        self.assertEqual(sorted(r.status_code for r in responses),[200,409])
        self.assertEqual(len(self.get(key)['plan_reviews']),1)
