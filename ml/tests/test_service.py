import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.soil import dose as D
from app.soil.models import ExtractedValue, SoilReportExtraction
from app.soil.profiles import PROFILES
from app.soil.sample import SAMPLE_EXTRACTION
from app.soil.service import ENGINE_VERSION, build_plan

NOYYAL = "tn-rice-kharif-noyyal"


def full_report(**changes) -> SoilReportExtraction:
    base = SAMPLE_EXTRACTION.model_copy(deep=True)
    base.potassium = ExtractedValue(printed_label="Available Potassium (K)", value=236, unit="kg/ha", legible=True)
    for k, v in changes.items():
        setattr(base, k, v)
    return base


def plan(**kw):
    args = dict(extraction=full_report(), overrides={}, profile_id=NOYYAL, target_q_ha=None,
                area=1.0, area_unit="acre", lang="en")
    args.update(kw)
    return build_plan(**args)


def test_complete_report_produces_a_plan():
    r = plan()
    assert r.status == "plan" and not r.questions
    p = r.plan
    assert p.target_q_ha == 60 and p.area_ha == round(0.404686, 4)
    expected = D.compute_doses(PROFILES[NOYYAL], 60, 212, 18.5, 236).doses
    assert [d.kg_per_ha for d in p.doses] == [d.kg_per_ha for d in expected]
    assert [l.product for l in p.products] == ["dap", "urea", "mop"]
    assert p.summary.startswith("Fertilizer for 1 acre of rice (kharif), yield target 60 q/ha")
    assert len(p.lines) == 3 and p.lines[1].startswith("Urea: ")
    assert p.ratings == {"nitrogen": "Low", "phosphorus": "Medium", "potassium": "Medium"}
    assert p.source_page == 32


def test_unreadable_value_asks_instead_of_guessing():
    r = plan(extraction=SAMPLE_EXTRACTION)
    assert r.status == "needs_input" and r.plan is None
    assert [(q.field, q.reason) for q in r.questions] == [("potassium", "unreadable")]
    assert "Potassium (K) can't be read clearly" in r.questions[0].message
    assert r.values.nitrogen == 212 and r.values.phosphorus == 18.5 and r.values.potassium is None


def test_typed_value_answers_the_question():
    r = plan(extraction=SAMPLE_EXTRACTION, overrides={"potassium": {"value": 236, "unit": "kg/ha"}})
    assert r.status == "plan"
    assert r.audit["typed_fields"] == ["potassium"]


def test_target_above_tested_target_is_refused():
    r = plan(target_q_ha=75)
    assert r.status == "needs_input"
    assert r.questions[0].reason == "target_too_high" and "60" in r.questions[0].message


def test_lower_target_is_allowed():
    r = plan(target_q_ha=50)
    assert r.status == "plan" and r.plan.target_q_ha == 50


def test_unknown_profile():
    r = plan(profile_id="tn-wheat-kharif")
    assert r.status == "needs_input" and r.questions[0].reason == "unknown_profile"


def test_not_a_soil_report_is_rejected():
    r = plan(extraction=full_report(is_soil_test_report=False))
    assert r.status == "rejected" and r.questions[0].reason == "not_a_report"


def test_not_a_report_but_all_values_typed_still_works():
    typed = {f: {"value": v} for f, v in (("nitrogen", 212), ("phosphorus", 18.5), ("potassium", 236))}
    r = plan(extraction=full_report(is_soil_test_report=False), overrides=typed)
    assert r.status == "plan"


def test_typed_values_without_any_report():
    typed = {"nitrogen": 212, "phosphorus": 18.5, "potassium": 236}
    r = plan(extraction=None, overrides={k: {"value": v} for k, v in typed.items()})
    assert r.status == "plan" and r.values.ph is None


def test_typed_only_missing_value_asks_plainly():
    r = plan(extraction=None, overrides={"nitrogen": {"value": 212}, "phosphorus": {"value": 18.5}})
    assert r.status == "needs_input"
    assert r.questions[0].message.startswith("Potassium (K) is needed for the calculation")


