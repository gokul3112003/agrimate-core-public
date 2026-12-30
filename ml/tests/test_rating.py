"""The rating-class index (app/soil/rating.py): deterministic, bounded, monotone, honest about gaps.

No network and no OCR here. The limits are the published ones listed in docs/adr/0013-keyless-endpoints.md.
"""
import itertools
import json
import random
import re

import pytest

from app.soil import profiles, rating as R

OK = {"nitrogen": 300, "phosphorus": 12, "potassium": 150}


def score(**values):
    return R.score_values(values)["score"]


# ------------------------------------------------------------------ the published limits


@pytest.mark.parametrize("field,value,cls", [
    ("nitrogen", 279.9, "low"), ("nitrogen", 280, "medium"), ("nitrogen", 560, "medium"), ("nitrogen", 560.1, "high"),
    ("phosphorus", 9.9, "low"), ("phosphorus", 10, "medium"), ("phosphorus", 25, "medium"), ("phosphorus", 25.1, "high"),
    ("potassium", 119.9, "low"), ("potassium", 120, "medium"), ("potassium", 280, "medium"), ("potassium", 280.1, "high"),
    ("organic_carbon", 0.49, "low"), ("organic_carbon", 0.5, "medium"), ("organic_carbon", 0.75, "medium"),
    ("organic_carbon", 0.76, "high"),
])
def test_nutrient_classes_follow_the_chart(field, value, cls):
    assert R.classify(field, value)[0] == cls


@pytest.mark.parametrize("value,cls", [(5.9, "acidic"), (6.0, "normal"), (7.6, "normal"), (8.5, "normal"),
                                       (8.6, "tending_alkaline"), (9.0, "tending_alkaline"), (9.1, "alkaline")])
def test_ph_classes_follow_the_tnau_chart(value, cls):
    assert R.classify("ph", value)[0] == cls


@pytest.mark.parametrize("value,cls", [(0.0, "normal"), (0.99, "normal"), (1.0, "critical_for_germination"),
                                       (1.99, "critical_for_germination"), (2.0, "critical_for_sensitive_crops"),
                                       (4.0, "critical_for_sensitive_crops"), (4.1, "injurious")])
def test_ec_classes_follow_the_tnau_chart(value, cls):
    assert R.classify("ec", value)[0] == cls


def test_nitrogen_and_phosphorus_limits_match_the_plan_page_chart():
    """/api/soil-plan shows ratings from profiles.RATING_CHART; N and P must not disagree with the index.
    (Potassium differs on purpose: the plan page's 108 is not in any source we could open, the national
    chart says 120. Reported to the owner of profiles.py, see ADR-0013.)"""
    for field in ("nitrogen", "phosphorus"):
        assert R.NUTRIENT_LIMITS[field] == profiles.RATING_CHART[field]
    assert R.NUTRIENT_LIMITS["potassium"][1] == profiles.RATING_CHART["potassium"][1]


# ------------------------------------------------------------------ properties


def test_all_low_is_zero_and_all_high_is_hundred():
    assert score(nitrogen=1, phosphorus=1, potassium=1) == 0
    assert score(nitrogen=900, phosphorus=90, potassium=900) == 100
    assert score(nitrogen=300, phosphorus=12, potassium=150) == 50


def test_deterministic():
    results = {json.dumps(R.rate_soil_data({**OK, "ph": 7.6, "ec": 0.4, "organic_carbon": 0.6}), sort_keys=True)
               for _ in range(5)}
    assert len(results) == 1


GRIDS = {
    "nitrogen": [0, 30, 100, 279, 280, 281, 400, 559, 560, 561, 900, 1500],
    "phosphorus": [0, 1, 5, 9, 10, 11, 20, 24, 25, 26, 100, 300],
    "potassium": [0, 15, 100, 119, 120, 121, 200, 279, 280, 281, 1000, 2500],
    "organic_carbon": [0, 0.1, 0.49, 0.5, 0.51, 0.7, 0.75, 0.76, 1.5, 5],
}


@pytest.mark.parametrize("field", list(GRIDS))
def test_monotone_non_decreasing_in_each_nutrient(field):
    others = [dict(zip(("nitrogen", "phosphorus", "potassium"), combo))
              for combo in itertools.product((100, 300, 700), (5, 15, 40), (60, 200, 400))]
    for base in others:
        for oc in (None, 0.3, 0.6, 0.9):
            fixed = {**base, **({"organic_carbon": oc} if oc is not None else {})}
            seq = [score(**{**fixed, field: v}) for v in GRIDS[field]]
            assert seq == sorted(seq), (field, base, oc, seq)


