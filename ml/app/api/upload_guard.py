"""Checks on an untrusted upload, run on the raw bytes BEFORE OpenCV, PDFium or the OCR model see them.

Why: the offline reader decodes whatever a stranger posts. A PNG or GIF header is a few bytes
that can claim 30,000 x 30,000 pixels; OpenCV allocates that buffer before it finds the pixel data
is missing (measured on this repo's old check: a 250 KB PNG claiming 16,000 x 16,000 made the
"too large" probe take about 250 MB of RAM). So everything is decided from the header first.

What `check_upload` does, in this order, and stops at the first failure:

1. Byte limits: 5 MB for an image, 32 MB for a PDF (413).
2. The file's own magic bytes say what it is; the declared Content-Type or extension is only a
   claim. A PDF sent as `image/png`, or the reverse, is refused (415), so a client cannot steer a
   file to the other parser. A JPEG sent as `image/png` is read as the JPEG it is.
3. Pixel count from the header, not from a decode: at most 40 million pixels and 16,384 on a
   side (422). For a PDF, the first page's size at the reader's render resolution.
4. Animated or multi-frame files are refused (GIF with more than one frame, APNG, animated WebP).
5. Truncated files are refused: no PNG IEND, no JPEG EOI, no GIF trailer, a WebP shorter than
   its RIFF size, a PDF without `%%EOF`. A cut-off JPEG would otherwise decode as a half-grey
   photo and could be read as a card.
6. Polyglots: PNG, GIF and WebP must end exactly where the format ends (bytes appended after IEND
   or the GIF trailer are how a PNG doubles as a ZIP or script). A PDF's header must be the first
   five bytes (PDFium would accept it up to 1 KB in). JPEG trailers ARE allowed: Android motion
   photos append an MP4 after the JPEG, and farmers use phone cameras. Nothing here is stored,
   returned or served, so a trailer has nowhere to go.

EXIF: OpenCV reads the orientation tag and nothing else. The bytes are never written to disk,
logged or sent on (the optional cloud reader is the exception and is off by default). JPEG
segments are at most 64 KB, which bounds the EXIF block.

Standard library only, so the tests need neither OpenCV nor PDFium; PDFium is imported lazily
for the page-size check and skipped (the reader then refuses PDFs itself) when missing.
"""
from __future__ import annotations

import re
import struct
import unicodedata
import zlib
from dataclasses import dataclass
from typing import Optional

PDF_TYPE = "application/pdf"
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")

# Kept equal to app.soil.extract / app.reader.preprocess / app.reader.reader by tests/test_upload_guard.py.
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 40_000_000
PDF_RENDER_DPI = 200
MAX_SIDE = 16_384
_MAX_SEGMENTS = 200_000  # CPU bound for the header walkers on a hostile file


class UploadRejected(ValueError):
    """The upload is refused. `status` is the HTTP status, `code` a stable machine-readable reason."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


@dataclass(frozen=True)
class Checked:
    media_type: str          # what the bytes are, from their magic, not what the client said
    width: Optional[int]     # pixels; for a PDF, the first page rendered at PDF_RENDER_DPI
    height: Optional[int]

    @property
    def pixels(self) -> Optional[int]:
        return None if self.width is None or self.height is None else self.width * self.height


def _bad(code: str, message: str, status: int = 422) -> UploadRejected:
    return UploadRejected(status, code, message)


_NOT_IMAGE = ("not_an_image", "The file is not a readable image.")
_CUT_OFF = ("truncated", "The upload was cut off. Try again.")
_ANIMATED = ("animated", "Animated images are not accepted. Upload a still photo.")
_TRAILING = ("trailing_data", "The file has extra data after the image.")


def _check_dims(w: int, h: int) -> None:
    if w <= 0 or h <= 0:
        raise _bad(*_NOT_IMAGE)
    if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
        raise _bad("too_many_pixels", "The photo is too large. Retake it at a lower resolution.")


# --------------------------------------------------------------------------------------- sniffing

# Formats we recognise but do not accept, so the answer is "wrong type" (415) and not "unreadable" (422).
_OTHER = (
    (b"PK\x03\x04", "a ZIP archive"), (b"PK\x05\x06", "a ZIP archive"), (b"MZ", "a program"),
    (b"\x7fELF", "a program"), (b"\x1f\x8b", "a compressed file"), (b"Rar!", "an archive"),
    (b"BM", "a BMP image"), (b"II*\x00", "a TIFF image"), (b"MM\x00*", "a TIFF image"),
    (b"\x00\x00\x01\x00", "an icon"), (b"8BPS", "a Photoshop file"), (b"OggS", "audio"), (b"ID3", "audio"),
)
_TEXTY = re.compile(rb"\s*(?:<\?xml|<svg|<!doctype|<html|<script|<\?php|#!)", re.IGNORECASE)


def sniff(data: bytes) -> Optional[str]:
    """The media type the bytes claim by their first bytes, or None when they are none we accept."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:5] == b"%PDF-":
        return PDF_TYPE
    return None


