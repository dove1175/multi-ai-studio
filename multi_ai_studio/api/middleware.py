"""Local Host/Origin checks with an explicit container proxy peer exception."""

import asyncio
import socket
from ipaddress import ip_address
from urllib.parse import urlsplit

from multi_ai_studio.api.errors import error_response


def _local_peer(host: str) -> bool:
    try:
        address = ip_address(host)
        mapped = getattr(address, "ipv4_mapped", None)
        return (mapped or address).is_loopback
    except ValueError:
        return False


def _normalized_address(host: str):
    address = ip_address(host)
    return getattr(address, "ipv4_mapped", None) or address


async def _proxy_peer(host: str, proxy_host: str | None) -> bool:
    """Trust a named container's actual peer address, never forwarded headers."""
    if proxy_host is None:
        return False
    try:
        peer = _normalized_address(host)
        if peer.is_global or peer.is_unspecified or peer.is_multicast:
            return False
        addresses = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(proxy_host, None, type=socket.SOCK_STREAM),
            timeout=2,
        )
        return any(_normalized_address(item[4][0]) == peer for item in addresses)
    except (OSError, ValueError, TimeoutError):
        # DNS changes/failures deny access; no public network range is trusted.
        return False


def _authority(value: str, scheme: str):
    parsed = urlsplit(scheme + "://" + value)
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise ValueError
    if parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError
    return parsed.hostname, parsed.port or (443 if scheme == "https" else 80)


class LocalOnlyMiddleware:
    def __init__(self, app, *, trusted_proxy_host: str | None = None):
        self.app = app
        self.trusted_proxy_host = trusted_proxy_host

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        peer = scope.get("client")
        if peer is None or not (
            _local_peer(peer[0]) or await _proxy_peer(peer[0], self.trusted_proxy_host)
        ):
            await error_response(403, "local_only", "로컬 환경에서만 접근할 수 있습니다.")(
                scope, receive, send
            )
            return
        headers = scope.get("headers", [])
        hosts = [value.decode("latin-1") for key, value in headers if key.lower() == b"host"]
        try:
            if len(hosts) != 1:
                raise ValueError
            authority = _authority(hosts[0], scope.get("scheme", "http"))
        except ValueError:
            await error_response(400, "invalid_host", "허용되지 않은 Host입니다.")(scope, receive, send)
            return
        origins = [value.decode("latin-1") for key, value in headers if key.lower() == b"origin"]
        route_path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
        oauth_origin = (route_path == "/auth/callback" and scope.get("method") == "GET"
                        and origins == ["https://auth.openai.com"])
        if origins and not oauth_origin:
            try:
                origin = urlsplit(origins[0])
                if (
                    len(origins) != 1 or origin.scheme not in ("http", "https")
                    or origin.scheme != scope.get("scheme", "http")
                    or origin.path or origin.query or origin.fragment
                    or _authority(origin.netloc, origin.scheme) != authority
                ):
                    raise ValueError
            except ValueError:
                await error_response(403, "origin_not_allowed", "허용되지 않은 Origin입니다.")(
                    scope, receive, send
                )
                return

        started = False
        async def guarded_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)
        try:
            await self.app(scope, receive, guarded_send)
        except Exception:
            # Avoid returning or logging raw exceptions that might contain credentials.
            if not started:
                await error_response(500, "internal_error", "서버 요청 처리에 실패했습니다.")(
                    scope, receive, send
                )