def test_monotone_non_increasing_in_ec():
    seq = [score(**OK, ec=v) for v in (0, 0.5, 0.99, 1, 1.5, 2, 3, 4, 4.1, 10, 40)]
    assert seq == sorted(seq, reverse=True)


def test_ph_peaks_in_the_normal_band():
    low, mid, high = score(**OK, ph=5.0), score(**OK, ph=7.0), score(**OK, ph=9.5)
    assert mid > low and mid > high


def test_bounded_for_random_inputs():
    rng = random.Random(20261221)
    for _ in range(2000):
        vals = {"nitrogen": rng.uniform(0, 1500), "phosphorus": rng.uniform(0, 300), "potassium": rng.uniform(0, 2500)}
        for opt, lo, hi in (("organic_carbon", 0, 10), ("ph", 3, 11), ("ec", 0, 40)):
            if rng.random() < 0.5:
                vals[opt] = rng.uniform(lo, hi)
        out = R.score_values(vals)
        assert isinstance(out["score"], int) and 0 <= out["score"] <= 100
        assert out["status"] == R.status_for(out["score"])


def test_status_thirds():
    assert [R.status_for(s) for s in (0, 33, 34, 66, 67, 100)] == ["low", "low", "medium", "medium", "high", "high"]


def test_half_up_rounding_is_integer_exact():
    # one scored parameter at 3/6 points is exactly 50; 2 parameters at 3 and 6 is 75; 3 at 6,6,3 is 83.33 -> 83
    assert R.score_from_points([3]) == 50
    assert R.score_from_points([3, 6]) == 75
    assert R.score_from_points([6, 6, 3]) == 83
    assert R.score_from_points([6, 6, 0, 0, 0, 0, 0]) == 29  # 28.57 -> 29
    with pytest.raises(ValueError):
        R.score_from_points([])


# ------------------------------------------------------------------ the API-shaped report


def test_report_for_a_complete_card():
    rep = R.rate_soil_data({**OK, "ph": 7.6, "ec": 0.42, "organic_carbon": 0.48})
    assert rep["status"] == "medium" and rep["score"] is not None
    assert rep["method"] == R.METHOD and "not a validated" in rep["disclaimer"]
    by = {p["field"]: p for p in rep["parameters"]}
    assert by["nitrogen"]["class"] == "medium" and by["organic_carbon"]["class"] == "low"
    assert by["nitrogen"]["low_below"] == 280 and by["nitrogen"]["high_above"] == 560
    assert any("Organic carbon" in d for d in rep["deficiencies"])
    assert rep["questions"] == [] and rep["not_scored"] == []
    assert {s["url"].split("/")[2] for s in rep["sources"]} == {"epubs.icar.org.in", "agritech.tnau.ac.in"}


def test_optional_parameters_are_not_scored_when_absent():
    rep = R.rate_soil_data(OK)
    assert rep["not_scored"] == ["organic_carbon", "ph", "ec"]
    assert [p["field"] for p in rep["parameters"]] == ["nitrogen", "phosphorus", "potassium"]


@pytest.mark.parametrize("data,field,reason", [
    ({}, "nitrogen", "missing"),
    ({"nitrogen": 300, "phosphorus": 12}, "potassium", "missing"),
    ({**OK, "potassium": None}, "potassium", "missing"),
    ({**OK, "potassium": "lots"}, "potassium", "not_a_number"),
    ({**OK, "potassium": True}, "potassium", "not_a_number"),
    ({**OK, "potassium": float("nan")}, "potassium", "not_a_number"),
    ({**OK, "nitrogen": 21}, "nitrogen", "implausible"),            # a misread 212
    ({**OK, "nitrogen": 5000}, "nitrogen", "implausible"),
    ({**OK, "potassium": {"value": 150, "unit": "furlongs"}}, "potassium", "unknown_unit"),
    ({**OK, "ph": 14.2}, "ph", "implausible"),
    ({**OK, "ph": "acid"}, "ph", "not_a_number"),
    ({**OK, "ec": -1}, "ec", "implausible"),
    ({**OK, "ec": {"value": 1, "unit": "bags"}}, "ec", "unknown_unit"),
    ({**OK, "organic_carbon": 55}, "organic_carbon", "implausible"),
])
def test_missing_or_implausible_is_a_question_not_a_guess(data, field, reason):
    rep = R.rate_soil_data(data)
    assert rep["status"] == "needs_input" and rep["score"] is None
    assert (field, reason) in {(q["field"], q["reason"]) for q in rep["questions"]}
    assert rep["parameters"] == [] and rep["recommendations"] == []


