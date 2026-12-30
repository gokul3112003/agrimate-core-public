"""One error contract for the ML service (ADR-0013).

Every error body is JSON with a human `detail` (kept for older callers) and a machine `code`
that stays stable across releases, so a page can branch on it without parsing prose:

    {"detail": "Photo is larger than 5 MB.", "code": "file_too_large"}

Codes this service can return, by status:

    400 bad_request
    404 not_found, 405 method_not_allowed, 408 upload_timeout
    413 file_too_large, audio_too_large, audio_too_long, payload_too_large
    415 unsupported_media_type, unsupported_audio_type
    422 invalid_request, unreadable_image, undecodable_audio, empty_file, invalid_language
    429 busy
    500 internal_error
    502 reader_failed, upstream_failed
    503 reader_unavailable, voice_assistant_not_configured, voice_upstream_unavailable,
        stt_local_disabled, stt_local_unavailable, service_unavailable

Validation errors keep FastAPI's `detail` list (location, message, type) without echoing the
submitted input, so a rejected upload or typed value never comes back in a log or a response.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncIterator, Iterator, Optional

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("agrimate.ml")

MB = 1024 * 1024


class ServiceNotConfigured(RuntimeError):
    """A paid API this feature needs has no key. The endpoint answers 503 rather than inventing output."""


class ApiError(HTTPException):
    """An HTTP error with a stable machine-readable `code` (and optional extra JSON fields)."""

    def __init__(self, status_code: int, code: str, detail: str, *, headers: Optional[dict] = None,
                 **extra: Any):
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
        self.extra = extra


_DEFAULT_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 413: "payload_too_large", 415: "unsupported_media_type",
    422: "invalid_request", 429: "rate_limited", 500: "internal_error", 502: "upstream_failed",
    503: "service_unavailable",
}


def default_code(status_code: int) -> str:
    return _DEFAULT_CODES.get(status_code, "error")


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code == 400 and isinstance(exc.__cause__, OSError):
        # FastAPI calls every failure while it stores an upload a 400. A full disk is not the farmer's mistake.
        log.error("could not store an upload: %s errno %s", type(exc.__cause__).__name__, exc.__cause__.errno)
        return JSONResponse({"detail": "The upload could not be stored. Try again in a few minutes.",
                             "code": "service_unavailable"}, status_code=503)
    if isinstance(exc, ApiError):
        body = {"detail": exc.detail, "code": exc.code, **exc.extra}
    else:
        body = {"detail": exc.detail, "code": default_code(exc.status_code)}
    return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))


async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default echoes `input` and `ctx`; a rejected field may hold a farmer's value or a file.
    errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
              for e in exc.errors()]
    return JSONResponse({"detail": errors, "code": "invalid_request"}, status_code=422)


async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    # Class name only: the message may quote user data.
    log.error("unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path)
    return JSONResponse({"detail": "Internal error.", "code": "internal_error"}, status_code=500)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(Exception, _unhandled_handler)


async def read_upload(file: UploadFile, limit: int, *, code: str, what: str) -> bytes:
    """Read an upload but stop one byte past `limit`: a 413, not a gigabyte in memory. Empty is a 422."""
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, code, f"{what} is larger than {limit // MB} MB.")
    if not data:
        raise ApiError(422, "empty_file", "The uploaded file is empty.")
    return data


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, default)))
    except ValueError:
        return default


class ConcurrencyGate:
    """Refuse (429, Retry-After) instead of queueing when too many heavy requests are in flight.

    One event loop runs the handlers, so the counter needs no lock: there is no await between the
    check and the increment.
    """

    def __init__(self, env_name: str, default: int):
        self.env_name, self.default, self.inflight = env_name, default, 0

    @property
    def limit(self) -> int:
        return _env_int(self.env_name, self.default)

    @contextmanager
    def slot(self) -> Iterator[None]:
        if self.inflight >= self.limit:
            raise ApiError(429, "busy", "The service is busy with other requests. Try again in a few seconds.",
                           headers={"Retry-After": "5"})
        self.inflight += 1
        try:
            yield
        finally:
            self.inflight -= 1


class AdmissionQueue:
    """Bounded admission for the card reader: `limit` reads run at once, up to `queue` more wait their
    turn, and anything beyond that is refused at once with 429 `busy` and a Retry-After.

    Why: a read holds the decoded photo and the OCR working set (about 100 MB), and one OCR session
    runs one inference at a time anyway. Without a bound, 60 simultaneous uploads measured at 2.1 GB of
    memory and a 100 s wait for every one of them (docs/PRODUCTION_READINESS.md). With a bound, memory
    stays flat, the farmers at the front are served in a few seconds, and the rest are told to retry.

    A slot is handed straight from a finishing request to the oldest waiter, so the order is first in,
    first out and a woken waiter cannot lose its turn to a newcomer. One event loop runs the handlers,
    so the counters need no lock: there is no await between a check and the change it guards.
    """

    def __init__(self, limit_env: str, limit_default: int, queue_env: str, queue_default: int):
        self.limit_env, self.limit_default = limit_env, limit_default
        self.queue_env, self.queue_default = queue_env, queue_default
        self.inflight = 0
        self._waiters: deque[asyncio.Future] = deque()

    @property
    def limit(self) -> int:
        return _env_int(self.limit_env, self.limit_default)

    @property
    def queue(self) -> int:
        try:
            return max(0, int(os.getenv(self.queue_env, self.queue_default)))
        except ValueError:
            return self.queue_default

    @property
    def waiting(self) -> int:
        return len(self._waiters)

    def _busy(self) -> ApiError:
        return ApiError(429, "busy", "The reader is busy with other cards. Try again in a few seconds.",
                        headers={"Retry-After": "5"})

    def _release(self) -> None:
        while self._waiters:
            nxt = self._waiters.popleft()
            if not nxt.done():
                nxt.set_result(None)  # the slot passes to the waiter; `inflight` stays as it is
                return
        self.inflight -= 1

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        if self.inflight < self.limit:
            self.inflight += 1
        else:
            if len(self._waiters) >= self.queue:
                raise self._busy()
            fut: asyncio.Future = asyncio.get_running_loop().create_future()
            self._waiters.append(fut)
            try:
                await fut
            except BaseException:  # the client went away while waiting
                if fut in self._waiters:
                    self._waiters.remove(fut)
                elif fut.done() and not fut.cancelled():
                    self._release()  # the slot had already been handed to us: pass it on
                raise
        try:
            yield
        finally:
            self._release()

