"""The paper-under-the-value check (occlusion.py) on drawn images: no OCR, fast.

The property: a value printed on clean paper scores about 1 under any lighting;
one printed under a translucent smudge or stain scores below the limit and is
refused, with the OCR's reading kept only as a candidate for the farmer to confirm.
"""
import cv2
import numpy as np
import pytest

from app.reader.occlusion import (BRIGHT_RATIO, CONTRAST_RATIO, FAINT_AREA, LAYER_CONF, OCCLUDED_RATIO, SHORT_BOX,
                                  SHORT_GLYPHS,
                                  SIDE_BRIGHT, SIDE_DARK, STRAY_AREA, _ink_rows, _units, faint_trace, ink_contrast,
                                  lift_rules, local_ink_contrast, measure, paper_ratio, refuse_occluded, side_paper)
from app.reader.parse import FieldNote, ParseResult
from app.reader.tokens import Token
from app.soil.models import ExtractedValue, SoilReportExtraction

PAPER, INK = 245, 25
BOX = (700.0, 100.0, 790.0, 140.0)  # a 90 x 40 px word box, about four digits


def page(text: str = "40.8") -> np.ndarray:
    img = np.full((240, 1600), PAPER, np.uint8)
    cv2.putText(img, "Phosphorus (P2O5)", (150, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    cv2.putText(img, text, (702, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    cv2.putText(img, "kg/ha", (930, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    return img


def smudge(img: np.ndarray, x0, y0, x1, y1, alpha=0.88, grey=140) -> np.ndarray:
    """Translucent ellipse, the way the card generator draws one (alpha >= 0.88, grey 60..140)."""
    mask = np.zeros_like(img)
    cv2.ellipse(mask, ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 255, -1)
    out = img.astype(np.float32)
    m = mask > 0
    out[m] = alpha * grey + (1 - alpha) * out[m]
    return out.astype(np.uint8)


def test_clean_value_scores_about_one():
    assert paper_ratio(page(), BOX) == pytest.approx(1.0, abs=0.05)


@pytest.mark.parametrize("grey", [60, 100, 140])
def test_translucent_smudge_over_the_value_is_below_the_limit(grey):
    img = smudge(page(), 690, 92, 804, 150, alpha=0.88, grey=grey)  # the generator's most see-through
    r = paper_ratio(img, BOX)
    assert r < OCCLUDED_RATIO
    # physics: a*g/P + (1 - a), measured on the box's darkest strip
    assert r == pytest.approx(0.88 * grey / PAPER + 0.12, abs=0.06)


def test_uneven_light_does_not_look_like_a_smudge():
    """A shadow or a lamp makes the page darker on one side: a ramp from 55% to 105% brightness
    across the row (steeper than the generator's lighting). Left and right references cancel it."""
    ramp = np.linspace(0.55, 1.05, 1600, dtype=np.float32)[None, :]
    img = np.clip(page().astype(np.float32) * ramp, 0, 255).astype(np.uint8)
    assert paper_ratio(img, BOX) == pytest.approx(1.0, abs=0.06)


def test_stain_over_one_digit_is_caught():
    """The darkest digit-wide window counts: a stain over the last digit of "263" only."""
    img = smudge(page("263"), 742, 98, 762, 142, alpha=0.9, grey=110)
    box = (700.0, 100.0, 762.0, 140.0)  # "263" is 58 px wide from x=702
    assert np.median(img[100:140, 700:762]) > 0.9 * PAPER  # the whole-box median alone would miss it
    assert paper_ratio(img, box) < OCCLUDED_RATIO


def test_stain_over_a_digit_ocr_dropped_is_caught():
    """OCR can lose the digit under a stain and return "26" for "263", with a box that ends before
    the stain. The window search reaches past the box edge, so the stain is still found."""
    img = smudge(page("263"), 742, 98, 762, 142, alpha=0.9, grey=110)
    box_26 = (700.0, 100.0, 741.0, 140.0)
    assert paper_ratio(img, box_26) < OCCLUDED_RATIO


def test_stain_that_stretches_the_ocr_box_is_still_caught():
    """A tall stain can make OCR return a box twice the text height. The row's text height comes
    from the label, so the windows stay digit-sized."""
    img = smudge(page("263"), 742, 72, 766, 168, alpha=0.95, grey=140)
    tall = (700.0, 70.0, 766.0, 170.0)
    assert paper_ratio(img, tall, text_h=40.0) < OCCLUDED_RATIO


def test_dark_cell_beside_the_value_does_not_hide_a_smudge():
    """A dark printed cell (a red rating cell is about grey 80) in one reference window would pull a
    mean of the two sides down to about 160 and let a smudge score 0.94. The sides disagree, so
    the brighter one is the paper."""
    img = page()
    img[100:140, 830:910] = 80
    assert paper_ratio(img, BOX) == pytest.approx(1.0, abs=0.06)
    assert paper_ratio(smudge(img, 690, 92, 804, 150, alpha=0.88, grey=140), BOX) < OCCLUDED_RATIO


def test_value_at_the_page_edge_uses_the_one_side_it_has():
    img = page()
    box = (1515.0, 100.0, 1598.0, 140.0)  # no paper to the right
    cv2.putText(img, "40.8", (1517, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    assert paper_ratio(img, box) == pytest.approx(1.0, abs=0.05)
    assert paper_ratio(smudge(img, 1505, 92, 1600, 150), box) < OCCLUDED_RATIO


def test_unmeasurable_box_returns_none():
    img = page()
    assert paper_ratio(img, (5000.0, 100.0, 5090.0, 140.0)) is None  # off the image
    assert paper_ratio(np.zeros((240, 1600), np.uint8), BOX) is None  # black page: nothing to compare with


def _parsed(value: float) -> ParseResult:
    ev = ExtractedValue(printed_label="Phosphorus (P2O5)", value=value, unit="kg/ha", legible=True)
    blank = ExtractedValue(printed_label=None, value=None, unit=None, legible=True)
    ex = SoilReportExtraction(is_soil_test_report=True, issuer=None, sample_date=None, ph=blank, ec=blank,
                              organic_carbon=blank, nitrogen=blank, phosphorus=ev, potassium=blank)
    return ParseResult(extraction=ex,
                       notes={"phosphorus": FieldNote(state="value", confidence=1.0, printed_rating="medium",
                                                      source_text="Phosphorus (P2O5)")},
                       boxes={"phosphorus": {"value": BOX, "label": [(150.0, 100.0, 450.0, 140.0)]}})


def test_smudged_value_is_refused_and_kept_only_as_a_candidate():
    img = smudge(page(), 690, 92, 804, 150, alpha=0.88, grey=100)
    ex, notes = refuse_occluded(img, _parsed(40.8))
    assert ex.phosphorus.value is None and ex.phosphorus.legible is False
    assert ex.phosphorus.unit == "kg/ha" and ex.phosphorus.printed_label == "Phosphorus (P2O5)"
    n = notes["phosphorus"]
    assert n.state == "flagged" and n.reason == "low_confidence"
    assert "darkened patch" in n.detail and n.candidate == 40.8 and n.paper_ratio < OCCLUDED_RATIO


def test_clean_value_is_kept_and_its_score_reported():
    ex, notes = refuse_occluded(page(), _parsed(40.8))
    assert ex.phosphorus.value == 40.8 and ex.phosphorus.legible
    assert notes["phosphorus"].state == "value" and notes["phosphorus"].paper_ratio >= OCCLUDED_RATIO


def test_value_whose_page_cannot_be_checked_is_refused():
    # Missing evidence is not evidence of a clean page: no box, a box off the image, a black page.
    no_box = _parsed(40.8)
    no_box.boxes.clear()
    off_image = _parsed(40.8)
    off_image.boxes["phosphorus"]["value"] = (5000.0, 100.0, 5090.0, 140.0)
    for img, parsed in ((page(), no_box), (page(), off_image), (np.zeros((240, 1600), np.uint8), _parsed(40.8))):
        ex, notes = refuse_occluded(img, parsed)
        assert ex.phosphorus.value is None and ex.phosphorus.legible is False
        n = notes["phosphorus"]
        assert n.state == "flagged" and n.candidate == 40.8 and n.paper_ratio is None
        assert "could not be checked" in n.detail


def test_score_just_under_the_limit_is_refused_not_rounded_up(monkeypatch):
    import app.reader.occlusion as occ
    monkeypatch.setattr(occ, "measure", lambda *a, **k: {"paper": OCCLUDED_RATIO - 0.0004, "bright": 1.0, "stray": 0.0})
    ex, notes = occ.refuse_occluded(page(), _parsed(40.8))
    assert ex.phosphorus.value is None and notes["phosphorus"].paper_ratio == round(OCCLUDED_RATIO - 0.0004, 3)


# Cases from an adversarial review (Gemini, 6 Dec 2026), each checked here before it was trusted:
# the first version of the check scored all three silent cases as clean paper (r = 1.00, 1.00, 1.08).

def layer(img: np.ndarray, x0, y0, x1, y1, alpha: float, grey: int) -> np.ndarray:
    """A uniform translucent rectangle: P' = alpha*grey + (1 - alpha)*P."""
    out = img.astype(np.float32)
    out[y0:y1, x0:x1] = alpha * grey + (1 - alpha) * out[y0:y1, x0:x1]
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def test_smudge_wide_enough_to_cover_the_paper_on_both_sides_is_refused():
    # Value and both reference windows under one smudge: the paper ratio cancels to 1. The ink
    # contrast does not: (P' - I') / P' fell from 0.90 to 0.21.
    img = layer(page(), 480, 90, 1020, 150, alpha=0.90, grey=80)
    assert paper_ratio(img, BOX) == pytest.approx(1.0, abs=0.06)
    ex, notes = refuse_occluded(img, _parsed(40.8))
    n = notes["phosphorus"]
    assert ex.phosphorus.value is None and n.state == "flagged" and n.candidate == 40.8
    assert n.ink_contrast < CONTRAST_RATIO and "faint" in n.detail


@pytest.mark.parametrize("alpha, grey", [(0.90, 250), (0.75, 245), (0.90, 170)])
def test_glare_or_a_pale_layer_over_the_value_is_refused(alpha, grey):
    # Glare, correction fluid or dust brightens the paper instead of darkening it.
    img = layer(page(), 650, 90, 840, 150, alpha=alpha, grey=grey)
    ex, notes = refuse_occluded(img, _parsed(40.8))
    assert ex.phosphorus.value is None and notes["phosphorus"].ink_contrast < CONTRAST_RATIO


def test_opaque_blot_under_half_the_text_height_is_refused():
    # A blot over the decimal point and the foot of the digits, 18 px of a 40 px box: a per-column
    # median over the box height never saw it.
    img = page()
    img[120:138, 738:762] = 0
    assert paper_ratio(img, BOX) < OCCLUDED_RATIO
    ex, _ = refuse_occluded(img, _parsed(40.8))
    assert ex.phosphorus.value is None


def test_bold_digit_in_a_tight_box_is_not_mistaken_for_a_patch():
    # A heavy "8" filling its box: the old column median read the strokes as a dark patch (0.09).
    img = np.full((120, 400), 230, np.uint8)
    for y in (40, 56, 72):
        img[y:y + 8, 180:202] = 20
    img[40:80, 180:188] = 20
    img[40:80, 194:202] = 20
    assert paper_ratio(img, (160.0, 40.0, 220.0, 80.0), text_h=40.0) >= OCCLUDED_RATIO


def test_faded_print_is_compared_with_its_own_labels():
    # Low-contrast printing everywhere (ink 150 on paper 220): the value is as faint as the labels.
    img = np.full((240, 1600), 220, np.uint8)
    for text, x in (("Phosphorus (P2O5)", 150), ("40.8", 702), ("kg/ha", 930)):
        cv2.putText(img, text, (x, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 150, 2)
    ex, notes = refuse_occluded(img, _parsed(40.8))
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].ink_contrast >= CONTRAST_RATIO


def test_value_with_no_label_to_compare_its_ink_with_is_refused():
    parsed = _parsed(40.8)
    parsed.boxes["phosphorus"]["label"] = []
    ex, notes = refuse_occluded(page(), parsed)
    assert ex.phosphorus.value is None and notes["phosphorus"].ink_contrast is None
    assert "could not be checked" in notes["phosphorus"].detail


# Cases from a code review (ChatGPT, 6 Dec 2026), each reproduced here first. Card 1400 px wide,
# paper 245, ink 25, label box 32 px tall.

def _card() -> np.ndarray:
    img = np.full((128, 1400), 245, np.uint8)
    img[20:44, 302:330:4] = 25          # a label's strokes
    return img


def _eight(img: np.ndarray, x: int) -> None:
    for y in (52, 63, 74):
        img[y:y + 2, x:x + 13] = 25
    img[52:76, x:x + 2] = 25
    img[52:76, x + 11:x + 13] = 25


@pytest.mark.parametrize("shift", [0, 1])
def test_near_opaque_stain_over_one_digit_is_caught_at_every_pixel_offset(shift):
    # "81" with the 1 under an 11 px stain: a subsampled search saw it at one offset and missed
    # it at the next, keeping "8". The search is now exact at full resolution.
    img = _card()
    _eight(img, 607)
    img[52:76, 633 + shift:636 + shift] = 25
    img = layer(img, 630 + shift, 48, 641 + shift, 80, alpha=0.98, grey=95)
    assert paper_ratio(img, (600.0, 48.0, 650.0, 80.0), text_h=32.0) < OCCLUDED_RATIO


def test_label_wrapped_onto_two_lines_does_not_widen_the_squares():
    img = _card()
    _eight(img, 607)
    img[52:76, 633:636] = 25
    img = layer(img, 630, 48, 642, 80, alpha=0.98, grey=95)
    assert paper_ratio(img, (600.0, 48.0, 650.0, 80.0), text_h=80.0) < OCCLUDED_RATIO


@pytest.mark.parametrize("box", [(-12.0, 48.0, 24.0, 80.0),        # runs off the left edge
                                 (600.0, -30.0, 624.0, 2.0),        # runs off the top
                                 (600.0, 48.0, 602.0, 50.0),        # a 2 px sliver
                                 (float("nan"), 48.0, 624.0, 80.0)])  # not a box at all
def test_partial_or_broken_box_is_not_evidence_of_a_clean_page(box):
    img = _card()
    _eight(img, 607)
    parsed = _parsed(8.0)
    parsed.boxes["phosphorus"] = {"value": box, "label": [(300.0, 16.0, 332.0, 48.0)]}
    ex, notes = refuse_occluded(img, parsed)
    assert ex.phosphorus.value is None and "could not be checked" in notes["phosphorus"].detail


def test_broken_label_box_does_not_crash_the_card():
    img = _card()
    _eight(img, 607)
    parsed = _parsed(8.0)
    parsed.boxes["phosphorus"] = {"value": (600.0, 48.0, 624.0, 80.0),
                                  "label": [(300.0, 16.0, float("inf"), 48.0), (300.0, 16.0, 332.0, 48.0)]}
    ex, _ = refuse_occluded(img, parsed)
    assert ex.phosphorus.value == 8.0


# Cases from the stress test (ml/eval/occlusion_sweep.py, 8 Dec 2026). OCR reads only the part of a
# value outside a smudge, at confidence 1.0, and returns a box around that part: "57.2" came back
# as "57", "193" as "103". Every case below was a silent wrong read before test 3.

def _tinted(text: str = "40.8", tint: int = 204) -> np.ndarray:
    """page() with the value's row printed on a tinted table cell (grey 204)."""
    img = np.full((240, 1600), PAPER, np.uint8)
    img[80:160, :] = tint
    for t, x in (("Phosphorus (P2O5)", 150), (text, 702), ("kg/ha", 930)):
        cv2.putText(img, t, (x, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    return img


@pytest.mark.parametrize("x1", [745.0, 748.0])   # the "." ends at x 745; the "8" starts at 749
def test_digit_ocr_left_out_beside_the_box_is_refused(x1):
    # A light smudge over the "8" of "40.8": the paper under it is still 0.85 of the row's, but OCR
    # returned "40." with a box that ends before the "8". The "8" is ink no OCR word accounts for.
    img = layer(page(), 748, 100, 768, 138, alpha=0.35, grey=140)
    parsed = _parsed(40.0)
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, x1, 140.0)
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert n.paper_ratio >= OCCLUDED_RATIO and n.ink_contrast >= CONTRAST_RATIO   # tests 1 and 2 pass
    assert ex.phosphorus.value is None and n.candidate == 40.0
    assert n.stray_ink >= STRAY_AREA and "did not read" in n.detail


def test_correction_fluid_over_a_digit_on_a_tinted_cell_is_refused():
    # White-out (grey 250) over the "8" on a grey-204 cell: nothing is darker or fainter, and OCR
    # returns "40.". The patch is brighter than any paper on the row.
    assert refuse_occluded(_tinted(), _parsed(40.8))[0].phosphorus.value == 40.8   # the clean cell is kept
    img = layer(_tinted(), 748, 102, 782, 136, alpha=0.95, grey=250)
    parsed = _parsed(40.0)
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, 747.0, 140.0)
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert n.paper_ratio >= OCCLUDED_RATIO and n.ink_contrast >= CONTRAST_RATIO
    assert ex.phosphorus.value is None and n.bright_ratio > BRIGHT_RATIO and "brighter" in n.detail


def test_grey_band_over_the_foot_of_the_digits_on_a_tinted_cell_is_refused():
    # Grey 140 at alpha 0.88 over the lower 40% of the box, on a grey-204 cell: the paper under it is
    # 0.72 of the row's (test 1 passes) and the upper half keeps the whole box's contrast. The lower
    # band's ink is faint.
    img = layer(_tinted(), 690, 122, 800, 140, alpha=0.88, grey=140)
    card = ink_contrast(img, (150.0, 100.0, 450.0, 140.0))
    assert paper_ratio(img, BOX, text_h=40.0) >= OCCLUDED_RATIO
    assert ink_contrast(img, BOX) / card >= CONTRAST_RATIO        # the whole box alone looks fine
    assert local_ink_contrast(img, BOX) / card < CONTRAST_RATIO
    ex, notes = refuse_occluded(img, _parsed(40.8))
    assert ex.phosphorus.value is None and "faint" in notes["phosphorus"].detail


def test_patch_below_a_box_shorter_than_the_label_is_found():
    # "88" with a dark band over the lower part of both digits; OCR boxes only the upper 18 px of a
    # 32 px row. The squares search the 14 px the box lost; without the label's height they don't.
    img = _card()
    _eight(img, 607)
    _eight(img, 623)
    box = (600.0, 48.0, 640.0, 66.0)
    parsed = _parsed(88.0)
    parsed.boxes["phosphorus"] = {"value": box, "label": [(300.0, 16.0, 332.0, 48.0)]}
    assert refuse_occluded(img, parsed)[0].phosphorus.value == 88.0   # clean, the short box is kept
    img = layer(img, 598, 66, 642, 80, alpha=0.9, grey=95)
    assert paper_ratio(img, box) >= OCCLUDED_RATIO                    # the box's own rows look clean
    ex, notes = refuse_occluded(img, parsed)
    assert ex.phosphorus.value is None and notes["phosphorus"].paper_ratio < OCCLUDED_RATIO


@pytest.mark.parametrize("box", [(708.0, 100.0, 790.0, 140.0),    # cuts into the "4" (x 703..719)
                                 (700.0, 100.0, 760.0, 140.0),    # cuts into the "8" (x 749..765)
                                 (708.0, 100.0, 760.0, 140.0)])
def test_glyph_running_past_a_tight_box_is_the_values_own_ink(box):
    parsed = _parsed(40.8)
    parsed.boxes["phosphorus"]["value"] = box
    ex, notes = refuse_occluded(page(), parsed)
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].stray_ink == 0.0


def test_table_rules_beside_the_value_are_not_digits():
    clean = (700.0, 100.0, 790.0, 140.0)
    mark = page()
    mark[112:132, 800:802] = INK                     # a digit-high stroke there is counted...
    assert measure(mark, clean, 40.0)["stray"] > 0
    for rule in ((slice(85, 155), slice(800, 802)),   # ...a column rule across the row is not
                 (slice(143, 145), slice(100, 1500))):  # nor is the row's bottom border
        img = page()
        img[rule] = INK
        ex, notes = refuse_occluded(img, _parsed(40.8))
        assert ex.phosphorus.value == 40.8 and notes["phosphorus"].stray_ink == 0.0


def test_unit_word_next_to_the_value_is_explained_but_a_bare_number_is_not():
    img = page()
    cv2.putText(img, "kg", (798, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    kg = Token("kg", 796.0, 104.0, 834.0, 140.0, 0.99)
    assert refuse_occluded(img, _parsed(40.8), tokens=[kg])[0].phosphorus.value == 40.8
    img = page()
    cv2.putText(img, "5", (798, 132), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)   # maybe the rest of "40.85"
    five = Token("5", 796.0, 104.0, 818.0, 140.0, 0.99)
    ex, notes = refuse_occluded(img, _parsed(40.8), tokens=[five])
    assert ex.phosphorus.value is None and "did not read" in notes["phosphorus"].detail


def test_table_rule_cut_by_a_header_box_is_still_a_rule():
    # The row's top border runs under the column header "Result", whose OCR box (padded) covers part
    # of it. Cut at that box first, the border left a 21 px piece beside the value that no longer
    # spanned the strip, and a clean pH value was refused (seed 4100151).
    img = page()
    img[97:100, 100:1500] = INK
    header = Token("Result", 700.0, 60.0, 880.0, 98.0, 0.99)
    ex, notes = refuse_occluded(img, _parsed(40.8), tokens=[header])
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].stray_ink == 0.0


def test_ocr_padding_above_the_digits_is_not_read_as_faint_ink():
    # OCR boxes run 20 to 30% taller than the label, the extra above the digits. The top 40% of such
    # a box held under 2.5% ink and read as faint: 27 needless questions on 2,016 eval dose fields.
    # The bands now come from the rows that hold the digits.
    tall = (700.0, 76.0, 790.0, 140.0)
    parsed = _parsed(40.8)
    parsed.boxes["phosphorus"]["value"] = tall
    ex, notes = refuse_occluded(page(), parsed)
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].ink_contrast >= CONTRAST_RATIO


def test_cell_border_inside_the_box_is_not_part_of_the_digits():
    # A padded box whose top edge reaches into the row's grey border (grey 175, two rows across the
    # box, apart from the digits; seen on eval card test-1-0075). Taken as the top of the glyphs, it
    # made the upper band a faint border over blank paper. A thin run dark across the whole box is a
    # rule, and a run apart from the digits is not part of them.
    img = page()
    img[77:79, 100:1500] = 175
    tall = (700.0, 76.0, 790.0, 140.0)
    parsed = _parsed(40.8)
    parsed.boxes["phosphorus"]["value"] = tall
    ex, notes = refuse_occluded(img, parsed)
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].ink_contrast >= CONTRAST_RATIO
    assert local_ink_contrast(img, tall) == pytest.approx(local_ink_contrast(page(), tall), abs=0.02)


# Cases from the stress test on fresh cards (seeds 4200000+, 8 Dec 2026): each passed tests 1 to 3 and
# was read wrong. A grey patch on dim paper darkens the paper by less than test 1's limit and leaves the
# hidden digit lighter than test 3's ink level; white-out on white paper is barely brighter than it.

def _dim(img: np.ndarray, light: float) -> np.ndarray:
    return np.clip(img.astype(np.float32) * light, 0, 255).astype(np.uint8)


def test_grey_patch_over_a_digit_ocr_dropped_on_dim_paper_is_refused():
    # "40.8" under 75% light (paper 184), grey 140 at alpha 0.88 over the "8"; OCR returns "40.".
    img = smudge(_dim(page(), 0.75), 744, 92, 776, 148, alpha=0.88, grey=140)
    parsed = _parsed(40.0)
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, 747.0, 140.0)
    m = measure(img, (700.0, 100.0, 747.0, 140.0), 40.0)
    assert m["paper"] >= OCCLUDED_RATIO and m["stray"] < STRAY_AREA and m["bright"] <= BRIGHT_RATIO  # 1 to 3 pass
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert ex.phosphorus.value is None and n.candidate == 40.0
    assert n.side_paper < SIDE_DARK and "darker than the paper under it" in n.detail


def test_correction_fluid_over_a_digit_ocr_dropped_is_refused():
    # White-out (grey 250, alpha 0.75) over the "8" on paper at 92% light: 1.08 of the row's paper,
    # under test 3's 1.09, but brighter than the paper inside the value's own box.
    img = layer(_dim(page(), 0.92), 748, 102, 782, 136, alpha=0.75, grey=250)
    parsed = _parsed(40.0)
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, 747.0, 140.0)
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert n.bright_ratio <= BRIGHT_RATIO and n.stray_ink < STRAY_AREA
    assert ex.phosphorus.value is None and n.side_bright > SIDE_BRIGHT and "brighter than the paper under it" in n.detail


def _three_values(parsed: ParseResult) -> ParseResult:
    """Add nitrogen and potassium value boxes of the full text height (40 px) elsewhere on the card.
    Only their heights are read; their label is the drawn one, so the card's label contrast is real."""
    label = [(150.0, 100.0, 450.0, 140.0)]
    parsed.boxes["nitrogen"] = {"value": (700.0, 20.0, 760.0, 60.0), "label": label}
    parsed.boxes["potassium"] = {"value": (700.0, 180.0, 760.0, 220.0), "label": label}
    return parsed


def test_value_whose_lower_half_is_whited_out_is_refused_by_its_short_box():
    # "430" with white-out over the foot of the digits on white paper: nothing is darker, fainter or
    # brighter than the paper beside it, and OCR boxes the upper half only, reading "420". Every
    # value on the card is printed in one font, so its box is shorter than the others.
    img = layer(page("430"), 690, 125, 780, 140, alpha=0.88, grey=250)
    parsed = _three_values(_parsed(420.0))
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, 760.0, 125.0)
    parsed.boxes["phosphorus"]["label"] = [(150.0, 108.0, 450.0, 140.0)]   # a 32 px label: the row's text height
    m = measure(img, (700.0, 100.0, 760.0, 125.0), 32.0)
    assert m["paper"] >= OCCLUDED_RATIO and m["stray"] < STRAY_AREA and m["bright"] <= BRIGHT_RATIO  # 1 to 3 pass
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert ex.phosphorus.value is None and n.box_height < SHORT_BOX and "shorter than the card's other" in n.detail


def test_short_box_needs_three_value_boxes_to_compare_with():
    parsed = _three_values(_parsed(40.8))
    ex, notes = refuse_occluded(page(), parsed)
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].box_height == pytest.approx(1.0)
    ex, notes = refuse_occluded(page(), _parsed(40.8))      # one value box: nothing to compare with
    assert ex.phosphorus.value == 40.8 and notes["phosphorus"].box_height is None


def test_tinted_cell_on_both_sides_of_the_value_is_its_own_paper():
    # Test 1 compares with the row and reads a tinted cell as 0.83; test 4 compares with the paper
    # inside the value's own box, which is tinted too.
    dark, bright = side_paper(_tinted(), BOX, 40.0)
    assert dark == pytest.approx(1.0, abs=0.03) and bright == pytest.approx(1.0, abs=0.03)
    assert refuse_occluded(_tinted(), _parsed(40.8))[0].phosphorus.value == 40.8


def _three_rows(n: str = "186", p: str = "430", k: str = "250") -> tuple[np.ndarray, ParseResult]:
    """Three value rows drawn in one font, as on a card: N, P and K, each with its label, and OCR-like
    boxes 40 px tall around digits about 22 px tall."""
    img = np.full((240, 1600), PAPER, np.uint8)
    for y, label, text in ((52, "Nitrogen (N)", n), (132, "Phosphorus (P2O5)", p), (212, "Potassium (K2O)", k)):
        cv2.putText(img, label, (150, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
        cv2.putText(img, text, (702, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    parsed = _parsed(float(p))
    parsed.boxes["nitrogen"] = {"value": (700.0, 20.0, 760.0, 60.0), "label": [(150.0, 20.0, 350.0, 60.0)]}
    parsed.boxes["phosphorus"] = {"value": (700.0, 100.0, 760.0, 140.0), "label": [(150.0, 100.0, 450.0, 140.0)]}
    parsed.boxes["potassium"] = {"value": (700.0, 180.0, 760.0, 220.0), "label": [(150.0, 180.0, 420.0, 220.0)]}
    return img, parsed


def test_blurred_bold_digits_are_not_a_table_rule():
    # On a blurred card the horizontal strokes of bold digits can darken 90% of a row of their box.
    # Ink rows border those, so they are glyph rows: the digits keep their full height.
    img = np.full((42, 53), 220, np.uint8)
    cv2.putText(img, "589", (1, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.95, 90, 5)
    crop = cv2.GaussianBlur(img, (0, 0), 1.8).astype(np.float32)
    dark = (crop < 0.85 * np.percentile(crop, 90)).sum(axis=1)
    assert (dark >= 0.9 * crop.shape[1]).any()                     # some stroke rows look like a rule
    r0, r1 = _ink_rows(crop)
    assert r1 - r0 >= 18                                            # the digits are about 22 px tall


def test_table_rule_clear_of_the_digits_is_still_left_out_of_their_rows():
    img = np.full((48, 60), PAPER, np.uint8)
    cv2.putText(img, "43", (4, 38), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    img[3:5, :] = 120                                               # a rule above the digits, clear of them
    r0, r1 = _ink_rows(img.astype(np.float32))
    assert r0 > 5 and r1 - r0 <= 26


def test_digits_whose_foot_is_under_white_on_white_paper_are_refused_by_their_height():
    # "430" with a white layer over the foot of its digits on white paper: the layer is 1.02 of the
    # paper, OCR keeps a padded box of the full height (box test passes) and reads the upper half
    # ("186" came back as "196" in the stress test). The digits' own rows span half the card's.
    img, parsed = _three_rows()
    img = layer(img, 690, 121, 780, 136, alpha=0.88, grey=250)
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert n.box_height >= SHORT_BOX and n.bright_ratio <= BRIGHT_RATIO
    assert ex.phosphorus.value is None and n.glyph_height < SHORT_GLYPHS
    assert "digits are shorter than the card's other values" in n.detail


def test_three_clean_rows_in_one_font_keep_their_values():
    img, parsed = _three_rows()
    ex, notes = refuse_occluded(img, parsed)
    assert ex.phosphorus.value == 430.0
    assert notes["phosphorus"].glyph_height == pytest.approx(1.0, abs=0.06)
    assert notes["phosphorus"].faint_trace == 0.0


def test_faint_trace_of_a_digit_under_correction_fluid_is_refused():
    # "19.4" on grey paper (92% light) with a white layer at 0.75 over ".4"; OCR returns "19". The
    # layer is under every brightness limit, but the "4" still shows through it, digit-tall.
    img = layer(_dim(page("19.4"), 0.92), 742, 104, 790, 140, alpha=0.75, grey=250)
    parsed = _parsed(19.0)
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, 739.0, 140.0)
    ex, notes = refuse_occluded(img, parsed)
    n = notes["phosphorus"]
    assert ex.phosphorus.value is None and n.faint_trace >= FAINT_AREA
    assert n.bright_ratio <= BRIGHT_RATIO and n.stray_ink < STRAY_AREA


def test_paper_grain_beside_the_value_is_not_a_faint_trace():
    # Specks and grain a few pixels across, as faint as a trace, are not digit-tall.
    rng = np.random.default_rng(7)
    img = page().astype(np.int16)
    for _ in range(120):
        x, y = int(rng.integers(780, 830)), int(rng.integers(100, 140))
        img[y:y + 2, x:x + 2] -= 20
    img = np.clip(img, 0, 255).astype(np.uint8)
    assert faint_trace(img, BOX, 40.0) < FAINT_AREA
    assert refuse_occluded(img, _parsed(40.8))[0].phosphorus.value == 40.8


def test_a_whole_digit_whited_out_on_white_paper_is_beyond_any_test():
    # Documented limit: under a white layer at 0.95 the digit's trace keeps a local contrast of about
    # 0.04 and the layer is within 1.02 of white paper, so the page shows "19". This test pins the
    # limit so a change that claims to catch it has to prove it here.
    img = layer(page("19.4"), 742, 104, 790, 140, alpha=0.95, grey=250)
    parsed = _parsed(19.0)
    parsed.boxes["phosphorus"]["value"] = (700.0, 100.0, 739.0, 140.0)
    assert faint_trace(img, (700.0, 100.0, 739.0, 140.0), 40.0) < FAINT_AREA


def _confident(parsed: ParseResult, conf: float) -> ParseResult:
    parsed.notes["phosphorus"] = FieldNote(state="value", confidence=conf, printed_rating="medium",
                                           source_text="Phosphorus (P2O5)")
    return parsed


def test_value_under_a_light_layer_needs_a_confident_read():
    # A light grey layer (0.3 of grey 90) over "40.8" and the paper right beside it, short of the row's
    # reference paper: legible, and tests 1 to 4 pass, but OCR misreads under such layers at 0.83 to
    # 0.89. Read at 0.89 it is refused; at 0.99 it is kept.
    img = layer(page(), 668, 92, 834, 150, alpha=0.3, grey=90)
    ex, notes = refuse_occluded(img, _confident(_parsed(40.8), 0.89))
    n = notes["phosphorus"]
    assert n.paper_ratio >= OCCLUDED_RATIO and n.stray_ink < STRAY_AREA and n.faint_trace < FAINT_AREA
    assert ex.phosphorus.value is None and "OCR confidence 0.89" in n.detail and n.candidate == 40.8
    assert refuse_occluded(img, _confident(_parsed(40.8), 0.99))[0].phosphorus.value == 40.8


def test_clean_value_keeps_the_parsers_threshold():
    # No layer: a read at 0.89 passes the parser's 0.80 and nothing here asks for more.
    assert 0.89 < LAYER_CONF
    assert refuse_occluded(page(), _confident(_parsed(40.8), 0.89))[0].phosphorus.value == 40.8


# ------------------------------------------------------- the government card: a number against its unit's cell line

def _national(text: str = "480.00", tilt: float = 0.0, line: int = 150, rows: int = 3) -> tuple[np.ndarray, tuple]:
    """Three rows of a table, the value set right against the line of the unit cell, as the national card prints it.
    Returns the page and the box of the middle row's value."""
    img = np.full((300, 1200), PAPER, np.uint8)
    for r in range(rows):
        y = 92 + r * 56
        cv2.putText(img, "Nitrogen (N)", (150, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
        w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)[0][0]
        cv2.putText(img, text, (692 - w, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
        cv2.putText(img, "kg/ha", (708, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
    for y in range(30, 290):
        x = int(round(700 + tilt * (y - 140)))
        img[y, x:x + 2] = np.minimum(img[y, x:x + 2], line)
    w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)[0][0]
    return cv2.GaussianBlur(img, (0, 0), 0.8), (690.0 - w, 116.0, 694.0, 156.0)


def _nitrogen(value: float, box: tuple) -> ParseResult:
    p = _parsed(value)
    p.boxes = {"phosphorus": {"value": box, "label": [(150.0, 118.0, 350.0, 156.0)]}}
    return p


UNIT_WORD = Token("kg/ha", 706.0, 116.0, 794.0, 158.0, 0.99)


@pytest.mark.parametrize("tilt", [-0.10, -0.04, 0.0, 0.04, 0.10])
@pytest.mark.parametrize("line", [90, 150, 200])
def test_a_number_against_its_unit_cell_is_kept(tilt, line):
    img, box = _national(tilt=tilt, line=line)
    ex, notes = refuse_occluded(img, _nitrogen(480.0, box), tokens=[UNIT_WORD])
    assert ex.phosphorus.value == 480.0, notes["phosphorus"].detail


@pytest.mark.parametrize("alpha,grey", [(0.6, 90), (0.88, 140), (0.88, 60), (0.95, 140), (0.75, 40)])
def test_a_smudged_last_digit_beside_the_cell_line_is_refused(alpha, grey):
    img, (x0, y0, x1, y1) = _national()
    img = smudge(img, int(x1 - 24), int(y0), int(x1 + 6), int(y1), alpha, grey)
    ex, notes = refuse_occluded(img, _nitrogen(480.0, (x0, y0, x1 - 24, y1)), tokens=[UNIT_WORD])   # OCR read "480.0"
    assert ex.phosphorus.value is None, notes["phosphorus"]


@pytest.mark.parametrize("digit", ["1", "7", "0"])
def test_a_digit_ocr_left_out_beside_the_cell_line_is_refused(digit):
    img, (x0, y0, x1, y1) = _national(f"480.0{digit}")
    ex, _ = refuse_occluded(img, _nitrogen(480.0, (x0, y0, x1 - 22, y1)), tokens=[UNIT_WORD])
    assert ex.phosphorus.value is None


def test_only_a_line_that_runs_past_the_row_is_taken_off():
    img, box = _national()
    img[118:152, 700:702] = INK                    # as tall as a digit
    img[30:110, 696:706] = img[160:290, 696:706] = PAPER
    assert (lift_rules(img, box, 38.0) == img).all()
    whole, _ = _national()
    lifted = lift_rules(whole, box, 38.0)
    assert lifted[120:150, 698:705].min() > 0.95 * PAPER and whole[120:150, 698:705].min() < 200
    x0, y0, x1, y1 = (int(v) for v in box)
    assert (lifted[y0:y1, x0:x1 - 4] == whole[y0:y1, x0:x1 - 4]).all()    # never inside the value


def test_a_smudge_over_the_line_stays_dark_when_the_line_is_taken_off():
    img, box = _national()
    img = smudge(img, 670, 110, 730, 162, 0.88, 120)
    assert lift_rules(img, box, 38.0)[136, 696:708].max() < 0.75 * PAPER


def test_only_an_exact_unit_narrows_the_gap_beside_the_value():
    assert len(_units([Token(t, 0, 0, 9, 9, 0.99) for t in ("kg/ha", "ppm", "%", "dS/m", "mg/kg")])) == 5
    assert _units([Token(t, 0, 0, 9, 9, 0.99) for t in ("Skg/ha", "5kg/ha", "8%", "Low", "-", "l")]) == []


# ------------------------------------------------------------- OCR joined the number and its unit into one word

def _joined_rows(value: str = "160.19") -> tuple[np.ndarray, ParseResult]:
    """_three_rows with the unit right after each number, and boxes around both, as for the word "160.19kg/ha"."""
    img, parsed = _three_rows(p=value)
    for name, y, text in (("nitrogen", 52, "186"), ("phosphorus", 132, value), ("potassium", 212, "250")):
        w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)[0][0]
        cv2.putText(img, "kg/ha", (708 + w, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, INK, 2)
        end = 710.0 + w + cv2.getTextSize("kg/ha", cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)[0][0]
        parsed.boxes[name]["value"] = (700.0, y - 32.0, end, y + 8.0)
        parsed.boxes[name]["number"] = (700.0, y - 32.0, 694.0 + w, y + 8.0)
    return img, parsed


def test_a_clean_number_joined_to_its_unit_is_kept():
    img, parsed = _joined_rows()
    parsed.extraction.phosphorus.value = 160.19
    ex, notes = refuse_occluded(img, parsed)
    assert ex.phosphorus.value == 160.19, notes["phosphorus"].detail


@pytest.mark.parametrize("alpha,grey", [(0.95, 140), (0.88, 140), (0.95, 150)])
def test_a_band_over_the_foot_of_the_digits_is_not_hidden_by_a_clean_unit(alpha, grey):
    # Smudge test, 24 Dec: "160.19" came back as "160.1" at confidence 1.0. The ink test found the clean feet of
    # "kg/ha" in the lower half of the word, and on dim paper the band is still 0.81 of the row's paper.
    img, parsed = _joined_rows()
    x1 = int(parsed.boxes["phosphorus"]["number"][2]) + 8
    img = layer(_dim(img, 0.7), 698, 122, x1, 138, alpha=alpha, grey=grey)
    ex, notes = refuse_occluded(img, parsed)
    assert notes["phosphorus"].paper_ratio >= OCCLUDED_RATIO
    assert ex.phosphorus.value is None and notes["phosphorus"].ink_contrast < CONTRAST_RATIO


def test_whited_out_feet_are_not_hidden_by_a_clean_unit():
    img, parsed = _joined_rows()
    x1 = int(parsed.boxes["phosphorus"]["number"][2]) + 8
    img = layer(img, 698, 121, x1, 136, alpha=0.88, grey=250)
    ex, notes = refuse_occluded(img, parsed)
    assert ex.phosphorus.value is None and notes["phosphorus"].glyph_height < SHORT_GLYPHS
