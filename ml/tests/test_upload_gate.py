"""Uploads that stop half-way are ended, and all uploads together can't fill the disk they are stored on."""
import asyncio
import errno
import tempfile

from fastapi import FastAPI, File, UploadFile
from fastapi.testclient import TestClient

from app.services.errors import install_error_handlers
from app.services.upload_gate import UploadGateMiddleware
from main import app as service

HEAD = (b'--b\r\nContent-Disposition: form-data; name="file"; filename="c.jpg"\r\n'
        b'Content-Type: image/jpeg\r\n\r\n')
END = b"\r\n--b--\r\n"
CHUNK = b"x" * 65536


def make_app():
    """The gate in front of an endpoint that reads one file, with the service's error handlers."""
    inner = FastAPI()
    install_error_handlers(inner)

    @inner.post("/up")
    async def up(file: UploadFile = File(...)):
        return {"size": len(await file.read())}
    return inner


async def post(app, pieces, *, path="/up"):
    """Send `pieces` as one body. A number is a pause in seconds, None is a client that sends nothing more."""
    sent, it = [], iter(pieces)

    async def receive():
        for piece in it:
            if piece is None:
                await asyncio.Event().wait()
            if isinstance(piece, (int, float)):
                await asyncio.sleep(piece)
                continue
            return {"type": "http.request", "body": piece, "more_body": piece is not END}
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
               "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
               "headers": [(b"content-type", b"multipart/form-data; boundary=b")],
               "client": ("test", 1), "server": ("test", 80)}, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    return start["status"], dict(start["headers"]), b"".join(m.get("body", b"") for m in sent)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def test_upload_that_stops_half_way_is_ended_and_its_connection_closed():
    gate = UploadGateMiddleware(make_app(), idle_s=0.1, total_s=5)
    status, headers, body = run(post(gate, [HEAD, CHUNK, None]))
    assert status == 408 and b"upload_timeout" in body
    assert headers[b"connection"] == b"close"      # or uvicorn keeps waiting for the rest
    assert gate.held == 0


def test_upload_that_drips_is_ended_at_the_total_limit():
    gate = UploadGateMiddleware(make_app(), idle_s=0.2, total_s=0.5)
    drip = [HEAD] + [x for _ in range(100) for x in (0.05, b"x")]
    status, _, body = run(post(gate, drip))
    assert status == 408 and b"upload_timeout" in body


def test_slow_but_steady_upload_gets_its_answer():
    gate = UploadGateMiddleware(make_app(), idle_s=0.3, total_s=5)
    status, _, body = run(post(gate, [HEAD] + [x for _ in range(8) for x in (0.1, CHUNK)] + [END]))
    assert status == 200 and body == b'{"size":%d}' % (8 * len(CHUNK))


def test_time_limits_end_with_the_body():
    """Reading a card may take longer than the pause that is allowed inside an upload."""
    inner = make_app()

    @inner.post("/slow")
    async def slow(file: UploadFile = File(...)):
        await asyncio.sleep(0.5)
        return {"ok": True}
    status, _, _ = run(post(UploadGateMiddleware(inner, idle_s=0.1, total_s=0.2), [HEAD, CHUNK, END], path="/slow"))
    assert status == 200


def test_all_uploads_together_stay_under_the_budget():
    """Two are under way and stuck; the third is told `busy`. Once they are gone there is room again."""
    async def scenario():
        gate = UploadGateMiddleware(make_app(), idle_s=0.5, total_s=5, budget=3 * len(CHUNK))
        stuck = [asyncio.create_task(post(gate, [HEAD, CHUNK, None])) for _ in range(2)]
        await asyncio.sleep(0.1)
        status, headers, body = await post(gate, [HEAD, CHUNK, END])
        assert status == 429 and b'"busy"' in body and headers[b"retry-after"] == b"5"
        assert [r[0] for r in await asyncio.gather(*stuck)] == [408, 408]
        assert gate.held == 0
        assert (await post(gate, [HEAD, CHUNK, END]))[0] == 200
    run(scenario())


def test_the_service_has_the_gate():
    assert UploadGateMiddleware in [m.cls for m in service.user_middleware]


def test_full_disk_is_a_503_and_not_the_farmers_mistake(monkeypatch):
    def full(self, data):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "write", full)
    r = TestClient(service).post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                                 files={"file": ("c.jpg", b"\xff\xd8" + CHUNK, "image/jpeg")})
    assert r.status_code == 503 and r.json()["code"] == "service_unavailable", r.text
