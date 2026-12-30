"""Untrusted-upload checks (ml/app/api/upload_guard.py): bombs, polyglots, truncation, animation,
content-type confusion, file names, temp files, and the same cases through the HTTP API.

Nothing here needs the OCR model: the API cases use a reader stub that fails if OCR is reached.
"""
import ast
import io
import os
import random
import resource
import struct
import tempfile
import time
import tracemalloc
import zlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app.api.soil_plan as soil_api
from app.api import upload_guard as guard
from app.api.upload_guard import UploadRejected, check_upload, safe_filename
from main import app

client = TestClient(app)
PROFILE = {"profile_id": "tn-rice-kharif-noyyal"}


# ------------------------------------------------------------------------------- builders

def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def png_claiming(w: int, h: int, color_type: int = 0) -> bytes:
    """A PNG whose header says w x h but whose pixel data is a few bytes: what a bomb looks like."""
    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(b"\x00"))
            + _chunk(b"IEND", b""))


def gif_claiming(w: int, h: int) -> bytes:
    return (b"GIF89a" + struct.pack("<HHBBB", w, h, 0x80, 0, 0) + b"\x00\x00\x00\xff\xff\xff"
            + b"\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0) + b"\x02\x02\x44\x01\x00\x3b")


def webp_claiming(w: int, h: int) -> bytes:
    vp8x = struct.pack("<B3x", 0) + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    body = b"WEBP" + b"VP8X" + struct.pack("<I", 10) + vp8x
    lossless = b"\x2f" + (((h - 1) & 0x3FFF) << 14 | ((w - 1) & 0x3FFF)).to_bytes(4, "little")
    body += b"VP8L" + struct.pack("<I", len(lossless) + 1) + lossless + b"\x00" * (1 + len(lossless) % 2 * 0)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def jpeg_claiming(w: int, h: int) -> bytes:
    sof = struct.pack(">BHHB", 8, h, w, 1) + b"\x01\x11\x00"
    sos = b"\x01\x01\x00\x00\x3f\x00"
    return (b"\xff\xd8" + b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof
            + b"\xff\xda" + struct.pack(">H", len(sos) + 2) + sos + b"\x00\x01\x02" + b"\xff\xd9")


def real_images() -> dict[str, bytes]:
    rng = np.random.default_rng(7)
    img = (rng.random((240, 320, 3)) * 255).astype("uint8")
    out = {"jpeg": cv2.imencode(".jpg", img)[1].tobytes(), "png": cv2.imencode(".png", img)[1].tobytes(),
           "webp": cv2.imencode(".webp", img)[1].tobytes()}
    b = io.BytesIO()
    Image.fromarray(img).save(b, "GIF")
    out["gif"] = b.getvalue()
    b = io.BytesIO()
    Image.fromarray(img).save(b, "PDF")
    out["pdf"] = b.getvalue()
    return out


IMAGES = real_images()
TYPES = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif", "pdf": "application/pdf"}


def refused(data: bytes, declared=None) -> UploadRejected:
    with pytest.raises(UploadRejected) as e:
        check_upload(data, declared)
    return e.value


# ------------------------------------------------------------------------------- the happy path

@pytest.mark.parametrize("kind", list(IMAGES))
def test_real_files_pass_and_are_typed_by_their_bytes(kind):
    r = check_upload(IMAGES[kind], TYPES[kind])
    assert r.media_type == TYPES[kind]
    if kind != "pdf":
        assert (r.width, r.height) == (320, 240)


def test_limits_match_the_modules_that_enforce_them():
    from app.reader.preprocess import MAX_PIXELS
    from app.reader.reader import PDF_DPI
    from app.soil.extract import MAX_IMAGE_BYTES, MAX_PDF_BYTES
    assert (guard.MAX_PIXELS, guard.PDF_RENDER_DPI) == (MAX_PIXELS, PDF_DPI)
    assert (guard.MAX_IMAGE_BYTES, guard.MAX_PDF_BYTES) == (MAX_IMAGE_BYTES, MAX_PDF_BYTES)


def test_phone_style_jpegs_are_not_refused():
    """Real cameras write restart markers, progressive scans, ICC profiles and an EXIF block; Android
    motion photos append a video after the JPEG. None of that may turn a farmer's photo away."""
    rng = np.random.default_rng(3)
    img = (rng.random((200, 300, 3)) * 255).astype("uint8")
    rst = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_RST_INTERVAL, 4])[1].tobytes()
    b = io.BytesIO()
    exif = Image.Exif()
    exif[274] = 6  # orientation
    Image.fromarray(img).save(b, "JPEG", progressive=True, optimize=True, exif=exif, icc_profile=b"p" * 20000)
    b2 = io.BytesIO()
    Image.fromarray(img[:, :, 0]).save(b2, "JPEG")  # greyscale
    motion = IMAGES["jpeg"] + b"\x00\x00\x00\x18ftypmp42" + os.urandom(4000)
    for data in (rst, b.getvalue(), b2.getvalue(), motion):
        assert check_upload(data, "image/jpeg").media_type == "image/jpeg"


