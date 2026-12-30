"""Legacy ML endpoints, made honest (ADR-0013).

GET  /api/capabilities  what works in this deployment right now (booleans only, never a key)
POST /api/soil-report   transcribe a card: offline reader by default, cloud vision only if asked for
POST /api/soil-score    deterministic rating-class index from published rating charts, no network
POST /api/transcribe    experimental local speech-to-text, transcript only, off unless configured
POST /api/voice         opt-in cloud prototype: 503 `voice_assistant_not_configured` without both keys

Rules for every handler: no invented values or advice, a stable `code` on every error (see
app/services/errors.py), no logging of what a farmer sent, a timeout on every outbound call.
"""
import logging
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

import app.api.soil_plan as soil_api
from app.api.soil_plan import _media_type, demo_mode, reader_mode
from app.reader.preprocess import InvalidImage
from app.reader.reader import UnsupportedForOffline, read_card
from app.services import capabilities, llm_service, stt_local, stt_service, tts_service
from app.services.errors import ApiError, ConcurrencyGate, MB, ServiceNotConfigured, read_upload
from app.services.llm_service import generate_agri_response
from app.services.soil_score_service import calculate_soil_health
from app.services.stt_service import transcribe_audio
from app.services.tts_service import generate_speech
from app.soil.extract import (MAX_IMAGE_BYTES, MAX_PDF_BYTES, PDF_TYPE, ExtractionFailed,
                              ExtractionUnavailable, FileTooLarge, UnsupportedFile, extract_report)
from app.soil.sample import SAMPLE_EXTRACTION

log = logging.getLogger("agrimate.ml")
router = APIRouter()

AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".webm")
AUDIO_CONTENT_TYPES = {"audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp3", "audio/mp4",
                       "audio/x-m4a", "audio/m4a", "audio/ogg", "audio/webm", "video/webm"}
MAX_AUDIO_BYTES = 10 * MB

# At most this many of each heavy job at once; the next caller gets 429 and Retry-After (env-tunable).
REPORT_GATE = ConcurrencyGate("AGRIMATE_MAX_CONCURRENT_REPORTS", 4)
TRANSCRIBE_GATE = ConcurrencyGate("AGRIMATE_MAX_CONCURRENT_TRANSCRIPTIONS", 1)
VOICE_GATE = ConcurrencyGate("AGRIMATE_MAX_CONCURRENT_VOICE", 4)


# ------------------------------------------------------------------------------ capabilities


@router.get("/capabilities")
def get_capabilities() -> dict:
    """Which features work in this deployment, so a page can hide or label the rest."""
    return capabilities.build()


# ------------------------------------------------------------------------------ soil score


class SoilDataModel(BaseModel):
    soil_data: Dict[str, Any]
    language: Literal["en", "ta", "hi"] = "en"


@router.post("/soil-score")
async def get_soil_health_score(payload: SoilDataModel):
    """Rating-class index from the printed N, P, K (and pH, EC, organic carbon if given).

    Deterministic and offline. A missing or implausible value returns status "needs_input" with a
    question for each gap and score null; it is never guessed. Recommendations carry no doses.
    """
    report = calculate_soil_health(payload.soil_data, payload.language)
    return {"success": report["status"] != "needs_input", "report": report}


# ------------------------------------------------------------------------------ soil report


async def _read_offline(data: bytes, media: str) -> dict:
    try:
        # Looked up on the module at call time so tests (and a custom engine) can swap it.
        result = await run_in_threadpool(read_card, data, media, soil_api._offline_engine())
    except InvalidImage as exc:
        raise ApiError(422, "unreadable_image", str(exc))
    except UnsupportedForOffline as exc:
        raise ApiError(415, "unsupported_media_type", str(exc))
    return {"success": True, "demo": False, "engine": "offline-reader",
            "data": result.extraction.model_dump(), "reader": result.block()}


async def _read_cloud(data: bytes, media: str) -> dict:
    try:
        extraction = await extract_report(data, media)
    except FileTooLarge as exc:
        raise ApiError(413, "file_too_large", str(exc))
    except UnsupportedFile as exc:
        raise ApiError(415, "unsupported_media_type", str(exc))
    except ExtractionUnavailable as exc:
        raise ApiError(503, "reader_unavailable", str(exc))
    except ExtractionFailed as exc:
        raise ApiError(502, "reader_failed", str(exc))
    return {"success": True, "demo": False, "engine": "cloud-vision", "data": extraction.model_dump()}