def test_tamil_output():
    r = plan(lang="ta")
    assert "நெல்" in r.plan.summary and "யூரியா" in r.plan.lines[1]
    q = plan(extraction=SAMPLE_EXTRACTION, lang="ta").questions[0]
    assert "சாம்பல்சத்து" in q.message


def test_hindi_output():
    r = plan(lang="hi")
    assert "धान" in r.plan.summary and "यूरिया" in r.plan.lines[1]


def test_unknown_language_falls_back_to_english():
    assert plan(lang="fr").plan.summary.startswith("Fertilizer for")


def test_cents_area():
    r = plan(area=50, area_unit="cent")
    assert r.plan.area_ha == round(50 * 0.00404686, 4)


def test_conversions_are_reported():
    report = full_report(phosphorus=ExtractedValue(printed_label="Available P2O5", value=42,
                                                   unit="kg/ha", legible=True))
    r = plan(extraction=report)
    assert r.status == "plan"
    assert r.conversions[0].field == "phosphorus" and r.values.phosphorus == round(42 * 0.4364, 1)


def test_audit_is_reproducible_fingerprint():
    a, b = plan(), plan()
    assert a.audit["inputs_sha256"] == b.audit["inputs_sha256"]
    c = plan(overrides={"potassium": {"value": 240}})
    assert c.audit["inputs_sha256"] != a.audit["inputs_sha256"]


def test_plan_lines_use_singular_for_exactly_one_bag():
    # Regression: the English line read "about 1 bags". 0.86 acre makes DAP round to 1.0 bag.
    r = plan(area=0.86)
    assert any(p.bags == 1 for p in r.plan.products)
    for prod, line in zip(r.plan.products, r.plan.lines):
        if prod.bags == 1:
            assert "about 1 bag of" in line, line
        else:
            assert f"about {prod.bags:g} bags of" in line, line
    assert not any("about 1 bags" in line for line in r.plan.lines)


# ---------------------------------------------------------------- P2O5 / K2O answers

def printed(label, value=None, unit="kg/ha"):
    return ExtractedValue(printed_label=label, value=value, unit=unit, legible=value is not None)


@pytest.mark.parametrize("field,label,unit,number,wrong", [
    ("phosphorus", "Available Phosphorus (P2O5)", "kg/ha", 50, 50.0),
    ("potassium", "Available Potassium (K2O)", "kg/ha", 300, 300.0),
    ("phosphorus", "Available Phosphorus", "kg P2O5/ha", 50, 50.0),   # the oxide is in the unit column
])
def test_typed_answer_uses_the_basis_printed_on_the_card(field, label, unit, number, wrong):
    # The farmer copies the number from a row the reader could not read. The page sends no label. The plan
    # must be the one the card gives when the row is readable, not one that takes P2O5 for elemental P.
    clean = plan(extraction=full_report(**{field: printed(label, number, unit)}))
    card = full_report(**{field: printed(label, None, unit)})
    asked = plan(extraction=card)
    assert asked.status == "needs_input" and asked.questions[0].field == field

    answered = plan(extraction=card, overrides={field: {"value": number, "unit": "kg/ha", "label": None}})
    assert clean.status == answered.status == "plan"
    assert getattr(answered.values, field) == getattr(clean.values, field) != wrong
    assert [d.kg_per_ha for d in answered.plan.doses] == [d.kg_per_ha for d in clean.plan.doses]
    assert [(p.product, p.bags) for p in answered.plan.products] == [(p.product, p.bags) for p in clean.plan.products]
    assert answered.conversions[0].field == field       # the conversion is shown, not hidden


def test_a_label_sent_with_the_answer_wins_over_the_card():
    card = full_report(phosphorus=printed("Available Phosphorus (P2O5)"))
    r = plan(extraction=card, overrides={"phosphorus": {"value": 21.8, "label": "P"}})
    assert r.values.phosphorus == 21.8


