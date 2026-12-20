"""Court API and collaboration regression tests: no real AI or DB connections."""

import copy
import unittest
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.court import OFFICES, default_court, execution_plan
from multi_ai_studio.domain.models import GenerationResult, Role
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.providers.timely import TimelyProvider
from multi_ai_studio.providers.timely_claude import TimelyClaudeProvider
from multi_ai_studio.repositories.memory import InMemoryConversationRepository


class CourtTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("No real HTTP"))
        blocker.start()
        self.addCleanup(blocker.stop)
        self.repository = InMemoryConversationRepository()
        self.client = self.enterContext(TestClient(
            create_app(Settings(), self.repository), base_url="http://127.0.0.1",
            client=("127.0.0.1", 50000)))
        self.id = self.client.post("/conversations").json()["conversation_id"]
        self.path = f"/conversations/{self.id}/court"

    def config(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save(self, config):
        response = self.client.put(self.path, json=config)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def run_meeting(self, version=0, prompt="국왕의 질문"):
        return self.client.post(self.path + "/meetings", json={"prompt": prompt, "config_version": version})

    def test_offices_defaults_and_plan_never_generate(self):
        with patch.object(MockProvider, "generate", side_effect=AssertionError("Unexpected AI")):
            catalog = self.client.get("/court/offices").json()
            self.assertEqual(catalog["sovereign"]["name"], "국왕")
            self.assertEqual(len(catalog["offices"]), 10)
            config = self.config()
            self.assertEqual(len(config["appointments"]), 10)
            self.assertTrue(all(item["provider_id"] == "mock" for item in config["appointments"]))
            self.save(config)
            plan = self.client.get(self.path + "/plan").json()
            self.assertEqual(config["execution_order"], [])
            self.assertEqual(plan["ai_count"], 0)
            self.assertEqual(plan["generation_calls"], 0)
            self.assertEqual(plan["minimum_http_calls"], 0)
            self.assertEqual(self.repository.get(self.id).messages, ())

    def test_all_ten_offices_mock_flow_and_follow_up(self):
        config = self.config()
        config["execution_order"] = list(reversed(OFFICES))
        saved = self.save(config)
        response = self.run_meeting(saved["version"])
        self.assertEqual(response.status_code, 200, response.text)
        messages = response.json()["messages"]
        effective_order = [office for office in config["execution_order"] if office != "sagwan"] + ["sagwan"]
        self.assertEqual([item["agent_id"] for item in messages], effective_order)
        for message in messages:
            self.assertEqual(message["office_name"], OFFICES[message["agent_id"]][0])
            self.assertEqual((message["provider_id"], message["model_name"]), ("mock", "mock-v1"))
        follow_up = self.run_meeting(saved["version"], "이어서 논의").json()
        self.assertIn("previous_agents=" + ",".join(effective_order), follow_up["messages"][0]["content"])
        self.assertEqual(len(self.repository.get(self.id).messages), 22)

    def test_custom_prompt_history_and_preceding_replies_reach_next_agent(self):
        self.client.post(f"/conversations/{self.id}/messages", json={"prompt": "기존 Planner 대화", "provider": "mock"})
        config = self.config()
        config["execution_order"] = ["gongjo", "uuijeong", "jwauijeong"]
        config["appointments"][8]["system_prompt"] = "공조판서 사용자 지정 지침"
        saved = self.save(config)
        seen = []
        original = MockProvider.generate

        def record(provider, request):
            seen.append(request)
            return original(provider, request)

        with patch.object(MockProvider, "generate", record):
            self.assertEqual(self.run_meeting(saved["version"]).status_code, 200)
        self.assertEqual([item.agent.agent_id for item in seen], config["execution_order"])
        self.assertEqual(seen[0].messages[0].content, "공조판서 사용자 지정 지침")
        self.assertTrue(any(item.content == "기존 Planner 대화" for item in seen[2].messages))
        self.assertEqual([item.agent_id for item in seen[2].messages if item.role is Role.ASSISTANT],
                         ["planner", "reviewer", "gongjo", "uuijeong"])

    def test_unused_providers_need_no_keys_or_authorization(self):
        config = self.config()
        for item in config["appointments"]:
            if item["office_id"] != "gongjo":
                item.update(provider_id="chatgpt", model_name="test-account-model")
        config["execution_order"] = ["gongjo"]
        saved = self.save(config)
        with (patch("multi_ai_studio.bootstrap.ChatGPTProvider", side_effect=AssertionError("Unused adapter")),
              patch("multi_ai_studio.bootstrap.GeminiProvider", side_effect=AssertionError("Unused adapter"))):
            response = self.run_meeting(saved["version"])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["messages"]), 1)
        self.assertEqual(response.json()["messages"][0]["agent_id"], "gongjo")

    def test_selected_missing_key_fails_before_any_generation(self):
        config = self.config()
        config["execution_order"] = ["yeonguijeong", "jwauijeong"]
        config["appointments"][1].update(provider_id="timely", model_name="test-school-model")
        saved = self.save(config)
        with patch.object(MockProvider, "generate", side_effect=AssertionError("Must preflight all keys")):
            self.assertEqual(self.run_meeting(saved["version"]).status_code, 503)
        self.assertEqual(self.repository.get(self.id).version, 0)

    def test_legacy_server_provider_defaults_do_not_activate_unselected_ai(self):
        config = self.config()
        config["execution_order"] = ["yeonguijeong", "jwauijeong"]
        saved = self.save(config)
        app = create_app(Settings(provider_id="timely", planner_provider_id="gemini",
                                  reviewer_provider_id="groq", require_provider_keys=False), self.repository)
        with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
            response = client.post(self.path + "/meetings", json={"prompt": "Mock only", "config_version": saved["version"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(all(item["provider_id"] == "mock" for item in response.json()["messages"]))

    def test_multiple_providers_and_distinct_models_are_passed_per_office(self):
        config = self.config()
        config["appointments"][0].update(provider_id="timely", model_name="test-gpt-a")
        config["appointments"][1].update(provider_id="timely", model_name="test-gpt-b")
        config["appointments"][2].update(provider_id="timely_claude", model_name="test-claude")
        config["execution_order"] = ["uuijeong", "yeonguijeong", "gongjo", "jwauijeong"]
        saved = self.save(config)
        seen = []

        def generate(provider, request):
            seen.append((request.agent.agent_id, request.agent.provider_id, request.agent.model_name))
            return GenerationResult("모의 혼합 협업", request.agent.provider_id, request.agent.model_name)

        app = create_app(Settings(timely_api_key="fake-test-only"), self.repository)
        with (TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client,
              patch.object(TimelyProvider, "generate", generate),
              patch.object(TimelyClaudeProvider, "generate", generate)):
            response = client.post(self.path + "/meetings", json={"prompt": "혼합", "config_version": saved["version"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(seen, [("uuijeong", "timely_claude", "test-claude"),
                                ("yeonguijeong", "timely", "test-gpt-a"),
                                ("jwauijeong", "timely", "test-gpt-b")])
        self.assertEqual([item["model_name"] for item in response.json()["messages"]],
                         ["test-claude", "test-gpt-a", "mock-v1", "test-gpt-b"])

    def test_failure_is_atomic_and_does_not_retry_or_run_later_offices(self):
        config = self.config()
        config["execution_order"] = ["gongjo", "uuijeong", "sagwan"]
        saved = self.save(config)
        seen = []

        def generate(provider, request):
            seen.append(request.agent.agent_id)
            if len(seen) == 2:
                raise RuntimeError("private upstream detail")
            return GenerationResult("첫 답변", "mock", "mock-v1")

        with patch.object(MockProvider, "generate", generate):
            response = self.run_meeting(saved["version"])
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private upstream detail", response.text)
        self.assertEqual(seen, ["gongjo", "uuijeong"])
        self.assertEqual(self.repository.get(self.id).messages, ())

    def test_config_conflicts_and_stale_execution_do_not_call_ai(self):
        config = self.config()
        self.save(config)
        with patch.object(MockProvider, "generate", side_effect=AssertionError("Stale request")):
            self.assertEqual(self.client.put(self.path, json=config).status_code, 409)
            self.assertEqual(self.run_meeting(0).status_code, 409)
        self.assertEqual(self.config()["version"], 1)

    def test_appointment_changes_never_rewrite_historical_provenance(self):
        config = self.config()
        config["execution_order"] = ["yeonguijeong", "jwauijeong"]
        saved = self.save(config)
        self.assertEqual(self.run_meeting(saved["version"]).status_code, 200)
        before = self.repository.get(self.id).messages
        config = self.config()
        config["appointments"][0].update(provider_id="timely", model_name="test-new-model", system_prompt="새 임명 지침")
        self.save(config)
        self.assertEqual(self.repository.get(self.id).messages, before)
        self.assertEqual(before[1].office_name, "영의정")
        self.assertEqual(before[1].model_name, "mock-v1")
        # Legacy route still works alongside a court configuration and history.
        legacy = self.client.post(f"/conversations/{self.id}/messages", json={"prompt": "기존 API", "provider": "mock"})
        self.assertEqual(legacy.status_code, 200)
        self.assertEqual(legacy.json()["messages"][0]["agent_id"], "planner")

    def test_config_restores_across_app_instances_and_is_scoped_to_room(self):
        config = self.config()
        config["execution_order"] = ["hojo", "ijo"]
        config["appointments"][4]["system_prompt"] = "재무 지침"
        saved = self.save(config)
        with TestClient(create_app(Settings(), self.repository), base_url="http://127.0.0.1",
                        client=("127.0.0.1", 50000)) as other:
            self.assertEqual(other.get(self.path).json(), saved)
            new_id = other.post("/conversations").json()["conversation_id"]
            self.assertEqual(other.get(f"/conversations/{new_id}/court").json()["version"], 0)

    def test_validation_rejects_duplicates_unknowns_blanks_and_extra_fields(self):
        original = self.config()
        invalid = []
        for order in (["king"], ["gongjo", "gongjo"]):
            invalid.append({**original, "execution_order": order})
        invalid.append({**original, "version": True})
        invalid.append({**original, "api_key": "do-not-reflect-this"})
        duplicate = copy.deepcopy(original)
        duplicate["appointments"][1] = duplicate["appointments"][0]
        invalid.append(duplicate)
        for field, value in (("system_prompt", " "), ("model_name", "unapproved-model"),
                             ("provider_id", "unknown"), ("office_id", "king")):
            config = copy.deepcopy(original)
            config["appointments"][0][field] = value
            invalid.append(config)
        for config in invalid:
            with self.subTest(config=config):
                response = self.client.put(self.path, json=config)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertNotIn("do-not-reflect-this", response.text)
        self.assertEqual(self.config(), original)
        self.assertEqual(self.run_meeting(prompt=" ").status_code, 422)
        self.assertEqual(self.client.post(self.path + "/meetings", json={"prompt": "x"}).status_code, 422)

    def test_missing_rooms_are_404_for_all_court_routes(self):
        path = f"/conversations/{uuid4()}/court"
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(path + "/plan").status_code, 404)
        self.assertEqual(self.client.put(path, json=self.config()).status_code, 404)
        self.assertEqual(self.client.post(path + "/meetings", json={"prompt": "x", "config_version": 0}).status_code, 404)

    def test_estimates_include_each_selected_catalog_but_not_unused_offices(self):
        config = replace(default_court(), execution_order=("yeonguijeong", "jwauijeong"))
        appointments = list(config.appointments)
        appointments[0] = replace(appointments[0], provider_id="chatgpt", model_name="test-plan")
        appointments[1] = replace(appointments[1], provider_id="timely_claude", model_name="test-claude")
        plan = execution_plan(replace(config, appointments=tuple(appointments)))
        self.assertEqual(plan["minimum_catalog_calls"], 2)
        self.assertEqual(plan["minimum_http_calls"], 4)
        self.assertTrue(plan["catalog_calls_may_paginate"])


if __name__ == "__main__":
    unittest.main()
