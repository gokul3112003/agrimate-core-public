"""Uploads that stop half-way, and too many at once.

uvicorn waits for the rest of a request body for ever. Until it is complete, the part of a photo that has arrived
lies in /tmp, which is a small memory disk in production. Measured on 24 Dec 2026 on the production containers:
23 phones that lost their signal 2.8 MB into an upload filled the 64 MB, and from then on every photo over 1 MB was
answered "400 There was an error parsing the body", for as long as those connections stayed open, while /health was
fine. Two rules, both on this side of the parser:

- A body must keep coming: `idle_s` without a byte, or `total_s` for all of it, ends in a 408 and the connection is
  closed. The page itself gives up after 120 s, so `total_s` is above that.
- All bodies together may hold `budget` bytes. Above it an upload is told 429 `busy`, which the page already explains,
  and the ones that are under way finish. The production /tmp is larger than the budget, so it can't fill up first.
"""
from __future__ import annotations

import asyncio
import os
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.services.errors import MB, ApiError

IDLE_S, TOTAL_S, BUDGET_MB = 30.0, 150.0, 96.0


def _env(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, default))
    except ValueError:
        return default
    return value if 0 < value < float("inf") else default


class UploadGateMiddleware:
    """Plain ASGI, so nothing is buffered here. One event loop runs it, so the counter needs no lock."""

    def __init__(self, app: ASGIApp, idle_s: float | None = None, total_s: float | None = None,
                 budget: int | None = None):
        self.app = app
        self.idle_s = idle_s or _env("AGRIMATE_UPLOAD_IDLE_S", IDLE_S)
        self.total_s = total_s or _env("AGRIMATE_UPLOAD_TOTAL_S", TOTAL_S)
        self.budget = budget or int(_env("AGRIMATE_UPLOADS_MB", BUDGET_MB) * MB)
        self.held = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        deadline, taken, complete = time.monotonic() + self.total_s, 0, False

        async def gated() -> Message:
            nonlocal taken, complete
            if complete:  # from here on `receive` only waits for the client to leave
                return await receive()
            try:
                message = await asyncio.wait_for(receive(), min(self.idle_s, max(0.0, deadline - time.monotonic())))
            except TimeoutError:
                raise ApiError(408, "upload_timeout", "The upload stopped or was too slow. Check the connection and try again.",
                               headers={"Connection": "close"}) from None
            complete = message["type"] != "http.request" or not message.get("more_body", False)
            size = len(message.get("body", b""))
            if size and self.held + size > self.budget:
                raise ApiError(429, "busy", "The reader is busy with other cards. Try again in a few seconds.",
                               headers={"Retry-After": "5"})
            taken += size
            self.held += size
            return message

        try:
            await self.app(scope, gated, send)
        finally:
            self.held -= taken
