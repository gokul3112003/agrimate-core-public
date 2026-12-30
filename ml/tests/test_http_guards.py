"""The request body is limited before anything parses it, and every answer carries security headers."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.api.upload_guard import MAX_IMAGE_BYTES, MAX_PDF_BYTES
from app.services.http_guards import MAX_BODY_BYTES
from main import app

client = TestClient(app)
ORIGIN = {"Origin": "http://localhost:3001"}
HEAD = (b'--b\r\nContent-Disposition: form-data; name="profile_id"\r\n\r\ntn-rice-kharif-noyyal\r\n'
        b'--b\r\nContent-Disposition: form-data; name="file"; filename="c.jpg"\r\nContent-Type: image/jpeg\r\n\r\n')


def post_stream(total: int, declared: int | None = None):
    """Call the app as a server would; count how much of the body it takes before it answers."""
    taken, sent, chunk = 0, [], b"x" * 65536

    async def receive():
        nonlocal taken
        if taken >= total:
            return {"type": "http.request", "body": b"\r\n--b--\r\n", "more_body": False}
        body = HEAD if taken == 0 else chunk
        taken += len(body)
        return {"type": "http.request", "body": body, "more_body": True}

    async def send(message):
        sent.append(message)

    headers = [(b"content-type", b"multipart/form-data; boundary=b"), (b"origin", ORIGIN["Origin"].encode())]
    if declared is not None:
        headers.append((b"content-length", str(declared).encode()))
    asyncio.run(app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
                     "path": "/api/soil-plan", "raw_path": b"/api/soil-plan", "query_string": b"", "root_path": "",
                     "headers": headers, "client": ("test", 1), "server": ("test", 80)}, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return taken, start["status"], dict(start["headers"]), json.loads(body)


def test_declared_oversize_is_refused_without_reading_the_body():
    taken, status, headers, body = post_stream(800 * 2**20, declared=800 * 2**20)
    assert taken == 0 and status == 413 and body["code"] == "payload_too_large"
    assert headers[b"access-control-allow-origin"] == ORIGIN["Origin"].encode()   # or the page can't read the reason


@pytest.mark.parametrize("declared", [None, 100])
def test_body_without_an_honest_length_is_cut_at_the_limit(declared):
    taken, status, headers, body = post_stream(200 * 2**20, declared=declared)
    assert MAX_BODY_BYTES < taken <= MAX_BODY_BYTES + 2 * 65536
    assert status == 413 and body["code"] == "payload_too_large"
    assert headers[b"access-control-allow-origin"] == ORIGIN["Origin"].encode()


def test_largest_allowed_pdf_fits_under_the_body_limit():
    data = b"%PDF-" + b"0" * (MAX_PDF_BYTES - 5)
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                    files={"file": ("c.pdf", data, "application/pdf")})
    assert r.status_code == 422, r.text       # read, then refused for what it is, not for its size


def test_photo_over_its_own_limit_is_read_only_one_byte_past_it(monkeypatch):
    from starlette.datastructures import UploadFile
    asked, read = [], UploadFile.read

    async def spy(self, size=-1):
        asked.append(size)
        return await read(self, size)

    monkeypatch.setattr(UploadFile, "read", spy)
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                    files={"file": ("c.jpg", b"x" * (MAX_IMAGE_BYTES + 1000), "image/jpeg")})
    assert r.status_code == 413 and r.json()["code"] == "file_too_large" and "5 MB" in r.json()["detail"]
    assert asked == [MAX_IMAGE_BYTES + 1]


@pytest.mark.parametrize("length", ["abc", "-5", "1e9"])
def test_malformed_length_is_a_400(length):
    r = client.post("/api/soil-plan", content=b"x", headers={"Content-Length": length})
    assert r.status_code == 400


@pytest.mark.parametrize("path,status", [("/health", 200), ("/soil", 200), ("/api/soil-plan/profiles", 200), ("/nope", 404)])
def test_every_answer_carries_the_security_headers(path, status):
    r = client.get(path)
    assert r.status_code == status
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["strict-transport-security"] == "max-age=31536000"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    if path != "/soil":
        assert "default-src 'none'" in r.headers["content-security-policy"]


def test_plans_are_not_cached():
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "values": '{"nitrogen": 212}'})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
