"""Historian and room-management checks with deterministic, network-free adapters."""

import json
import unittest
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.court import default_court, execution_plan
from multi_ai_studio.domain.models import GenerationResult, Message, Role
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.repositories.memory import InMemoryConversationRepository


class AnnalsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("No real HTTP")))
        self.repo = InMemoryConversationRepository()
        self.client = self.enterContext(TestClient(create_app(Settings(), self.repo),
            base_url="http://127.0.0.1", client=("127.0.0.1", 50000)))
        self.id = self.client.post("/conversations").json()["conversation_id"]
        self.path = f"/conversations/{self.id}"

    def enable(self, order=None, auto=True):
        config = self.client.get(self.path + "/court").json()
        config.update(auto_summary=auto)
        if order is None:
            config["execution_order"] = ["yeonguijeong", "jwauijeong"]
        if order is not None:
            config["execution_order"] = order
        response = self.client.put(self.path + "/court", json=config)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["version"]

    def run_meeting(self, version=0, stream=False):
        payload = {"prompt": "  첫 질문\n  함께 논의  ", "config_version": version}
        if stream:
            payload["request_id"] = str(uuid4())
        return self.client.post(self.path + "/court/meetings" + ("/stream" if stream else ""), json=payload)

    def test_defaults_off_title_uses_first_question_without_extra_calls(self):
        self.assertFalse(self.client.get(self.path + "/court").json()["auto_summary"])
        version = self.enable(["yeonguijeong", "jwauijeong"], auto=False)
        original = MockProvider.generate
        with patch.object(MockProvider, "generate", autospec=True, side_effect=original) as generate:
            self.assertEqual(self.run_meeting(version).status_code, 200)
            self.assertEqual(generate.call_count, 2)
        self.assertEqual(self.client.get(self.path + "/annals").json(), [])
        self.assertEqual(self.client.get(self.path).json()["title"], "첫 질문 함께 논의")
        self.assertEqual(self.client.get("/conversations").json()["items"][0]["title"], "첫 질문 함께 논의")

    def test_structured_summary_last_once_has_all_reports_and_no_inferred_decision(self):
        version = self.enable(["sagwan", "gongjo", "hojo"])
        seen = []

        def generate(provider, request):
            seen.append(request)
            content = json.dumps({"summary": "합의된 요약", "unresolved_issues": ["일정 미정"],
                                  "follow_up_tasks": ["일정 확인"], "king_decision": "AI가 결정함"})
            return GenerationResult(content if request.agent.agent_id == "sagwan" else "의견 " + request.agent.agent_id,
                                    "mock", "mock-v1")

        with patch.object(MockProvider, "generate", generate):
            result = self.run_meeting(version)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([r.agent.agent_id for r in seen], ["gongjo", "hojo", "sagwan"])
        self.assertEqual([m.agent_id for m in seen[-1].messages if m.role == Role.ASSISTANT], ["gongjo", "hojo"])
        record = self.client.get(self.path + "/annals").json()[0]
        self.assertEqual(record["king_decision"], "")
        self.assertEqual(record["summary"], "합의된 요약")
        self.assertEqual(record["unresolved_issues"], ["일정 미정"])
        self.assertEqual(record["follow_up_tasks"], ["일정 확인"])
        self.assertEqual([m["office_name"] for m in record["minister_opinions"]], ["공조판서", "호조판서"])
        self.assertEqual(record["historian_provider"], "mock")
        self.assertEqual(self.client.get(self.path + "/court/plan").json()["generation_calls"], 3)

    def test_manual_historian_and_sse_both_persist_without_automatic_extra_call(self):
        version = self.enable(["sagwan", "gongjo"], auto=False)
        response = self.run_meeting(version, stream=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('"meeting_completed"', response.text)
        self.assertEqual(len(self.repo.list_annals(self.id)), 1)
        self.assertTrue(self.repo.list_annals(self.id)[0].summary.startswith("[Mock 사관]"))
        self.assertEqual(self.repo.get(self.id).messages[-1].agent_id, "sagwan")

    def test_malformed_and_truncated_historian_preserves_raw_without_retry(self):
        version = self.enable(["sagwan"])
        with patch.object(MockProvider, "generate", return_value=GenerationResult("{잘린 요약", "mock", "mock-v1", finish_reason="length")) as generate:
            self.assertEqual(self.run_meeting(version).status_code, 200)
            self.assertEqual(generate.call_count, 1)
        record = self.repo.list_annals(self.id)[0]
        self.assertEqual(record.summary, "{잘린 요약")
        self.assertTrue(record.is_truncated)
        self.assertEqual(record.unresolved_issues, ())

    def test_historian_failure_rolls_back_whole_turn_without_retry(self):
        version = self.enable()
        original = MockProvider.generate
        seen = []

        def generate(provider, request):
            seen.append(request.agent.agent_id)
            if request.agent.agent_id == "sagwan":
                raise RuntimeError("private detail")
            return original(provider, request)

        with patch.object(MockProvider, "generate", generate):
            response = self.run_meeting(version)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private detail", response.text)
        self.assertEqual(seen, ["yeonguijeong", "jwauijeong", "sagwan"])
        self.assertEqual(self.repo.get(self.id).messages, ())
        self.assertEqual(self.repo.list_annals(self.id), ())

    def test_rename_decision_restart_scoped_delete_preserves_other_room(self):
        version = self.enable()
        self.assertEqual(self.run_meeting(version).status_code, 200)
        annal = self.repo.list_annals(self.id)[0]
        other = self.repo.create().conversation_id
        self.repo.save_court(other, default_court())
        self.repo.append_messages(other, (Message(Role.USER, "다른 대화"),), expected_version=0)
        before = self.repo.get(other)
        with patch.object(MockProvider, "generate", side_effect=AssertionError("No AI for management")):
            self.assertEqual(self.client.patch(self.path, json={"title": "새 이름"}).json()["title"], "새 이름")
            decision = self.client.patch(self.path + "/annals/" + annal.annal_id, json={"king_decision": "진행한다"})
            self.assertEqual(decision.status_code, 200, decision.text)
            self.assertEqual(decision.json()["king_decision"], "진행한다")
            self.assertEqual(self.client.patch(f"/conversations/{other}/annals/{annal.annal_id}", json={"king_decision": "안 됨"}).status_code, 404)
        self.run_meeting(version)
        self.assertEqual(self.repo.get(self.id).title, "새 이름")
        with TestClient(create_app(Settings(), self.repo), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as restarted:
            self.assertEqual(restarted.get(self.path).json()["title"], "새 이름")
            self.assertEqual(restarted.delete(self.path).status_code, 204)
            self.assertEqual(restarted.get(self.path).status_code, 404)
            self.assertEqual(restarted.get(self.path + "/annals").status_code, 404)
            self.assertEqual(restarted.delete(self.path).status_code, 404)
        self.assertEqual(self.repo.get(other), before)
        self.assertEqual(self.repo.get_court(other).version, 1)
        self.assertNotIn(self.id, self.repo._courts)
        self.assertNotIn(self.id, self.repo._annals)

    def test_validation_and_missing_records(self):
        for title in ("", " ", "x" * 81, 123):
            self.assertEqual(self.client.patch(self.path, json={"title": title}).status_code, 422)
        missing = f"/conversations/{uuid4()}"
        self.assertEqual(self.client.patch(missing, json={"title": "title"}).status_code, 404)
        self.assertEqual(self.client.delete(missing).status_code, 404)
        self.assertEqual(self.client.get(missing + "/annals").status_code, 404)
        self.assertEqual(self.client.patch(self.path + f"/annals/{uuid4()}", json={"king_decision": "x" * 16001}).status_code, 422)

    def test_optional_summary_plan_counts_selected_provider_catalog(self):
        config = replace(default_court(), execution_order=("yeonguijeong", "jwauijeong"))
        appointments = tuple(replace(item, provider_id="timely_claude", model_name="test-claude")
                             if item.office_id == "sagwan" else item for item in config.appointments)
        enabled = replace(config, appointments=appointments, auto_summary=True)
        self.assertEqual(execution_plan(config)["generation_calls"], 2)
        self.assertEqual(execution_plan(enabled)["generation_calls"], 3)
        self.assertEqual(execution_plan(enabled)["minimum_catalog_calls"], 1)
        self.assertEqual(execution_plan(enabled)["minimum_http_calls"], 2)