def test_synthetic_cards_pass():
    from app.synth.cards import find_fonts, make_card
    fonts = find_fonts()
    for seed in range(3_100_000, 3_100_006):
        data, _ = make_card(seed, fonts)
        assert check_upload(data, "image/jpeg").media_type == "image/jpeg"


# ------------------------------------------------------------------------------- decompression bombs

BOMBS = {
    "png 60000x60000": png_claiming(60000, 60000),
    "png 30000x30000": png_claiming(30000, 30000),
    "png 10000x10000": png_claiming(10000, 10000),
    "png 1 x 2^31-1": png_claiming(1, 2**31 - 1),
    "gif 65535x65535": gif_claiming(65535, 65535),
    "webp 16M x 16M": webp_claiming(2**24, 2**24),
    "webp lossless 16384x16384": webp_claiming(16384, 16384),
    "jpeg 60000x60000": jpeg_claiming(60000, 60000),
    "jpeg 20000x5000": jpeg_claiming(20000, 5000),
}


@pytest.mark.parametrize("name", list(BOMBS))
def test_bomb_is_refused_from_the_header_without_allocating(name):
    data = BOMBS[name]
    assert len(data) < 200, "the bomb is a tiny file"
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    tracemalloc.start()
    try:
        err = refused(data)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert err.code == "too_many_pixels" and err.status == 422
    assert peak < 1_000_000, f"the guard itself allocated {peak} bytes"
    assert resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before < 50_000  # KB: no 900 MB buffer


def test_pixel_limit_edges():
    assert check_upload(png_claiming(8000, 5000)).pixels == 40_000_000  # exactly the cap: allowed
    assert refused(png_claiming(8001, 5000)).code == "too_many_pixels"
    assert refused(png_claiming(16385, 1)).code == "too_many_pixels"  # one side over the cap
    assert refused(png_claiming(0, 10)).code == "not_an_image"


