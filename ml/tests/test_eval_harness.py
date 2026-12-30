"""The eval must count a value read from a field the card marks unreadable as a silent error.

Before TEST_REPORT #17 the scorer only compared digits, so a smudged value that OCR read through
correctly counted as a correct read, and the CI gate could not see the reader breaking its rule.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from app.eval import harness
from app.soil.models import ExtractedValue, SoilReportExtraction


def _field(label, value, unit, legible=True):
    return {"label": label, "value": value, "value_text": str(value), "unit": unit, "legible": legible,
            "rating": None, "kg_ha": None}


def _dataset(tmp_path, p_legible):
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "c0.jpg").write_bytes(b"not read: read_card is replaced")
    label = {"id": "c0", "image": "images/c0.jpg", "is_soil_test_report": True, "fields": {
        "nitrogen": _field("Nitrogen (N)", 240.0, "kg/ha"),
        "phosphorus": _field("Phosphorus (P)", 40.8, "kg/ha", legible=p_legible),
        "potassium": _field("Potassium (K)", 263.0, "kg/ha"),
    }}
    (tmp_path / "labels.jsonl").write_text(json.dumps(label) + "\n")
    return tmp_path


def _reads_every_printed_digit(monkeypatch):
    """A reader that returns every printed value, smudged or not (the pre-#17 reader on such a card)."""
    def ev(label, value):
        return ExtractedValue(printed_label=label, value=value, unit="kg/ha", legible=True)

    blank = ExtractedValue(printed_label=None, value=None, unit=None, legible=True)
    ex = SoilReportExtraction(is_soil_test_report=True, issuer=None, sample_date=None,
                              nitrogen=ev("Nitrogen (N)", 240.0), phosphorus=ev("Phosphorus (P)", 40.8),
                              potassium=ev("Potassium (K)", 263.0), ph=blank, ec=blank, organic_carbon=blank)
    monkeypatch.setattr(harness, "read_card",
                        lambda data, engine=None, tau=None: SimpleNamespace(extraction=ex, fields={}, tau=0.8,
                                                                             timings_ms={"ocr": 1.0}))
    monkeypatch.setattr(harness, "get_engine",
                        lambda name: SimpleNamespace(name="fake", describe=lambda: {}))


def test_reading_a_smudged_value_is_a_silent_error_even_when_the_digits_match(tmp_path, monkeypatch):
    _reads_every_printed_digit(monkeypatch)
    m = harness.evaluate(_dataset(tmp_path, p_legible=False))["metrics"]["dose_fields"]
    assert m["silent_error_rate"]["k"] == 1
    assert m["unreadable_on_card"] == {"fields": 1, "read_anyway": 1}


def test_the_same_read_on_a_clean_card_is_correct(tmp_path, monkeypatch):
    _reads_every_printed_digit(monkeypatch)
    m = harness.evaluate(_dataset(tmp_path, p_legible=True))["metrics"]["dose_fields"]
    assert m["silent_error_rate"]["k"] == 0
    assert m["unreadable_on_card"] == {"fields": 0, "read_anyway": 0}


def test_a_plan_built_on_a_smudged_value_is_a_wrong_plan_not_coverage(tmp_path, monkeypatch):
    # The card has no valid plan (P is unreadable), so a plan from the read is a silent plan error.
    # Before #17 this case made plan coverage k > n and the eval crashed.
    _reads_every_printed_digit(monkeypatch)
    m = harness.evaluate(_dataset(tmp_path, p_legible=False))["metrics"]
    assert m["plan_level_silent_error"]["k"] == m["plan_level_silent_error"]["n"] == 1
    assert m["plan_coverage"]["k"] == m["plan_coverage"]["n"] == 0


def test_a_printed_zero_read_as_zero_is_read_right_and_any_other_zero_is_wrong():
    # 1 nitrogen value in 8 on the national cards is a printed 0 ("not tested"). It has no usable amount, and the
    # scorer compared usable amounts, so it called 14 right readings wrong (24 Dec).
    label = "Available Nitrogen (N)"

    def right(read, printed, unit="kg/ha", legible=True):
        ev = ExtractedValue(printed_label=label, value=read, unit=unit, legible=True)
        return harness._correct("nitrogen", ev, {"label": label, "value": printed, "unit": "kg/ha", "legible": legible})

    assert right(0.0, 0.0)
    assert not right(0.0, 212.0) and not right(212.0, 0.0)      # a lost or an invented number
    assert not right(0.0, 0.0, unit="ppm")                       # not the unit on the card
    assert not right(0.0, 0.0, legible=False)                    # read through a smudge
