"""ADR-0013: the legacy endpoints without any paid key, and the error contract.

Every test here runs with sockets refused (the `no_network` fixture), so a call that tried to reach
Anthropic, OpenAI or the Hugging Face hub would fail the test instead of passing quietly.
"""
import ast
import json
import logging
import socket
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.api.endpoints as ep
import app.api.soil_plan as soil_api
from app.services import capabilities, llm_service, stt_local, stt_service, tts_service
from app.soil.extract import ExtractionFailed, ExtractionUnavailable
from app.soil.models import SoilReportExtraction
from app.soil.sample import SAMPLE_EXTRACTION
from main import app

client = TestClient(app)
PNG = ("card.png", b"\x89PNG fake image bytes", "image/png")
WEBM = ("q.webm", b"\x1a\x45\xdf\xa3 fake audio", "audio/webm")
ML = Path(__file__).resolve().parents[1]
SECRET = "sk-test-SECRET-DO-NOT-LEAK-123456"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("AGRIMATE_DEMO_EXTRACTION", "AGRIMATE_READER", "AGRIMATE_STT_LOCAL", "AGRIMATE_STT_MODEL_DIR",
                 "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for gate in (ep.REPORT_GATE, ep.TRANSCRIBE_GATE, ep.VOICE_GATE):
        gate.inflight = 0
    stt_local._load_model.cache_clear()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    calls = []

    def refuse(*a, **k):
        calls.append(a[1:] if a else k)
        raise OSError("network disabled by test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    yield calls
    assert calls == [], f"network attempted: {calls}"


class _NoOcr:
    name = "none"

    def tokens(self, image):  # pragma: no cover
        raise AssertionError("OCR should not run")

    def describe(self):
        return {}


# ------------------------------------------------------------------ /api/capabilities


def _features(body):
    return body["features"]


def test_capabilities_with_no_keys():
    r = client.get("/api/capabilities")
    assert r.status_code == 200
    body = r.json()
    f = _features(body)
    assert body["keys_present"] == {"anthropic": False, "openai": False}
    assert f["soil_plan"]["available"] is True and f["soil_plan"]["typed_values"] is True
    assert f["soil_report_offline"]["available"] is True and f["soil_report_offline"]["active"] is True
    assert f["soil_report_cloud"] == {"available": False, "enabled": False, "keyless": False,
                                      "sends_image_off_device": True}
    assert f["soil_score_rating"]["available"] is True and f["soil_score_rating"]["validated"] is False
    assert f["soil_score_rating"]["method"] == "rating-class-index/1"
    assert f["voice_stt"]["available"] is False and f["voice_stt"]["reason"] == "flag_off"
    assert f["voice_assistant"]["available"] is False and f["voice_assistant"]["reason"] == "keys_missing"
    assert body["demo_mode"] is False


def test_capabilities_never_leaks_a_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_API_KEY", SECRET + "-openai")
    monkeypatch.setattr(llm_service, "client", object())
    monkeypatch.setattr(stt_service, "client", object())
    monkeypatch.setattr(tts_service, "client", object())
    r = client.get("/api/capabilities")
    assert r.json()["keys_present"] == {"anthropic": True, "openai": True}
    assert _features(r.json())["voice_assistant"]["available"] is True
    assert "SECRET" not in r.text and "sk-" not in r.text
    assert all(isinstance(v, bool) for v in r.json()["keys_present"].values())


def test_capabilities_reports_demo_and_cloud_modes(monkeypatch):
    monkeypatch.setenv("AGRIMATE_DEMO_EXTRACTION", "1")
    body = client.get("/api/capabilities").json()
    assert body["demo_mode"] is True and _features(body)["soil_plan"]["engine"] == "demo-sample"
    monkeypatch.delenv("AGRIMATE_DEMO_EXTRACTION")
    monkeypatch.setenv("AGRIMATE_READER", "cloud")
    body = client.get("/api/capabilities").json()
    assert _features(body)["soil_plan"]["engine"] == "cloud-vision"
    assert _features(body)["soil_plan"]["photo"] is False          # cloud reader selected but no key
    assert _features(body)["soil_report_offline"]["active"] is False


def test_capabilities_voice_stt_turns_on_only_with_everything(monkeypatch, tmp_path):
    monkeypatch.setenv("AGRIMATE_STT_LOCAL", "1")
    monkeypatch.setattr(stt_local, "installed", lambda: False)
    assert _features(client.get("/api/capabilities").json())["voice_stt"]["reason"] == "faster_whisper_not_installed"
    monkeypatch.setattr(stt_local, "installed", lambda: True)
    assert _features(client.get("/api/capabilities").json())["voice_stt"]["reason"] == "model_dir_not_set"
    monkeypatch.setenv("AGRIMATE_STT_MODEL_DIR", str(tmp_path))
    assert _features(client.get("/api/capabilities").json())["voice_stt"]["reason"] == "model_files_missing"
    (tmp_path / "model.bin").write_bytes(b"x")
    (tmp_path / "config.json").write_text("{}")
    f = _features(client.get("/api/capabilities").json())["voice_stt"]
    assert f["available"] is True and f["reason"] is None and f["experimental"] and not f["evaluated"]
    assert str(tmp_path) not in json.dumps(client.get("/api/capabilities").json())   # no paths


# ------------------------------------------------------------------ /api/soil-report


def test_soil_report_default_is_the_offline_reader_and_it_says_so(ocr_engine, qa_cards, monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: ocr_engine)
    data, label = qa_cards["positive"][0]
    r = client.post("/api/soil-report", files={"file": ("card.jpg", data, "image/jpeg")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] is True and body["demo"] is False and body["engine"] == "offline-reader"
    assert body["reader"]["engine"] == "rapidocr" and body["reader"]["name"].startswith("offline-reader/")
    ext = SoilReportExtraction.model_validate(body["data"])      # the LLM extraction's schema
    assert ext.is_soil_test_report is True
    assert body["data"] != SAMPLE_EXTRACTION.model_dump()        # never the fixed sample
    for fld in ("ph", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium"):
        v = body["data"][fld]
        assert set(v) == {"printed_label", "value", "unit", "legible"}
        if v["value"] is None:
            assert v["printed_label"] is None or v["legible"] is False or v["legible"] is True


def test_soil_report_not_a_card_returns_no_values(ocr_engine, qa_cards, monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: ocr_engine)
    data, _ = qa_cards["negative"]
    r = client.post("/api/soil-report", files={"file": ("x.jpg", data, "image/jpeg")})
    assert r.status_code == 200 and r.json()["engine"] == "offline-reader"
    d = r.json()["data"]
    assert d["is_soil_test_report"] is False
    assert all(d[f]["value"] is None for f in ("nitrogen", "phosphorus", "potassium"))


def test_soil_report_unreadable_file_is_422_never_a_sample(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    r = client.post("/api/soil-report", files={"file": PNG})
    assert r.status_code == 422 and r.json()["code"] == "unreadable_image"
    assert "demo" not in r.json() and "data" not in r.json()


def test_soil_report_demo_is_explicit_and_labelled(monkeypatch):
    monkeypatch.setenv("AGRIMATE_DEMO_EXTRACTION", "1")
    r = client.post("/api/soil-report", files={"file": PNG})
    assert r.status_code == 200 and r.json()["demo"] is True and r.json()["engine"] == "demo-sample"
    assert r.json()["data"] == SAMPLE_EXTRACTION.model_dump()


def test_soil_report_cloud_is_opt_in_and_labelled(monkeypatch):
    async def fake(data, media):
        return SAMPLE_EXTRACTION

    monkeypatch.setenv("AGRIMATE_READER", "cloud")
    monkeypatch.setattr(ep, "extract_report", fake)
    r = client.post("/api/soil-report", files={"file": PNG})
    assert r.status_code == 200 and r.json()["engine"] == "cloud-vision" and r.json()["demo"] is False


def test_soil_report_cloud_without_a_key_is_503_not_offline_not_sample(monkeypatch):
    monkeypatch.setenv("AGRIMATE_READER", "cloud")
    r = client.post("/api/soil-report", files={"file": PNG})        # the real extract_report, no key, no network
    assert r.status_code == 503 and r.json()["code"] == "reader_unavailable"
    assert "data" not in r.json()


@pytest.mark.parametrize("exc,status,code", [
    (ExtractionUnavailable("busy"), 503, "reader_unavailable"),
    (ExtractionFailed("declined"), 502, "reader_failed"),
])
def test_soil_report_cloud_failures_have_codes(monkeypatch, exc, status, code):
    async def boom(data, media):
        raise exc

    monkeypatch.setenv("AGRIMATE_READER", "cloud")
    monkeypatch.setattr(ep, "extract_report", boom)
    r = client.post("/api/soil-report", files={"file": PNG})
    assert r.status_code == status and r.json()["code"] == code


def test_soil_report_oversize_is_413_before_decoding(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    big = b"\xff\xd8" + b"0" * (6 * 1024 * 1024)
    r = client.post("/api/soil-report", files={"file": ("card.jpg", big, "image/jpeg")})
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"


def test_soil_report_wrong_type_is_415_and_empty_is_422():
    r = client.post("/api/soil-report", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 415 and r.json()["code"] == "unsupported_media_type"
    r = client.post("/api/soil-report", files={"file": ("card.png", b"", "image/png")})
    assert r.status_code == 422 and r.json()["code"] == "empty_file"
    r = client.post("/api/soil-report")
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def test_soil_report_busy_is_429_with_retry_after(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    ep.REPORT_GATE.inflight = ep.REPORT_GATE.limit
    r = client.post("/api/soil-report", files={"file": PNG})
    assert r.status_code == 429 and r.json()["code"] == "busy" and r.headers["retry-after"] == "5"
    ep.REPORT_GATE.inflight = 0
    assert client.post("/api/soil-report", files={"file": PNG}).status_code == 422   # a slot freed up


def test_soil_report_gate_releases_after_an_error(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    for _ in range(ep.REPORT_GATE.limit + 2):
        assert client.post("/api/soil-report", files={"file": PNG}).status_code == 422
    assert ep.REPORT_GATE.inflight == 0


# ------------------------------------------------------------------ /api/soil-score


def test_soil_score_needs_no_key_and_no_network(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)    # even with a key it must not call out
    r = client.post("/api/soil-score", json={"soil_data": {"nitrogen": 212, "phosphorus": 18.5, "potassium": 236,
                                                            "ph": 7.6, "ec": 0.42, "organic_carbon": 0.48}})
    assert r.status_code == 200
    rep = r.json()["report"]
    assert r.json()["success"] is True and rep["method"] == "rating-class-index/1"
    assert isinstance(rep["score"], int) and 0 <= rep["score"] <= 100
    assert rep["status"] in ("low", "medium", "high") and "demo" not in rep
    assert "not a validated soil-health index" in rep["disclaimer"]
    assert SECRET not in r.text


def test_soil_score_missing_values_is_needs_input_with_questions():
    r = client.post("/api/soil-score", json={"soil_data": {"nitrogen": 212}, "language": "ta"})
    assert r.status_code == 200 and r.json()["success"] is False
    rep = r.json()["report"]
    assert rep["status"] == "needs_input" and rep["score"] is None
    assert {q["field"] for q in rep["questions"]} == {"phosphorus", "potassium"}


def test_soil_score_bad_bodies_are_422_with_a_code():
    for body in ({}, {"soil_data": "212"}, {"soil_data": {}, "language": "fr"}, {"soil_data": {}}):
        r = client.post("/api/soil-score", json=body)
        if body == {"soil_data": {}}:         # an empty object is a valid body: it asks for all three values
            assert r.status_code == 200 and r.json()["report"]["status"] == "needs_input"
        else:
            assert r.status_code == 422 and r.json()["code"] == "invalid_request"
            assert "input" not in json.dumps(r.json())     # the submitted value is not echoed back


def test_soil_score_agrees_with_the_plan_page_on_the_card_ratings():
    """Same chart for N and P as /api/soil-plan's ratings: a card read both ways must not contradict."""
    for n in (100, 280, 400, 560, 700):
        for p in (5, 10, 15, 25, 30):
            plan = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "values": json.dumps(
                {"nitrogen": n, "phosphorus": p, "potassium": 200})}).json()
            rep = client.post("/api/soil-score", json={"soil_data": {"nitrogen": n, "phosphorus": p, "potassium": 200}}).json()["report"]
            by = {x["field"]: x["class"] for x in rep["parameters"]}
            label = {"Low": "low", "Medium": "medium", "High": "high"}
            assert label[plan["plan"]["ratings"]["nitrogen"]] == by["nitrogen"]
            assert label[plan["plan"]["ratings"]["phosphorus"]] == by["phosphorus"]


# ------------------------------------------------------------------ /api/transcribe (local STT, off by default)


def _model_dir(tmp_path):
    (tmp_path / "model.bin").write_bytes(b"x")
    (tmp_path / "config.json").write_text("{}")
    return tmp_path


class FakeWhisper:
    def __init__(self, text="vanakkam", duration=3.2, error=None):
        self.text, self.duration, self.error, self.calls = text, duration, error, []

    def transcribe(self, audio, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        info = SimpleNamespace(language="ta", language_probability=0.91234, duration=self.duration)
        segs = [SimpleNamespace(text=f" {self.text} ")] if self.text else []
        return iter(segs), info


@pytest.fixture
def stt_on(monkeypatch, tmp_path):
    monkeypatch.setenv("AGRIMATE_STT_LOCAL", "1")
    monkeypatch.setenv("AGRIMATE_STT_MODEL_DIR", str(_model_dir(tmp_path)))
    monkeypatch.setattr(stt_local, "installed", lambda: True)
    fake = FakeWhisper()
    monkeypatch.setattr(stt_local, "_load_model", lambda directory, threads: fake)
    return fake


def test_transcribe_is_off_by_default_with_a_code():
    r = client.post("/api/transcribe", files={"file": WEBM})
    assert r.status_code == 503 and r.json()["code"] == "stt_local_disabled" and r.json()["reason"] == "flag_off"


def test_transcribe_unavailable_when_flag_on_but_nothing_installed(monkeypatch):
    monkeypatch.setenv("AGRIMATE_STT_LOCAL", "1")
    monkeypatch.setattr(stt_local, "installed", lambda: False)
    r = client.post("/api/transcribe", files={"file": WEBM})
    assert r.status_code == 503 and r.json()["code"] == "stt_local_unavailable"
    assert r.json()["reason"] == "faster_whisper_not_installed"


def test_transcribe_returns_the_transcript_and_nothing_else(stt_on):
    r = client.post("/api/transcribe", files={"file": WEBM}, data={"language": "ta"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transcript"] == "vanakkam" and body["language"] == "ta" and body["language_probability"] == 0.912
    assert body["experimental"] is True and body["evaluated"] is False and body["engine"] == "faster-whisper"
    assert body["speech_detected"] is True and "Check the text" in body["disclaimer"]
    # transcript only: no answer, no advice, no audio
    assert not ({"response_text", "audio_base64", "advice", "answer"} & set(body))
    assert stt_on.calls[0]["language"] == "ta" and stt_on.calls[0]["vad_filter"] is True


def test_transcribe_silence_is_an_empty_transcript_not_invented_text(stt_on):
    stt_on.text = ""
    r = client.post("/api/transcribe", files={"file": WEBM})
    assert r.status_code == 200 and r.json()["transcript"] == "" and r.json()["speech_detected"] is False


def test_transcribe_failure_modes_have_codes(stt_on):
    assert client.post("/api/transcribe", files={"file": ("q.txt", b"hi", "text/plain")}).status_code == 415
    r = client.post("/api/transcribe", files={"file": WEBM}, data={"language": "fr"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_language"
    r = client.post("/api/transcribe", files={"file": ("q.webm", b"", "audio/webm")})
    assert r.status_code == 422 and r.json()["code"] == "empty_file"
    big = ("q.webm", b"0" * (10 * 1024 * 1024 + 1), "audio/webm")
    r = client.post("/api/transcribe", files={"file": big})
    assert r.status_code == 413 and r.json()["code"] == "audio_too_large"
    stt_on.duration = 61
    r = client.post("/api/transcribe", files={"file": WEBM})
    assert r.status_code == 413 and r.json()["code"] == "audio_too_long"
    stt_on.duration, stt_on.error = 3, RuntimeError("av.error.InvalidDataError")
    r = client.post("/api/transcribe", files={"file": WEBM})
    assert r.status_code == 422 and r.json()["code"] == "undecodable_audio"
    stt_on.error = None
    ep.TRANSCRIBE_GATE.inflight = ep.TRANSCRIBE_GATE.limit
    r = client.post("/api/transcribe", files={"file": WEBM})
    assert r.status_code == 429 and r.json()["code"] == "busy"


def test_local_model_is_loaded_from_disk_only_and_the_hub_is_forced_offline(monkeypatch, tmp_path):
    seen = {}

    class Recorder:
        def __init__(self, path, **kw):
            seen["path"], seen["kw"] = path, kw

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Recorder))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    stt_local._load_model(str(tmp_path), 2)
    assert seen["path"] == str(tmp_path)               # a directory, never a model name that would be fetched
    assert seen["kw"]["local_files_only"] is True and seen["kw"]["device"] == "cpu"
    assert seen["kw"]["compute_type"] == "int8" and seen["kw"]["cpu_threads"] == 2
    import os
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    monkeypatch.delenv("HF_HUB_OFFLINE")


# ------------------------------------------------------------------ /api/voice (opt-in cloud prototype)


@pytest.fixture
def voice_on(monkeypatch):
    for mod in (stt_service, llm_service, tts_service):
        monkeypatch.setattr(mod, "client", object())
    calls = []

    async def stt(data, filename, ctype):
        calls.append(("stt", filename, ctype, len(data)))
        return "என் நெல் இலை மஞ்சள்"

    async def llm(text):
        calls.append(("llm", text))
        return "Please upload your soil report."

    async def tts(text):
        calls.append(("tts", text))
        return "QUJD"

    monkeypatch.setattr(ep, "transcribe_audio", stt)
    monkeypatch.setattr(ep, "generate_agri_response", llm)
    monkeypatch.setattr(ep, "generate_speech", tts)
    return calls


def test_voice_with_keys_runs_in_memory(voice_on, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", lambda *a, **k: pytest.fail("audio was written to disk"))
    r = client.post("/api/voice", files={"file": WEBM})
    assert r.status_code == 200 and r.json()["audio_base64"] == "QUJD"
    assert [c[0] for c in voice_on] == ["stt", "llm", "tts"] and voice_on[0][1:3] == ("q.webm", "audio/webm")


def test_voice_failure_is_503_with_a_code_and_logs_no_user_text(voice_on, monkeypatch, caplog):
    async def boom(text):
        raise RuntimeError(f"upstream said: {text}")

    monkeypatch.setattr(ep, "generate_agri_response", boom)
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/voice", files={"file": WEBM})
    assert r.status_code == 503 and r.json()["code"] == "voice_upstream_unavailable"
    assert "மஞ்சள்" not in caplog.text and "upstream said" not in caplog.text and "RuntimeError" in caplog.text


def test_voice_oversize_and_busy(voice_on):
    big = ("q.webm", b"0" * (10 * 1024 * 1024 + 1), "audio/webm")
    r = client.post("/api/voice", files={"file": big})
    assert r.status_code == 413 and r.json()["code"] == "audio_too_large"
    ep.VOICE_GATE.inflight = ep.VOICE_GATE.limit
    r = client.post("/api/voice", files={"file": WEBM})
    assert r.status_code == 429 and r.json()["code"] == "busy"


def test_voice_never_invents_an_answer_without_keys(monkeypatch):
    for mod in (stt_service, llm_service, tts_service):
        monkeypatch.setattr(mod, "client", None)
    r = client.post("/api/voice", files={"file": WEBM})
    assert r.status_code == 503 and not ({"transcription", "response_text", "audio_base64"} & set(r.json()))


# ------------------------------------------------------------------ error contract and code hygiene


def test_unknown_route_and_method_have_codes():
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    r = client.get("/api/soil-score")
    assert r.status_code == 405 and r.json()["code"] == "method_not_allowed"


def test_every_error_body_has_detail_and_code():
    cases = [client.post("/api/voice", files={"file": ("q.txt", b"x", "text/plain")}),
             client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}),
             client.post("/api/soil-plan", data={"profile_id": "x"}, files={"file": ("n.txt", b"h", "text/plain")}),
             client.post("/api/transcribe", files={"file": WEBM}),
             client.get("/api/nope")]
    for r in cases:
        assert r.status_code >= 400
        body = r.json()
        assert "detail" in body and isinstance(body["code"], str) and body["code"]


def test_validation_errors_do_not_echo_the_submitted_value():
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "area": "not-a-number-ZZZ"})
    assert r.status_code == 422 and "ZZZ" not in r.text


def test_unhandled_exception_is_a_500_with_a_code_and_no_message(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("secret farmer text")

    monkeypatch.setattr(ep, "calculate_soil_health", boom)
    quiet = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.DEBUG):
        r = quiet.post("/api/soil-score", json={"soil_data": {}})
    assert r.status_code == 500 and r.json() == {"detail": "Internal error.", "code": "internal_error"}
    assert "secret farmer text" not in caplog.text and "secret farmer text" not in r.text


SHIPPED = [ML / "app" / "api" / "endpoints.py", ML / "app" / "soil" / "rating.py", ML / "app" / "soil" / "extract.py",
           *sorted((ML / "app" / "services").glob("*.py"))]


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.name)
def test_no_print_calls_in_the_request_path(path):
    """User data (a transcript, a typed value, a stack trace quoting either) must not reach stdout."""
    calls = [n for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "print"]
    assert calls == [], f"{path.name}: print() at lines {[c.lineno for c in calls]}"


def test_outbound_clients_have_deadlines(monkeypatch):
    import importlib

    from app.soil import extract

    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    try:
        for mod in (stt_service, tts_service, llm_service):
            importlib.reload(mod)
            assert mod.client is not None and mod.client.timeout == 30.0 and mod.client.max_retries == 1
        c = extract.default_client()
        assert c.timeout == extract.TIMEOUT_S == 60.0 and c.max_retries == 1
    finally:
        monkeypatch.undo()
        for mod in (stt_service, tts_service, llm_service):
            importlib.reload(mod)


def test_soil_score_service_has_no_llm_client():
    from app.services import soil_score_service
    assert not hasattr(soil_score_service, "client") and not hasattr(soil_score_service, "anthropic")


def test_capabilities_module_lists_every_route_it_names():
    paths = set(app.openapi()["paths"])      # route objects differ across FastAPI versions; the schema does not
    for feat in capabilities.build()["features"].values():
        if "endpoint" in feat:
            assert feat["endpoint"].split(" ", 1)[1] in paths
