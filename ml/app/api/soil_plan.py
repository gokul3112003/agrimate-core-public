"""HTTP API for the soil-report-to-fertilizer-plan flow.

POST /api/soil-plan            report photo/PDF and/or typed values -> plan or questions
GET  /api/soil-plan/profiles   soil type + season profiles the engine supports
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from app.api.upload_guard import UploadRejected, check_upload
from app.reader.cpu import effective_cpus
from app.reader.preprocess import InvalidImage
from app.reader.reader import UnsupportedForOffline, read_card
from app.services.errors import AdmissionQueue, read_upload
from app.services.observability import Metrics
from app.soil.extract import (IMAGE_TYPES, MAX_IMAGE_BYTES, MAX_PDF_BYTES, PDF_TYPE, ExtractionFailed,
                              ExtractionUnavailable, FileTooLarge, UnsupportedFile, extract_report)
from app.soil.models import PlanResult, SoilReportExtraction
from app.soil.normalize import NUTRIENTS
from app.soil.profiles import PROFILES
from app.soil.sample import SAMPLE_EXTRACTION
from app.soil.service import build_plan

router = APIRouter(prefix="/soil-plan", tags=["soil-plan"])

_EXT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
              ".webp": "image/webp", ".gif": "image/gif", ".pdf": PDF_TYPE}


def demo_mode() -> bool:
    """Offline demo: skip the vision call and use a fixed, clearly labelled sample."""
    return os.getenv("AGRIMATE_DEMO_EXTRACTION") == "1"


def reader_mode() -> str:
    """offline (default): on-device OCR, no network. cloud: the vision model, needs ANTHROPIC_API_KEY."""
    return "cloud" if os.getenv("AGRIMATE_READER", "offline").lower() == "cloud" else "offline"


# At most two cards are read at once and twelve wait; the rest get 429 `busy` (see AdmissionQueue).
READ_QUEUE = AdmissionQueue("AGRIMATE_READ_CONCURRENCY", 2 if effective_cpus() >= 2 else 1, "AGRIMATE_READ_QUEUE", 12)
METRICS = Metrics({"agrimate_ml_reads_running": lambda: READ_QUEUE.inflight,
                   "agrimate_ml_reads_waiting": lambda: READ_QUEUE.waiting})


@lru_cache(maxsize=1)
def _offline_engine():
    """One OCR engine per process: loading the models takes about a second."""
    from app.reader.engines import get_engine

    return get_engine()


async def _read_offline(data: bytes, media: str):
    try:  # bytes decide the type and size (header only), before OpenCV or PDFium see the file
        media = (await run_in_threadpool(check_upload, data, media)).media_type
    except UploadRejected as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    try:
        async with READ_QUEUE.slot():
            return await run_in_threadpool(read_card, data, media, _offline_engine())
    except InvalidImage as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except UnsupportedForOffline as exc:
        raise HTTPException(status_code=415, detail=str(exc))


@router.get("/profiles")
def list_profiles() -> list[dict]:
    return [{"id": p.id, "crop": p.crop, "variety": p.variety, "season": p.season, "soil": p.soil,
             "districts": list(p.districts), "target_q_ha": p.target_q_ha,
             "blanket_n_p2o5_k2o": list(p.blanket)} for p in PROFILES.values()]


def _media_type(upload: UploadFile) -> str:
    content_type = (upload.content_type or "").lower()
    if content_type in IMAGE_TYPES or content_type == PDF_TYPE:
        return content_type
    name = (upload.filename or "").lower()
    for ext, media in _EXT_TYPES.items():
        if name.endswith(ext):
            return media
    raise HTTPException(status_code=415, detail="Upload a JPG, PNG, WEBP or PDF.")


def _parse_values(raw: Optional[str]) -> dict[str, dict]:
    """Typed values, e.g. {"potassium": {"value": 240, "unit": "kg/ha"}} or {"potassium": 240}.

    `{"value": null, "label": "P2O5"}` is an empty box whose row the card prints as P2O5."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):  # not JSON, a number of thousands of digits, or nested without end
        raise HTTPException(status_code=422, detail="values must be a JSON object.")
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="values must be a JSON object.")
    out: dict[str, dict] = {}
    for field, entry in data.items():
        if field not in NUTRIENTS:
            raise HTTPException(status_code=422, detail=f"Unknown field {field!r}. Use {', '.join(NUTRIENTS)}.")
        if isinstance(entry, (int, float)) and not isinstance(entry, bool):
            entry = {"value": entry}
        if not isinstance(entry, dict):
            raise HTTPException(status_code=422, detail=f"{field} needs a numeric value.")
        for key in ("unit", "label"):
            if not isinstance(entry.get(key), (str, type(None))):
                raise HTTPException(status_code=422, detail=f"{field}: {key} must be text.")
        if not isinstance(entry.get("confirmed", False), bool):
            raise HTTPException(status_code=422, detail=f"{field}: confirmed must be true or false.")
        value = entry.get("value")
        empty_box = value is None and "value" in entry and bool(entry.get("label"))
        if not empty_box:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HTTPException(status_code=422, detail=f"{field} needs a numeric value.")
            try:
                value = float(value)
            except OverflowError:
                raise HTTPException(status_code=422, detail=f"{field} needs a numeric value.")
        out[field] = {"value": value, "unit": entry.get("unit") or None,
                      "label": entry.get("label"), "confirmed": entry.get("confirmed", False)}
    return out


