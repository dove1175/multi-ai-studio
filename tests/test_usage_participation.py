"""Network-free usage/participation scenarios. Providers are deterministic test doubles."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.court import default_court
from multi_ai_studio.domain.exceptions import ProviderQuotaExhaustedError, ProviderRateLimitError, ProviderOutputLimitError
from multi_ai_studio.domain.models import GenerationResult
from multi_ai_studio.domain.usage import UsageCall, account_scope, summarize
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.providers.quota import check_quota
from multi_ai_studio.providers.timely import TimelyProvider
from multi_ai_studio.repositories.memory import InMemoryConversationRepository


class UsageParticipationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('httpx.HTTPTransport.handle_request', side_effect=AssertionError('Real HTTP forbidden')))
        self.repo = InMemoryConversationRepository()
        self.client = self.enterContext(TestClient(create_app(Settings(timely_api_key='fake-test-only'), self.repo,
            chatgpt_sessions=object()), base_url='http://127.0.0.1', client=('127.0.0.1', 50000)))
        self.room = self.repo.create().conversation_id
        self.path = f'/conversations/{self.room}/court'

    def select_school(self, order=('yeonguijeong', 'jwauijeong')):
        config = default_court()
        appointments = tuple(replace(item, provider_id='timely', model_name='test-school')
            if item.office_id in order else item for item in config.appointments)
        return self.repo.save_court(self.room, replace(config, appointments=appointments, execution_order=order))

    def meeting(self, version):
        return self.client.post(self.path+'/meetings', json={'prompt':'Mock transport only', 'config_version':version})

    def test_empty_new_room_can_save_but_never_generate(self):
        self.assertEqual(self.repo.get_court(self.room).execution_order, ())
        config = self.client.get(self.path).json()
        with patch.object(MockProvider, 'generate', side_effect=AssertionError('No selected offices')):
            saved = self.client.put(self.path, json=config).json()
            self.assertEqual(self.meeting(saved['version']).status_code, 409)
        self.assertEqual(self.repo.list_usage(), ())

    def test_running_snapshot_changes_only_next_meeting(self):
        saved = self.repo.save_court(self.room, replace(default_court(), execution_order=('gongjo','ijo')))
        original = MockProvider.generate
        calls = []
        def generate(provider, request):
            calls.append(request.agent.agent_id)
            if len(calls) == 1:
                config = self.client.get(self.path).json()
                config['execution_order'] = ['hojo']
                self.assertEqual(self.client.put(self.path, json=config).status_code, 200)
            return original(provider, request)
        with patch.object(MockProvider, 'generate', generate):
            self.assertEqual(self.meeting(saved.version).status_code, 200)
            self.assertEqual(calls, ['gongjo','ijo'])
            self.assertEqual(self.meeting(saved.version+1).status_code, 200)
            self.assertEqual(calls, ['gongjo','ijo','hojo'])
        self.assertEqual(self.client.get('/usage').json()['groups'], [])

    def test_observed_usage_survives_failed_turn_and_room_deletion(self):
        saved = self.select_school()
        result = GenerationResult('test answer', 'timely', 'actual-returned-model', prompt_tokens=11,
                                  completion_tokens=7, reasoning_tokens=3)
        with patch.object(TimelyProvider, 'generate', side_effect=[result, ProviderRateLimitError('safe')]) as generate:
            self.assertEqual(self.meeting(saved.version).status_code, 429)
            self.assertEqual(generate.call_count, 2)
        self.assertEqual(self.repo.get(self.room).messages, ())
        calls = self.repo.list_usage()
        self.assertEqual([call.outcome for call in calls], ['completed', 'rate_limit'])
        self.assertEqual(calls[0].model_name, 'actual-returned-model')
        self.assertIsNone(self.repo.get_usage_block('school:timely'))
        totals = self.client.get('/usage').json()['groups']
        self.assertEqual(totals[0]['cumulative']['prompt_tokens'], 11)
        self.assertEqual(totals[1]['cumulative']['unknown_reasoning_tokens'], 1)
        self.client.delete('/conversations/'+self.room)
        self.assertEqual(len(self.repo.list_usage()), 2)

    def test_confirmed_exhaustion_is_persistent_shared_and_requires_explicit_recovery(self):
        saved = self.select_school()
        reset = datetime.now(UTC) + timedelta(days=1)
        with patch.object(TimelyProvider, 'generate', side_effect=ProviderQuotaExhaustedError(reset)) as generate:
            response = self.meeting(saved.version)
            self.assertEqual(response.json()['error']['code'], 'provider_quota_exhausted')
            self.assertEqual(generate.call_count, 1)
        state = self.client.get(self.path+'/usage').json()['offices']
        self.assertTrue(all(item['block'] for item in state[:2]))
        self.assertEqual(state[0]['block']['reset_at'], reset.isoformat())
        with patch.object(TimelyProvider, 'generate', side_effect=AssertionError('Blocked generation')):
            self.assertEqual(self.meeting(saved.version).status_code, 409)
            path = self.path+'/offices/yeonguijeong/return'
            self.assertFalse(self.client.post(path, json={}).json()['returned'])
            self.assertIsNotNone(self.repo.get_usage_block('school:timely'))
            self.assertTrue(self.client.post(path, json={'recovery_confirmed':True}).json()['returned'])
        with patch.object(TimelyProvider, 'generate', return_value=GenerationResult('recovered', 'timely')) as generate:
            self.assertEqual(self.meeting(saved.version).status_code, 200)
            self.assertEqual(generate.call_count, 2)

    def test_output_budget_is_not_account_exhaustion_and_keeps_returned_usage(self):
        saved = self.select_school(('yeonguijeong',))
        error = ProviderOutputLimitError('timely', 'length', 100,
            usage={'prompt_tokens':4,'completion_tokens':100,'completion_tokens_details':{'reasoning_tokens':100}})
        with patch.object(TimelyProvider, 'generate', side_effect=error):
            self.assertEqual(self.meeting(saved.version).status_code, 502)
        call = self.repo.list_usage()[0]
        self.assertEqual((call.prompt_tokens,call.completion_tokens,call.reasoning_tokens), (4,100,100))
        self.assertIsNone(self.repo.get_usage_block('school:timely'))

    def test_confirmed_exhaustion_stream_has_departure_and_no_next_generation(self):
        from uuid import uuid4
        saved = self.select_school()
        with patch.object(TimelyProvider, 'generate', side_effect=ProviderQuotaExhaustedError()) as generate:
            response = self.client.post(self.path+'/meetings/stream', json={
                'prompt':'Mock only', 'config_version':saved.version, 'request_id':str(uuid4())})
        self.assertEqual(generate.call_count, 1)
        import json
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertTrue(any(event.get('type') == 'agent_failed' and event.get('limit_exceeded') is True for event in events))
        self.assertIsNotNone(self.repo.get_usage_block('school:timely'))
        self.assertEqual(self.repo.list_usage()[0].outcome, 'quota_exhausted')

    def test_periods_unknown_counters_accounts_and_idempotent_calls(self):
        now = datetime(2026,12,20,12,tzinfo=UTC)
        first = UsageCall(self.room,'ijo','chatgpt','model','personal:chatgpt:account-a', created_at=now,
            prompt_tokens=12, completion_tokens=8, reasoning_tokens=None)
        self.repo.record_usage(first)
        self.repo.record_usage(first)
        self.repo.record_usage(replace(first,call_id='week',created_at=now-timedelta(days=1), reasoning_tokens=0))
        self.repo.record_usage(replace(first,call_id='old',created_at=now-timedelta(days=8)))
        self.repo.record_usage(replace(first,call_id='other',account_scope='personal:chatgpt:account-b'))
        self.repo.record_usage(replace(first,call_id='mock',provider_id='mock'))
        groups = summarize(self.repo.list_usage(),now)
        self.assertEqual(len(groups), 2)
        totals = groups[0]
        self.assertEqual([totals[period]['calls'] for period in ('daily','weekly','cumulative')], [1,2,3])
        self.assertEqual(totals['weekly']['unknown_reasoning_tokens'],1)
        self.assertEqual(totals['weekly']['prompt_tokens'],24)
        self.assertNotEqual(account_scope('chatgpt','a'), account_scope('chatgpt','b'))
        self.assertEqual(account_scope('timely'), account_scope('timely_claude'))

    def test_only_structured_quota_evidence_can_depart_no_retry_time_guess(self):
        for body in ({'error':{'message':'quota exhausted'}}, {'error':{'status':'RESOURCE_EXHAUSTED'}},
                     {'error':{'code':'rate_limit_exceeded'}}, {'error':'insufficient_quota'}):
            check_quota(httpx.Response(429, json=body, headers={'Retry-After':'3600'}))
        for body in ({'error':{'code':'insufficient_quota'}}, {'error':{'type':'insufficient_quota'}}):
            with self.assertRaises(ProviderQuotaExhaustedError) as caught:
                check_quota(httpx.Response(429,json=body,headers={'Retry-After':'3600'}))
            self.assertIsNone(caught.exception.reset_at)

    def test_pending_call_is_counted_as_unknown_not_free_or_zero(self):
        self.repo.record_usage(UsageCall(self.room,'ijo','gemini','model',account_scope('gemini')))
        totals = summarize(self.repo.list_usage())[0]['cumulative']
        self.assertEqual((totals['calls'],totals['unknown_calls']), (1,1))
