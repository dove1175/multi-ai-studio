"""Mock-only streamed execution, atomicity, exclusion and real local SSE delivery."""
import http.client
import json
import socket
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import uvicorn
from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.chatgpt.errors import ChatGPTError
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import ProviderAuthenticationError, ProviderRateLimitError, ProviderTimeoutError, StorageTransactionError
from multi_ai_studio.domain.models import GenerationResult
from multi_ai_studio.domain.court import default_court
from multi_ai_studio.providers.mock import MockProvider
from multi_ai_studio.repositories.memory import InMemoryConversationRepository


def unpack(response):
    return [json.loads(block.split("data: ", 1)[1]) for block in response.text.split("\n\n") if "data: " in block]


class CourtStreamTests(unittest.TestCase):
    def setUp(self):
        self.block = patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real AI HTTP forbidden"))
        self.block.start()
        self.addCleanup(self.block.stop)
        self.repository = InMemoryConversationRepository()
        # A stub session ensures test startup cannot read any credential file.
        self.app = create_app(Settings(), self.repository, chatgpt_sessions=object())
        self.client = self.enterContext(TestClient(self.app, base_url="http://127.0.0.1", client=("127.0.0.1",50000)))
        self.room = self.repository.create().conversation_id
        self.repository.save_court(self.room, replace(default_court(), execution_order=("yeonguijeong", "jwauijeong")))
        self.path = "/conversations/" + self.room + "/court/meetings/stream"

    def run_meeting(self, request_id=None, version=1):
        return self.client.post(self.path, json={"prompt":"Mock-only question", "config_version":version,
                                                  "request_id":str(request_id or uuid4())})

    def test_order_metadata_terminal_and_atomic_commit(self):
        response = self.run_meeting()
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        self.assertEqual(response.headers["x-accel-buffering"], "no")
        self.assertEqual(response.headers["cache-control"], "no-store")
        events = unpack(response)
        self.assertEqual([e["sequence"] for e in events], list(range(1,len(events)+1)))
        self.assertEqual([e["type"] for e in events],
                         ["meeting_started"] + ["agent_started","agent_generating","agent_completed"]*2 + ["meeting_completed"])
        self.assertEqual(events[0]["execution_order"], ["yeonguijeong","jwauijeong"])
        self.assertEqual([e["office_id"] for e in events if e["type"]=="agent_generating"], ["yeonguijeong","jwauijeong"])
        self.assertFalse(any(e.get("office_id")=="sagwan" for e in events))
        self.assertEqual(len(self.repository.get(self.room).messages), 3)
        self.assertEqual(events[-1]["version"],1)

    def test_failure_is_scoped_and_only_confirmed_limits_depart(self):
        for error, limited, code in (
            (ProviderRateLimitError("private-key"), False, "provider_rate_limit"),
            (ChatGPTError("subscription_sharing_usage_limit_exceeded",429), True, "subscription_sharing_usage_limit_exceeded"),
            (ProviderTimeoutError("private-key"), False, "provider_timeout"),
            (ProviderAuthenticationError("private-key"), False, "provider_authentication_error"),
            (RuntimeError("private-key"), False, "provider_response_error"),
        ):
            with self.subTest(code=code):
                calls=[]
                def generate(provider, request):
                    calls.append(request.agent.agent_id)
                    if len(calls)==2: raise error
                    return GenerationResult("Mock answer","mock","mock-v1")
                with patch.object(MockProvider,"generate",generate):
                    response=self.run_meeting()
                events=unpack(response)
                self.assertEqual(calls,["yeonguijeong","jwauijeong"])
                failed=[e for e in events if e["type"]=="agent_failed"]
                self.assertEqual([(e["office_id"],e["limit_exceeded"]) for e in failed],[("jwauijeong",limited)])
                self.assertEqual(events[-1]["type"],"meeting_failed")
                self.assertEqual(events[-1]["error"]["code"],code)
                self.assertNotIn("private-key",response.text)
                self.assertEqual(self.repository.get(self.room).messages,())

    def test_replayed_request_and_concurrent_legacy_or_stream_do_not_generate_twice(self):
        started, release=threading.Event(),threading.Event()
        calls=[]
        def generate(provider, request):
            calls.append(request.agent.agent_id)
            started.set()
            self.assertTrue(release.wait(5))
            return GenerationResult("Mock","mock","mock-v1")
        key=uuid4()
        results=[]
        with patch.object(MockProvider,"generate",generate):
            thread=threading.Thread(target=lambda: results.append(self.run_meeting(key)))
            thread.start()
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(self.run_meeting().status_code,409)
                legacy=self.client.post(self.path.removesuffix("/stream"),json={"prompt":"duplicate","config_version":0})
                self.assertEqual(legacy.status_code,409)
            finally:
                release.set(); thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(calls),2)
        self.assertEqual(results[0].status_code,200)
        self.assertEqual(self.run_meeting(key).status_code,409)
        self.assertEqual(self.repository.get(self.room).version,1)

    def test_preflight_error_is_json_and_generates_nothing(self):
        with patch.object(MockProvider,"generate",side_effect=AssertionError("Must not invoke")):
            response=self.run_meeting(version=100)
            self.assertEqual(response.status_code,409)
            self.assertIn("application/json",response.headers["content-type"])
            self.assertEqual(self.client.post(self.path,json={"prompt":"x","config_version":0}).status_code,422)
            self.assertEqual(self.client.post(self.path.replace(self.room,str(uuid4())),json={
                "prompt":"x","config_version":0,"request_id":str(uuid4())}).status_code,404)

    def test_storage_failure_has_no_office_warning_and_no_partial_messages(self):
        with patch.object(self.repository,"append_messages",side_effect=StorageTransactionError("private-password")):
            response=self.run_meeting()
        events=unpack(response)
        self.assertEqual(events[-1]["error"]["code"],"storage_transaction_error")
        self.assertFalse(any(e["type"]=="agent_failed" for e in events))
        self.assertNotIn("private-password",response.text)
        self.assertEqual(self.repository.get(self.room).messages,())

    def test_cancellation_between_agents_aborts_before_next_call_and_commit(self):
        stopped=threading.Event()
        service=build_service(Settings(),repository=self.repository)
        calls=[]
        def observe(event):
            calls.append(event.phase)
            if event.phase=="agent_completed": stopped.set()
        with self.assertRaises(Exception):
            service.run_turn(self.room,"test",build_agents(Settings()),on_event=observe,cancelled=stopped.is_set)
        self.assertEqual(calls,["agent_started","agent_generating","agent_completed"])
        self.assertEqual(self.repository.get(self.room).messages,())

    def test_sse_reaches_real_loopback_client_before_mock_generation_finishes(self):
        entered, release=threading.Event(),threading.Event()
        sock=socket.socket()
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(
            create_app(Settings(),self.repository,chatgpt_sessions=object()),
            host="127.0.0.1",port=port,log_config=None,access_log=False))
        thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
        def generate(provider,request):
            entered.set()
            if not release.wait(5): raise AssertionError("Mock not released")
            return GenerationResult("Mock answer","mock","mock-v1")
        connection=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
        with patch.object(MockProvider,"generate",generate):
            thread.start()
            try:
                deadline=time.monotonic()+3
                while not server.started and time.monotonic()<deadline: time.sleep(.01)
                self.assertTrue(server.started)
                connection.request("POST",self.path,body=json.dumps({
                    "prompt":"test", "config_version":1,"request_id":str(uuid4())}),
                    headers={"Content-Type":"application/json"})
                response=connection.getresponse()
                self.assertEqual(response.status,200)
                observed=[]
                while "agent_generating" not in observed:
                    line=response.readline().decode()
                    if line.startswith("data: "): observed.append(json.loads(line[6:])["type"])
                self.assertTrue(entered.wait(1))
                self.assertFalse(release.is_set())
                self.assertEqual(self.repository.get(self.room).messages,())
                release.set()
                remaining=response.read().decode()
                self.assertIn("meeting_completed",remaining)
            finally:
                release.set(); connection.close(); server.should_exit=True; thread.join(5); sock.close()
        self.assertFalse(thread.is_alive())
