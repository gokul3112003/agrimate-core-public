import pytest

from app.soil.models import ExtractedValue
from app.soil.normalize import (K2O_TO_K, KG_ACRE_TO_KG_HA, P2O5_TO_P, canonical_unit, normalize_nutrient,
                                printed_basis, printed_oxide, simple_value)


def ev(value, unit="kg/ha", label=None, legible=True):
    return ExtractedValue(printed_label=label, value=value, unit=unit, legible=legible)


@pytest.mark.parametrize("raw,expected", [
    ("kg/ha", "kg/ha"), ("Kg / Ha", "kg/ha"), ("kg ha-1", "kg/ha"), ("kg ha⁻¹", "kg/ha"),
    ("kg/hectare", "kg/ha"), ("kg P₂O₅/ha", "kg/ha"), ("kg K₂O ha-1", "kg/ha"), ("kg P2O5/ha", "kg/ha"), ("kg K2O ha-1", "kg/ha"),
    ("ppm", "ppm"), ("mg/kg", "ppm"), ("mg kg-1", "ppm"),
    ("kg/acre", "kg/acre"), ("lbs/acre", None), ("%", None),
    ("kg per ha", "kg/ha"), ("kg/ha-1", "kg/ha"), ("kgha", "kg/ha"), ("kg./ha.", "kg/ha"),
    ("mg kg⁻¹", "ppm"), ("mg kg−1", "ppm"), ("mg per kg", "ppm"), ("p.p.m.", "ppm"),       # superscript, minus sign
    ("\u00b5g/g", "ppm"), ("\u03bcg/g", "ppm"), ("ug/g", "ppm"),                            # micro sign, Greek mu
    ("kg/ac", "kg/acre"), ("kg acre-1", "kg/acre"), ("kg per acre", "kg/acre"),
])
def test_canonical_unit(raw, expected):
    assert canonical_unit(raw) == expected


def test_plain_kg_per_ha_passes_through():
    n = normalize_nutrient("nitrogen", ev(212))
    assert n.value == 212.0 and n.reason is None and n.conversion is None


def test_p2o5_label_is_converted_to_elemental_p():
    n = normalize_nutrient("phosphorus", ev(46, label="Available P2O5"))
    assert n.value == pytest.approx(20.1, abs=0.05)
    assert "P2O5 → P" in n.conversion.note


def test_k2o_in_unit_is_converted_to_elemental_k():
    n = normalize_nutrient("potassium", ev(300, unit="kg K2O/ha", label="Available Potassium"))
    assert n.value == pytest.approx(249.0, abs=0.05)


def test_ppm_is_converted_to_kg_per_ha():
    n = normalize_nutrient("phosphorus", ev(8, unit="ppm", label="Available P"))
    assert n.value == pytest.approx(17.9, abs=0.05)
    assert "ppm" in n.conversion.note


def test_kg_per_acre_is_converted():
    assert normalize_nutrient("nitrogen", ev(100, unit="kg/acre")).value == pytest.approx(247.1)


@pytest.mark.parametrize("value,legible,unit,label,reason", [
    (None, True, None, None, "missing"),
    (None, False, "kg/ha", "Available K", "unreadable"),
    (210, True, None, "Available N", "no_unit"),
    (210, True, "lbs/acre", "Available N", "unknown_unit"),
    (21, True, "kg/ha", "Available N", "implausible"),     # a misread decimal point
])
def test_uncertain_values_become_questions(value, legible, unit, label, reason):
    n = normalize_nutrient("nitrogen", ev(value, unit=unit, label=label, legible=legible))
    assert n.value is None and n.reason == reason


def test_absent_field_is_missing():
    assert normalize_nutrient("nitrogen", None).reason == "missing"


def test_farmer_can_confirm_an_unusual_value():
    assert normalize_nutrient("nitrogen", ev(21), confirmed=True).value == 21.0


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0])
def test_a_number_that_cannot_be_an_amount_is_never_accepted(value):
    bad = ExtractedValue.model_construct(printed_label="Available N", value=value, unit="kg/ha", legible=True)
    assert normalize_nutrient("nitrogen", bad, confirmed=True).reason == "unreadable"