def test_elemental_card_keeps_a_typed_answer_as_typed():
    card = full_report(phosphorus=printed("Available Phosphorus (P)"))
    assert plan(extraction=card, overrides={"phosphorus": {"value": 21.8}}).values.phosphorus == 21.8


def test_basis_is_not_taken_from_something_that_is_not_a_soil_report():
    other = full_report(is_soil_test_report=False, phosphorus=printed("P2O5 in fertilizer"))
    typed = {f: {"value": v} for f, v in (("nitrogen", 212), ("phosphorus", 18.5), ("potassium", 236))}
    assert plan(extraction=other, overrides=typed).values.phosphorus == 18.5


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
@pytest.mark.parametrize("field,label,formula,element", [
    ("phosphorus", "Available Phosphorus (P2O5)", "(P₂O₅)", "(P)"),
    ("potassium", "Available Potassium (K2O)", "(K₂O)", "(K)"),
])
def test_question_names_the_basis_the_answer_will_be_read_in(lang, field, label, formula, element):
    asked = plan(extraction=full_report(**{field: printed(label)}), lang=lang).questions[0].message
    assert formula in asked and element not in asked
    element_card = full_report(**{field: printed(label.split(" (")[0])})
    plain = plan(extraction=element_card, lang=lang).questions[0].message
    assert element in plain and formula not in plain


# ---------------------------------------------------------------- numbers that can't be an amount

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -50.0])
def test_impossible_typed_numbers_are_asked_again_even_when_confirmed(bad):
    r = plan(overrides={"nitrogen": {"value": bad, "confirmed": True}})
    assert r.status == "needs_input" and r.plan is None
    assert [(q.field, q.reason) for q in r.questions] == [("nitrogen", "missing")]
    assert "Please type the value from your report" in r.questions[0].message
    assert r.values.nitrogen is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_impossible_yield_target_is_refused(bad):
    r = plan(target_q_ha=bad)
    assert r.status == "needs_input" and r.questions[0].reason in ("bad_target", "target_too_high")


def test_value_marked_unreadable_is_not_used():
    # A reader that says "can't read this with certainty" and still sends a number has not read it.
    r = plan(extraction=full_report(nitrogen=ExtractedValue(printed_label="Available Nitrogen (N)", value=185,
                                                            unit="kg/ha", legible=False)))
    assert r.status == "needs_input" and r.questions[0].reason == "unreadable"


# ---------------------------------------------------------------- the unit of a typed answer
# ppm and kg/acre numbers are 2.24 and 2.47 times smaller than kg/ha. An answer read in the wrong unit
# made the plan buy 93 kg DAP instead of 58 for the same field.

UNITS = [("ppm", 2.24), ("mg/kg", 2.24), ("kg/acre", 2.471), ("kg/ha", 1.0)]
SOIL = {"nitrogen": ("Available Nitrogen (N)", 212.0), "phosphorus": ("Available Phosphorus (P)", 18.5),
        "potassium": ("Available Potassium (K)", 236.0)}


def card_in(unit, factor, refused=None):
    return full_report(**{f: printed(label, None if f == refused else round(v / factor, 2), unit)
                          for f, (label, v) in SOIL.items()})


@pytest.mark.parametrize("unit,factor", UNITS)
@pytest.mark.parametrize("field", list(SOIL))
def test_question_carries_the_unit_of_the_row_and_an_answer_in_it_gives_the_plan_of_the_readable_card(field, unit, factor):
    clean = plan(extraction=card_in(unit, factor))
    card = card_in(unit, factor, refused=field)
    q = plan(extraction=card).questions[0]
    assert q.unit == ("ppm" if factor == 2.24 else unit)
    number = round(SOIL[field][1] / factor, 2)
    for answer in ({"value": number, "unit": q.unit}, {"value": number}):       # the page's answer, and an API caller's
        r = plan(extraction=card, overrides={field: answer})
        assert r.status == "plan"
        assert [(p.product, p.kg) for p in r.plan.products] == [(p.product, p.kg) for p in clean.plan.products]


