"""Local notification inbox. Only bounded, allow-listed alert metadata is kept.

No external accounts, outbound calls, payload logging or persistent credentials.
"""

import json
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

ALERTS = frozenset(("StudioTargetDown", "StudioServiceUnavailable", "StudioNginxUnavailable",
                   "StudioPostgresUnavailable", "StudioAPIHighErrorRate", "StudioAPISlow",
                   "StudioProviderFailures", "StudioDatabaseConnectionsHigh",
                   "StudioHostCPUHigh", "StudioHostMemoryHigh"))
EVENTS = deque(maxlen=200)
LOCK = Lock()


def safe_events(payload):
    result = []
    for alert in payload.get("alerts", [])[:50]:
        labels = alert.get("labels", {})
        name, status = labels.get("alertname"), alert.get("status")
        if name in ALERTS and status in ("firing", "resolved"):
            result.append({"alertname": name, "status": status})
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log request URLs, headers, bodies or Alertmanager annotations.

    def reply(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"status": "ok"})
        if self.path != "/events":
            return self.reply(404, {})
        with LOCK:
            events = list(EVENTS)
        self.reply(200, events)

    def do_POST(self):
        if self.path != "/alerts":
            return self.reply(404, {})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                return self.reply(413, {})
            events = safe_events(json.loads(self.rfile.read(length)))
        except (ValueError, TypeError, AttributeError, KeyError):
            return self.reply(400, {})
        with LOCK:
            EVENTS.extend(events)
        self.reply(200, {"accepted": len(events)})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