def test_a_value_marked_unreadable_is_not_used():
    n = normalize_nutrient("nitrogen", ev(212, legible=False))
    assert n.value is None and n.reason == "unreadable"


@pytest.mark.parametrize("field,label,unit,expected", [
    ("phosphorus", "Available Phosphorus (P2O5)", "kg/ha", "P2O5"),
    ("phosphorus", "Available P205", None, "P2O5"),                 # OCR zero for the letter O
    ("phosphorus", "Available Phosphorus", "kg P2O5/ha", "P2O5"),
    ("phosphorus", "Available Phosphorus (P)", "kg/ha", None),
    ("potassium", "Available K₂O", "kg/ha", "K2O"),
    ("potassium", "Available Potassium (K)", "kg/ha", None),
    ("nitrogen", "Available Nitrogen (N)", "kg/ha", None),
    ("phosphorus", None, None, None),
])
def test_printed_oxide(field, label, unit, expected):
    assert printed_oxide(field, label, unit) == expected


# What the real reader made of "P₂O₅" and "K₂O" printed with small lowered digits (100 drawn cards, 25 Dec 2026).
# Before soil-plan/0.5 most of these were taken for elemental P: 2.3 times too much phosphorus in the soil.
READ_AS = ["P2O5", "P₂O₅", "P₂O5", "P2O₅", "P2O{", "P2O_{", "P2Os", "P2O_)", "P2O", "P₂Os", "P_2O{", "P_2O{}", "P_{2}O_{}", "P_{2O_{5}",
           "P_2O_{5", "P_2O{5", "P_2Os", "P_2O_s", "P2O_{s", "P2O_s}", "P_2}O{", "P_2O5}", "P,O5", "PO5", "PzO5", "P O5", "P2 O5", "p2o5"]


@pytest.mark.parametrize("text", READ_AS)
@pytest.mark.parametrize("label", ["Available {}", "Available Phosphorus ({})", "{}"])
def test_lowered_digits_lost_by_ocr_are_still_the_oxide(text, label):
    assert printed_basis("phosphorus", label.replace("{}", text, 1), "kg/ha") == "P2O5"


@pytest.mark.parametrize("text", ["K2O", "K₂O", "K_2O", "K_{2}O", "K20", "K₂0", "K,O", "KO", "KzO", "K 2 O"])
def test_lowered_digit_of_potash_lost_by_ocr_is_still_the_oxide(text):
    for label in (f"Available {text}", f"Potassium ({text})"):
        assert printed_basis("potassium", label, "kg/ha") == "K2O"


@pytest.mark.parametrize("field,basis,labels", [
    ("phosphorus", "P", ["Available Phosphorus (P)", "Available P", "P", "Phosphorus", "Phosphorous", "Olsen P", "P (Olsen)", "Bray P1",
                         "Phos.", "Available P (0-15 cm)", "P (0.5 M NaHCO3)", "Avail. P (Bray 1)", "Phosphate (P)", "phosphorus"]),
    ("potassium", "K", ["Available Potassium (K)", "Available K", "K", "Potassium", "K (0-20 cm)", "Exchangeable K", "Potash (K)",
                        "Potassium (Kg/ha)", "potassium"]),
    ("nitrogen", "N", ["Available Nitrogen (N)", "N", None]),
])
def test_an_element_is_the_element(field, basis, labels):
    assert {label: printed_basis(field, label, "kg/ha") for label in labels} == dict.fromkeys(labels, basis)


@pytest.mark.parametrize("field,labels", [
    ("phosphorus", ["P2", "P20", "PO", "P0", "P_", "P{", "P₂", "PO4", "P,0", "Phosphorus (P2)", "Phosphorus (2Os)", "Phosphorus (2O5)",
                    "Phosphorus (O5)", "Phosphorus (Os)", "Phosphate", "Available Phosphate", "Phosphoric acid", "", None, "xyz"]),
    ("potassium", ["K2", "K_", "K{", "K₂", "Potassium (K2)", "Potassium (2O)", "Potassium (zO)", "Potash", "Available Potash (Kg/ha)",
                   "", None, "xyz"]),
])
def test_a_half_read_formula_or_a_word_for_both_settles_nothing(field, labels):
    assert {label: printed_basis(field, label, "kg/ha") for label in labels} == dict.fromkeys(labels)
    n = normalize_nutrient(field, ev(28, label=labels[0]), confirmed=True)
    assert (n.value, n.reason) == (None, "no_basis")
    assert normalize_nutrient(field, ev(None, label=labels[0], legible=False)).reason == "unreadable"