def test_unit_named_in_the_answer_wins_over_the_card():
    r = plan(extraction=card_in("ppm", 2.24, refused="potassium"), overrides={"potassium": {"value": 236, "unit": "kg/ha"}})
    assert r.values.potassium == 236


@pytest.mark.parametrize("unit", [None, "kg/bigha"])
def test_unit_the_card_does_not_settle_is_asked_and_never_assumed(unit):
    card = full_report(potassium=printed("Available Potassium (K)", None, unit))
    assert plan(extraction=card).questions[0].unit is None
    r = plan(extraction=card, overrides={"potassium": {"value": 95.5}})
    assert r.status == "needs_input"
    q = r.questions[0]
    assert (q.field, q.reason, q.unit, q.value) == ("potassium", "no_unit", None, 95.5)


def test_without_a_card_typed_values_stay_kg_per_ha():
    r = plan(extraction=None, overrides={"nitrogen": {"value": 212}, "phosphorus": {"value": 18.5}})
    assert r.values.nitrogen == 212
    assert [(q.field, q.reason, q.unit) for q in r.questions] == [("potassium", "missing", "kg/ha")]


def test_unusual_value_is_asked_with_its_number_and_unit():
    r = plan(extraction=full_report(nitrogen=printed("Available Nitrogen (N)", 900, "ppm")))
    q = r.questions[0]
    assert (q.reason, q.value, q.unit) == ("implausible", 900, "ppm")
    typed = plan(overrides={"nitrogen": {"value": 900, "unit": "ppm"}}).questions[0]    # card says kg/ha, the answer ppm
    assert (typed.reason, typed.value, typed.unit) == ("implausible", 900, "ppm")


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
@pytest.mark.parametrize("field,oxide,formula", [("phosphorus", "P2O5", "(P₂O₅)"), ("potassium", "K2O", "(K₂O)")])
def test_empty_box_of_the_typed_form_says_how_the_card_prints_the_row(lang, field, oxide, formula):
    typed = {f: {"value": v} for f, v in (("nitrogen", 212), ("phosphorus", 18.5), ("potassium", 236)) if f != field}
    r = plan(extraction=None, lang=lang, overrides={**typed, field: {"value": None, "label": oxide}})
    q = r.questions[0]
    assert (q.field, q.reason) == (field, "missing") and formula in q.message
    assert field not in r.audit["typed_fields"]


def test_empty_boxes_do_not_count_as_typed_values_for_a_photo_that_is_no_report():
    other = full_report(is_soil_test_report=False)
    r = plan(extraction=other, overrides={f: {"value": None, "label": "x"} for f in SOIL})
    assert r.status == "rejected"


@pytest.mark.parametrize("lang,acre", [("en", "kg/acre"), ("ta", "ஏக்கர"), ("hi", "एकड़")])
def test_question_about_the_unit_names_all_three(lang, acre):
    r = plan(lang=lang, extraction=full_report(nitrogen=printed("Available Nitrogen (N)", 212, None)))
    assert r.questions[0].reason == "no_unit" and acre in r.questions[0].message and "ppm" in r.questions[0].message


# ---------------------------------------------------------------- P or P2O5: asked when the card's words do not settle it

OPEN = [("phosphorus", "Available Phosphate", "P / P₂O₅", {"P": 28.0, "P2O5": 12.2}),
        ("phosphorus", "Available Phosphorus (P2)", "P / P₂O₅", {"P": 28.0, "P2O5": 12.2}),
        ("potassium", "Available Potash", "K / K₂O", {"K": 28.0, "K2O": 23.2})]


