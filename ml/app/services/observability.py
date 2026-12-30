"""Request log and `GET /metrics` for the reader service. No dependency, no client address, no file name.

/metrics is closed unless METRICS_TOKEN (16+ characters) is set, and then needs `Authorization: Bearer
<token>`; otherwise it answers 404 like any unknown path. Labels hold the route pattern, never the path a
client typed, so the number of series stays small.

LOG_FORMAT=json writes one JSON object per line with the names Cloud Logging reads (`severity`,
`message`); the default is a plain line.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Callable

from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 40.0, 80.0)
METHODS = {"GET", "POST", "HEAD", "OPTIONS"}
MIN_TOKEN = 16


def log_line(severity: str, message: str, **fields) -> str:
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    if os.getenv("LOG_FORMAT", "text").lower() == "json":
        return json.dumps({"time": now, "severity": severity, "message": message, **fields}, ensure_ascii=False)
    rest = " ".join(f"{k}={v}" for k, v in fields.items())
    return f"[{now}] {severity} {message} {rest}".rstrip()


class _Stdout(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        sys.stdout.write(record.getMessage() + "\n")
        sys.stdout.flush()


access = logging.getLogger("agrimate.access")  # its own handler: the line is already formatted
access.setLevel(logging.INFO)
access.propagate = False
if not access.handlers:
    access.addHandler(_Stdout())


def _rss_bytes() -> int:
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):  # not Linux
        return 0


class Metrics:
    def __init__(self, gauges: dict[str, Callable[[], int]] | None = None):
        self.requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self.durations: dict[tuple[str, str], list[float]] = {}  # one slot per bucket, then sum, count
        self.plans: dict[str, int] = defaultdict(int)
        self.gauges = gauges or {}

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        method = method if method in METHODS else "OTHER"
        self.requests[(method, route, status)] += 1
        row = self.durations.setdefault((method, route), [0.0] * (len(BUCKETS) + 2))
        for i, le in enumerate(BUCKETS):
            if seconds <= le:
                row[i] += 1
        row[-2] += seconds
        row[-1] += 1

    def render(self) -> str:
        out: list[str] = []

        def head(name: str, kind: str, text: str) -> None:
            out.extend((f"# HELP {name} {text}", f"# TYPE {name} {kind}"))

        head("agrimate_ml_http_requests_total", "counter", "Requests answered, by route pattern and status.")
        for (m, r, s), n in self.requests.items():
            out.append(f'agrimate_ml_http_requests_total{{method="{m}",route="{r}",status="{s}"}} {n}')
        name = "agrimate_ml_http_request_duration_seconds"
        head(name, "histogram", "Time to answer; for a card photo this includes waiting for a turn.")
        for (m, r), row in self.durations.items():
            label = f'method="{m}",route="{r}"'
            out.extend(f'{name}_bucket{{{label},le="{le}"}} {int(row[i])}' for i, le in enumerate(BUCKETS))
            out.extend((f'{name}_bucket{{{label},le="+Inf"}} {int(row[-1])}', f"{name}_sum{{{label}}} {row[-2]}",
                        f"{name}_count{{{label}}} {int(row[-1])}"))
        head("agrimate_ml_plans_total", "counter",
             "Soil-plan answers by status. A rising needs_input share means cards the reader will not read.")
        out.extend(f'agrimate_ml_plans_total{{status="{s}"}} {n}' for s, n in self.plans.items())
        for gauge, read in self.gauges.items():
            head(gauge, "gauge", "Card reads now.")
            out.append(f"{gauge} {read()}")
        head("process_resident_memory_bytes", "gauge", "Resident memory.")
        out.append(f"process_resident_memory_bytes {_rss_bytes()}")
        return "\n".join(out) + "\n"


def route_of(scope: Scope) -> str:
    """The matched route's pattern. A router included with a prefix records its own part only ("/soil-plan");
    when that part has no parameter the request path is the pattern, prefix included."""
    pattern = getattr(scope.get("route"), "path", None)
    if not pattern:
        return "unmatched"
    path = scope["path"]
    return path if "{" not in pattern and path.endswith(pattern) else pattern


class RequestLogMiddleware:
    """Times and logs every request. Plain ASGI, so an upload is never buffered here."""

    def __init__(self, app: ASGIApp, metrics: Metrics):
        self.app, self.metrics = app, metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-request-id"), "")
        ok = 0 < len(given) <= 64 and all(c.isascii() and (c.isalnum() or c in "-_") for c in given)
        request_id = given if ok else str(uuid.uuid4())
        start, status = time.perf_counter(), 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message.get("headers", ()), (b"x-request-id", request_id.encode())]}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            seconds = time.perf_counter() - start
            route = route_of(scope)
            self.metrics.observe(scope["method"], route, status, seconds)
            access.info("%s", log_line("INFO" if status < 500 else "ERROR", "request", requestId=request_id,
                                       method=scope["method"], route=route, status=status, ms=round(seconds * 1000)))


def install_observability(app: FastAPI, metrics: Metrics) -> None:
    app.add_middleware(RequestLogMiddleware, metrics=metrics)

    @app.get("/metrics", include_in_schema=False)
    def metrics_page(request: Request) -> PlainTextResponse:
        token = os.getenv("METRICS_TOKEN", "")
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if len(token) < MIN_TOKEN or not hmac.compare_digest(given.encode(), token.encode()):
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4",
                                 headers={"Cache-Control": "no-store"})
