"""Payload/label privacy, response accounting, Mock failures and SSE metrics."""

import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from prometheus_client import generate_latest

from multi_ai_studio.api.app import create_app
from multi_ai_studio.config import Settings
from multi_ai_studio.domain.exceptions import ProviderResponseError
from multi_ai_studio.domain.models import GenerationResult
from multi_ai_studio.monitoring import StudioMetrics
from multi_ai_studio.providers.mock import MockProvider
from monitoring.webhook import safe_events


class MonitoringTests(unittest.TestCase):
    def client(self):
        app = create_app(Settings())
        return app, TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))

    def sample(self, app, name, labels=None):
        return app.state.metrics.registry.get_sample_value(name, labels or {})

    def test_request_metrics_never_include_ids_queries_headers_or_body(self):
        app, client = self.client()
        secret = "SECRET-metric-leak-marker"
        with client:
            room = client.post("/conversations").json()["conversation_id"]
            response = client.post(f"/conversations/{room}/messages?token={secret}",
                                   json={"prompt": secret, "provider": "mock", "mode": "single"},
                                   headers={"Authorization": "Bearer " + secret, "Cookie": "auth=" + secret})
            self.assertEqual(response.status_code, 200)
            client.get("/unknown/" + secret, headers={"X-Api-Key": secret})
            client.request("PRIVATE-" + secret, "/unknown/" + secret)
            self.assertEqual(client.get("/metrics").status_code, 404)
        text = generate_latest(app.state.metrics.registry).decode()
        self.assertNotIn(secret, text)
        self.assertNotIn(room, text)
        self.assertIn('route="/conversations/{conversation_id}/messages"', text)
        self.assertIn('method="OTHER"', text)
        self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "success"}), 1)
        self.assertEqual(self.sample(app, "studio_http_requests_in_progress"), 0)

    def test_mock_failure_recovery_and_registry_isolation(self):
        app, client = self.client()
        with client:
            room = client.post("/conversations").json()["conversation_id"]
            with patch.object(MockProvider, "generate", side_effect=ProviderResponseError("PRIVATE ERROR")):
                response = client.post(f"/conversations/{room}/messages", json={"prompt": "private", "mode": "single"})
                self.assertEqual(response.status_code, 502)
            self.assertEqual(client.post(f"/conversations/{room}/messages", json={"prompt": "restored", "mode": "single"}).status_code, 200)
        for outcome in ("failure", "success"):
            self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": outcome}), 1)
        self.assertNotIn("PRIVATE ERROR", generate_latest(app.state.metrics.registry).decode())
        other, _ = self.client()
        self.assertEqual(self.sample(other, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "failure"}), 0)

    def test_sse_failures_are_counted_even_when_http_status_is_200(self):
        app, client = self.client()
        with client:
            room = client.post("/conversations").json()["conversation_id"]
            path = f"/conversations/{room}/court"
            config = client.get(path).json()
            config["execution_order"] = ["ijo"]
            config = client.put(path, json=config).json()
            with patch.object(MockProvider, "generate", side_effect=ProviderResponseError("private")):
                response = client.post(path + "/meetings/stream", json={"prompt": "private",
                    "config_version": config["version"], "request_id": str(uuid4())})
            self.assertEqual(response.status_code, 200)
            self.assertIn("meeting_failed", response.text)
            response = client.post(path + "/meetings/stream", json={"prompt": "recovered",
                "config_version": config["version"], "request_id": str(uuid4())})
            self.assertIn("meeting_completed", response.text)
        self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "failure"}), 1)
        self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "success"}), 1)
        self.assertEqual(self.sample(app, "studio_http_request_duration_seconds_count", {
            "method": "POST", "route": "/conversations/{conversation_id}/court/meetings/stream"}), 2)

    def test_rejected_requests_are_counted_without_untrusted_labels(self):
        app, client = self.client()
        with client:
            self.assertEqual(client.get("/health", headers={"Host": "PRIVATE.example"}).status_code, 400)
        self.assertEqual(self.sample(app, "studio_http_requests_total", {"method": "GET", "route": "unmatched", "status": "400"}), 1)
        self.assertNotIn("PRIVATE", generate_latest(app.state.metrics.registry).decode())

    def test_webhook_discards_all_non_allowlisted_metadata(self):
        payload = {"alerts": [{"status": "firing", "labels": {"alertname": "StudioTargetDown", "secret": "PRIVATE"},
                               "annotations": {"body": "PRIVATE"}},
                              {"status": "resolved", "labels": {"alertname": "StudioTargetDown"}},
                              {"status": "firing", "labels": {"alertname": "PRIVATE"}}]}
        self.assertEqual(safe_events(payload), [{"alertname": "StudioTargetDown", "status": "firing"},
                                               {"alertname": "StudioTargetDown", "status": "resolved"}])
        self.assertNotIn("PRIVATE", json.dumps(safe_events(payload)))

    def test_repository_failure_is_not_an_ai_provider_failure(self):
        app, client = self.client()
        with client:
            room = client.post("/conversations").json()["conversation_id"]
            with patch.object(app.state.repository, "append_messages", side_effect=RuntimeError("PRIVATE DB failure")):
                response = client.post(f"/conversations/{room}/messages", json={"prompt": "private", "mode": "single"})
            self.assertEqual(response.status_code, 500)
        self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "success"}), 1)
        self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "failure"}), 0)
        self.assertNotIn("PRIVATE", generate_latest(app.state.metrics.registry).decode())

    def test_invalid_adapter_response_counts_as_failure_without_metadata_labels(self):
        app, client = self.client()
        with client:
            room = client.post("/conversations").json()["conversation_id"]
            with patch.object(MockProvider, "generate", return_value=GenerationResult(content="PRIVATE", provider_id="PRIVATE")):
                self.assertEqual(client.post(f"/conversations/{room}/messages",
                    json={"prompt": "private", "mode": "single"}).status_code, 502)
        self.assertEqual(self.sample(app, "studio_ai_provider_calls_total", {"provider": "mock", "outcome": "failure"}), 1)
        self.assertNotIn("PRIVATE", generate_latest(app.state.metrics.registry).decode())

    def test_arbitrary_adapter_labels_are_bounded(self):
        metrics = StudioMetrics()
        metrics.provider_finished("PRIVATE-custom-adapter", False, .5)
        self.assertEqual(metrics.registry.get_sample_value("studio_ai_provider_calls_total",
                         {"provider": "other", "outcome": "failure"}), 1)
        self.assertNotIn("PRIVATE", generate_latest(metrics.registry).decode())

    def test_internal_500_and_latency_are_measured(self):
        app, client = self.client()
        with client:
            with (patch.object(app.state.repository, "check_connection", side_effect=RuntimeError("PRIVATE")),
                  patch("multi_ai_studio.monitoring.perf_counter", side_effect=(10, 13))):
                self.assertEqual(client.get("/health").status_code, 500)
        self.assertEqual(self.sample(app, "studio_http_requests_total", {"method": "GET", "route": "/health", "status": "500"}), 1)
        self.assertEqual(self.sample(app, "studio_http_request_duration_seconds_sum", {"method": "GET", "route": "/health"}), 3)
        self.assertEqual(self.sample(app, "studio_http_requests_in_progress"), 0)
