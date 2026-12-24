import json, unittest
from dataclasses import replace
from uuid import uuid4
from unittest.mock import patch
from fastapi.testclient import TestClient
from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.domain.models import Role, GenerationResult

class OrchestrationTests(unittest.TestCase):

    def setUp(self):
        self.repo = InMemoryConversationRepository()
        self.client = TestClient(create_app(Settings(), self.repo, chatgpt_sessions=object()), base_url='http://127.0.0.1', client=('127.0.0.1', 50000))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        room = self.repo.create()
        self.room = room.conversation_id
        self.path = '/conversations/' + self.room + '/orchestrations'
        c = self.repo.get_court(self.room)
        self.repo.save_court(self.room, replace(c, execution_order=('yeonguijeong', 'jwauijeong', 'gongjo')))
        self.requests = []
        old = MockProvider.generate

        def record(provider, request):
            self.requests.append(request)
            return old(provider, request)
        patcher = patch.object(MockProvider, 'generate', record)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stream(self, path, body):
        response = self.client.post(path, json=body)
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertEqual(events[-1]['type'], 'meeting_completed', events[-1].get('error', {}))
        return events[-1]

    def start(self, mode='supervisor', **extra):
        return self.stream(self.path + '/start/stream', dict(request_id=str(uuid4()), prompt='배포 장애를 검토해 주세요.', config_version=1, mode=mode, **extra))

    def get(self, key):
        return self.client.get(self.path + '/' + key).json()

    def phase(self, key, phase, version):
        return self.stream(self.path + '/' + key + '/' + phase + '/stream', {'request_id': str(uuid4()), 'version': version, 'approved': True})

    def test_single_does_not_receive_other_answers(self):
        result = self.start('single', single_office='gongjo')
        state = self.get(result['workflow_id'])
        self.assertEqual(state['stage'], 'single_review')
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0].agent.agent_id, 'gongjo')
        self.assertFalse(any((m.role is Role.ASSISTANT for m in self.requests[0].messages)))
        self.assertEqual(state['measurement']['observed_calls'], 1)
        self.assertIsNone(state['measurement']['prompt_tokens'])

    def test_hierarchy_waits_for_human_and_isolates_workers(self):
        key = self.start()['workflow_id']
        state = self.get(key)
        self.assertEqual(state['stage'], 'plan_review')
        self.assertEqual(len(self.requests), 1)
        wrong = self.client.post(self.path + '/' + key + '/final/stream', json={'request_id': str(uuid4()), 'version': 1, 'approved': True})
        self.assertEqual(wrong.status_code, 409)
        not_approved = self.client.post(self.path + '/' + key + '/workers/stream', json={'request_id': str(uuid4()), 'version': 1, 'approved': False})
        self.assertEqual(not_approved.status_code, 422)
        self.phase(key, 'workers', 1)
        state = self.get(key)
        self.assertEqual(state['stage'], 'reports_review')
        self.assertEqual(len(self.requests), 3)
        for request in self.requests[1:3]:
            payload = json.loads(request.messages[-1].content)
            self.assertNotIn('actual_reports', payload)
            self.assertNotIn('assignable_offices', payload)
            self.assertFalse(any((m.role is Role.ASSISTANT for m in request.messages)))
        self.phase(key, 'final', 2)
        state = self.get(key)
        self.assertEqual(state['stage'], 'final_review')
        self.assertEqual(len(self.requests), 4)
        sources = json.loads(self.requests[-1].messages[-1].content)['actual_reports']
        self.assertEqual([s['office_name'] for s in sources], ['좌의정', '공조판서'])
        self.assertEqual([s['assigned_task'] for s in sources], [state['tasks'][office] for office in state['workers']])
        self.assertEqual({s['message_id'] for s in sources}, set(state['outputs']['reports_review']))
        self.assertEqual(state['measurement']['observed_calls'], 4)
        self.assertEqual(self.client.post(self.path + '/' + key + '/decision', json={'version': 3, 'decision': '추가 근거를 확인한 뒤 결정'}).status_code, 200)
        self.assertEqual(self.get(key)['stage'], 'decided')
        self.assertEqual(len(self.requests), 4)

    def test_bad_supervisor_plan_has_no_repair_or_worker_calls(self):
        with patch.object(MockProvider, 'generate', return_value=GenerationResult(content='{"tasks":[{"office_id":"not-a-real-office","task":"invent"}]}', provider_id='mock', model_name='mock-v1')) as calls:
            response = self.client.post(self.path + '/start/stream', json={'request_id': str(uuid4()), 'prompt': 'x', 'config_version': 1, 'mode': 'supervisor'})
            self.assertIn('meeting_failed', response.text)
            self.assertEqual(calls.call_count, 1)
        self.assertEqual(self.repo.get(self.room).messages, ())

    def test_legacy_sequential_still_receives_previous_answers(self):
        response = self.client.post('/conversations/' + self.room + '/court/meetings', json={'prompt': 'sequential', 'config_version': 1})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any((m.role is Role.ASSISTANT for m in self.requests[-1].messages)))

    def test_approval_requires_boolean_true_and_stale_decision_is_blocked(self):
        key = self.start()['workflow_id']
        for value in [False, 1, 'true', None]:
            response = self.client.post(self.path + '/' + key + '/workers/stream', json={'request_id': str(uuid4()), 'version': 1, 'approved': value})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(len(self.requests), 1)
        response = self.client.post(self.path + '/' + key + '/decision', json={'version': 1, 'decision': 'too early'})
        self.assertEqual(response.status_code, 409)

    def test_existing_assistant_history_never_enters_new_single_or_plan(self):
        from multi_ai_studio.domain.models import Message
        self.repo.append_messages(self.room, (Message(role=Role.USER, content='old'), Message(role=Role.ASSISTANT, content='OLD_FOREIGN_OPINION', agent_id='ijo')), expected_version=0)
        self.start('single', single_office='gongjo')
        self.start()
        for request in self.requests:
            self.assertNotIn('OLD_FOREIGN_OPINION', ''.join((m.content for m in request.messages)))

    def test_hierarchical_mock_markdown_has_actual_newlines_and_human_names(self):
        key = self.start('single', single_office='gongjo')['workflow_id']
        report = self.get(key)['reports']['single_review'][0]
        self.assertTrue(report['content'].startswith('## 공조판서 검토\n\n'))
        self.assertNotIn('gongjo', report['content'])
        self.assertNotIn('\\n', report['content'])

    def test_duplicate_missing_extra_and_truncated_plans_stop_without_repair(self):
        cases = [
            ('{"tasks":[{"office_id":"gongjo","task":"x"},{"office_id":"gongjo","task":"y"}]}', 'stop'),
            ('{"tasks":[{"office_id":"gongjo","task":"x"}]}', 'stop'),
            ('{"tasks":[{"office_id":"gongjo","task":"x","extra":"bad"}]}', 'stop'),
            ('{}', 'length'),
        ]
        for content, reason in cases:
            with self.subTest(reason=reason, content=content):
                with patch.object(MockProvider, 'generate', return_value=GenerationResult(content=content, provider_id='mock', model_name='mock-v1', finish_reason=reason)) as calls:
                    response = self.client.post(self.path+'/start/stream',json={'request_id':str(uuid4()),'prompt':'plan check','config_version':1,'mode':'supervisor'})
                self.assertIn('invalid_supervisor_assignment', response.text)
                self.assertEqual(calls.call_count, 1)
                self.assertEqual(self.repo.get(self.room).messages, ())

    def test_provided_token_counters_and_call_durations_are_observed(self):
        with patch.object(MockProvider, 'generate', return_value=GenerationResult(content='검토 결과', provider_id='mock', model_name='mock-v1', prompt_tokens=12, completion_tokens=8, reasoning_tokens=3)):
            key = self.start('single', single_office='gongjo')['workflow_id']
        state = self.get(key)
        self.assertEqual(state['measurement']['prompt_tokens'], 12)
        self.assertEqual(state['measurement']['completion_tokens'], 8)
        self.assertEqual(state['measurement']['missing_usage_calls'], 0)
        observation = state['attempts'][0]['observations'][0]
        self.assertGreaterEqual(observation['elapsed_ms'], 0)
        self.assertEqual(observation['reasoning_tokens'], 3)
        self.assertGreaterEqual(state['phase_metrics']['single_review']['server_elapsed_ms'], observation['elapsed_ms'])


    def dependent_start(self):
        content=json.dumps({'tasks':[
            {'office_id':'jwauijeong','task':'원래 질문으로 위험 요소를 독립 분석하세요.','depends_on':[]},
            {'office_id':'gongjo','task':'Gemini의 선행 답변을 검토해 수정하세요.','depends_on':['jwauijeong']},
        ]},ensure_ascii=False)
        with patch.object(MockProvider,'generate',return_value=GenerationResult(content=content,provider_id='mock',model_name='mock-v1')) as calls:
            key=self.start()['workflow_id']
            self.assertEqual(calls.call_count,1)
        return key

    def test_dependent_assignment_blocks_before_calls_and_edit_requires_new_approval(self):
        key=self.dependent_start();before=self.repo.get(self.room).messages
        state=self.get(key);self.assertEqual(len(state['plan_issues']),1)
        with patch.object(MockProvider,'generate') as calls:
            blocked=self.client.post(self.path+'/'+key+'/workers/stream',json={'request_id':str(uuid4()),'version':1,'approved':True})
            self.assertEqual(blocked.status_code,409);self.assertEqual(blocked.json()['error']['code'],'assignment_review_required');calls.assert_not_called()
        tasks=[{'office_id':office,'task':'원래 질문의 인프라 위험을 독립 분석하세요.','depends_on':[]} for office in state['workers']]
        with patch.object(MockProvider,'generate') as calls:
            edited=self.client.patch(self.path+'/'+key+'/plan',json={'version':1,'tasks':tasks,'notes':'선행 답변 없이 수행하도록 수정'})
            self.assertEqual(edited.status_code,200);calls.assert_not_called()
        self.assertEqual(edited.json()['version'],2);self.assertEqual(edited.json()['plan_issues'],[])
        self.assertEqual(self.repo.get(self.room).messages,before)
        stale=self.client.post(self.path+'/'+key+'/workers/stream',json={'request_id':str(uuid4()),'version':1,'approved':True})
        self.assertEqual(stale.status_code,409)
        self.phase(key,'workers',2);self.assertEqual(self.get(key)['stage'],'reports_review')
        self.assertEqual(self.get(key)['plan_reviews'][0]['action'],'edit')

    def test_plan_rejection_preserves_original_report_and_never_calls_workers(self):
        key=self.dependent_start();before=self.repo.get(self.room)
        with patch.object(MockProvider,'generate') as calls:
            response=self.client.post(self.path+'/'+key+'/reject',json={'version':1,'reason':'미생성 답변에 의존함'})
            self.assertEqual(response.status_code,200);self.assertEqual(response.json()['stage'],'rejected')
            blocked=self.client.post(self.path+'/'+key+'/workers/stream',json={'request_id':str(uuid4()),'version':2,'approved':True})
            self.assertEqual(blocked.status_code,409);calls.assert_not_called()
        self.assertEqual(self.repo.get(self.room),before)
        self.assertEqual(self.client.patch(self.path+'/'+key+'/plan',json={'version':2,'tasks':[]}).status_code,422)

    def test_role_reference_is_data_in_hierarchy_but_single_and_sequential_keep_prompt(self):
        c=self.repo.get_court(self.room);marker='좌의정의 답변을 검토하고 보완하세요. CUSTOM_REFERENCE'
        self.repo.save_court(self.room,replace(c,appointments=tuple(replace(a,system_prompt=marker) if a.office_id=='gongjo' else a for a in c.appointments)))
        # setUp saved v1, this edit saves v2.
        result=self.stream(self.path+'/start/stream',{'request_id':str(uuid4()),'prompt':'질문','mode':'supervisor','config_version':2})
        key=result['workflow_id'];self.assertTrue(any(c['office_id']=='gongjo' for c in self.get(key)['role_conflicts']))
        self.phase(key,'workers',1)
        worker=next(r for r in self.requests if r.agent.agent_id=='gongjo')
        self.assertNotIn(marker,worker.agent.system_prompt)
        self.assertEqual(json.loads(worker.messages[-1].content)['role_reference'],marker)
        self.assertFalse(any(m.role is Role.ASSISTANT for m in worker.messages))
        self.requests.clear()
        self.stream(self.path+'/start/stream',{'request_id':str(uuid4()),'prompt':'질문','mode':'single','single_office':'gongjo','config_version':2})
        self.assertIn(marker,self.requests[-1].agent.system_prompt)

    def test_not_performed_and_unstructured_reports_are_not_normal_completions(self):
        key=self.start()['workflow_id'];old=MockProvider.generate
        def reports(provider,request):
            if request.agent.agent_id=='gongjo':
                return GenerationResult(content=json.dumps({'status':'not_performed','content':'필수 자료가 없어 수행하지 못했습니다.','reason':'업무 입력 누락'},ensure_ascii=False),provider_id='mock',model_name='mock-v1')
            return GenerationResult(content='분석을 진행했습니다.',provider_id='mock',model_name='mock-v1')
        with patch.object(MockProvider,'generate',reports):self.phase(key,'workers',1)
        state=self.get(key);outcomes=state['report_outcomes']
        self.assertEqual({outcome['status'] for outcome in outcomes.values()},{'not_performed','needs_review'})
        self.phase(key,'final',2)
        source=json.loads(self.requests[-1].messages[-1].content)['actual_reports']
        self.assertEqual({r['execution_status']['status'] for r in source},{'not_performed','needs_review'})
        self.assertEqual(self.get(key)['measurement']['observed_calls'],4)

    def test_local_dependency_checks_are_conservative_and_have_no_remote_validation(self):
        from multi_ai_studio.services.orchestration import has_dependency,report_transform
        from multi_ai_studio.domain.models import Message
        for text in ['앞선 답변을 검토하세요.','Gemini의 의견을 바탕으로 검증','좌의정 보고를 검토하세요.','Review the previous agent output.','Compare Groq response with GPT answer.']:
            self.assertTrue(has_dependency(text),text)
        for text in ['서버 응답 지연 원인을 독립적으로 분석하세요.','다른 신하의 답변 없이 독립 분석하세요.','원래 질문만으로 인덱스를 제안하세요.']:
            self.assertFalse(has_dependency(text),text)
        state={};message=Message(role=Role.ASSISTANT,content='앞선 답변이 없어 업무를 수행할 수 없습니다.',agent_id='gongjo')
        report_transform(state)(message)
        self.assertEqual(state['report_outcomes'][message.message_id]['status'],'not_performed')


    def test_claimed_completed_with_refusal_text_still_requires_review(self):
        from multi_ai_studio.services.orchestration import report_transform
        from multi_ai_studio.domain.models import Message
        state={};message=Message(role=Role.ASSISTANT,content=json.dumps({'status':'completed','content':'입력이 없어서 업무를 수행하지 못했습니다.','reason':''},ensure_ascii=False))
        report_transform(state)(message)
        self.assertEqual(state['report_outcomes'][message.message_id]['status'],'needs_review')