@router.post("", response_model=PlanResult)
async def soil_plan(
    profile_id: str = Form(..., description="Profile id from GET /api/soil-plan/profiles"),
    file: Optional[UploadFile] = File(None, description="Soil Health Card or lab report: JPG, PNG, WEBP or PDF"),
    extraction: Optional[str] = Form(None, description="A previous response's extraction, to answer questions without re-reading the photo"),
    values: Optional[str] = Form(None, description="Typed values as JSON; these win over values read from the report"),
    target_q_ha: Optional[float] = Form(None, description="Yield target in q/ha; defaults to the profile's tested target"),
    area: float = Form(1.0, gt=0, le=1_000_000, allow_inf_nan=False),
    area_unit: Literal["acre", "ha", "cent"] = Form("acre"),
    lang: Literal["en", "ta", "hi"] = Form("en"),
    demo: bool = Form(False, description="Echo of a previous demo response, so follow-ups stay labelled"),
) -> PlanResult:
    overrides = _parse_values(values)
    parsed: Optional[SoilReportExtraction] = None
    reader_block: Optional[dict] = None

    if extraction:
        try:
            parsed = SoilReportExtraction.model_validate_json(extraction)
        except ValidationError:
            raise HTTPException(status_code=422, detail="extraction is not a valid soil report extraction.")
    elif file is not None and file.filename:
        media = _media_type(file)
        pdf = media == PDF_TYPE
        data = await read_upload(file, MAX_PDF_BYTES if pdf else MAX_IMAGE_BYTES, code="file_too_large",
                                 what="PDF" if pdf else "Photo")
        if demo_mode():
            parsed, demo = SAMPLE_EXTRACTION, True
        elif reader_mode() == "offline":
            result = await _read_offline(data, media)
            parsed, reader_block = result.extraction, result.block()
        else:
            try:
                parsed = await extract_report(data, media)
            except FileTooLarge as exc:
                raise HTTPException(status_code=413, detail=str(exc))
            except UnsupportedFile as exc:
                raise HTTPException(status_code=415, detail=str(exc))
            except ExtractionUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            except ExtractionFailed as exc:
                raise HTTPException(status_code=502, detail=str(exc))
    elif all(v["value"] is None for v in overrides.values()):
        raise HTTPException(status_code=422, detail="Upload a soil report, or type the N, P and K values.")

    result = build_plan(extraction=parsed, overrides=overrides, profile_id=profile_id,
                        target_q_ha=target_q_ha, area=area, area_unit=area_unit, lang=lang, demo=demo)
    result.reader = reader_block
    METRICS.plans[result.status] += 1
    return result