@pytest.mark.parametrize("field,unit,basis", [("phosphorus", "kg P₂O₅/ha", "P2O5"), ("phosphorus", "kg P_2O{/ha", "P2O5"), ("potassium", "kg K₂O/ha", "K2O")])
def test_the_unit_can_name_the_oxide_too(field, unit, basis):
    assert printed_basis(field, "Phosphate" if field == "phosphorus" else "Potash", unit) == basis


# ---------------------------------------------------------------- a printed 0 is "not tested", not "none"

@pytest.mark.parametrize("field", ["nitrogen", "phosphorus", "potassium"])
@pytest.mark.parametrize("unit", ["kg/ha", "ppm", None])
@pytest.mark.parametrize("confirmed", [False, True])
def test_a_zero_is_never_a_soil_value_even_when_confirmed(field, unit, confirmed):
    n = normalize_nutrient(field, ev(0, unit=unit), confirmed=confirmed)
    assert (n.value, n.reason) == (None, "not_tested")


def test_an_amount_that_rounds_to_zero_is_not_used_either():
    assert normalize_nutrient("phosphorus", ev(0.04, label="Available P"), confirmed=True).reason == "not_tested"


# ---------------------------------------------------------------- factors, limits and what the farmer is told

def test_factors_follow_from_atomic_masses_and_the_size_of_an_acre():
    p, k, o = 30.974, 39.098, 15.999
    assert P2O5_TO_P == pytest.approx(2 * p / (2 * p + 5 * o), abs=1e-4)
    assert K2O_TO_K == pytest.approx(2 * k / (2 * k + o), abs=1e-4)
    assert KG_ACRE_TO_KG_HA == pytest.approx(10_000 / (43_560 * 0.3048 ** 2), abs=5e-4)


@pytest.mark.parametrize("field,lo,hi", [("nitrogen", 30, 1500), ("phosphorus", 0.5, 300), ("potassium", 15, 2500)])
def test_the_limits_of_a_plausible_value_are_inside(field, lo, hi):
    assert [normalize_nutrient(field, ev(v, label=field)).value for v in (lo, hi)] == [lo, hi]
    for v in (lo - 0.1, hi + 0.1):
        n = normalize_nutrient(field, ev(v, label=field))
        assert (n.value, n.reason, n.params) == (None, "implausible", {"value": f"{v:g}", "unit": "kg/ha"})


def test_an_unknown_unit_is_repeated_to_the_farmer():
    assert normalize_nutrient("nitrogen", ev(210, unit="kg/bigha")).params == {"unit": "kg/bigha"}


@pytest.mark.parametrize("field,label,unit,value,note", [
    ("phosphorus", "Available P2O5", "ppm", 19.6, "ppm × 2.24; P2O5 → P × 0.4364"),
    ("potassium", "Available K2O", "kg/acre", 41.0, "kg/acre × 2.471; K2O → K × 0.8301"),
    ("potassium", "Available K", "kg/acre", 49.4, "kg/acre × 2.471"),
])
def test_every_step_of_a_conversion_is_shown(field, label, unit, value, note):
    n = normalize_nutrient(field, ev(20, unit=unit, label=label))
    assert n.value == value
    assert n.conversion.model_dump() == {"field": field, "printed_value": 20.0, "printed_unit": unit,
                                         "kg_per_ha": value, "note": note}


def test_a_value_that_is_only_shown_is_passed_on_or_left_out():
    assert simple_value(ev(7.6, unit=None)) == 7.6
    assert [simple_value(v) for v in (None, ev(None), ev(7.6, legible=False))] == [None, None, None]