@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
@pytest.mark.parametrize("field,label,both,meant", OPEN)
def test_a_number_that_can_be_the_element_or_the_oxide_gives_no_plan(lang, field, label, both, meant):
    card = full_report(**{field: printed(label, 28)})
    r = plan(extraction=card, lang=lang)
    assert (r.status, r.plan) == ("needs_input", None)
    q, = r.questions
    assert (q.field, q.reason, q.basis, q.unit, q.value) == (field, "no_basis", None, "kg/ha", 28)
    assert both in q.message and "{" not in q.message
    # the number alone, confirmed or not, says nothing new
    again = plan(extraction=card, overrides={field: {"value": 28, "unit": "kg/ha", "confirmed": True}})
    assert [(q.reason, q.basis, q.value) for q in again.questions] == [("no_basis", None, 28)]
    # with the basis chosen, it is the value the card prints
    got = {b: getattr(plan(extraction=card, overrides={field: {"value": 28, "unit": "kg/ha", "label": b}}).values, field) for b in meant}
    assert got == meant


def test_a_basis_that_is_no_basis_is_asked_again():
    r = plan(overrides={"phosphorus": {"value": 28, "unit": "kg/ha", "label": "Phosphate"}})
    assert [(q.field, q.reason, q.basis) for q in r.questions] == [("phosphorus", "no_basis", None)]


def test_a_row_that_is_not_on_the_card_is_asked_with_its_basis_open():
    """The farmer reads the number from the card, and only the card says whether it is P2O5."""
    card = full_report(phosphorus=ExtractedValue(printed_label=None, value=None, unit=None, legible=True))
    q, = plan(extraction=card).questions
    assert (q.reason, q.basis) == ("missing", None) and "P / P₂O₅" in q.message
    q, = plan(extraction=card, overrides={"phosphorus": {"value": 28, "unit": "kg/ha"}}).questions
    assert (q.reason, q.basis) == ("no_basis", None)
    assert plan(extraction=card, overrides={"phosphorus": {"value": 28, "unit": "kg/ha", "label": "P2O5"}}).values.phosphorus == 12.2


@pytest.mark.parametrize("field,label,basis", [
    ("nitrogen", "Available Nitrogen (N)", "N"), ("phosphorus", "Available P", "P"), ("phosphorus", "Available P₂O5", "P2O5"),
    ("potassium", "Available Potassium (K)", "K"), ("potassium", "Potassium (K_2O)", "K2O")])
def test_the_question_carries_the_basis_of_the_row(field, label, basis):
    q, = plan(extraction=full_report(**{field: printed(label)})).questions
    assert (q.reason, q.basis) == ("unreadable", basis)
    sent_back = plan(extraction=full_report(**{field: printed(label)}), overrides={field: {"value": 200, "unit": "kg/ha", "label": q.basis}})
    assert getattr(sent_back.values, field) == {"P2O5": 87.3, "K2O": 166.0}.get(basis, 200)


def test_without_a_card_the_basis_is_the_one_of_the_form():
    r = plan(extraction=None, overrides={"phosphorus": {"value": None, "label": "P2O5"}, "potassium": {"value": 200}})
    assert {q.field: q.basis for q in r.questions} == {"nitrogen": "N", "phosphorus": "P2O5"} and r.values.potassium == 200
    assert {q.field: q.basis for q in plan(extraction=None, overrides={"nitrogen": {"value": 212}}).questions} == {"phosphorus": "P", "potassium": "K"}


def test_an_empty_box_does_not_change_the_basis_of_a_row_on_the_card():
    """The number asked about is the card's, so its label is too."""
    card = full_report(phosphorus=printed("Available P2O5", 900), potassium=printed("Available Potash", 200))
    r = plan(extraction=card, overrides={"phosphorus": {"value": None, "label": "P"}, "potassium": {"value": None, "label": "K"}})
    assert [(q.reason, q.basis, q.value) for q in r.questions] == [("implausible", "P2O5", 900), ("no_basis", None, 200)]