def _other_kind(data: bytes) -> Optional[str]:
    for magic, name in _OTHER:
        if data.startswith(magic):
            return name
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "a video or HEIC file"
    if _TEXTY.match(data[:512]):
        return "a text or web file"
    return None


# --------------------------------------------------------------------------------------- PNG

def _png(data: bytes) -> tuple[int, int]:
    n = len(data)
    if n < 33 or data[12:16] != b"IHDR" or struct.unpack(">I", data[8:12])[0] != 13:
        raise _bad(*_NOT_IMAGE)
    w, h, depth, ctype, comp, filt, interlace = struct.unpack(">IIBBBBB", data[16:29])
    crc_ok = struct.unpack(">I", data[29:33])[0] == (zlib.crc32(data[12:29]) & 0xFFFFFFFF)
    if not crc_ok or ctype not in (0, 2, 3, 4, 6) or depth not in (1, 2, 4, 8, 16) or comp or filt or interlace > 1:
        raise _bad(*_NOT_IMAGE)
    _check_dims(w, h)  # decided from the header, before any decode allocates the image
    pos, seen_idat = 33, False
    for _ in range(_MAX_SEGMENTS):
        if pos + 12 > n:
            raise _bad(*_CUT_OFF)
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        if pos + 12 + length > n:
            raise _bad(*_CUT_OFF)
        if kind == b"acTL" and not seen_idat:
            raise _bad(*_ANIMATED)
        seen_idat = seen_idat or kind == b"IDAT"
        pos += 12 + length
        if kind == b"IEND":
            if pos != n:
                raise _bad(*_TRAILING)
            if not seen_idat:
                raise _bad(*_NOT_IMAGE)
            return w, h
    raise _bad(*_NOT_IMAGE)


# --------------------------------------------------------------------------------------- JPEG

_SOF = frozenset((0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF))
# A real marker: one or more 0xFF, then a byte that is not 0x00 (stuffing) or 0xD0-0xD7 (restart).
_MARKER = re.compile(rb"\xff+([\x01-\xcf\xd8-\xfe])")


def _jpeg(data: bytes) -> tuple[int, int]:
    n = len(data)
    pos, size, in_scan = 2, None, False
    for _ in range(_MAX_SEGMENTS):
        m = _MARKER.search(data, pos)
        if m is None:
            raise _bad(*(_CUT_OFF if size else _NOT_IMAGE))  # no EOI: the upload ended early
        if not in_scan and m.start() != pos:
            raise _bad(*_NOT_IMAGE)  # junk between header segments
        marker, pos = m.group(1)[0], m.end()
        if marker == 0xD9:  # EOI
            if size is None:
                raise _bad(*_NOT_IMAGE)
            return size
        if marker in (0xD8, 0x01):  # a bare SOI or TEM has no length
            continue
        if pos + 2 > n:
            raise _bad(*_CUT_OFF)
        seg = struct.unpack(">H", data[pos:pos + 2])[0]
        if seg < 2 or pos + seg > n:
            raise _bad(*_CUT_OFF)
        if marker in _SOF:
            if seg < 8:
                raise _bad(*_NOT_IMAGE)
            precision, h, w, comps = struct.unpack(">BHHB", data[pos + 2:pos + 8])
            if precision not in (8, 12) or comps not in (1, 3, 4):
                raise _bad(*_NOT_IMAGE)
            _check_dims(w, h)
            size = size or (w, h)
        in_scan = marker == 0xDA  # entropy-coded data follows a scan header
        pos += seg
    raise _bad(*_NOT_IMAGE)


# --------------------------------------------------------------------------------------- WebP

def _webp(data: bytes) -> tuple[int, int]:
    n = len(data)
    riff = struct.unpack("<I", data[4:8])[0]
    if riff + 8 > n:
        raise _bad(*_CUT_OFF)
    if riff + 8 < n:
        raise _bad(*_TRAILING)
    pos, dims = 12, None
    for _ in range(_MAX_SEGMENTS):
        if pos + 8 > n:
            break
        kind = data[pos:pos + 4]
        length = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + length]
        if len(body) < length:
            raise _bad(*_CUT_OFF)
        if kind in (b"ANIM", b"ANMF"):
            raise _bad(*_ANIMATED)
        w = h = 0
        if kind == b"VP8X" and length >= 10:
            if body[0] & 0x02:  # animation flag
                raise _bad(*_ANIMATED)
            w, h = int.from_bytes(body[4:7], "little") + 1, int.from_bytes(body[7:10], "little") + 1
        elif kind == b"VP8L" and length >= 5 and body[0] == 0x2F:
            bits = int.from_bytes(body[1:5], "little")
            w, h = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        elif kind == b"VP8 " and length >= 10 and body[3:6] == b"\x9d\x01\x2a":
            w, h = (x & 0x3FFF for x in struct.unpack("<HH", body[6:10]))
        if w:
            _check_dims(w, h)
            dims = dims or (w, h)
        pos += 8 + length + (length & 1)
    if dims is None:
        raise _bad(*_NOT_IMAGE)
    return dims


# --------------------------------------------------------------------------------------- GIF

