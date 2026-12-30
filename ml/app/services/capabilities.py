"""What this deployment can do right now, for /api/capabilities (ADR-0013).

A page uses this to hide or label a feature honestly. It reports booleans only: never a key, a prefix
of a key, a path or a model name beyond the folder's last component.
"""
from __future__ import annotations

import importlib.util
import os

from app.services import llm_service, stt_local, stt_service, tts_service
from app.soil.rating import METHOD as RATING_METHOD

SCHEMA_VERSION = 1


def _key_present(env_name: str, *clients) -> bool:
    return bool(os.getenv(env_name)) or any(c is not None for c in clients)


def keys() -> dict:
    return {"anthropic": _key_present("ANTHROPIC_API_KEY", llm_service.client),
            "openai": _key_present("OPENAI_API_KEY", stt_service.client, tts_service.client)}


def build() -> dict:
    # Imported here: soil_plan pulls in the reader, which this module must not import at start-up.
    from app.api.soil_plan import demo_mode, reader_mode

    k = keys()
    demo = demo_mode()
    mode = reader_mode()
    offline_ready = importlib.util.find_spec("rapidocr") is not None
    stt = stt_local.status()
    voice_missing = [name for name, client in (("OPENAI_API_KEY", stt_service.client),
                                               ("ANTHROPIC_API_KEY", llm_service.client),
                                               ("OPENAI_API_KEY", tts_service.client)) if client is None]
    voice_missing = sorted(set(voice_missing))

    if demo:
        report_engine = "demo-sample"
    elif mode == "cloud":
        report_engine = "cloud-vision"
    else:
        report_engine = "offline-reader"
    cloud_ready = k["anthropic"]
    photo_ready = True if demo else (cloud_ready if mode == "cloud" else offline_ready)

    return {
        "schema_version": SCHEMA_VERSION,
        "service": "agrimate-ml",
        "features": {
            "soil_plan": {"available": True, "endpoint": "POST /api/soil-plan",
                          "typed_values": True, "photo": photo_ready, "engine": report_engine, "demo": demo},
            "soil_report_offline": {"available": offline_ready, "endpoint": "POST /api/soil-report",
                                    "keyless": True, "engine": "offline-reader",
                                    "active": report_engine == "offline-reader"},
            "soil_report_cloud": {"available": cloud_ready, "enabled": mode == "cloud", "keyless": False,
                                  "sends_image_off_device": True},
            "soil_score_rating": {"available": True, "endpoint": "POST /api/soil-score", "keyless": True,
                                  "method": RATING_METHOD, "validated": False},
            "voice_stt": {"available": stt["available"], "endpoint": "POST /api/transcribe", "keyless": True,
                          "experimental": True, "evaluated": False, "reason": stt["reason"]},
            "voice_assistant": {"available": not voice_missing, "endpoint": "POST /api/voice", "keyless": False,
                                "sends_audio_off_device": True,
                                "reason": None if not voice_missing else "keys_missing",
                                "missing": voice_missing},
        },
        "keys_present": k,
        "demo_mode": demo,
    }