def test_a_question_that_is_no_soil_value_has_no_basis():
    assert [q.basis for q in plan(target_q_ha=70).questions] == [None]


# ---------------------------------------------------------------- a card that prints 0 for a test nobody did

@pytest.mark.parametrize("lang", ["en", "ta", "hi"])
def test_a_card_with_zero_nitrogen_gets_a_question_and_no_plan(lang):
    """1 nitrogen value in 8 on the national records is exactly 0. Used as a soil value it asked for 263 kg N/ha."""
    r = plan(extraction=full_report(nitrogen=printed("Available Nitrogen (N)", 0.0, "kg/ha")), lang=lang)
    assert (r.status, r.plan) == ("needs_input", None)
    assert [(q.field, q.reason, q.value) for q in r.questions] == [("nitrogen", "not_tested", None)]
    assert r.values.nitrogen is None


@pytest.mark.parametrize("typed", [{"value": 0}, {"value": 0, "confirmed": True}, {"value": 0.0, "unit": "ppm", "confirmed": True}])
def test_typing_the_zero_from_the_card_does_not_give_a_dose(typed):
    r = plan(overrides={"nitrogen": typed})
    assert (r.status, r.plan) == ("needs_input", None) and r.questions[0].reason == "not_tested"
    assert "did not test it" in r.questions[0].message


# ---------------------------------------------------------------- what the plan says, checked against a hand calculation
# Page 32, target 60 q/ha, soil N 201, P 20, K 201 needs 158.9 : 60.6 : 68.0 kg/ha (worked out in test_dose.py).

BY_HAND = {"nitrogen": {"value": 201}, "phosphorus": {"value": 20}, "potassium": {"value": 201}}


@pytest.mark.parametrize("area,unit,lines", [
    (1, "ha", ["DAP: 131.7 kg (about 2.6 bags of 50 kg)", "Urea: 293.9 kg (about 6.5 bags of 45 kg)",
               "Potash (MOP): 113.3 kg (about 2.3 bags of 50 kg)"]),
    (2, "ha", ["DAP: 263.5 kg (about 5.3 bags of 50 kg)", "Urea: 587.8 kg (about 13.1 bags of 45 kg)",
               "Potash (MOP): 226.7 kg (about 4.5 bags of 50 kg)"]),
    (1, "acre", ["DAP: 53.3 kg (about 1.1 bags of 50 kg)", "Urea: 118.9 kg (about 2.6 bags of 45 kg)",
                 "Potash (MOP): 45.9 kg (about 0.9 bags of 50 kg)"]),
    (100, "cent", ["DAP: 53.3 kg (about 1.1 bags of 50 kg)", "Urea: 118.9 kg (about 2.6 bags of 45 kg)",
                   "Potash (MOP): 45.9 kg (about 0.9 bags of 50 kg)"]),
])
def test_the_lines_a_farmer_buys_by(area, unit, lines):
    p = plan(extraction=None, overrides=BY_HAND, area=area, area_unit=unit).plan
    assert p.lines == lines and p.warnings == []
    assert p.source.startswith("ICAR-IISS") and p.source_url.startswith("https://iiss.res.in/")


def one_warning(lang, overrides, **kw):
    r = plan(extraction=None, lang=lang, overrides={**BY_HAND, **overrides}, **kw)
    assert r.status == "plan" and len(r.plan.warnings) == 1, r.plan.warnings
    return r.plan.warnings[0]


@pytest.mark.parametrize("lang,start", [("en", "Nitrogen (N) 300.5 kg/ha is outside the range"),
                                        ("ta", "தழைச்சத்து (N) 300.5"), ("hi", "नाइट्रोजन (N) 300.5")])
def test_a_plan_for_an_unusual_soil_says_which_value_and_which_range(lang, start):
    text = one_warning(lang, {"nitrogen": {"value": 300.5}})
    assert text.startswith(start) and "180–280" in text and "{" not in text


