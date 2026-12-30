"""Parser unit tests on hand-built OCR tokens: no image, no OCR engine.

Each test builds the token boxes a results table would produce and checks
what the parser reads, and above all what it refuses to read.
"""
import math

import pytest

from app.reader.parse import DEFAULT_TAU, level_tokens, parse_tokens, residual_skew
from app.reader.tokens import Token
from app.soil.normalize import normalize_nutrient

COLS = {"sno": 60, "parameter": 300, "value": 760, "unit": 940, "rating": 1150}
ROW_H = 40


def cell(text, col, row, conf=0.99, dx=0.0):
    """One OCR word centred in column `col` on table row `row` (row 0 = header)."""
    cx = (COLS[col] if isinstance(col, str) else col) + dx
    w = max(len(text) * 14, 14)
    cy = 200 + row * ROW_H
    return Token(text, cx - w / 2, cy - 14, cx + w / 2, cy + 14, conf)


def header(unit_word="Unit"):
    return [cell("S.No.", "sno", 0), cell("Parameter", "parameter", 0), cell("Value", "value", 0),
            cell(unit_word, "unit", 0), cell("Rating", "rating", 0)]


def row(i, label, value, unit=None, rating=None, conf=0.99):
    toks = [cell(str(i), "sno", i)]
    words = label.split()
    start = COLS["parameter"] - 60
    for j, w in enumerate(words):
        toks.append(cell(w, start + j * 110, i))
    if value is not None:
        toks.append(cell(value, "value", i, conf=conf))
    if unit:
        toks.append(cell(unit, "unit", i))
    if rating:
        toks.append(cell(rating, "rating", i))
    return toks


def card(*rows, title=True, unit_word="Unit"):
    toks = [Token("SOIL", 300, 40, 380, 70, 0.99), Token("HEALTH", 390, 40, 500, 70, 0.99),
            Token("CARD", 510, 40, 590, 70, 0.99)] if title else []
    toks += header(unit_word)
    for r in rows:
        toks += r
    return toks


GOOD = [
    row(1, "Soil pH", "6.8", "-", "Neutral"),
    row(2, "EC", "0.42", "dS/m", "Normal"),
    row(3, "Organic Carbon (OC)", "0.61", "%", "Medium"),
    row(4, "Available Nitrogen (N)", "212", "kg/ha", "Low"),
    row(5, "Available Phosphorus (P)", "18.5", "kg/ha", "Medium"),
    row(6, "Available Potassium (K)", "236", "kg/ha", "Medium"),
]


