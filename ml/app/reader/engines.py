"""OCR engines behind one interface. Both run on CPU with no network.

RapidOCR ships its ONNX models inside the wheel (PP-OCRv6 small det/rec; its v2.0
direction classifier is switched off), so nothing is downloaded at run time.
Tesseract is the comparison engine required by ADR-0002.
"""
from __future__ import annotations

import hashlib
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np

from .tokens import Token, box_to_xyxy

# ONNX Runtime's official builds send usage telemetry to Microsoft unless this is set before
# onnxruntime is first imported (1.32: mobile.events.data.microsoft.com, plus a device ID in
# ~/.cache/Microsoft). The reader must make no outside request (ADR-0005), so it is off here,
# in main.py, in the CLI and in the ml image. tests/test_no_telemetry.py checks it.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")


class OcrEngine(Protocol):
    name: str

    def tokens(self, image_bgr: np.ndarray) -> list[Token]: ...

    def describe(self) -> dict: ...


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class RapidOcrEngine:
    name = "rapidocr"

    def __init__(self, threads: int | None = None):
        from rapidocr import RapidOCR  # imported lazily: heavy, and tests may stub it

        # No per-line direction step: on upright cards it turned single numbers upside down (398 was read as 868,
        # and 166 would be a valid 991), and photos that are really upside down gave no values with it either.
        params = {"Global.log_level": "error", "Global.use_cls": False}
        if threads:
            params["EngineConfig.onnxruntime.intra_op_num_threads"] = int(threads)
        self._engine = RapidOCR(params=params)
        self._lock = threading.Lock()  # one ONNX Runtime session set, shared by request threads
        self._described: dict | None = None

    def tokens(self, image_bgr: np.ndarray) -> list[Token]:
        with self._lock:
            out = self._engine(image_bgr, return_word_box=True)
        # With no text found RapidOCR returns txts=None and a placeholder
        # word_results of (('', 1.0, None),), not a list of lines.
        if not getattr(out, "txts", None):
            return []
        toks: list[Token] = []
        for line in out.word_results or ():
            for item in line or ():
                if not isinstance(item, (tuple, list)) or len(item) != 3 or item[2] is None:
                    continue
                text, score, box = item
                if not str(text).strip():
                    continue
                x0, y0, x1, y1 = box_to_xyxy(box)
                toks.append(Token(str(text).strip(), x0, y0, x1, y1, float(score)))
        return toks

    def describe(self) -> dict:
        # Hashing the ONNX files costs tens of ms; do it once per engine, not per card.
        if self._described is None:
            import rapidocr

            models = Path(rapidocr.__file__).parent / "models"
            self._described = {"engine": self.name,
                               "version": getattr(rapidocr, "__version__", None) or _pkg_version("rapidocr"),
                               "models": {p.name: _sha256(p) for p in sorted(models.glob("*.onnx"))}}
        return dict(self._described)


class TesseractEngine:
    name = "tesseract"

    def __init__(self, psm: int = 11):
        import pytesseract

        self._pt = pytesseract
        self.psm = psm

    def tokens(self, image_bgr: np.ndarray) -> list[Token]:
        d = self._pt.image_to_data(image_bgr, config=f"--psm {self.psm}", output_type=self._pt.Output.DICT)
        toks = []
        for text, conf, x, y, w, h in zip(d["text"], d["conf"], d["left"], d["top"], d["width"], d["height"]):
            text = str(text).strip()
            conf = float(conf)
            if not text or conf < 0:
                continue
            toks.append(Token(text, float(x), float(y), float(x + w), float(y + h), conf / 100.0))
        return toks

    def describe(self) -> dict:
        return {"engine": self.name, "version": str(self._pt.get_tesseract_version()), "psm": self.psm,
                "models": {}}


def _pkg_version(name: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(name)
    except Exception:
        return None


@lru_cache(maxsize=4)
def get_engine(name: str | None = None) -> OcrEngine:
    name = (name or os.getenv("AGRIMATE_OCR_ENGINE") or "rapidocr").lower()
    threads = os.getenv("AGRIMATE_OCR_THREADS")
    if name == "rapidocr":
        # An explicit setting wins; otherwise size the pool from the CPUs this process may really use.
        from app.reader.cpu import default_ocr_threads

        return RapidOcrEngine(threads=int(threads) if threads else default_ocr_threads())
    if name == "tesseract":
        return TesseractEngine()
    raise ValueError(f"unknown OCR engine {name!r}; use rapidocr or tesseract")
