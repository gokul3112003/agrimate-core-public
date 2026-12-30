"""The recorded demo's pass/fail logic (scripts/demo/soil_demo.py), without a browser or a stack."""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "demo"))

import soil_demo as sd  # noqa: E402

LABELS = json.loads((ROOT / "ml" / "samples" / "labels.json").read_text())


def _ex(values):
    return {f: {"printed_label": f, "value": v, "unit": "kg/ha", "legible": v is not None} for f, v in values.items()}


def _plan():
    return {"products": [{"name": "Urea", "kg": 10, "bags": 0.2}], "source": "TNAU", "source_url": "https://x",
            "source_page": 32}


def good_run():
    clean = sd.printed(LABELS[sd.CLEAN])
    stain = sd.printed(LABELS[sd.STAIN])
    reader = {"engine": "rapidocr", "timings_ms": {"total": 2500.0}}
    return {
        "clean": {"status": "plan", "plan": _plan(), "questions": [], "demo": False, "extraction": _ex(clean),
                  "reader": reader},
        "stain": {"status": "needs_input", "plan": None, "demo": False, "extraction": _ex(stain), "reader": reader,
                  "questions": [{"field": "potassium", "reason": "unreadable", "message": "..."}]},
        "stain_answer": {"status": "plan", "plan": _plan(), "questions": [], "demo": False},
        "receipt": {"status": "rejected", "plan": None, "demo": False, "reader": reader,
                    "questions": [{"field": "document", "reason": "not_report", "message": "..."}]},
        "answer_value": "217",
    }


def failed(res):
    return [c["name"] for c in sd.summarize(res, LABELS)["checks"] if not c["ok"]]


def test_samples_are_what_the_story_needs():
    assert all(LABELS[sd.CLEAN]["fields"][f]["legible"] for f in sd.DOSE)
    assert [f for f in sd.DOSE if not LABELS[sd.STAIN]["fields"][f]["legible"]] == ["potassium"]
    assert LABELS[sd.RECEIPT]["is_soil_test_report"] is False


def test_good_run_passes_every_check():
    s = sd.summarize(good_run(), LABELS)
    assert failed(good_run()) == []
    assert s["numbers"]["reader_total_ms"]["clean"] == 2500.0


def test_a_wrong_value_on_the_clean_card_fails():
    r = good_run()
    r["clean"]["extraction"]["nitrogen"]["value"] += 1
    assert failed(r) == ["clean card: N, P, K read exactly as printed"]


def test_guessing_the_stained_value_fails():
    r = good_run()
    r["stain"]["extraction"]["potassium"]["value"] = 217.0
    r["stain"]["status"], r["stain"]["questions"], r["stain"]["plan"] = "plan", [], _plan()
    assert set(failed(r)) == {"stained card: asks for potassium only, gives no doses",
                              "stained card: N and P read exactly as printed, K left empty"}


def test_asking_for_more_than_the_stain_fails():
    r = good_run()
    r["stain"]["questions"].append({"field": "nitrogen", "reason": "unreadable", "message": "..."})
    assert failed(r) == ["stained card: asks for potassium only, gives no doses"]


def test_a_plan_for_the_receipt_or_demo_fixtures_fail():
    r = good_run()
    r["receipt"] = {**r["receipt"], "status": "plan", "plan": _plan()}
    assert failed(r) == ["receipt: refused, no plan"]
    r = good_run()
    r["clean"]["demo"] = True
    assert failed(r) == ["values come from the photo, not demo fixtures"]


def test_a_plan_without_its_source_fails_and_missing_responses_fail_cleanly():
    r = good_run()
    r["stain_answer"]["plan"] = {**_plan(), "source_url": ""}
    assert failed(r) == ["every plan names its source and page"]
    r = copy.deepcopy(good_run())
    del r["receipt"], r["stain_answer"]
    assert "receipt: refused, no plan" in failed(r) and "stained card: plan after the farmer types K" in failed(r)


def test_gate_allows_only_the_three_local_services():
    gate = sd.allowed_pattern("http://localhost:3001", "http://localhost:3000", "http://localhost:8000")
    assert gate.match("http://localhost:3001/soil-report")
    assert gate.match("http://127.0.0.1:8000/api/soil-plan")
    assert not gate.match("http://localhost:9000/")
    assert not gate.match("https://fonts.googleapis.com/css2")
    assert not gate.match("http://localhost.evil.example:3001/")


def test_launch_options_follow_the_environment():
    assert sd.launch_options({}) == {}
    assert sd.launch_options({"E2E_CHROME": "/usr/bin/google-chrome"}) == {"executable_path": "/usr/bin/google-chrome"}
    assert sd.launch_options({"E2E_NO_SANDBOX": "1"}) == {"args": ["--no-sandbox"]}
    both = sd.launch_options({"E2E_CHROME": "/c", "E2E_NO_SANDBOX": "1"})
    assert both == {"executable_path": "/c", "args": ["--no-sandbox"]}
