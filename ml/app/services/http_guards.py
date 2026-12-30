"""Two outer guards of the reader service: a limit on the request body, and security headers.

Why a body limit: FastAPI parses a multipart form before the handler runs, so the per-file limits (5 MB for a
photo, 32 MB for a PDF) came after the whole upload was stored and then read into memory. Measured on 23 Dec
2026: one 800 MB upload took the service from 160 to 981 MB before its 413. Here a declared length over the
limit is refused without reading a byte, and a body with no or a false length is cut at the limit.
"""
from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.upload_guard import MAX_PDF_BYTES
from app.services.errors import MB, ApiError

MAX_BODY_BYTES = MAX_PDF_BYTES + 1 * MB  # the largest file, plus the other form fields
_TOO_LARGE = f"The request is larger than {MAX_BODY_BYTES // MB} MB."


class BodyLimitMiddleware:
    """Plain ASGI, so nothing is buffered here."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES):
        self.app, self.limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = Headers(scope=scope).get("content-length")
        if declared is not None and not (declared.isascii() and declared.isdigit()):
            return await JSONResponse({"detail": "Content-Length is not a number.", "code": "bad_request"},
                                      status_code=400)(scope, receive, send)
        if declared is not None and int(declared[:20]) > self.limit:
            return await JSONResponse({"detail": _TOO_LARGE, "code": "payload_too_large"},
                                      status_code=413)(scope, receive, send)
        taken = 0

        async def limited() -> Message:
            nonlocal taken
            message = await receive()
            taken += len(message.get("body", b""))
            if taken > self.limit:
                raise ApiError(413, "payload_too_large", _TOO_LARGE)  # FastAPI passes this on while it parses
            return message

        await self.app(scope, limited, send)


_FRAME = "frame-ancestors 'none'; base-uri 'none'"
_CSP_API = f"default-src 'none'; {_FRAME}"
_CSP_PAGE = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
             f"img-src 'self' data: blob:; form-action 'self'; {_FRAME}")


class SecurityHeadersMiddleware:
    """The headers the Node API already sends. /docs loads its viewer from a CDN, so there only framing is limited."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                html = headers.get("content-type", "").startswith("text/html")
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Strict-Transport-Security"] = "max-age=31536000"  # browsers ignore it over plain HTTP
                headers["Content-Security-Policy"] = (_CSP_PAGE if scope["path"] == "/soil" else _FRAME) if html else _CSP_API
                if scope["method"] == "POST":
                    headers["Cache-Control"] = "no-store"  # an answer about one farmer's field
            await send(message)

        await self.app(scope, receive, with_headers)