@router.post("/soil-report")
async def process_soil_report(file: UploadFile = File(...)):
    """Transcribe a soil report. Values come back exactly as printed, with unreadable ones marked
    legible=false. Default engine is the offline reader (no key, no network); `engine` says which ran.
    Only AGRIMATE_DEMO_EXTRACTION=1 returns the fixed sample, and then `demo` is true.
    For a fertilizer plan use /api/soil-plan."""
    media = _media_type(file)
    if demo_mode():
        return {"success": True, "demo": True, "engine": "demo-sample", "data": SAMPLE_EXTRACTION.model_dump()}
    limit = MAX_PDF_BYTES if media == PDF_TYPE else MAX_IMAGE_BYTES
    data = await read_upload(file, limit, code="file_too_large",
                             what="PDF" if media == PDF_TYPE else "Photo")
    with REPORT_GATE.slot():
        if reader_mode() == "cloud":
            return await _read_cloud(data, media)
        return await _read_offline(data, media)


# ------------------------------------------------------------------------------ voice


def _check_audio(file: UploadFile) -> str:
    name = (file.filename or "").lower()
    ctype = (file.content_type or "").lower().split(";")[0].strip()
    if not (name.endswith(AUDIO_EXTENSIONS) or ctype in AUDIO_CONTENT_TYPES):
        raise ApiError(415, "unsupported_audio_type", "Upload audio as WAV, MP3, M4A, OGG or WEBM.")
    return ctype or "application/octet-stream"


@router.post("/transcribe")
async def transcribe_local(file: UploadFile = File(...), language: Optional[str] = Form(None)):
    """Experimental keyless speech-to-text. Transcript only: no answer, no advice, no audio back.
    Off unless AGRIMATE_STT_LOCAL=1, faster-whisper and a local model are present (see /api/capabilities)."""
    st = stt_local.status()
    if not st["available"]:
        code = "stt_local_disabled" if st["reason"] == "flag_off" else "stt_local_unavailable"
        raise ApiError(503, code, f"Local speech-to-text is not available ({st['reason']}).", reason=st["reason"])
    if language is not None and language not in stt_local.ALLOWED_LANGUAGES:
        raise ApiError(422, "invalid_language", "language must be one of: " + ", ".join(stt_local.ALLOWED_LANGUAGES) + ".")
    _check_audio(file)
    data = await read_upload(file, MAX_AUDIO_BYTES, code="audio_too_large", what="Audio")
    with TRANSCRIBE_GATE.slot():
        try:
            out = await run_in_threadpool(stt_local.transcribe, data, language)
        except stt_local.UndecodableAudio as exc:
            raise ApiError(422, "undecodable_audio", str(exc))
        except stt_local.AudioTooLong as exc:
            raise ApiError(413, "audio_too_long", str(exc))
    return {"success": True, "engine": "faster-whisper", "model": st["model"], "experimental": True,
            "evaluated": False, "disclaimer": stt_local.DISCLAIMER, **out}


@router.post("/voice")
async def process_voice_input(file: UploadFile = File(...)):
    """Opt-in cloud prototype (speech-to-text, answer, text-to-speech). Without both keys: 503
    `voice_assistant_not_configured`. It sends the audio off the device and is not evaluated."""
    ctype = _check_audio(file)
    # Check every key before the first paid call, so a missing one costs nothing.
    missing = sorted({key for key, client in (("OPENAI_API_KEY", stt_service.client),
                                              ("ANTHROPIC_API_KEY", llm_service.client),
                                              ("OPENAI_API_KEY", tts_service.client)) if client is None})
    if missing:
        raise ApiError(503, "voice_assistant_not_configured",
                       f"Voice assistant is not configured: set {', '.join(missing)}.", missing=missing)
    data = await read_upload(file, MAX_AUDIO_BYTES, code="audio_too_large", what="Audio")
    with VOICE_GATE.slot():
        try:
            text = await transcribe_audio(data, file.filename or "audio.webm", ctype)
            response_text = await generate_agri_response(text)
            audio_base64 = await generate_speech(response_text)
        except ServiceNotConfigured as exc:
            raise ApiError(503, "voice_assistant_not_configured", str(exc))
        except Exception as exc:
            # Class name only: the message or the transcript may quote the farmer.
            log.error("voice pipeline failed: %s", type(exc).__name__)
            raise ApiError(503, "voice_upstream_unavailable",
                           "The voice service could not be reached or timed out. Try again later.")
    return {"transcription": text, "response_text": response_text, "audio_base64": audio_base64}
