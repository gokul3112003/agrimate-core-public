import json

import pytest
from fastapi.testclient import TestClient

import app.api.soil_plan as soil_api
from app.soil.extract import ExtractionUnavailable
from app.soil.sample import SAMPLE_EXTRACTION
from main import app

client = TestClient(app)
PNG = ("card.png", b"\x89PNG fake image bytes", "image/png")


@pytest.fixture(autouse=True)
def no_demo(monkeypatch):
    monkeypatch.delenv("AGRIMATE_DEMO_EXTRACTION", raising=False)
    monkeypatch.delenv("AGRIMATE_READER", raising=False)  # default: the offline reader


def test_profiles():
    r = client.get("/api/soil-plan/profiles")
    assert r.status_code == 200
    ids = {p["id"] for p in r.json()}
    assert len(ids) == 9 and "tn-rice-kharif-noyyal" in ids


def test_demo_page_is_served():
    r = client.get("/soil")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


def test_typed_values_only():
    r = client.post("/api/soil-plan", data={
        "profile_id": "tn-rice-kharif-noyyal", "area": "2", "area_unit": "acre", "lang": "en",
        "values": json.dumps({"nitrogen": 212, "phosphorus": {"value": 18.5}, "potassium": {"value": 236}}),
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "plan" and body["demo"] is False
    assert body["plan"]["area"] == 2 and len(body["plan"]["products"]) == 3


def test_photo_then_answer_without_rereading(monkeypatch):
    calls = []

    async def fake_extract(data, media):
        calls.append(media)
        return SAMPLE_EXTRACTION

    monkeypatch.setenv("AGRIMATE_READER", "cloud")
    monkeypatch.setattr(soil_api, "extract_report", fake_extract)
    first = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}, files={"file": PNG})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "needs_input" and body["questions"][0]["field"] == "potassium"

    second = client.post("/api/soil-plan", data={
        "profile_id": "tn-rice-kharif-noyyal",
        "extraction": json.dumps(body["extraction"]),
        "values": json.dumps({"potassium": {"value": 236, "unit": "kg/ha"}}),
    })
    assert second.status_code == 200 and second.json()["status"] == "plan"
    assert calls == ["image/png"]          # the photo was read once


def test_answer_to_a_p2o5_row_is_read_as_p2o5():
    # The request the soil report page really sends: value and unit, no label.
    card = SAMPLE_EXTRACTION.model_dump()
    card["potassium"] = {"printed_label": "Available Potassium (K)", "value": 236, "unit": "kg/ha", "legible": True}
    card["phosphorus"] = {"printed_label": "Available Phosphorus (P2O5)", "value": None, "unit": "kg/ha", "legible": False}
    form = {"profile_id": "tn-rice-kharif-noyyal", "extraction": json.dumps(card)}
    asked = client.post("/api/soil-plan", data=form).json()
    assert asked["status"] == "needs_input" and "P₂O₅" in asked["questions"][0]["message"]
    r = client.post("/api/soil-plan", data={**form, "values": json.dumps(
        {"phosphorus": {"value": 50, "unit": "kg/ha", "confirmed": False}})}).json()
    assert r["status"] == "plan" and r["values"]["phosphorus"] == 21.8


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-50"])
def test_impossible_numbers_get_a_question_not_a_plan(number):
    values = '{"nitrogen": {"value": %s, "confirmed": true}, "phosphorus": 18.5, "potassium": 236}' % number
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "values": values})
    assert r.status_code == 200 and r.json()["status"] == "needs_input" and r.json()["plan"] is None


@pytest.mark.parametrize("number", [float("nan"), float("inf")])
def test_impossible_number_inside_an_extraction_is_422(number):
    card = SAMPLE_EXTRACTION.model_dump()
    card["nitrogen"]["value"] = number
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "extraction": json.dumps(card)})
    assert r.status_code == 422


def test_reader_unavailable_is_503_not_fake_data(monkeypatch):
    async def down(data, media):
        raise ExtractionUnavailable("The report reader isn't configured.")

    monkeypatch.setenv("AGRIMATE_READER", "cloud")
    monkeypatch.setattr(soil_api, "extract_report", down)
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}, files={"file": PNG})
    assert r.status_code == 503 and "isn't configured" in r.json()["detail"]
    assert r.json()["code"] == "service_unavailable"   # soil_plan.py's own errors get the status default


def test_demo_mode_is_labelled(monkeypatch):
    monkeypatch.setenv("AGRIMATE_DEMO_EXTRACTION", "1")
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}, files={"file": PNG})
    assert r.status_code == 200 and r.json()["demo"] is True
    old = client.post("/api/soil-report", files={"file": PNG})
    assert old.status_code == 200 and old.json()["demo"] is True


def test_nothing_to_work_with_is_422():
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"})
    assert r.status_code == 422


@pytest.mark.parametrize("values", ['{"nitrogen": "lots"}', '{"zinc": 2}', '[1,2]', 'not json'])
def test_bad_values_are_422(values):
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "values": values})
    assert r.status_code == 422


def test_unsupported_file_is_415():
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                    files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 415


def test_bad_area_unit_is_422():
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "area_unit": "bigha",
                                            "values": json.dumps({"nitrogen": 212, "phosphorus": 18, "potassium": 236})})
    assert r.status_code == 422


