"""Container proxy boundaries are tested without DNS/network or real AI calls."""

import asyncio
import socket
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from multi_ai_studio.api.app import create_app
from multi_ai_studio.api.container import main as container_main
from multi_ai_studio.api.middleware import _proxy_peer
from multi_ai_studio.config import Settings


class ContainerProxyTests(unittest.TestCase):
    def setUp(self):
        blocker = patch("httpx.HTTPTransport.handle_request",
                        side_effect=AssertionError("external AI HTTP forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def client(self, peer="172.20.0.2", **kwargs):
        return TestClient(
            create_app(Settings(), trusted_proxy_host="frontend"),
            base_url="http://127.0.0.1:8080", client=(peer, 50000), root_path="/api", **kwargs,
        )

    def test_named_proxy_can_run_mock_and_swagger_uses_api_prefix(self):
        with patch("multi_ai_studio.api.middleware._proxy_peer", new=AsyncMock(return_value=True)) as peer_check:
            with self.client() as client:
                self.assertEqual(client.get("/health").status_code, 200)
                room = client.post("/conversations", headers={"Origin": "http://127.0.0.1:8080"}).json()
                response = client.post("/conversations/" + room["conversation_id"] + "/messages",
                                       json={"prompt": "container mock", "provider": "mock"},
                                       headers={"Origin": "http://127.0.0.1:8080"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual([m["provider_id"] for m in response.json()["messages"]], ["mock", "mock"])
                self.assertIn("/api/openapi.json", client.get("/docs").text)
                self.assertIn({"url": "/api"}, client.get("/openapi.json").json()["servers"])
            peer_check.assert_awaited_with("172.20.0.2", "frontend")

    def test_unrecognized_peer_cannot_spoof_forwarded_identity(self):
        with patch("multi_ai_studio.api.middleware._proxy_peer", new=AsyncMock(return_value=False)):
            with self.client() as client:
                response = client.get("/health", headers={
                    "X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1",
                    "Forwarded": "for=127.0.0.1;host=localhost",
                })
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["error"]["code"], "local_only")

    def test_allowed_peer_still_requires_local_host_and_matching_origin(self):
        with patch("multi_ai_studio.api.middleware._proxy_peer", new=AsyncMock(return_value=True)):
            with self.client() as client:
                for headers, status in (
                    ({"Host": "public.example"}, 400),
                    ({"Origin": "https://example.com"}, 403),
                    ({"Origin": "http://127.0.0.1:5173"}, 403),
                    ({"Origin": "null"}, 403),
                ):
                    with self.subTest(status=status):
                        self.assertEqual(client.post("/conversations", headers=headers).status_code, status)

    def test_regular_app_does_not_enable_container_peer_access(self):
        with TestClient(create_app(Settings()), base_url="http://127.0.0.1",
                        client=("172.20.0.2", 50000)) as client:
            self.assertEqual(client.get("/health").status_code, 403)

    def test_container_health_on_loopback_needs_no_dns(self):
        with patch("multi_ai_studio.api.middleware._proxy_peer", new=AsyncMock()) as lookup:
            with self.client(peer="127.0.0.1") as client:
                self.assertEqual(client.get("/health").status_code, 200)
            lookup.assert_not_awaited()

    def test_container_runner_has_explicit_network_binding_and_no_forwarded_trust(self):
        with (
            patch("multi_ai_studio.api.container.Settings.from_env", return_value=Settings()),
            patch("multi_ai_studio.api.container.uvicorn.run") as run,
            patch("multi_ai_studio.api.container.start_http_server") as metrics_server,
        ):
            metrics_server.return_value = (unittest.mock.Mock(), unittest.mock.Mock())
            self.assertEqual(container_main(), 0)
        self.assertEqual(run.call_args.kwargs["host"], "0.0.0.0")
        self.assertEqual(run.call_args.kwargs["port"], 8000)
        self.assertEqual(run.call_args.kwargs["workers"], 1)
        self.assertFalse(run.call_args.kwargs["proxy_headers"])
        self.assertEqual(run.call_args.kwargs["root_path"], "/api")

    def test_container_configuration_error_is_sanitized(self):
        with (
            patch("multi_ai_studio.api.container.Settings.from_env", side_effect=ValueError("private diagnostic")),
            patch("multi_ai_studio.api.container.print") as output,
        ):
            self.assertEqual(container_main(), 1)
        self.assertNotIn("private diagnostic", str(output.call_args))


class ProxyDnsTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_resolved_proxy_peer_is_accepted(self):
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.20.0.2", 0))]
        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo", new=AsyncMock(return_value=addresses)) as lookup:
            self.assertTrue(await _proxy_peer("172.20.0.2", "frontend"))
            self.assertFalse(await _proxy_peer("172.20.0.3", "frontend"))
            self.assertTrue(await _proxy_peer("::ffff:172.20.0.2", "frontend"))
            lookup.assert_awaited_with("frontend", None, type=socket.SOCK_STREAM)

    async def test_ip_changes_are_resolved_again(self):
        first = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.20.0.2", 0))]
        second = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.20.0.3", 0))]
        with patch.object(asyncio.get_running_loop(), "getaddrinfo",
                          new=AsyncMock(side_effect=[first, second, second])):
            self.assertTrue(await _proxy_peer("172.20.0.2", "frontend"))
            self.assertFalse(await _proxy_peer("172.20.0.2", "frontend"))
            self.assertTrue(await _proxy_peer("172.20.0.3", "frontend"))

    async def test_dns_failure_and_timeout_deny_access(self):
        for failure in (OSError("private DNS error"), TimeoutError()):
            with self.subTest(failure=type(failure).__name__):
                with patch.object(asyncio.get_running_loop(), "getaddrinfo",
                                  new=AsyncMock(side_effect=failure)):
                    self.assertFalse(await _proxy_peer("172.20.0.2", "frontend"))

    async def test_default_mode_invalid_and_public_peers_never_resolve(self):
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", new=AsyncMock()) as lookup:
            for peer, name in (("172.20.0.2", None), ("invalid", "frontend"),
                               ("8.8.8.8", "frontend"), ("0.0.0.0", "frontend")):
                self.assertFalse(await _proxy_peer(peer, name))
            lookup.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