def test_the_bomb_never_reaches_opencv(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("cv2.imdecode must not run for a refused upload")
    monkeypatch.setattr(cv2, "imdecode", boom)
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    for name in ("png 60000x60000", "png 10000x10000", "gif 65535x65535", "jpeg 60000x60000"):
        ctype = {"png": "image/png", "gif": "image/gif", "jpe": "image/jpeg"}[name[:3]]
        r = client.post("/api/soil-plan", data=PROFILE, files={"file": ("card", BOMBS[name], ctype)})
        assert r.status_code == 422 and "too large" in r.json()["detail"], name


def test_pdf_page_that_would_render_to_a_huge_bitmap_is_refused():
    pdfium = pytest.importorskip("pypdfium2")
    doc = pdfium.PdfDocument.new()
    doc.new_page(14400, 14400)  # 200 inches square: 40,000 px a side at 200 dpi
    buf = io.BytesIO()
    doc.save(buf)
    assert refused(buf.getvalue(), "application/pdf").code == "too_many_pixels"
    ok = pdfium.PdfDocument.new()
    ok.new_page(595, 842)  # A4
    buf = io.BytesIO()
    ok.save(buf)
    r = check_upload(buf.getvalue(), "application/pdf")
    assert (r.width, r.height) == (1652, 2338)


def test_pdf_with_no_pages_or_bad_header_is_refused():
    pdfium = pytest.importorskip("pypdfium2")
    buf = io.BytesIO()
    pdfium.PdfDocument.new().save(buf)
    assert refused(buf.getvalue(), "application/pdf").code == "not_an_image"
    assert refused(b"%PDF-9.9\n%%EOF").code == "not_an_image"
    assert refused(b"%PDF-1.4 junk with no end marker " * 10).code == "truncated"


# ------------------------------------------------------------------------------- size limits

def test_size_limits_are_checked_before_anything_is_parsed():
    assert refused(b"\xff\xd8\xff" + b"0" * guard.MAX_IMAGE_BYTES).status == 413
    assert refused(b"%PDF-1.4" + b"0" * guard.MAX_PDF_BYTES).status == 413
    assert refused(b"").code == "empty"


# ------------------------------------------------------------------------------- truncated files

@pytest.mark.parametrize("kind", ["jpeg", "png", "webp", "gif", "pdf"])
def test_every_truncation_is_refused(kind):
    data = IMAGES[kind]
    cuts = sorted({1, 3, 8, 11, 12, 20, 33, 100, len(data) // 3, len(data) // 2, len(data) - 40, len(data) - 12,
                   len(data) - 3, len(data) - 1} | {len(data) - k for k in range(1, 60, 7)})
    for cut in cuts:
        if cut <= 0 or cut >= len(data):
            continue
        if kind == "pdf" and cut > len(data) - 7:
            continue  # the cut leaves "%%EOF" intact
        with pytest.raises(UploadRejected):
            check_upload(data[:cut], TYPES[kind])


def test_a_cut_off_card_photo_is_a_clear_422_through_the_api(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    r = client.post("/api/soil-plan", data=PROFILE,
                    files={"file": ("card.jpg", IMAGES["jpeg"][:5000], "image/jpeg")})
    assert r.status_code == 422 and "cut off" in r.json()["detail"]


# ------------------------------------------------------------------------------- animated and multi-frame

def _frames(fmt: str, **kw) -> bytes:
    a = Image.fromarray((np.random.default_rng(1).random((40, 40, 3)) * 255).astype("uint8"))
    b = Image.fromarray((np.random.default_rng(2).random((40, 40, 3)) * 255).astype("uint8"))
    buf = io.BytesIO()
    a.save(buf, fmt, save_all=True, append_images=[b], **kw)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["GIF", "PNG", "WEBP"])
def test_animated_images_are_refused(fmt):
    err = refused(_frames(fmt))
    assert err.code == "animated"


def test_single_frame_gif_is_fine():
    assert check_upload(IMAGES["gif"], "image/gif").media_type == "image/gif"


# ------------------------------------------------------------------------------- polyglots and type confusion

POLYGLOTS = {
    "png + zip": IMAGES["png"] + b"PK\x03\x04" + b"\x00" * 30,
    "png + html": IMAGES["png"] + b"<script>alert(1)</script>",
    "gif + js": IMAGES["gif"] + b"/*" + b"a" * 20 + b"*/alert(1)",
    "webp + php": IMAGES["webp"] + b"<?php system($_GET[0]); ?>",
}


@pytest.mark.parametrize("name", list(POLYGLOTS))
def test_bytes_after_the_end_of_png_gif_webp_are_refused(name):
    kind = name.split()[0]
    assert refused(POLYGLOTS[name], TYPES[kind]).code == "trailing_data"


def test_jpeg_trailer_is_allowed_and_documented():
    data = IMAGES["jpeg"] + b"PK\x03\x04 anything"
    assert check_upload(data, "image/jpeg").media_type == "image/jpeg"  # Android motion photos do this


def test_pdf_header_must_be_the_first_bytes():
    pdf = IMAGES["pdf"]
    for lead in (b"GIF89a", b"\x89PNG\r\n\x1a\n", b"PK\x03\x04", b"<html>", b"\xff\xd8\xff\xe0", b"\n"):
        err = refused(lead + b"\x00" * 20 + pdf, "application/pdf")
        assert err.status in (415, 422)


def test_a_pdf_is_never_read_as_an_image_or_the_reverse():
    assert refused(IMAGES["pdf"], "image/png").code == "type_mismatch"
    assert refused(IMAGES["png"], "application/pdf").code == "type_mismatch"
    assert refused(IMAGES["gif"], "application/pdf").status == 415


def test_a_jpeg_sent_as_png_is_read_as_the_jpeg_it_is():
    assert check_upload(IMAGES["jpeg"], "image/png").media_type == "image/jpeg"


@pytest.mark.parametrize("data", [b"PK\x03\x04" + b"\0" * 40, b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                                  b"  <!DOCTYPE html><html>", b"MZ" + b"\0" * 40, b"\x7fELF" + b"\0" * 40,
                                  b"II*\x00" + b"\0" * 40, b"BM" + b"\0" * 40, b"\x00\x00\x00\x18ftypheic" + b"\0" * 8,
                                  b"#!/bin/sh\nrm -rf /\n"])
def test_other_formats_are_415(data):
    assert refused(data, "image/jpeg").status == 415


@pytest.mark.parametrize("data", [b"hello world", bytes(range(256)) * 4, b"\x89PNG fake image bytes"])
def test_unknown_bytes_keep_the_old_422(data):
    err = refused(data, "image/png")
    assert err.status == 422 and "readable image" in str(err)


# ------------------------------------------------------------------------------- fuzz: only UploadRejected, fast

@pytest.mark.parametrize("kind", ["jpeg", "png", "webp", "gif", "pdf"])
def test_mutated_files_never_crash_or_stall_the_guard(kind):
    rng = random.Random(kind)
    base = IMAGES[kind] if kind != "jpeg" else IMAGES["jpeg"][:3000] + b"\xff\xd9"
    t0 = time.perf_counter()
    for i in range(250):
        data = bytearray(base)
        for _ in range(rng.randint(1, 6)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        if i % 5 == 0:
            data = data[: rng.randrange(1, len(data))]
        try:
            check_upload(bytes(data), TYPES[kind])
        except UploadRejected:
            pass
    assert time.perf_counter() - t0 < 20


def test_hostile_structures_are_cut_off_by_the_cpu_bound():
    many_chunks = b"\x89PNG\r\n\x1a\n" + png_claiming(10, 10)[8:33] + _chunk(b"tEXt", b"") * 150_000
    t0 = time.perf_counter()
    assert refused(many_chunks).status == 422
    one_byte_blocks = b"GIF89a" + struct.pack("<HHBBB", 10, 10, 0, 0, 0) + b"\x21\xf9" + b"\x01\x00" * 400_000
    assert refused(one_byte_blocks).status == 422
    assert time.perf_counter() - t0 < 3


# ------------------------------------------------------------------------------- file names

@pytest.mark.parametrize("raw, expected", [
    ("../../etc/passwd", "passwd"), ("..\\..\\windows\\win.ini", "win.ini"), ("a/b/c.jpg", "c.jpg"),
    ("card\x00.png", "card_.png"), ("card\r\nSet-Cookie: x=1.png", "card_Set-Cookie_x_1.png"),
    (".htaccess", "htaccess"), ("\u202egpj.exe", "gpj.exe"), ("", "upload"), (None, "upload"), ("///", "upload"),
    ("வயல்.jpg", "jpg"), ("my card (1).JPG", "my_card_1_.JPG"),
])
def test_safe_filename(raw, expected):
    assert safe_filename(raw) == expected


def test_safe_filename_is_bounded_and_idempotent():
    name = safe_filename("x" * 5000 + ".jpeg")
    assert len(name) <= 80 and name.endswith(".jpeg")
    assert safe_filename(name) == name
    assert safe_filename(".".join(["a"] * 100)) and len(safe_filename(".".join(["a"] * 100))) <= 80


def test_no_code_path_uses_the_clients_file_name_to_touch_the_disk():
    """The name from the upload may be read for its extension; it must never reach open(), Path(),
    os.path.*, shutil or a temp-file name."""
    sinks = {"open", "Path", "join", "NamedTemporaryFile", "mkstemp", "mkdtemp", "copyfile", "move", "rename",
             "remove", "unlink", "write_bytes", "write_text", "TemporaryFile", "SpooledTemporaryFile"}
    root = Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in sinks and any(isinstance(n, ast.Attribute) and n.attr == "filename"
                                     for a in [*node.args, *[k.value for k in node.keywords]] for n in ast.walk(a)):
                offenders.append(f"{path.name}:{node.lineno} {name}")
    assert offenders == []


# ------------------------------------------------------------------------------- temp files

class _NoOcr:
    name = "none"

    def tokens(self, image):  # pragma: no cover - a refused upload must never reach OCR
        raise AssertionError("OCR should not run")

    def describe(self):
        return {}


def _tmp_entries() -> set[str]:
    return set(os.listdir(tempfile.gettempdir()))


def test_a_large_upload_leaves_nothing_in_the_temp_directory(monkeypatch):
    """Starlette spools bodies over 1 MB to a temp file; it must be gone when the request ends."""
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    big = b"\xff\xd8\xff" + os.urandom(3 * 1024 * 1024)
    before = _tmp_entries()
    r = client.post("/api/soil-plan", data=PROFILE, files={"file": ("card.jpg", big, "image/jpeg")})
    assert r.status_code == 422
    assert _tmp_entries() - before == set()


def test_voice_upload_is_never_written_under_the_clients_name(monkeypatch, caplog):
    """The voice pipeline sends audio from memory (stt_service.transcribe_audio): no temp file exists to
    name, leak or leave behind, and a failing provider yields a coded 503 that does not echo the upload."""
    import app.api.endpoints as ep
    seen = {}

    async def fake_transcribe(data, filename, content_type):
        seen["args"] = (type(data), filename, content_type)
        raise RuntimeError("stop here: farmer said something private")

    for mod in (ep.stt_service, ep.llm_service, ep.tts_service):
        monkeypatch.setattr(mod, "client", object())
    monkeypatch.setattr(ep, "transcribe_audio", fake_transcribe)
    before = _tmp_entries()
    r = client.post("/api/voice", files={"file": ("../../evil name.webm", b"\x1a\x45\xdf\xa3 audio", "audio/webm")})
    assert r.status_code == 503 and r.json()["code"] == "voice_upstream_unavailable"
    assert seen["args"][0] is bytes
    assert "private" not in r.text and "private" not in caplog.text      # class name only, never the message
    assert _tmp_entries() - before == set()


# ------------------------------------------------------------------------------- through the API

def test_api_statuses_for_hostile_uploads(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    cases = [
        ("animated.gif", _frames("GIF"), "image/gif", 422, "Animated"),
        ("pdf-as.png", IMAGES["pdf"], "image/png", 415, "PDF"),
        ("png-as.pdf", IMAGES["png"], "application/pdf", 415, "image"),
        ("zip.jpg", b"PK\x03\x04" + b"\0" * 100, "image/jpeg", 415, "ZIP"),
        ("trail.png", POLYGLOTS["png + zip"], "image/png", 422, "extra data"),
        ("empty.jpg", b"", "image/jpeg", 422, ""),
    ]
    for name, data, ctype, status, text in cases:
        r = client.post("/api/soil-plan", data=PROFILE, files={"file": (name, data, ctype)})
        assert r.status_code == status and text in r.json().get("detail", ""), (name, r.status_code, r.text)


def test_a_real_photo_passes_the_guard_and_reaches_the_reader(monkeypatch):
    """The guard is not the last step: a clean JPEG must get to read_card (here a stub)."""
    reached = {}

    def fake_read(data, media, engine):
        reached["media"] = media
        raise soil_api.InvalidImage("stub")

    monkeypatch.setattr(soil_api, "read_card", fake_read)
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    r = client.post("/api/soil-plan", data=PROFILE, files={"file": ("c.png", IMAGES["jpeg"], "image/png")})
    assert reached == {"media": "image/jpeg"}  # typed by its bytes, not by the PNG label
    assert r.status_code == 422
