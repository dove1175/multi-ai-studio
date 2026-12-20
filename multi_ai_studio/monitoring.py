"""Bounded, payload-free metrics. One registry per API process/app instance."""

from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, ProcessCollector

PROVIDERS = frozenset(("mock", "gemini", "groq", "chatgpt", "timely", "timely_claude",
                       "timely_gemini", "timely_solar"))
METHODS = frozenset(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"))


class StudioMetrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        self.requests = Counter("studio_http_requests_total", "Completed API requests",
                                ("method", "route", "status"), registry=self.registry)
        self.duration = Histogram("studio_http_request_duration_seconds", "Full response time, including SSE",
                                  ("method", "route"), registry=self.registry,
                                  buckets=(.01, .05, .1, .25, .5, 1, 2, 5, 15, 30, 60, 120, 420))
        self.inflight = Gauge("studio_http_requests_in_progress", "Active API requests", registry=self.registry)
        self.provider_calls = Counter("studio_ai_provider_calls_total", "Generation outcomes, not catalog requests",
                                      ("provider", "outcome"), registry=self.registry)
        self.provider_duration = Histogram("studio_ai_provider_duration_seconds", "Generation adapter latency",
                                           ("provider",), registry=self.registry,
                                           buckets=(.01, .1, 1, 5, 15, 30, 60, 120, 420))
        for provider in PROVIDERS:
            for outcome in ("success", "failure"):
                self.provider_calls.labels(provider, outcome)

    def provider_finished(self, provider, success, duration):
        # Unknown custom adapters are bounded too; no arbitrary metadata labels.
        provider = provider if provider in PROVIDERS else "other"
        self.provider_calls.labels(provider, "success" if success else "failure").inc()
        self.provider_duration.labels(provider).observe(max(0, duration))


class RequestMetricsMiddleware:
    def __init__(self, app, *, metrics, routes):
        self.app, self.metrics = app, metrics
        # Capture only templates from the application's own route table.
        self.routes = frozenset(route.path for route in routes if hasattr(route, "path"))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started, status = perf_counter(), 500
        self.metrics.inflight.inc()

        async def measured_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, measured_send)
        finally:
            route = getattr(scope.get("route"), "path", None)
            route = route if route in self.routes else "unmatched"
            method = scope.get("method")
            method = method if method in METHODS else "OTHER"
            self.metrics.requests.labels(method, route, str(status)).inc()
            self.metrics.duration.labels(method, route).observe(perf_counter() - started)
            self.metrics.inflight.dec()