@pytest.mark.parametrize("lang,start", [("en", "Phosphorus is set to the minimum of 19 kg"),
                                        ("ta", "மணிச்சத்து"), ("hi", "फॉस्फोरस")])
def test_a_plan_on_the_phosphorus_minimum_says_so(lang, start):
    text = one_warning(lang, {"phosphorus": {"value": 36}})
    assert text.startswith(start) and "19" in text and "{" not in text


@pytest.mark.parametrize("lang,start", [("en", "The N dose is below half the blanket recommendation (150 kg/ha)"),
                                        ("ta", "N அளவு"), ("hi", "N की मात्रा")])
def test_a_plan_far_below_the_usual_dose_says_so(lang, start):
    # Adanur, 40 q/ha: 2.80 x 40 - 0.29 x 201 = 53.7 kg N, against a blanket dose of 150.
    r = plan(extraction=None, lang=lang, overrides=BY_HAND, profile_id="tn-rice-kharif-adanur", target_q_ha=40)
    assert r.plan.warnings[0].startswith(start) and "150" in r.plan.warnings[0]


@pytest.mark.parametrize("lang,start", [("en", "DAP already supplies all the nitrogen needed"),
                                        ("ta", "தேவையான தழைச்சத்து"), ("hi", "डीएपी से ही")])
def test_a_plan_without_urea_says_why(lang, start):
    r = plan(extraction=None, lang=lang, profile_id="tn-rice-kharif-adanur",
             overrides={**BY_HAND, "nitrogen": {"value": 650}})
    assert r.plan.products[1].kg == 0 and r.plan.warnings[-1].startswith(start)


# ---------------------------------------------------------------- questions: the right row, and words that fit

@pytest.mark.parametrize("target,reason", [(0, "bad_target"), (-5, "bad_target"), (0.5, None), (60, None), (60.1, "target_too_high")])
def test_only_a_target_between_zero_and_the_tested_one_gives_a_plan(target, reason):
    r = plan(target_q_ha=target)
    assert [(q.field, q.reason) for q in r.questions] == ([("target", reason)] if reason else [])
    assert (r.status, r.plan is None) == (("needs_input", True) if reason else ("plan", False))


def test_a_question_that_is_not_about_a_soil_value_names_its_field():
    assert plan(profile_id="tn-wheat-kharif").questions[0].field == "profile"
    assert plan(extraction=full_report(is_soil_test_report=False)).questions[0].field == "report"


def test_one_typed_value_does_not_make_a_plan_of_a_photo_that_is_no_report():
    r = plan(extraction=full_report(is_soil_test_report=False), overrides={"nitrogen": {"value": 212}})
    assert (r.status, r.questions[0].reason) == ("rejected", "not_a_report")


def test_an_unusual_value_is_used_once_the_farmer_confirms_it():
    asked = plan(overrides={"nitrogen": {"value": 21}})
    assert [(q.field, q.reason) for q in asked.questions] == [("nitrogen", "implausible")]
    assert plan(overrides={"nitrogen": {"value": 21, "confirmed": False}}).status == "needs_input"
    r = plan(overrides={"nitrogen": {"value": 21, "confirmed": True}})
    assert (r.status, r.values.nitrogen) == ("plan", 21)


def test_a_row_that_is_not_on_the_card_is_called_that_and_without_a_card_it_is_just_asked_for():
    absent = full_report(potassium=printed(None, None, None).model_copy(update={"legible": True}))
    on_card = plan(extraction=absent).questions[0].message
    without = plan(extraction=None, overrides={f: BY_HAND[f] for f in ("nitrogen", "phosphorus")}).questions[0].message
    assert "on the report" in on_card and "on the report" not in without


def test_a_typed_value_that_looks_wrong_is_repeated_and_not_asked_for_as_if_it_were_missing():
    q = plan(extraction=None, overrides={**BY_HAND, "nitrogen": {"value": 5}}).questions[0]
    assert q.reason == "implausible" and "5 kg/ha" in q.message


