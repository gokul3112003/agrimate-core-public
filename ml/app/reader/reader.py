"""Offline card reader: image bytes -> SoilReportExtraction, no network (ADR-0002, ADR-0007).

    preprocess (OpenCV: decode, find the card, flatten, resize)
      -> OCR word tokens (RapidOCR by default, Tesseract for comparison)
      -> label-anchored parser with refusals (parse.py)
      -> refuse values printed on a smudge, stain or shadow (occlusion.py)
"""
from __future__ import annotations

import io
import os
import time
from dataclasses import dataclass, field
from typing import Optional

import cv2

from ..soil.models import SoilReportExtraction
from .engines import OcrEngine, get_engine
from .occlusion import refuse_occluded
from .parse import DEFAULT_TAU, parse_tokens
from .preprocess import InvalidImage, decode, prepare

READER_VERSION = "offline-reader/0.4"  # 0.2: no per-line direction step. 0.3: reads the government card's layout.
#                                      0.4: P₂O₅ and K₂O with small lowered digits are told from P and K, or asked about
PDF_DPI = 200


class UnsupportedForOffline(Exception):
    """The offline reader can't open this file type."""


def tau_from_env() -> float:
    try:
        return float(os.getenv("AGRIMATE_READER_TAU", DEFAULT_TAU))
    except ValueError:
        return DEFAULT_TAU


@dataclass
class ReaderResult:
    extraction: SoilReportExtraction
    engine: str
    tau: float
    fields: dict = field(default_factory=dict)
    timings_ms: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)
    card_found: bool = False
    skew_deg: float = 0.0
    residual_skew_deg: float = 0.0
    header_found: bool = False

    def block(self) -> dict:
        """The `reader` block returned by the API: what was read, what was refused and why."""
        return {
            "name": READER_VERSION,
            "engine": self.engine,
            "tau": self.tau,
            "card_found": self.card_found,
            "skew_deg": self.skew_deg,
            "row_skew_deg": self.residual_skew_deg,
            "table_header_found": self.header_found,
            "fields": self.fields,
            "timings_ms": self.timings_ms,
            "models": self.models,
        }


def _pdf_first_page_png(data: bytes) -> bytes:
    try:
        import pypdfium2 as pdfium  # Apache-2.0 / BSD-3-Clause; PDFium is BSD-3-Clause
    except ImportError as e:  # pragma: no cover - the image and requirements include it
        raise UnsupportedForOffline("PDF needs pypdfium2, which is not installed") from e
    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as e:  # pdfium raises its own error type
        raise InvalidImage("could not open the PDF") from e
    if len(pdf) < 1:
        raise InvalidImage("the PDF has no pages")
    page = pdf[0]
    img = page.render(scale=PDF_DPI / 72).to_pil()
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def read_card(data: bytes, media_type: Optional[str] = None, engine: Optional[OcrEngine] = None,
              tau: Optional[float] = None) -> ReaderResult:
    eng = engine or get_engine()
    tau = tau_from_env() if tau is None else tau
    t: dict[str, float] = {}

    t0 = time.perf_counter()
    if media_type == "application/pdf" or data[:5] == b"%PDF-":
        data = _pdf_first_page_png(data)
        t["pdf_render"] = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    img = decode(data)
    prepared = prepare(img)
    t["preprocess"] = (time.perf_counter() - t1) * 1000

    t2 = time.perf_counter()
    tokens = eng.tokens(prepared.image)
    t["ocr"] = (time.perf_counter() - t2) * 1000

    t3 = time.perf_counter()
    parsed = parse_tokens(tokens, tau=tau)
    t["parse"] = (time.perf_counter() - t3) * 1000

    t4 = time.perf_counter()
    extraction, notes = refuse_occluded(cv2.cvtColor(prepared.image, cv2.COLOR_BGR2GRAY), parsed,
                                       tokens=tokens)
    t["occlusion"] = (time.perf_counter() - t4) * 1000
    t["total"] = (time.perf_counter() - t0) * 1000

    return ReaderResult(
        extraction=extraction,
        engine=eng.name,
        tau=tau,
        fields={k: v.to_dict() for k, v in notes.items()},
        timings_ms={k: round(v, 1) for k, v in t.items()},
        models=eng.describe(),
        card_found=prepared.warped,
        skew_deg=prepared.skew_deg,
        residual_skew_deg=parsed.residual_skew_deg,
        header_found=parsed.header_found,
    )
