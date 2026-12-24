"""Prometheus metrics. Labels hold route templates, never ids, names or questions."""

from __future__ import annotations

from fastapi import Request
from prometheus_client import Counter, Histogram, start_http_server

REQUESTS = Counter("lab_http_requests_total", "Requests", ["method", "route", "status"])
SECONDS = Histogram(
    "lab_http_request_seconds",
    "Time to answer a request",
    ["route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)

ASSISTANT = Counter(
    "lab_assistant_total", "Questions and agent tasks, by how they ended", ["kind", "outcome"]
)
CLAIMS = Counter("lab_assistant_claims_total", "Sentences written by the model", ["kind", "result"])


def observe(request: Request, status: int, seconds: float) -> None:
    route = getattr(request.scope.get("route"), "path", "refused")
    REQUESTS.labels(request.method, route, str(status)).inc()
    SECONDS.labels(route).observe(seconds)


def start_server(port: int) -> None:
    if port:
        start_http_server(port)