@pytest.mark.parametrize("number", [-0.5, -50])
def test_a_negative_number_is_asked_for_again(number):
    q = plan(overrides={"nitrogen": {"value": number}}).questions[0]
    assert q.reason == "missing" and "Please type the value from your report" in q.message


@pytest.mark.parametrize("typed", [{"value": 9000, "label": "P2O5"}, {"value": 9000, "unit": "kg P2O5/ha"}])
def test_a_question_about_a_typed_oxide_value_names_the_oxide(typed):
    q = plan(overrides={"phosphorus": typed}).questions[0]      # the card's own row says P
    assert q.reason == "implausible" and "(P₂O₅)" in q.message


def test_a_label_typed_with_the_answer_also_names_the_question():
    card = full_report(phosphorus=printed("Available Phosphorus (P2O5)"))
    q = plan(extraction=card, overrides={"phosphorus": {"value": 9000, "label": "P"}}).questions[0]
    assert "(P)" in q.message and "P₂O₅" not in q.message


# ---------------------------------------------------------------- beside the plan

def test_ph_ec_and_organic_carbon_are_passed_on_from_the_card():
    v = plan().values
    assert (v.ph, v.ec, v.organic_carbon) == (7.6, 0.42, 0.48)
    v = plan(extraction=full_report(ph=printed("pH", None, None))).values
    assert (v.ph, v.ec) == (None, 0.42)


def test_a_plan_is_a_demo_only_when_it_is_built_as_one_and_english_is_the_default():
    args = dict(extraction=full_report(), overrides={}, profile_id=NOYYAL, target_q_ha=None, area=1, area_unit="acre")
    assert build_plan(**args).demo is False and build_plan(**args, demo=True).demo is True
    assert build_plan(**args).plan.summary.startswith("Fertilizer for")


def test_the_audit_block_says_which_rules_which_inputs_and_when():
    before = datetime.now(timezone.utc) - timedelta(seconds=1)
    r = plan(extraction=full_report(phosphorus=printed("Available P2O5", 42)), overrides={"potassium": {"value": 240}},
             target_q_ha=50)
    audit = dict(r.audit)
    assert before <= datetime.fromisoformat(audit.pop("computed_at")) <= datetime.now(timezone.utc)
    assert re.fullmatch(r"[0-9a-f]{64}", audit.pop("inputs_sha256"))
    assert audit == {"engine": ENGINE_VERSION, "profile_id": NOYYAL, "target_q_ha": 50, "typed_fields": ["potassium"],
                     "values_kg_ha": {"nitrogen": 212, "phosphorus": 18.3, "potassium": 240, "ph": 7.6, "ec": 0.42,
                                      "organic_carbon": 0.48}}


def test_the_fingerprint_follows_the_card_and_not_the_order_of_the_answers():
    def mark(**kw):
        return plan(**kw).audit["inputs_sha256"]
    typed = {"nitrogen": {"value": 201}, "potassium": {"value": 240}}
    assert mark(overrides=typed) == mark(overrides=dict(reversed(typed.items())))
    assert mark() != mark(extraction=full_report(nitrogen=printed("Available Nitrogen (N)", 213)))


def test_the_fingerprint_can_be_worked_out_again_from_the_stored_reading_and_answers():
    card, typed = full_report(), {"potassium": {"value": 240}}
    kept = json.dumps({"extraction": card.model_dump(), "overrides": typed}, sort_keys=True)
    assert plan(extraction=card, overrides=typed).audit["inputs_sha256"] == hashlib.sha256(kept.encode()).hexdigest()


def test_the_version_of_the_rules_is_described_in_the_decision_record():
    adr = Path(__file__).resolve().parents[2] / "docs" / "adr" / "0004-dose-engine-rules.md"
    assert re.fullmatch(r"soil-plan/\d+\.\d+", ENGINE_VERSION) and f"`{ENGINE_VERSION}`" in adr.read_text(encoding="utf-8")