def test_a_confirmed_unusual_value_is_accepted():
    rep = R.rate_soil_data({**OK, "nitrogen": {"value": 21, "confirmed": True}})
    assert rep["status"] != "needs_input" and rep["parameters"][0]["class"] == "low"


def test_units_are_converted_like_the_plan_does():
    # 5 ppm P = 11.2 kg/ha (medium); 48 ppm K = 107.5 kg/ha (low); P2O5 label converts to elemental P
    rep = R.rate_soil_data({"nitrogen": 300, "phosphorus": {"value": 5, "unit": "ppm"},
                            "potassium": {"value": 48, "unit": "ppm"}})
    by = {p["field"]: p for p in rep["parameters"]}
    assert by["phosphorus"]["value"] == 11.2 and by["phosphorus"]["class"] == "medium"
    assert by["potassium"]["class"] == "low"
    assert len(rep["conversions"]) == 2
    ec = R.rate_soil_data({**OK, "ec": {"value": 420, "unit": "µS/cm"}})
    assert [p for p in ec["parameters"] if p["field"] == "ec"][0]["value"] == 0.42
    oc = R.rate_soil_data({**OK, "organic_carbon": {"value": 6, "unit": "g/kg"}})
    assert [p for p in oc["parameters"] if p["field"] == "organic_carbon"][0]["value"] == 0.6


def test_aliases_and_unknown_and_conflicting_keys():
    rep = R.rate_soil_data({"N": 300, "P": "12", "K": 150, "pH": 7.1, "zinc": 0.4})
    assert rep["status"] != "needs_input" and rep["ignored_fields"] == ["zinc"]
    dup = R.rate_soil_data({"N": 300, "nitrogen": 310, "P": 12, "K": 150})
    assert dup["status"] == "needs_input" and dup["questions"][0]["reason"] == "conflicting_fields"


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
def test_nutrient_questions_follow_the_language(lang):
    rep = R.rate_soil_data({}, lang)
    assert len(rep["questions"]) == 3 and all(q["message"] for q in rep["questions"])
    if lang != "en":
        assert not re.search(r"[A-Za-z]{6,} is needed", rep["questions"][0]["message"])


# ------------------------------------------------------------------ never a dose, never a bag count


DOSE_WORDS = re.compile(r"\b(bags?|kg|kilo\w*|dose[sd]?|quintals?|urea|dap|mop|potash|apply|spread|per acre|per hectare)\b|\d",
                        re.I)


def test_recommendations_carry_no_numbers_doses_or_products():
    seen = set()
    cases = [dict(zip(("nitrogen", "phosphorus", "potassium"), c))
             for c in itertools.product((100, 400, 700), (5, 15, 40), (60, 200, 400))]
    for base in cases:
        for extra in ({}, {"ph": 5.0}, {"ph": 9.5}, {"ec": 3.0}, {"organic_carbon": 0.3}, {"ph": 7, "ec": 0.2, "organic_carbon": 0.9}):
            for text in R.rate_soil_data({**base, **extra})["recommendations"]:
                seen.add(text)
                assert not DOSE_WORDS.search(text), text
    assert len(seen) >= 3
    assert all("soil plan" in t or "agriculture officer" in t for t in seen)


def test_deficiencies_state_soil_values_not_amounts_to_apply():
    rep = R.rate_soil_data({"nitrogen": 100, "phosphorus": 5, "potassium": 50, "ph": 5.2, "ec": 2.5})
    assert len(rep["deficiencies"]) == 5
    for text in rep["deficiencies"]:
        assert not re.search(r"\b(bags?|apply|dose[sd]?|add)\b", text, re.I), text


@pytest.mark.parametrize("field", ["nitrogen", "phosphorus", "potassium", "organic_carbon", "ph"])
@pytest.mark.parametrize("raw", [0, {"value": 0, "confirmed": True}])
def test_a_zero_is_not_tested_and_never_rated_low(field, raw):
    rep = R.rate_soil_data({**OK, field: raw})
    assert rep["status"] == "needs_input" and rep["score"] is None
    assert (field, "not_tested") in {(q["field"], q["reason"]) for q in rep["questions"]}


def test_an_ec_of_zero_is_a_rounded_reading():
    assert R.rate_soil_data({**OK, "ec": 0.0})["status"] != "needs_input"