def test_voice_without_keys_is_503_not_mock_text(monkeypatch):
    from app.services import llm_service, stt_service, tts_service
    for mod in (stt_service, llm_service, tts_service):
        monkeypatch.setattr(mod, "client", None)
    r = client.post("/api/voice", files={"file": ("q.webm", b"\x1a\x45\xdf\xa3 fake", "audio/webm")})
    assert r.status_code == 503
    assert "ANTHROPIC_API_KEY" in r.json()["detail"] and "OPENAI_API_KEY" in r.json()["detail"]
    assert r.json()["code"] == "voice_assistant_not_configured"
    assert r.json()["missing"] == ["ANTHROPIC_API_KEY", "OPENAI_API_KEY"]


def test_voice_rejects_non_audio():
    # ADR-0013: 415 with a stable code (it was a bare 400 before; no page calls this endpoint)
    r = client.post("/api/voice", files={"file": ("q.txt", b"hello", "text/plain")})
    assert r.status_code == 415 and r.json()["code"] == "unsupported_audio_type"


# ------------------------------------------------------------------ offline reader (default)


class _NoOcr:
    name = "none"

    def tokens(self, image):  # pragma: no cover - never reached for invalid input
        raise AssertionError("OCR should not run")

    def describe(self):
        return {}


def test_offline_reader_is_default_and_says_what_it_read(ocr_engine, qa_cards, monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: ocr_engine)
    data, _ = qa_cards["positive"][0]
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                    files={"file": ("card.jpg", data, "image/jpeg")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reader"]["engine"] == "rapidocr" and body["demo"] is False
    assert body["extraction"]["is_soil_test_report"] is True
    assert body["status"] in ("plan", "needs_input")


def test_offline_unreadable_file_is_422(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}, files={"file": PNG})
    assert r.status_code == 422 and "readable image" in r.json()["detail"]


def test_offline_empty_file_is_422(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                    files={"file": ("card.jpg", b"", "image/jpeg")})
    # An empty upload has no filename content; either "nothing to work with" or "not readable", never 500.
    assert r.status_code == 422


def test_offline_oversize_photo_is_413_before_decoding(monkeypatch):
    monkeypatch.setattr(soil_api, "_offline_engine", lambda: _NoOcr())
    big = b"\xff\xd8" + b"0" * (6 * 1024 * 1024)
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"},
                    files={"file": ("card.jpg", big, "image/jpeg")})
    assert r.status_code == 413


def test_cors_allows_named_origin_only():
    pre = {"Access-Control-Request-Method": "POST"}
    ok = client.options("/api/soil-plan", headers={"Origin": "http://localhost:3001", **pre})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3001"
    assert "access-control-allow-credentials" not in ok.headers
    bad = client.options("/api/soil-plan", headers={"Origin": "https://evil.example", **pre})
    assert bad.headers.get("access-control-allow-origin") is None


def test_service_starts_with_voice_keys_set():
    """openai 1.14.0 built its client with httpx's removed `proxies` argument, so with
    OPENAI_API_KEY set the voice modules raised at import and the whole service failed to start."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = {**os.environ, "OPENAI_API_KEY": "sk-test-not-real", "ANTHROPIC_API_KEY": "sk-ant-test-not-real"}
    r = subprocess.run([sys.executable, "-c", "import main"], cwd=Path(__file__).resolve().parents[1],
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]


FORM = {"profile_id": "tn-rice-kharif-noyyal"}
TYPED = {"nitrogen": 212, "phosphorus": 18, "potassium": 236}


@pytest.mark.parametrize("area", ["inf", "nan", "1e308", "-1", "0"])
def test_impossible_field_size_is_refused(area):
    r = client.post("/api/soil-plan", data={**FORM, "area": area, "values": json.dumps(TYPED)})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


@pytest.mark.parametrize("confirmed", ["false", "true", 1, 0, []])
def test_confirmed_must_be_a_real_true_or_false(confirmed):
    # bool("false") is True: an unusual value would have been accepted without the farmer's tick.
    r = client.post("/api/soil-plan", data={**FORM, "values": json.dumps(
        {**TYPED, "nitrogen": {"value": 5, "confirmed": confirmed}})})
    assert r.status_code == 422 and "confirmed" in r.json()["detail"]


@pytest.mark.parametrize("values", ['{"nitrogen": 1' + "0" * 400 + "}", '{"nitrogen": ' + "9" * 5000 + "}", "[" * 100_000,
                                    '{"nitrogen": {"value": null}}', '{"nitrogen": {"value": 5, "unit": 7}}'],
                         ids=["over float", "over int digits", "deep nesting", "null without label", "unit not text"])
def test_hostile_values_json_is_a_422_not_a_500(values):
    r = TestClient(app, raise_server_exceptions=False).post("/api/soil-plan", data={**FORM, "values": values})
    assert r.status_code == 422, r.text


def test_only_empty_boxes_ask_for_values():
    r = client.post("/api/soil-plan", data={**FORM, "values": json.dumps({"phosphorus": {"value": None, "label": "P2O5"}})})
    assert r.status_code == 422 and "type the N, P and K values" in r.json()["detail"]
