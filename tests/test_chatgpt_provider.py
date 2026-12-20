"""ChatGPT plan inference uses only HTTPX MockTransport and completed SSE."""

import json
from pathlib import Path
import tempfile
import unittest

import httpx
from unittest.mock import patch

from multi_ai_studio.bootstrap import build_agents, build_service
from multi_ai_studio.chatgpt.errors import ChatGPTError
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.models import AgentConfig, GenerationRequest, Message, ProviderCost, Role
from multi_ai_studio.domain.exceptions import ProviderNotAllowedError
from multi_ai_studio.providers.chatgpt import ChatGPTProvider
from multi_ai_studio.providers.registry import ProviderRegistry
from multi_ai_studio.repositories.memory import InMemoryConversationRepository
from tests.chatgpt_fakes import completed, login, make_sessions
from tests.fakes import RecordingProvider


class ChatGPTProviderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="studio-siwc-provider-")
        self.addCleanup(temporary.cleanup)
        self.sessions, self.fake = make_sessions(Path(temporary.name) / "auth")
        self.account, _, _ = login(self.sessions, self.fake)
        self.provider = ChatGPTProvider(self.sessions, account_id=self.account)
        self.request = GenerationRequest(AgentConfig("planner", "Make a plan", "chatgpt", "test-plan-a"), (
            Message(Role.SYSTEM, "Make a plan"), Message(Role.USER, "First question"),
        ))
        blocker = patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("Real HTTP forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def test_subscription_cost_is_explicit_and_not_a_paid_api_exception_for_others(self):
        self.assertEqual(self.provider.metadata.cost, ProviderCost.CHATGPT_PLAN)
        registry = ProviderRegistry()
        registry.register(self.provider)
        self.assertIs(registry.get("chatgpt"), self.provider)
        with self.assertRaises(ProviderNotAllowedError):
            registry.register(RecordingProvider(cost=ProviderCost.CHATGPT_PLAN))

    def test_official_responses_payload_omits_all_unsupported_fields(self):
        result = self.provider.generate(self.request)
        payload = self.fake.inferences[0]
        self.assertEqual(set(payload), {"model", "instructions", "input", "store", "stream"})
        self.assertFalse(payload["store"])
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["model"], "test-plan-a")
        self.assertEqual(payload["instructions"], "Make a plan")
        self.assertEqual(payload["input"], [{"role": "user", "content": "First question"}])
        self.assertEqual(result.provider_id, "chatgpt")
        self.assertEqual(result.model_name, "test-plan-a")
        self.assertEqual(result.finish_reason, "completed")
        self.assertIsNone(result.output_token_limit)
        self.assertEqual((result.prompt_tokens, result.completion_tokens, result.reasoning_tokens), (12, 20, 4))
        request = self.fake.requests[-1]
        self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
        self.assertEqual(request.headers["authorization"], "Bearer test-access-token")
        self.assertEqual(request.headers["content-type"], "application/json")
        self.assertEqual(request.headers["accept"], "text/event-stream")

    def test_two_agents_can_use_different_account_catalog_models_and_share_context(self):
        settings = Settings(planner_provider_id="chatgpt", reviewer_provider_id="chatgpt",
                            planner_model_name="test-plan-a", reviewer_model_name="test-plan-b",
                            chatgpt_account_id=self.account)
        repository = InMemoryConversationRepository()
        service = build_service(settings, repository=repository, chatgpt_sessions=self.sessions)
        room = service.start_conversation()
        turn = service.run_turn(room.conversation_id, "Cross-model question", build_agents(settings))
        self.assertEqual([m.model_name for m in turn.messages], ["test-plan-a", "test-plan-b"])
        reviewer_context = json.dumps(self.fake.inferences[1]["input"])
        self.assertIn("Test answer 1", reviewer_context)
        self.assertIn("provider:chatgpt", reviewer_context)
        self.assertIn("Cross-model question", reviewer_context)
        service.run_turn(room.conversation_id, "Continue previous conversation", build_agents(settings))
        self.assertIn("Cross-model question", json.dumps(self.fake.inferences[2]["input"]))
        self.assertEqual(len(repository.get(room.conversation_id).messages), 6)

    def test_mock_reviewer_remains_compatible(self):
        settings = Settings(planner_provider_id="chatgpt", reviewer_provider_id="mock",
                            planner_model_name="test-plan-a", chatgpt_account_id=self.account)
        service = build_service(settings, repository=InMemoryConversationRepository(),
                                chatgpt_sessions=self.sessions)
        room = service.start_conversation()
        result = service.run_turn(room.conversation_id, "Review the ChatGPT plan", build_agents(settings))
        self.assertEqual([m.provider_id for m in result.messages], ["chatgpt", "mock"])
        self.assertIn("previous_agents=planner", result.messages[1].content)

    def test_unknown_or_missing_model_never_starts_inference(self):
        for model in (None, "not-in-the-account-catalog"):
            request = GenerationRequest(AgentConfig("planner", "Plan", "chatgpt", model),
                                        (Message(Role.USER, "question"),))
            with self.assertRaises(ChatGPTError):
                self.provider.generate(request)
        self.assertEqual(self.fake.inferences, [])

    def test_terminal_failure_after_partial_delta_pauses_new_requests_without_retry(self):
        self.fake.events = [
            {"type": "response.output_text.delta", "delta": "not complete"},
            {"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}},
        ]
        for _ in range(2):
            with self.assertRaises(ChatGPTError) as caught:
                self.provider.generate(self.request)
            self.assertEqual(caught.exception.code, "subscription_sharing_usage_limit_exceeded")
        self.assertEqual(len(self.fake.inferences), 1)
        self.assertTrue(self.sessions.status()["accounts"][0]["usage_blocked"])

    def test_http_limit_error_preserves_exact_code_status_and_request_id(self):
        self.fake.inference_status = 429
        with self.assertRaises(ChatGPTError) as caught:
            self.provider.generate(self.request)
        error = caught.exception
        self.assertEqual(error.code, "subscription_sharing_usage_limit_exceeded")
        self.assertEqual(error.provider_status, 429)
        self.assertEqual(error.request_id, "req_testinference")
        self.assertEqual(len(self.fake.inferences), 1)

    def test_incomplete_or_interrupted_stream_never_commits_partial_turn(self):
        for events in (
            [{"type": "response.output_text.delta", "delta": "unfinished"}],
            [{"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"}}}],
        ):
            with self.subTest(events=events[0]["type"]):
                self.fake.events = events
                settings = Settings(planner_provider_id="mock", reviewer_provider_id="chatgpt",
                                    reviewer_model_name="test-plan-a", chatgpt_account_id=self.account)
                repository = InMemoryConversationRepository()
                service = build_service(settings, repository=repository, chatgpt_sessions=self.sessions)
                room = service.start_conversation()
                with self.assertRaises(ChatGPTError) as caught:
                    service.run_turn(room.conversation_id, "atomic turn", build_agents(settings))
                self.assertEqual(caught.exception.code, "chatgpt_incomplete_response")
                self.assertEqual(repository.get(room.conversation_id).messages, ())

    def test_direct_admission_detail_is_not_echoed_and_credentials_are_retained(self):
        self.fake.inference_status = 403
        self.fake.inference_error = {"detail": "test-access-token test-refresh-token private text"}
        with self.assertRaises(ChatGPTError) as caught:
            self.provider.generate(self.request)
        self.assertEqual(caught.exception.provider_status, 403)
        self.assertEqual(caught.exception.shape, "detail")
        self.assertNotIn("test-access-token", str(caught.exception))
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])

    def test_infrastructure_failure_does_not_clear_or_switch_credentials(self):
        self.fake.models_status = 503
        self.fake.models_body = {"error": {"code": "subscription_sharing_usage_unavailable"}}
        with self.assertRaises(ChatGPTError) as caught:
            self.provider.generate(self.request)
        self.assertEqual(caught.exception.code, "subscription_sharing_usage_unavailable")
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])
        self.assertFalse(self.fake.inferences)

    def test_catalog_schema_is_models_not_paid_api_data(self):
        self.fake.models_body = {"data": [{"id": "paid-api-model"}]}
        with self.assertRaises(ChatGPTError):
            self.provider.generate(self.request)
        self.assertFalse(self.fake.inferences)

    def test_reasoning_is_not_displayed_and_unrequested_tool_output_is_rejected(self):
        output = completed()
        output["output"] = [{"type": "function_call", "name": "not_requested", "arguments": "{}"}]
        self.fake.events = [{"type": "response.completed", "response": output}]
        with self.assertRaises(ChatGPTError):
            self.provider.generate(self.request)


    def _replace_inference_response(self, *, body=b"", status=200, media_type="text/event-stream",
                                    request_id="req_safediagnostic", failure=None):
        handler = self.fake.handler

        def replaced(request):
            original = handler(request)
            if str(request.url) != "https://api.openai.com/v1/responses":
                return original
            if failure is not None:
                raise failure
            return httpx.Response(status, content=body, headers={
                "content-type": media_type, "x-request-id": request_id,
                "x-private-test-header": "test-access-token",
            })

        self.sessions.http.transport = httpx.MockTransport(replaced)

    def _failure_with_log(self):
        with self.assertLogs("multi_ai_studio.providers.chatgpt", level="WARNING") as logs:
            with self.assertRaises(ChatGPTError) as caught:
                self.provider.generate(self.request)
        self.assertEqual(len(logs.records), 1)
        record = logs.records[0]
        self.assertIsNone(record.exc_info)
        detail = json.loads(record.getMessage().split(" ", 1)[1])
        for private in (
            "test-access-token", "test-refresh-token", "First question",
            "Make a plan", "test-plan-a", self.account,
        ):
            self.assertNotIn(private, record.getMessage())
        return caught.exception, detail

    def test_official_flat_error_keeps_usage_limit_and_pauses_without_retry(self):
        self.fake.events = [{
            "type": "error", "code": "subscription_sharing_usage_limit_exceeded",
            "message": "test-access-token First question", "param": None,
        }]
        error, detail = self._failure_with_log()
        self.assertEqual(error.code, "subscription_sharing_usage_limit_exceeded")
        self.assertEqual((error.status, error.provider_status, error.shape), (429, 200, "stream"))
        self.assertEqual(detail["last_event"], "error")
        self.assertEqual(detail["upstream_error_code"], error.code)
        self.assertEqual(detail["request_id"], "req_testinference")
        self.assertTrue(self.sessions.status()["accounts"][0]["usage_blocked"])
        with self.assertRaises(ChatGPTError):
            self.provider.generate(self.request)
        self.assertEqual(len(self.fake.inferences), 1)

    def test_documented_sse_codes_have_semantic_status_with_original_http_200(self):
        statuses = {
            "subscription_sharing_user_not_eligible": 403,
            "subscription_sharing_usage_unavailable": 503,
            "subscription_sharing_unsupported_capability": 400,
            "subscription_sharing_route_not_supported": 403,
            "subscription_sharing_invalid_user": 401,
            "chatpass_v2_scope_not_authorized": 403,
            "chatpass_v2_invalid_authorization_context": 403,
            "subscription_sharing_user_unavailable": 503,
        }
        for kind in ("error", "response.failed"):
            for code, status in statuses.items():
                with self.subTest(kind=kind, code=code):
                    error_body = {"code": code, "param": "model", "message": "test-refresh-token"}
                    self.fake.events = [
                        {"type": kind, **error_body} if kind == "error" else
                        {"type": kind, "response": {"error": error_body}},
                    ]
                    before = len(self.fake.inferences)
                    error, detail = self._failure_with_log()
                    self.assertEqual((error.code, error.status, error.provider_status), (code, status, 200))
                    self.assertEqual(error.param, "model")
                    self.assertEqual(detail["param"], "model")
                    self.assertEqual(len(self.fake.inferences), before + 1)
                    self.assertTrue(self.sessions.status()["accounts"][0]["connected"])

    def test_server_error_is_diagnosable_without_logging_its_message(self):
        self.fake.events = [{"type": "response.failed", "response": {"error": {
            "code": "server_error", "message": "test-access-token Make a plan",
        }}}]
        error, detail = self._failure_with_log()
        self.assertEqual(error.code, "chatgpt_response_error")
        self.assertEqual(detail["upstream_error_code"], "server_error")
        self.assertEqual((detail["stage"], detail["reason"]), ("sse", "upstream_stream_error"))
        self.assertEqual(len(self.fake.inferences), 1)

    def test_untrusted_codes_params_and_request_ids_are_never_logged(self):
        for code in ("test-access-token\nprivate", {"code": "test-access-token"}):
            with self.subTest(code_type=type(code).__name__):
                body = json.dumps({
                    "type": "error", "code": code, "param": "test-refresh-token",
                    "message": "First question test-access-token",
                }).encode()
                self._replace_inference_response(
                    body=b"data: " + body + b"\n\n", request_id="test-access-token",
                )
                error, detail = self._failure_with_log()
                self.assertEqual(detail["upstream_error_code"], "unrecognized")
                self.assertNotIn("param", detail)
                self.assertNotIn("request_id", detail)
                self.assertIsNone(error.request_id)

    def test_non_sse_success_and_http_gateway_failure_are_distinguishable(self):
        for status, media_type, reason in (
            (200, "application/json", "unexpected_content_type"),
            (502, "text/html; private=test-access-token", "non_json_http_error"),
        ):
            with self.subTest(status=status):
                self._replace_inference_response(
                    body=b"test-access-token First question", status=status, media_type=media_type,
                )
                error, detail = self._failure_with_log()
                self.assertEqual(error.provider_status, status)
                self.assertEqual(detail["reason"], reason)
                self.assertEqual(detail["upstream_http_status"], status)

    def test_invalid_sse_json_is_reported_without_echoing_payload(self):
        self._replace_inference_response(body=b"data: test-access-token not-json\n\n")
        error, detail = self._failure_with_log()
        self.assertEqual((error.code, error.provider_status), ("chatgpt_response_error", 200))
        self.assertEqual(detail["reason"], "invalid_sse_json")
        self.assertEqual(detail["request_id"], "req_safediagnostic")

    def test_bad_completed_schema_has_a_specific_safe_reason(self):
        for field, value, reason in (
            ("status", "failed", "invalid_completed_status"),
            ("model", None, "missing_response_model"),
            ("output", None, "invalid_output"),
            ("output", [], "empty_output_text"),
            ("usage", {"input_tokens": -1}, "invalid_usage"),
        ):
            with self.subTest(field=field, reason=reason):
                data = completed()
                data[field] = value
                self.fake.events = [{"type": "response.completed", "response": data}]
                error, detail = self._failure_with_log()
                self.assertEqual(detail["reason"], reason)
                self.assertEqual(detail["stage"], "completed_response")
                self.assertEqual(error.request_id, "req_testinference")

    def test_incomplete_terminal_logs_only_allowlisted_reason(self):
        for reason in ("max_output_tokens", "test-access-token"):
            self.fake.events = [
                {"type": "response.output_text.delta", "delta": "test-access-token"},
                {"type": "response.incomplete", "response": {"incomplete_details": {"reason": reason}}},
            ]
            error, detail = self._failure_with_log()
            self.assertEqual(error.code, "chatgpt_incomplete_response")
            self.assertEqual(detail["reason"], "incomplete_terminal")
            self.assertEqual(detail["incomplete_reason"], "max_output_tokens" if reason == "max_output_tokens" else "unrecognized")

    def test_done_sentinel_is_not_treated_as_a_completed_response(self):
        self._replace_inference_response(body=b'data: {"type":"response.output_text.delta","delta":"partial"}\n\ndata: [DONE]\n\n')
        error, detail = self._failure_with_log()
        self.assertEqual(error.code, "chatgpt_incomplete_response")
        self.assertEqual(detail["reason"], "missing_completed")
        self.assertEqual(len(self.fake.inferences), 1)

    def test_split_utf8_crlf_multiline_and_keepalive_sse_preserve_completed_text(self):
        class ByteChunks(httpx.SyncByteStream):
            def __iter__(self):
                yield from (bytes([byte]) for byte in body)

        data = {"type": "response.completed", "response": completed(text="모의 응답\n둘째 줄")}
        encoded = json.dumps(data, ensure_ascii=False, indent=2)
        body = (": keepalive\r\n\r\nevent: response.completed\r\n" +
                "".join("data: " + line + "\r\n" for line in encoded.splitlines()) +
                "\r\ndata: [DONE]\r\n\r\n").encode()
        handler = self.fake.handler

        def streamed(request):
            original = handler(request)
            if str(request.url) == "https://api.openai.com/v1/responses":
                return httpx.Response(200, stream=ByteChunks(), headers={
                    "content-type": "Text/Event-Stream; charset=utf-8",
                })
            return original

        self.sessions.http.transport = httpx.MockTransport(streamed)
        result = self.provider.generate(self.request)
        self.assertEqual(result.content, "모의 응답\n둘째 줄")
        self.assertEqual(result.finish_reason, "completed")
        self.assertEqual(len(self.fake.inferences), 1)

    def test_timeout_logs_no_exception_text_and_does_not_retry(self):
        self._replace_inference_response(failure=httpx.ReadTimeout("test-access-token First question"))
        error, detail = self._failure_with_log()
        self.assertEqual((error.code, error.status), ("chatgpt_timeout", 504))
        self.assertEqual(detail["reason"], "timeout")
        self.assertEqual(len(self.fake.inferences), 1)
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])


    def test_existing_nested_error_event_remains_supported(self):
        self.fake.events = [{"type": "error", "error": {
            "code": "subscription_sharing_usage_unavailable",
            "message": "test-access-token", "param": "model",
        }}]
        error, detail = self._failure_with_log()
        self.assertEqual((error.code, error.status), ("subscription_sharing_usage_unavailable", 503))
        self.assertEqual(detail["upstream_error_code"], error.code)
        self.assertEqual(len(self.fake.inferences), 1)


    def _response_with_raw_headers(self, headers, body, *, split_bytes=False):
        handler = self.fake.handler

        class Chunks(httpx.SyncByteStream):
            def __iter__(self):
                if split_bytes:
                    yield from (bytes([byte]) for byte in body)
                else:
                    yield body

        def replace(request):
            original = handler(request)
            if str(request.url) == "https://api.openai.com/v1/responses":
                return httpx.Response(200, headers=headers, stream=Chunks())
            return original

        self.sessions.http.transport = httpx.MockTransport(replace)

    @staticmethod
    def _completed_stream():
        data = {"type": "response.completed", "response": completed(text="안전한 모의 응답")}
        # Exercise standard SSE comments, empty events, multi-line JSON and CRLF.
        return (": keepalive\r\n\r\nevent: discarded-name\r\n\r\n"
                "event: response.completed\r\n" +
                "".join("data: " + line + "\r\n" for line in
                        json.dumps(data, ensure_ascii=False, indent=2).splitlines()) +
                "\r\n").encode()

    def test_content_type_lookup_preserves_all_header_casings(self):
        for name in ("Content-Type", "content-type", "CONTENT-TYPE", "cOnTeNt-TyPe"):
            with self.subTest(name=name):
                self._response_with_raw_headers(
                    [(name, "Text/Event-Stream; charset=UTF-8")], self._completed_stream(),
                )
                result = self.provider.generate(self.request)
                self.assertEqual(result.content, "안전한 모의 응답")

    def test_missing_content_type_requires_valid_completed_sse_and_reports_anomaly(self):
        self._response_with_raw_headers([], self._completed_stream(), split_bytes=True)
        with self.assertLogs("multi_ai_studio.providers.chatgpt", level="WARNING") as logs:
            result = self.provider.generate(self.request)
        self.assertEqual(result.content, "안전한 모의 응답")
        self.assertEqual(len(self.fake.inferences), 1)
        self.assertEqual(len(logs.records), 1)
        detail = json.loads(logs.records[0].getMessage().split(" ", 1)[1])
        self.assertEqual(detail["reason"], "validated_sse_missing_content_type")
        for private in ("test-access-token", "test-refresh-token", "안전한", self.account):
            self.assertNotIn(private, logs.records[0].getMessage())

    def test_present_empty_wrong_and_duplicate_content_types_never_use_fallback(self):
        for headers, state in (
            ([("Content-Type", "")], "empty"),
            ([("Content-Type", " ; charset=utf-8")], "empty"),
            ([("Content-Type", "application/json")], "present"),
            ([("Content-Type", "text/html")], "present"),
            ([("Content-Type", "text/event-stream"), ("content-type", "text/event-stream")], "multiple"),
            ([("Content-Type", "text/event-stream"), ("content-type", "application/json")], "multiple"),
        ):
            with self.subTest(headers=headers):
                self._response_with_raw_headers(headers, self._completed_stream())
                error, detail = self._failure_with_log()
                self.assertEqual(error.status, 502)
                self.assertEqual(detail["reason"], "unexpected_content_type")
                self.assertEqual(detail["content_type_state"], state)
                self.assertEqual(detail["content_type_header_count"], len(headers))
                self.assertEqual(detail["stage"], "http_response")

    def test_headerless_non_sse_and_invalid_sse_are_rejected_with_safe_diagnostics(self):
        complete = self._completed_stream()
        for body, reason in (
            (b"", "missing_completed"),
            (b"<html>test-access-token</html>\n\n", "invalid_sse_framing"),
            (b'{"private":"test-access-token"}\n\n', "invalid_sse_framing"),
            (b"private test-access-token\n\n" + complete, "invalid_sse_framing"),
            (b"data: test-access-token\n\n", "invalid_sse_json"),
            (b'data: {"type":"private-test-access-token"}\n\n', "invalid_event_type"),
            (b'event: response.failed\ndata: {"type":"response.completed"}\n\n', "sse_event_type_mismatch"),
            (b'data: {"type":"response.output_text.delta","delta":"test-access-token"}\n\n', "missing_completed"),
            (b"data: [DONE]\n\n", "missing_completed"),
            (b'data: {"type":"response.completed","response":{}}\n\n', "invalid_completed_status"),
        ):
            with self.subTest(reason=reason):
                self._response_with_raw_headers([], body)
                error, detail = self._failure_with_log()
                self.assertEqual(error.status, 502)
                self.assertEqual(detail["reason"], reason)
                self.assertEqual(detail["content_type_state"], "missing")
                self.assertEqual(detail["content_type_header_count"], 0)
                self.assertEqual(detail["response_format"], "missing")

    def test_headerless_upstream_error_preserves_limit_and_does_not_retry(self):
        body = b'event: error\ndata: {"type":"error","code":"subscription_sharing_usage_limit_exceeded","message":"test-access-token"}\n\n'
        self._response_with_raw_headers([], body)
        error, detail = self._failure_with_log()
        self.assertEqual((error.code, error.status, error.provider_status),
                         ("subscription_sharing_usage_limit_exceeded", 429, 200))
        self.assertEqual(detail["reason"], "upstream_stream_error")
        self.assertTrue(self.sessions.status()["accounts"][0]["connected"])
        self.assertTrue(self.sessions.status()["accounts"][0]["usage_blocked"])
        with self.assertRaises(ChatGPTError):
            self.provider.generate(self.request)
        self.assertEqual(len(self.fake.inferences), 1)

    def test_invalid_headerless_response_never_saves_a_partial_turn(self):
        self._response_with_raw_headers([], b"<html>not SSE</html>\n\n")
        settings = Settings(planner_provider_id="mock", reviewer_provider_id="chatgpt",
                            reviewer_model_name="test-plan-a", chatgpt_account_id=self.account)
        repository = InMemoryConversationRepository()
        service = build_service(settings, repository=repository, chatgpt_sessions=self.sessions)
        room = service.start_conversation()
        with self.assertLogs("multi_ai_studio.providers.chatgpt", level="WARNING"):
            with self.assertRaises(ChatGPTError):
                service.run_turn(room.conversation_id, "test only", build_agents(settings))
        self.assertEqual(repository.get(room.conversation_id).messages, ())
        self.assertEqual(len(self.fake.inferences), 1)


if __name__ == "__main__":
    unittest.main()