def _gif(data: bytes) -> tuple[int, int]:
    n = len(data)
    if n < 14:
        raise _bad(*_CUT_OFF)
    w, h, flags = struct.unpack("<HHB", data[6:11])
    _check_dims(w, h)
    pos = 13 + (3 * (2 << (flags & 7)) if flags & 0x80 else 0)
    frames, budget = 0, [_MAX_SEGMENTS]

    def skip_sub_blocks(p: int) -> int:
        while True:
            budget[0] -= 1
            if p >= n or budget[0] < 0:
                raise _bad(*_CUT_OFF)
            size = data[p]
            p += 1 + size
            if size == 0:
                return p

    while budget[0] > 0:
        budget[0] -= 1
        if pos >= n:
            raise _bad(*_CUT_OFF)
        block = data[pos]
        if block == 0x3B:  # trailer
            if pos + 1 != n:
                raise _bad(*_TRAILING)
            if frames == 0:
                raise _bad(*_NOT_IMAGE)
            return w, h
        if block == 0x21:  # extension: label byte, then sub-blocks
            pos = skip_sub_blocks(pos + 2)
        elif block == 0x2C:  # image descriptor
            if pos + 10 > n:
                raise _bad(*_CUT_OFF)
            fw, fh, fflags = struct.unpack("<HHB", data[pos + 5:pos + 10])
            _check_dims(fw, fh)
            frames += 1
            if frames > 1:
                raise _bad(*_ANIMATED)
            pos += 10 + (3 * (2 << (fflags & 7)) if fflags & 0x80 else 0) + 1  # colour table, LZW code size
            pos = skip_sub_blocks(pos)
        else:
            raise _bad(*_NOT_IMAGE)
    raise _bad(*_NOT_IMAGE)


# --------------------------------------------------------------------------------------- PDF

def _pdf(data: bytes) -> Optional[tuple[int, int]]:
    if not re.match(rb"%PDF-[12]\.\d", data[:8]):
        raise _bad("not_an_image", "The file is not a readable PDF.")
    if b"%%EOF" not in data[-2048:]:
        raise _bad(*_CUT_OFF)
    try:
        import pypdfium2 as pdfium
    except ImportError:  # the reader answers "needs pypdfium2" for PDFs itself
        return None
    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as exc:  # PDFium raises its own error type (also for password-protected files)
        raise _bad("not_an_image", "The file is not a readable PDF.") from exc
    try:
        if len(pdf) < 1:
            raise _bad("not_an_image", "The PDF has no pages.")
        width_pt, height_pt = pdf[0].get_size()
    except UploadRejected:
        raise
    except Exception as exc:  # a damaged page tree raises PdfiumError("Failed to load page")
        raise _bad("not_an_image", "The file is not a readable PDF.") from exc
    finally:
        pdf.close()
    scale = PDF_RENDER_DPI / 72.0
    w, h = int(width_pt * scale), int(height_pt * scale)
    _check_dims(w, h)  # the reader renders page 1 at this size: refuse a page that would not fit in memory
    return w, h


# --------------------------------------------------------------------------------------- public

def check_upload(data: bytes, declared: Optional[str] = None) -> Checked:
    """Return what the bytes are, or raise UploadRejected. `declared` is the client's claim."""
    limit_for = MAX_PDF_BYTES if (declared == PDF_TYPE or data[:5] == b"%PDF-") else MAX_IMAGE_BYTES
    if len(data) > limit_for:
        raise UploadRejected(413, "too_large", f"File is larger than {limit_for // (1024 * 1024)} MB.")
    if not data:
        raise _bad("empty", "The file is empty.")
    media = sniff(data)
    if media is None:
        kind = _other_kind(data)
        if kind:
            raise UploadRejected(415, "unsupported_type", f"That is {kind}. Upload a JPG, PNG, WEBP or PDF.")
        raise _bad(*_NOT_IMAGE)
    if declared and (declared == PDF_TYPE) != (media == PDF_TYPE):
        raise UploadRejected(415, "type_mismatch", f"The file is {'a PDF' if media == PDF_TYPE else 'an image'}, "
                             f"but it was sent as {declared}.")
    if media == "image/jpeg":
        dims = _jpeg(data)
    elif media == "image/png":
        dims = _png(data)
    elif media == "image/webp":
        dims = _webp(data)
    elif media == "image/gif":
        dims = _gif(data)
    else:
        dims = _pdf(data)
    return Checked(media, dims[0] if dims else None, dims[1] if dims else None)


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: Optional[str], default: str = "upload", max_len: int = 80) -> str:
    """A client file name made safe to log or use as a label: no directories, no dots or control
    characters at the start, ASCII letters, digits, `.`, `_`, `-` only. The service never uses the
    client's name to open or write a file; this is for the places that would print it."""
    if not name:
        return default
    base = unicodedata.normalize("NFKC", name).replace("\\", "/").split("/")[-1]
    base = _SAFE_NAME.sub("_", base).lstrip("._-")
    stem, dot, ext = base.rpartition(".")
    if dot and len(ext) > 8:
        base = base[:max_len]
    elif dot:
        base = stem[: max(1, max_len - len(ext) - 1)] + "." + ext
    else:
        base = base[:max_len]
    return base or default