def fields(res):
    return {f: getattr(res.extraction, f) for f in ("ph", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium")}


def test_reads_a_clean_table():
    res = parse_tokens(card(*GOOD))
    f = fields(res)
    assert res.header_found and res.extraction.is_soil_test_report
    assert res.extraction.issuer == "Soil Health Card"
    assert (f["ph"].value, f["ph"].unit) == (6.8, None)
    assert (f["ec"].value, f["ec"].unit) == (0.42, "dS/m")
    assert (f["organic_carbon"].value, f["organic_carbon"].unit) == (0.61, "%")
    assert (f["nitrogen"].value, f["nitrogen"].unit) == (212, "kg/ha")
    assert (f["phosphorus"].value, f["potassium"].value) == (18.5, 236)
    assert all(n.state == "value" for n in res.notes.values())


def test_never_reads_the_serial_number_as_a_value():
    res = parse_tokens(card(row(4, "Available Nitrogen (N)", None, "kg/ha", "Low"), *GOOD[:3]))
    assert res.extraction.nitrogen.value is None
    assert res.notes["nitrogen"].reason == "low_confidence"  # label found, no value


@pytest.mark.parametrize("label", ["Available Phosphorus (P2O5)", "Phosphorus (P205)", "P2 O5"])
def test_keeps_the_oxide_basis_even_when_ocr_reads_O_as_zero(label):
    res = parse_tokens(card(*GOOD[:4], row(5, label, "79.5", "kg/ha", "High"), GOOD[5]))
    ev = res.extraction.phosphorus
    assert ev.value == 79.5
    n = normalize_nutrient("phosphorus", ev)
    assert n.value == pytest.approx(79.5 * 0.4364, abs=0.1)  # P2O5 -> P applied
    assert n.conversion is not None and "P2O5" in n.conversion.note


def test_k2o_with_a_zero():
    res = parse_tokens(card(*GOOD[:5], row(6, "Potassium (K20)", "427", "kg/ha", "High")))
    n = normalize_nutrient("potassium", res.extraction.potassium)
    assert n.value == pytest.approx(427 * 0.8301, abs=0.1)


def test_a_misread_unit_header_does_not_lose_the_units():
    res = parse_tokens(card(*GOOD, unit_word="Uunit"))
    assert res.extraction.nitrogen.unit == "kg/ha"
    assert res.extraction.ec.unit == "dS/m"


def test_units_are_taken_even_with_no_unit_column_in_the_header():
    toks = [t for t in card(*GOOD) if t.text != "Unit"]
    res = parse_tokens(toks)
    assert res.extraction.potassium.unit == "kg/ha"


def test_value_with_the_unit_stuck_to_it():
    res = parse_tokens(card(*GOOD[:3], row(4, "Nitrogen (N)", "413kg/ha", None, "Medium"), *GOOD[4:]))
    assert (res.extraction.nitrogen.value, res.extraction.nitrogen.unit) == (413, "kg/ha")


# ---------------------------------------------------------------- refusals


def refused(res, f):
    return res.notes[f].state == "flagged" and getattr(res.extraction, f).value is None


def test_refuses_low_ocr_confidence_and_keeps_the_candidate_for_the_question():
    res = parse_tokens(card(*GOOD[:3], row(4, "Available Nitrogen (N)", "212", "kg/ha", "Low", conf=0.61), *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "low_confidence"
    assert res.notes["nitrogen"].candidate == 212 and res.notes["nitrogen"].confidence == 0.61


def test_tau_is_a_threshold():
    toks = card(*GOOD[:3], row(4, "Available Nitrogen (N)", "212", "kg/ha", "Low", conf=0.85), *GOOD[4:])
    assert parse_tokens(toks, tau=0.80).extraction.nitrogen.value == 212
    assert parse_tokens(toks, tau=0.90).extraction.nitrogen.value is None
    assert DEFAULT_TAU == 0.80


@pytest.mark.parametrize("bad", ["18,5", "1.8.5", "18o", "l85"])
def test_refuses_a_malformed_number(bad):
    res = parse_tokens(card(*GOOD[:4], row(5, "Available Phosphorus (P)", bad, "kg/ha", "Medium"), GOOD[5]))
    assert refused(res, "phosphorus")
    assert res.notes["phosphorus"].reason == "invalid_input"


def test_refuses_two_numbers_in_the_value_column():
    r = row(4, "Available Nitrogen (N)", "212", "kg/ha", "Low") + [cell("221", "value", 4, dx=60)]
    res = parse_tokens(card(*GOOD[:3], r, *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "competing_values"


def test_refuses_a_parameter_printed_on_two_rows():
    res = parse_tokens(card(*GOOD, row(7, "Nitrogen (N)", "300", "kg/ha", "Medium")))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "competing_values"


@pytest.mark.parametrize("unit", [None, "-"])
def test_refuses_a_dose_nutrient_with_no_unit(unit):
    res = parse_tokens(card(*GOOD[:3], row(4, "Available Nitrogen (N)", "212", unit, "Low"), *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "unit_unresolved"


def test_refuses_an_unknown_unit():
    res = parse_tokens(card(*GOOD[:5], row(6, "Available Potassium (K)", "236", "kg", "Medium")))
    assert refused(res, "potassium")
    assert res.notes["potassium"].reason == "unit_unresolved"


def test_refuses_when_the_printed_rating_disagrees_with_the_value():
    # P printed "Medium" but read as 185 kg/ha: a dropped decimal point (18.5).
    res = parse_tokens(card(*GOOD[:4], row(5, "Available Phosphorus (P)", "185", "kg/ha", "Medium"), GOOD[5]))
    assert refused(res, "phosphorus")
    assert res.notes["phosphorus"].reason == "out_of_range"


def test_refuses_an_implausible_dose_value_even_without_a_rating():
    res = parse_tokens(card(*GOOD[:3], row(4, "Available Nitrogen (N)", "21200", "kg/ha"), *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "out_of_range"


@pytest.mark.parametrize("f,label,value,unit", [
    ("ph", "Soil pH", "68", "-"),                     # dropped decimal point
    ("ec", "EC", "660", "dS/m"),
    ("organic_carbon", "Organic Carbon (OC)", "61", "%"),
])
def test_refuses_impossible_display_values(f, label, value, unit):
    i = ["ph", "ec", "organic_carbon"].index(f)
    rows = list(GOOD)
    rows[i] = row(i + 1, label, value, unit)
    res = parse_tokens(card(*rows))
    assert refused(res, f)
    assert res.notes[f].reason == "out_of_range"


def test_refuses_a_display_value_with_the_wrong_unit():
    rows = list(GOOD)
    rows[1] = row(2, "EC", "0.42", "%", "Normal")      # % belongs to OC: a row mix-up
    res = parse_tokens(card(*rows))
    assert refused(res, "ec")
    assert res.notes["ec"].reason == "unit_unresolved"


def test_absent_fields_are_absent_not_guessed():
    res = parse_tokens(card(*GOOD[3:]))
    for f in ("ph", "ec", "organic_carbon"):
        assert res.notes[f].state == "absent"
        assert getattr(res.extraction, f).value is None


def test_stops_at_the_recommendation_section():
    rec = [cell("Fertilizer", "parameter", 8), cell("Recommendation", 450, 8)]
    later = row(9, "Nitrogen (N)", "120", "kg/ha")
    res = parse_tokens(card(*GOOD, rec, later))
    assert res.extraction.nitrogen.value == 212  # not refused as "two rows", not 120


def test_not_a_soil_report():
    toks = [Token(w, 100 + i * 120, 100, 200 + i * 120, 130, 0.99) for i, w in enumerate(
        "ELECTRICITY BILL Units consumed 212 Amount 1450".split())]
    res = parse_tokens(toks)
    assert res.extraction.is_soil_test_report is False


def test_reads_issuer_and_sample_date():
    toks = card(*GOOD) + [Token("Date:", 100, 120, 160, 150, 0.99), Token("18/02/2026", 170, 120, 300, 150, 0.99)]
    assert parse_tokens(toks).extraction.sample_date == "18/02/2026"


# ---------------------------------------------------------------- tilted rows


def shear(tokens, deg):
    ta = math.tan(math.radians(deg))
    return [Token(t.text, t.x0, t.y0 + ta * t.cx, t.x1, t.y1 + ta * t.cx, t.conf) for t in tokens]


@pytest.mark.parametrize("deg", [-3.0, -2.0, 1.5, 3.0])
def test_re_levels_rows_tilted_by_a_few_degrees(deg):
    toks = shear(card(*GOOD), deg)
    # Without re-levelling, 3 degrees across ~1100 px is ~58 px: more than a row.
    assert residual_skew(toks) == pytest.approx(deg, abs=0.3)
    res = parse_tokens(toks)
    assert res.extraction.nitrogen.value == 212 and res.extraction.potassium.value == 236
    assert res.extraction.ec.unit == "dS/m"
    assert res.residual_skew_deg == pytest.approx(deg, abs=0.3)


def test_a_level_table_stays_level():
    assert residual_skew(card(*GOOD)) == 0.0
    toks = card(*GOOD)
    assert level_tokens(toks, 0.0) is toks


def test_few_tokens_are_not_re_levelled():
    assert residual_skew(card(*GOOD)[:5]) == 0.0


def test_oxide_label_spilling_under_value_header_is_kept():
    """Found end to end (seed 3000002): a long label put "(P2O5)" nearer the Value header than the
    Parameter header, the parser dropped it, and 47.5 kg/ha P2O5 was taken as 47.5 kg/ha P (2.3x)."""
    r = [cell("5", "sno", 5), cell("Available", 225, 5), cell("Phosphorus", 392, 5), cell("(P2O5)", 620, 5),
         cell("47.5", "value", 5), cell("kg/ha", "unit", 5), cell("Medium", "rating", 5)]
    res = parse_tokens(card(*GOOD[:4], r, GOOD[5]))
    p = res.extraction.phosphorus
    assert p.value == 47.5 and "P2O5" in (p.printed_label or "").upper().replace(" ", "")
    assert abs(normalize_nutrient("phosphorus", p, confirmed=True).value - 20.7) < 0.1


def test_number_under_value_header_is_still_not_label():
    """The fix above must not let a value-column number leak into the label."""
    res = parse_tokens(card(*GOOD))
    assert "18.5" not in (res.extraction.phosphorus.printed_label or "")


# CI eval, seed 3, card test-3-0056: OCR split "Parameter" into "Param" + "eter" and
# "Recommendation" into "Recom" + "mendation". The label column was lost, so "Available K"
# had no label, the stop rule missed the heading, and "Potassium 27 kg/acre" from the
# recommendation line was read as the soil K value (printed 263 kg/ha): a silent error.

def _split_header():
    return [cell("S.No.", "sno", 0), cell("Param", COLS["parameter"] - 35, 0), cell("eter", COLS["parameter"] + 35, 0),
            cell("Value", "value", 0), cell("Unit", "unit", 0), cell("Rating", "rating", 0)]


def test_a_header_word_split_by_ocr_still_finds_the_label_column():
    toks = [Token("SOIL", 300, 40, 380, 70, 0.99)] + _split_header()
    for r in GOOD[:5] + [row(6, "Available K", "263", "kg/ha", "Medium")]:
        toks += r
    res = parse_tokens(toks)
    assert res.extraction.potassium.value == 263
    assert res.extraction.phosphorus.value == 18.5


def test_stops_at_a_recommendation_heading_split_by_ocr():
    rec = [cell("Fertilizer", "parameter", 8), cell("Recom", 450, 8), cell("mendation", 560, 8)]
    later = row(9, "Nitrogen (N)", "120", "kg/ha")
    res = parse_tokens(card(*GOOD, rec, later))
    assert res.extraction.nitrogen.value == 212


def test_a_line_naming_several_nutrients_is_not_a_table_row():
    # "Nitrogen" and "Phosphorus" fall in the S.No. column and "Potassium" under the value header,
    # so the label alone would be "Potassium" and 27 would be taken as the soil K value.
    line = [cell("Nitrogen", 40, 8), cell("57", 105, 8), cell("Phosphorus", 160, 8), cell("22", 240, 8),
            cell("Potassium", 650, 8), cell("27", "value", 8), cell("kg/acre", "unit", 8)]
    res = parse_tokens(card(*GOOD[:5], line))
    assert res.extraction.potassium.value is None
    assert res.extraction.nitrogen.value == 212


@pytest.mark.parametrize("inline,column", [
    ("212kg/ha", "kg/acre"), ("212ppm", "kg/ha"), ("212kg/ac", "ppm"),
    ("212kg", "kg/ha"),
])
def test_conflicting_or_incomplete_inline_unit_requires_review(inline, column):
    res = parse_tokens(card(*GOOD[:3], row(4, "Nitrogen (N)", inline, column), *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "unit_unresolved"
    assert res.extraction.nitrogen.unit is None
    assert "nitrogen" not in res.boxes
    assert res.extraction.potassium.value == 236


@pytest.mark.parametrize("inline,column", [("212kg/ha", "kg/ha"), ("92kg/ac", "kg/acre")])
def test_matching_inline_and_column_units_are_accepted(inline, column):
    res = parse_tokens(card(*GOOD[:3], row(4, "Nitrogen (N)", inline, column), *GOOD[4:]))
    assert res.notes["nitrogen"].state == "value"


@pytest.mark.parametrize("first,second", [("Low", "High"), ("High", "Low")])
def test_conflicting_ratings_in_either_order(first, second):
    tokens = row(4, "Nitrogen (N)", "212", "kg/ha", first)
    tokens.append(cell(second, "rating", 4, dx=60))
    res = parse_tokens(card(*GOOD[:3], tokens, *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "competing_values"
    assert res.notes["nitrogen"].printed_rating is None


@pytest.mark.parametrize("word", ["Nitrogen", "(N)", "kg/ha"])
def test_weak_nutrient_context_requires_review(word):
    from dataclasses import replace
    tokens = row(4, "Nitrogen (N)", "212", "kg/ha", "Low")
    tokens = [replace(t, conf=0.35) if t.text == word else t for t in tokens]
    res = parse_tokens(card(*GOOD[:3], tokens, *GOOD[4:]))
    assert refused(res, "nitrogen")
    assert res.notes["nitrogen"].reason == "low_confidence"
    assert res.notes["nitrogen"].confidence == 0.35
    assert res.notes["nitrogen"].candidate is None
    assert "nitrogen" not in res.boxes


def test_context_threshold_is_inclusive_and_weakest_confidence_is_reported():
    tokens = row(4, "Nitrogen (N)", "212") + [cell("kg/ha", "unit", 4, conf=DEFAULT_TAU)]
    res = parse_tokens(card(*GOOD[:3], tokens, *GOOD[4:]))
    assert res.extraction.nitrogen.value == 212
    assert res.notes["nitrogen"].confidence == DEFAULT_TAU


# The unit of a refused row starts the answer box of the page, so it must be certain or absent.

def test_refused_number_keeps_a_unit_that_was_read_well():
    res = parse_tokens(card(*GOOD[:3], row(4, "Nitrogen (N)", None, "ppm"), *GOOD[4:]))
    assert refused(res, "nitrogen") and res.extraction.nitrogen.unit == "ppm"


@pytest.mark.parametrize("value", [None, "2l2"])
def test_refused_number_drops_a_weakly_read_unit(value):
    tokens = row(4, "Nitrogen (N)", value) + [cell("kg/ha", "unit", 4, conf=0.4)]
    res = parse_tokens(card(*GOOD[:3], tokens, *GOOD[4:]))
    assert refused(res, "nitrogen") and res.extraction.nitrogen.unit is None


@pytest.mark.parametrize("second,kept", [("kg/ha", "kg/ha"), ("ppm", None), (None, None)])
def test_parameter_printed_twice_keeps_the_unit_only_when_both_rows_agree(second, kept):
    res = parse_tokens(card(*GOOD, row(7, "Nitrogen (N)", "95", second)))
    assert refused(res, "nitrogen") and res.notes["nitrogen"].reason == "competing_values"
    assert res.extraction.nitrogen.unit == kept


# So does its label: it says whether the number is P or P2O5 (K or K2O), and 2.3 lies between them.

def with_p(*rows):
    return parse_tokens(card(*GOOD[:4], *rows, GOOD[5]))


@pytest.mark.parametrize("label", ["Available P_2O{", "Available P,O5", "PO5", "P₂O₅", "P2Os", "Phosphorus (P2O_{5})"])
def test_an_oxide_with_lowered_digits_is_found_and_read_as_the_oxide(label):
    res = with_p(row(5, label, "42.3", "kg/ha", "Medium"))
    assert res.extraction.phosphorus.value == 42.3 and res.extraction.phosphorus.printed_label == label
    assert normalize_nutrient("phosphorus", res.extraction.phosphorus).value == 18.5


@pytest.mark.parametrize("label", ["Available KO", "K_2O", "Potassium (K,O)"])
def test_an_oxide_of_potassium_with_a_lowered_digit_too(label):
    res = parse_tokens(card(*GOOD[:5], row(6, label, "284", "kg/ha", "Medium")))
    assert res.extraction.potassium.value == 284 and normalize_nutrient("potassium", res.extraction.potassium).value == 235.7


@pytest.mark.parametrize("label", ["Available P2", "Phosphorus (2Os)", "Available Phosphate", "Phosphorus (P{)"])
def test_a_formula_read_by_half_is_refused_with_its_number(label):
    res = with_p(row(5, label, "42.3", "kg/ha"))
    note = res.notes["phosphorus"]
    assert refused(res, "phosphorus") and (note.reason, note.candidate) == ("unit_unresolved", 42.3)
    assert label in note.detail and "P or P2O5" in note.detail
    assert res.extraction.phosphorus.unit == "kg/ha"


@pytest.mark.parametrize("value", [None, "18.5", "1l8"])
def test_a_weakly_read_label_does_not_start_the_answer_box(value):
    """"(P)" at low confidence may be a P₂O₅ whose small digits were lost."""
    from dataclasses import replace
    tokens = [replace(t, conf=0.4) if t.text == "(P)" else t for t in row(5, "Phosphorus (P)", value, "kg/ha")]
    res = with_p(tokens)
    assert refused(res, "phosphorus") and res.extraction.phosphorus.printed_label is None
    assert res.notes["phosphorus"].source_text == "Phosphorus (P)"


@pytest.mark.parametrize("second,kept", [("Phosphorus (P)", True), ("Available P2O5", False), ("Phosphate", False)])
def test_phosphorus_printed_twice_keeps_its_label_only_when_both_rows_mean_the_same(second, kept):
    res = with_p(GOOD[4], row(7, second, "42.3", "kg/ha"))
    assert refused(res, "phosphorus") and res.notes["phosphorus"].reason == "competing_values"
    assert res.extraction.phosphorus.printed_label == ("Available Phosphorus (P)" if kept else None)
    assert res.extraction.phosphorus.unit == "kg/ha"


# --------------------------------------------------------------- the layout of the national Soil Health Card
#
# Redrawn from the one filled government card we could find in an open-access paper (docs/evidence/REAL_CARD_SEARCH.md),
# with made-up values. What it does that our own drawings did not: a "General Recommendations" band above the results,
# "Test / Value" on two lines, "Sr.No." and "Parameter" read as one word, a "Normal Level" column full of numbers and
# units, values printed against the unit column, and fertiliser rows with an "N" in their names below.


def word(text, x0, cy, conf=0.99, ch=20):
    return Token(text, x0, cy - 18, x0 + ch * len(text), cy + 18, conf)


def national_row(i, label, value, unit, rating, normal):
    y = 420 + i * 64
    toks = [word(str(i), 60, y)]
    x = 140
    for w in label.split():
        toks.append(word(w, x, y))
        x += 20 * len(w) + 20
    if value is not None:
        text = f"{value}{unit}"  # OCR reads the two cells as one word
        toks.append(word(text, 790 - 20 * len(value), y))
    x = 1040
    for w in rating.split():
        toks.append(word(w, x, y))
        x += 20 * len(w) + 20
    x = 1290
    for w in normal.split():
        toks.append(word(w, x, y))
        x += 20 * len(w) + 14
    return toks


NATIONAL_ROWS = [
    ("pH", "6.90", "", "Neutral", "7, Neutral"),
    ("EC", "0.23", "dS/m", "Normal", "0 - 1 dS/m"),
    ("Organic Carbon (OC)", "0.48", "%", "Low", "0.51 - 0.75%"),
    ("Available Nitrogen (N)", "219.52", "kg/ha", "Low", "280 - 560"),
    ("Available Phosphorus (P)", "20.80", "kg/ha", "Medium", "10-25 kg/ha"),
    ("Available Potassium (K)", "232.96", "kg/ha", "Medium", "145 - 337"),
    ("Available Sulphur (S)", "13.59", "ppm", "Sufficient", "> 10 ppm"),
    ("Available Zinc (Zn)", "0.72", "ppm", "Sufficient", "> 0.6 ppm"),
]


def national_card(rows=NATIONAL_ROWS, *, two_line_header=True, merged_number=True, results=True):
    toks = [word("General", 570, 60), word("Recommendations", 730, 60), word("1", 40, 120), word("Lime", 130, 120),
            word("/", 220, 120), word("Gypsum", 250, 120), word("Soil", 650, 190), word("Test", 750, 190),
            word("Results", 850, 190), word("Soil", 20, 290), word("Type:", 120, 290), word("Acidic", 240, 290)]
    if results:
        toks += [word("Sr.No.Parameter", 14, 350)] if merged_number else [word("Sr.No.", 14, 350),
                                                                          word("Parameter", 140, 350)]
        toks += ([word("Test", 652, 350), word("Value", 652, 396)] if two_line_header
                 else [word("Test", 600, 350), word("Value", 700, 350)])
        toks += [word("Unit", 871, 350), word("Rating", 1097, 350), word("Normal", 1310, 350), word("Level", 1450, 350)]
        for i, r in enumerate(rows, start=1):
            toks += national_row(i, *r)
    y = 420 + (len(rows) + 2) * 64
    toks += [word("Fertilizer", 300, y), word("Combination-1", 520, y), word("(kg/ha)", 800, y)]
    for j, (name, qty) in enumerate((("Urea (46% N) (While free flowing)", "111"), ("Single Superphosphate", "144"),
                                     ("Muriate of Potash (K2O)", "67")), start=1):
        x = 140
        for w in name.split():
            toks.append(word(w, x, y + 64 * j, ch=12))
            x += 12 * len(w) + 12
        toks += [word(qty, 700, y + 64 * j), word("kg/ha", 871, y + 64 * j)]
    return toks


@pytest.mark.parametrize("two_line_header", [True, False])
@pytest.mark.parametrize("merged_number", [True, False])
def test_reads_the_national_card_layout(two_line_header, merged_number):
    res = parse_tokens(national_card(two_line_header=two_line_header, merged_number=merged_number))
    f = fields(res)
    assert res.header_found and res.extraction.is_soil_test_report
    assert {k: (v.value, v.unit) for k, v in f.items()} == {
        "ph": (6.9, None), "ec": (0.23, "dS/m"), "organic_carbon": (0.48, "%"), "nitrogen": (219.52, "kg/ha"),
        "phosphorus": (20.8, "kg/ha"), "potassium": (232.96, "kg/ha")}


def test_the_normal_level_column_is_never_a_value():
    """A row whose own value is unreadable must not take a number from the reference range beside it."""
    rows = [(label, None if "Nitrogen" in label else value, *rest) for label, value, *rest in NATIONAL_ROWS]
    res = parse_tokens(national_card(rows))
    assert res.extraction.nitrogen.value is None and res.notes["nitrogen"].state == "flagged"
    assert res.extraction.phosphorus.value == 20.8


@pytest.mark.parametrize("heading", [("Normal", "Level"), ("Reference", "Value"), ("Ideal", "Range"), ("Range",),
                                     ("Critical", "Limits"), ("NormalLevel",)])
def test_a_reference_column_is_told_apart_by_its_heading(heading):
    toks = [t for t in national_card(two_line_header=False) if t.text not in ("Normal", "Level") or t.y0 > 400]
    x = 1290
    for w in heading:
        toks.append(word(w, x, 350))
        x += 20 * len(w) + 14
    f = fields(parse_tokens(toks))
    assert (f["nitrogen"].value, f["phosphorus"].value, f["potassium"].value) == (219.52, 20.8, 232.96)
    assert f["ec"].unit == "dS/m"


def test_a_fertiliser_row_is_never_a_soil_value():
    """"Urea (46% N) 111 kg/ha" and "Single Superphosphate 144 kg/ha" stand below the results on a real card."""
    rows = [r for r in NATIONAL_ROWS if "Nitrogen" not in r[0] and "Phosphorus" not in r[0]]
    res = parse_tokens(national_card(rows))
    assert res.notes["nitrogen"].state == "absent" and res.notes["phosphorus"].state == "absent"
    assert res.extraction.potassium.value == 232.96
    # The same rows directly under the results, with no heading between them.
    toks = [t for t in national_card(rows) if t.text not in ("Fertilizer", "Combination-1", "(kg/ha)")]
    res = parse_tokens(toks)
    assert res.notes["nitrogen"].state == "absent" and res.notes["phosphorus"].state == "absent"
    assert res.extraction.potassium.value == 232.96


def test_a_recommendation_without_a_results_table_is_not_read():
    """The heading still ends the reading when no results table follows it."""
    res = parse_tokens(national_card(results=False) + [
        w for i, (name, qty) in enumerate((("Nitrogen", "120"), ("Phosphorus", "60"), ("Potassium", "40")))
        for w in (word(name, 140, 300 + 64 * i), word(qty, 700, 300 + 64 * i), word("kg/ha", 871, 300 + 64 * i))])
    assert all(n.state == "absent" for n in res.notes.values())
    assert not res.extraction.is_soil_test_report


def test_a_printed_zero_is_kept_as_printed():
    """One in eight government records prints nitrogen as 0: not analysed. The plan asks about it (test_service)."""
    rows = [(label, "0.00" if "Nitrogen" in label else value, *rest) for label, value, *rest in NATIONAL_ROWS]
    res = parse_tokens(national_card(rows))
    assert res.extraction.nitrogen.value == 0 and res.notes["nitrogen"].state == "value"


# --------------------------------------------------------------- the layout of a district manual's sample card
#
# Units printed with the name, a rating chart in a "Range" column, and a second table with the same headings below.


def manual_card(phosphorus="33", chart_x=700):
    toks = [word("Soil", 300, 40), word("Health", 400, 40), word("Card", 540, 40), word("#", 195, 120),
            word("Detail", 365, 120), word("Result", 588, 120), word("Range", 889, 120), word("Interpretation", 1186, 120)]
    rows = [("pH", "7.4", ("Acidic", "<6.5")), ("Organic Carbon (%)", "0.36", ("Low", "<0.5")),
            ("Available Phosphorous (kg/ha)", phosphorus, ("Low", "<", "28")),
            ("Available Nitrogen (kg/ha)", "241", ("Low", "<", "280")),
            ("Available Potash (Kg/ha)", "221", ("Low", "<", "140"))]
    for i, (name, value, chart) in enumerate(rows, start=1):
        y = 120 + 80 * i
        toks.append(word(f"{i}.", 195, y))
        x = 240
        for w in name.split():
            toks.append(word(w, x, y, ch=11))
            x += 11 * len(w) + 9
        if value:
            toks.append(word(value, 590, y, ch=16))
        x = chart_x
        for w in (*chart, "Medium", "140-280", "High", ">280"):
            toks.append(word(w, x, y, ch=11))
            x += 11 * len(w) + 10
    toks += [word("Sr.", 195, 640), word("Detail", 365, 640), word("Result", 588, 640), word("Range", 889, 640),
             word("Status", 1186, 640)]
    for i, (name, value) in enumerate((("Sulphur (PPM)", "34"), ("Magnesium", "5"))):
        toks += [word(f"{i + 1}.", 195, 720 + 80 * i)] + [word(w, 240 + 130 * j, 720 + 80 * i, ch=11)
                                                          for j, w in enumerate(name.split())]
        toks.append(word(value, 590, 720 + 80 * i, ch=16))
    return toks


def test_reads_units_printed_with_the_name_and_keeps_the_first_of_two_tables():
    res = parse_tokens(manual_card())
    f = fields(res)
    assert res.header_found and (f["ph"].value, f["organic_carbon"].value) == (7.4, 0.36)
    assert (f["phosphorus"].value, f["phosphorus"].unit) == (33, "kg/ha")
    assert (f["nitrogen"].value, f["nitrogen"].unit) == (241, "kg/ha")


def test_potash_without_a_formula_is_asked_about():
    res = parse_tokens(manual_card())
    assert res.extraction.potassium.value is None and res.notes["potassium"].reason == "unit_unresolved"
    assert "Potash" in res.notes["potassium"].detail and "K or K2O" in res.notes["potassium"].detail
    named = [Token(t.text.replace("Potash", "Potash(K)"), t.x0, t.y0, t.x1, t.y1, t.conf) for t in manual_card()]
    assert parse_tokens(named).extraction.potassium.value == 221


@pytest.mark.parametrize("chart_x", [700, 620, 560])
def test_a_rating_chart_never_fills_an_empty_value(chart_x):
    """With no value printed, the first limit of the chart ("< 28") can sit nearest to the value heading."""
    res = parse_tokens(manual_card(phosphorus="", chart_x=chart_x))
    assert res.extraction.phosphorus.value is None and res.notes["phosphorus"].state == "flagged"


def test_two_different_units_on_one_row_are_not_reconciled():
    rows = [("Available Nitrogen (ppm)" if "Nitrogen" in r[0] else r[0], *r[1:]) for r in NATIONAL_ROWS]
    res = parse_tokens(national_card(rows))
    assert res.extraction.nitrogen.value is None and res.notes["nitrogen"].reason == "unit_unresolved"


def test_a_farmers_initial_left_of_the_table_does_not_name_a_row():
    """The national card prints the farmer's details on the same lines as the results."""
    rows = [r for r in NATIONAL_ROWS if "Nitrogen" not in r[0]]
    toks = [Token(t.text, t.x0 + 700, t.y0, t.x1 + 700, t.y1, t.conf) for t in national_card(rows)]
    for i in range(1, len(rows) + 1):
        toks += [word("Name", 40, 420 + i * 64), word("N.", 200, 420 + i * 64), word("Raman", 260, 420 + i * 64)]
    res = parse_tokens(toks)
    assert res.notes["nitrogen"].state == "absent"
    assert (res.extraction.phosphorus.value, res.extraction.potassium.value) == (20.8, 232.96)


# ---------------------------------------------------------------- photos of the whole government page

def farmer_half(x: float = 1650, y: float = 330, pitch: float = 47):
    """The right half of the page: the farmer's details, with rows of another height than the results."""
    toks = [word("Farmer's", x + 200, y), word("Details", x + 360, y)]
    lines = (("Farmer", "Name"), ("Father's/Husband", "Name"), ("Address",), ("Mobile", "No."), ("Gender",), ("Category",),
             ("Date", "of", "Collection", "19-04-2025"), ("Survey", "No.,", "Khasra", "No."),
             ("Farm", "Size", "3.79", "Hectares", "Rainfed"), ("Geo", "Position", "(GPS)", "11.52", "78.10"))
    for i, line in enumerate(lines, start=1):
        cx = x
        for w in line:
            toks.append(word(w, cx, y + i * pitch, ch=14))
            cx += 14 * len(w) + 14
    return toks


NATIONAL_TRUTH = {"ph": 6.9, "ec": 0.23, "organic_carbon": 0.48, "nitrogen": 219.52, "phosphorus": 20.8, "potassium": 232.96}


def warp(toks, tilt_deg=0.0, fan_deg=0.0, y_mid=700.0, half=700.0):
    """Move words as a photo taken at a slant does: every row leans by `tilt_deg`, the top and bottom ones by
    `fan_deg` less and more."""
    out = []
    for t in toks:
        a = math.radians(tilt_deg + fan_deg * (t.cy - y_mid) / half)
        dy = math.tan(a) * t.cx
        out.append(Token(t.text, t.x0, t.y0 + dy, t.x1, t.y1 + dy, t.conf))
    return out


@pytest.mark.parametrize("farmer_x", [1650, -1200])
@pytest.mark.parametrize("tilt", [-3.0, 0.0, 2.0])
def test_the_farmers_half_of_the_page_does_not_mix_with_the_results(farmer_x, tilt):
    res = parse_tokens(warp(national_card() + farmer_half(farmer_x), tilt))
    assert {k: v.value for k, v in fields(res).items()} == NATIONAL_TRUTH
    # The farm's size and position never became a soil value, and boxes are where the words are on the photo.
    x0, y0, x1, y1 = res.boxes["nitrogen"]["value"]
    assert any((t.x0, t.y0, t.x1, t.y1) == (x0, y0, x1, y1) and t.text.startswith("219.52")
               for t in warp(national_card() + farmer_half(farmer_x), tilt))


@pytest.mark.parametrize("fan", [-1.0, 0.8])
def test_rows_that_fan_out_are_still_read(fan):
    assert {k: v.value for k, v in fields(parse_tokens(warp(national_card(), 0.5, fan))).items()} == NATIONAL_TRUTH


def test_a_heading_split_over_three_lines_is_found():
    toks = [t for t in national_card() if t.text not in ("Sr.No.Parameter", "Value")]
    toks += [word("Sr.No.Parameter", 14, 372), word("Value", 652, 396)]
    res = parse_tokens(toks)
    assert res.header_found and {k: v.value for k, v in fields(res).items()} == NATIONAL_TRUTH


def test_the_first_result_on_the_level_of_the_headings_second_line_is_read():
    toks = [t for t in national_card() if t.text != "Value"] + [word("Value", 652, 408)]
    assert fields(parse_tokens(toks))["ph"].value == 6.9


def test_a_parameter_heading_ocr_split_in_two_is_joined():
    toks = [t for t in national_card() if t.text != "Sr.No.Parameter"]
    toks += [word("Sr.No.Param", 14, 350, ch=16), word("eter", 194, 350, ch=16)]
    res = parse_tokens(toks)
    assert res.header_found and {k: v.value for k, v in fields(res).items()} == NATIONAL_TRUTH
