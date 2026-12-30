"""Local, keyless speech-to-text: transcript only (ADR-0013).

Off by default. It turns on only when ALL of these hold, and /api/capabilities says which one is missing:

  AGRIMATE_STT_LOCAL=1          the operator chose to run it
  faster-whisper installed      `pip install -r requirements-stt.txt` (MIT; CTranslate2 on CPU)
  AGRIMATE_STT_MODEL_DIR=<dir>  a CTranslate2 Whisper model already on disk (model.bin + config.json)

The service NEVER downloads weights. The directory is loaded with local_files_only and the Hugging Face
hub is forced offline, so a missing file is a clean 503 and not a network call from a farmer's request.
The one documented source for weights is Systran/faster-whisper-small (MIT), fetched by the operator at
build time; see docs/adr/0013-keyless-endpoints.md for sizes and the Tamil accuracy that is and is not known.

It returns what was said and nothing else: no answer, no advice, no text-to-speech. The page must show the
transcript to the farmer for correction before anything is done with it.
"""
from __future__ import annotations

import importlib.util
import io
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

FLAG = "AGRIMATE_STT_LOCAL"
MODEL_DIR_ENV = "AGRIMATE_STT_MODEL_DIR"
THREADS_ENV = "AGRIMATE_STT_THREADS"
ALLOWED_LANGUAGES = ("ta", "en", "hi")
MAX_AUDIO_SECONDS = 60.0
REQUIRED_FILES = ("model.bin", "config.json")
DISCLAIMER = ("Experimental, unevaluated speech-to-text. It can mishear, especially Tamil and noisy field audio. "
              "Check the text before using it. It is a transcript only and gives no advice.")


class UndecodableAudio(ValueError):
    """The bytes are not audio the decoder can open."""


class AudioTooLong(ValueError):
    pass


def installed() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def flag_on() -> bool:
    return os.getenv(FLAG) == "1"


def model_dir() -> Optional[Path]:
    raw = os.getenv(MODEL_DIR_ENV, "").strip()
    return Path(raw) if raw else None


def status() -> dict:
    """{'available': bool, 'reason': None | flag_off | faster_whisper_not_installed | model_dir_not_set |
    model_files_missing}. Reads the environment and the file system only; never loads a model."""
    if not flag_on():
        return {"available": False, "reason": "flag_off"}
    if not installed():
        return {"available": False, "reason": "faster_whisper_not_installed"}
    d = model_dir()
    if d is None:
        return {"available": False, "reason": "model_dir_not_set"}
    if not all((d / name).is_file() for name in REQUIRED_FILES):
        return {"available": False, "reason": "model_files_missing"}
    return {"available": True, "reason": None, "model": d.name}


@lru_cache(maxsize=1)
def _load_model(directory: str, threads: int):
    # Force the hub offline BEFORE faster-whisper (and so huggingface_hub) is imported.
    os.environ["HF_HUB_OFFLINE"] = "1"
    from faster_whisper import WhisperModel  # lazy: not installed in the default image

    return WhisperModel(directory, device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True)


def _threads() -> int:
    try:
        return max(1, int(os.getenv(THREADS_ENV, "2")))
    except ValueError:
        return 2


def transcribe(data: bytes, language: Optional[str] = None) -> dict:
    """Blocking: call from a thread pool. Raises UndecodableAudio or AudioTooLong; assumes status() is available."""
    d = model_dir()
    assert d is not None
    model = _load_model(str(d), _threads())
    try:
        segments, info = model.transcribe(io.BytesIO(data), language=language, beam_size=1, vad_filter=True,
                                          condition_on_previous_text=False)
    except Exception as exc:  # PyAV raises its own error types for bytes that are not audio
        raise UndecodableAudio("The audio could not be decoded.") from exc
    duration = float(getattr(info, "duration", 0.0) or 0.0)
    if duration > MAX_AUDIO_SECONDS:
        raise AudioTooLong(f"Audio is longer than {MAX_AUDIO_SECONDS:g} seconds.")
    text = " ".join(s.text.strip() for s in segments).strip()
    return {
        "transcript": text,
        "speech_detected": bool(text),
        "language": getattr(info, "language", None),
        "language_probability": round(float(getattr(info, "language_probability", 0.0) or 0.0), 3),
        "duration_s": round(duration, 2),
    }
