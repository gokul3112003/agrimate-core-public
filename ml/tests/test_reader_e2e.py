"""End to end: image bytes through OpenCV, RapidOCR and the parser.

The property under test is the one that matters to a farmer: a value the reader
returns is the value printed on the card, or the reader returns nothing for that
field and says why. A refusal is acceptable; a wrong number is not.
"""
import io
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from app.eval.harness import DISPLAY, DOSE, _correct, _plan
from app.reader.preprocess import MAX_PIXELS, InvalidImage
from app.reader.reader import read_card


def silent_errors(result, label) -> list[str]:
    out = []
    for f in DOSE + DISPLAY:
        read = getattr(result.extraction, f)
        if read.value is None or not read.legible:
            continue
        truth = label["fields"].get(f)
        if truth is None or not truth["legible"]:
            out.append(f"{f}: read {read.value} but the card shows no legible value")
        elif not _correct(f, read, truth):
            out.append(f"{f}: read {read.value} {read.unit}, card shows {truth['value']} {truth['unit']}")
    return out


def test_positive_cards_no_wrong_values(ocr_engine, qa_cards):
    read_dose = 0
    for data, label in qa_cards["positive"]:
        r = read_card(data, engine=ocr_engine, tau=0.80)
        assert silent_errors(r, label) == [], f"seed {label['seed']}"
        assert r.extraction.is_soil_test_report, f"seed {label['seed']} not recognised as a report"
        read_dose += sum(getattr(r.extraction, f).value is not None for f in DOSE)
        # Every field the reader did not return carries a reason.
        for f in DOSE + DISPLAY:
            if getattr(r.extraction, f).value is None:
                assert r.fields[f]["state"] in ("absent", "refused"), (f, r.fields[f])
                if r.fields[f]["state"] == "refused":
                    assert r.fields[f]["reason"], (f, r.fields[f])
    # Coverage floor: refusing everything would pass the check above, so require most reads.
    assert read_dose >= 9, f"only {read_dose}/12 dose fields read"


def test_smudged_fields_never_get_a_value(ocr_engine):
    """Every NPK value the label marks as smudged comes back empty, on the first 8 smudged cards."""
    from app.synth.cards import find_fonts, make_card

    fonts = find_fonts()
    found = 0
    for seed in range(3_100_000, 3_101_000):
        data, label = make_card(seed, fonts)
        smudged = [f for f, t in label["fields"].items() if not t["legible"]]
        if not smudged:
            continue
        r = read_card(data, engine=ocr_engine)
        for f in smudged:
            assert getattr(r.extraction, f).value is None, (
                f"seed {seed}: {f} was smudged but read as {getattr(r.extraction, f).value}")
        found += 1
        if found == 8:
            break
    assert found == 8


@pytest.mark.parametrize("seed,field,printed", [(3_100_001, "phosphorus", 40.8), (3_100_087, "potassium", 116)])
def test_value_read_through_a_smudge_is_refused(ocr_engine, seed, field, printed):
    """TEST_REPORT #17, the Aspire 7 failure. These cards are drawn with only the two DejaVu
    fonts (the font list the old generator found in the Docker image). OCR reads the printed
    value through the translucent smudge at confidence 1.0; the reader must still refuse it,
    because the paper under the value is dark, and keep the reading only as a candidate."""
    from app.synth.cards import Fonts, find_fonts, make_card

    by_name = {Path(f.regular).name: f for f in find_fonts()}
    dejavu = [by_name["DejaVuSans.ttf"], by_name["DejaVuSerif.ttf"]]
    data, label = make_card(seed, [Fonts(f.regular, f.bold) for f in dejavu])
    assert not label["fields"][field]["legible"] and label["fields"][field]["value"] == printed
    r = read_card(data, engine=ocr_engine)
    assert getattr(r.extraction, field).value is None
    note = r.fields[field]
    assert note["state"] == "flagged" and note["reason"] == "low_confidence", note
    assert "darkened patch" in note["detail"] and note["paper_ratio"] < 0.70, note
    assert note["candidate"] == printed and note["confidence"] >= 0.80  # the OCR was sure; the page says no
    assert _plan(r.extraction).status != "plan"  # a missing dose value is asked for, never assumed


def test_negative_document_gets_no_plan(ocr_engine, qa_cards):
    data, label = qa_cards["negative"]
    r = read_card(data, engine=ocr_engine)
    assert all(getattr(r.extraction, f).value is None for f in DOSE) or not r.extraction.is_soil_test_report
    assert _plan(r.extraction).status != "plan"


def test_reader_block_shape(ocr_engine, qa_cards):
    data, _ = qa_cards["positive"][0]
    b = read_card(data, engine=ocr_engine).block()
    for k in ("name", "engine", "tau", "card_found", "skew_deg", "row_skew_deg", "table_header_found",
              "fields", "timings_ms", "models"):
        assert k in b
    assert b["engine"] == "rapidocr"
    assert set(b["timings_ms"]) >= {"preprocess", "ocr", "parse", "total"}


def test_pdf_gives_same_reads_as_photo(ocr_engine, qa_cards):
    data, label = qa_cards["positive"][1]
    buf = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").save(buf, format="PDF", resolution=200)
    r_pdf = read_card(buf.getvalue(), engine=ocr_engine)
    assert "pdf_render" in r_pdf.timings_ms
    assert silent_errors(r_pdf, label) == []
    assert r_pdf.extraction.is_soil_test_report


def test_tau_env_var_is_used(ocr_engine, qa_cards, monkeypatch):
    data, _ = qa_cards["positive"][0]
    monkeypatch.setenv("AGRIMATE_READER_TAU", "0.99")
    strict = read_card(data, engine=ocr_engine)
    assert strict.tau == 0.99
    monkeypatch.setenv("AGRIMATE_READER_TAU", "not-a-number")
    assert read_card(data, engine=ocr_engine).tau == 0.80  # bad value falls back to the default


# ----------------------------------------------------------------- hostile and broken input


@pytest.mark.parametrize("data", [b"", b"\x00", b"hello world, not an image", bytes(range(256)) * 16],
                         ids=["empty", "one-byte", "text", "random"])
def test_garbage_is_invalid_image(ocr_engine, data):
    with pytest.raises(InvalidImage):
        read_card(data, engine=ocr_engine)


def test_decompression_bomb_refused_before_full_decode(ocr_engine):
    side = int((MAX_PIXELS * 1.2) ** 0.5)
    ok, png = cv2.imencode(".png", np.zeros((side, side), np.uint8))  # ~48 MP, a few KB compressed
    assert ok and len(png) < 2_000_000
    with pytest.raises(InvalidImage, match="too large"):
        read_card(png.tobytes(), engine=ocr_engine)


def test_truncated_jpeg_fails_safe(ocr_engine, qa_cards):
    data, label = qa_cards["positive"][2]
    try:
        r = read_card(data[: len(data) // 3], engine=ocr_engine)
    except InvalidImage:
        return
    assert silent_errors(r, label) == []


@pytest.mark.parametrize("data", [b"%PDF-1.4\n garbage", b"%PDF-"], ids=["broken", "header-only"])
def test_broken_pdf_is_invalid_image(ocr_engine, data):
    with pytest.raises(InvalidImage):
        read_card(data, engine=ocr_engine)


def test_pdf_with_no_pages(ocr_engine):
    pdfium = pytest.importorskip("pypdfium2")
    buf = io.BytesIO()
    pdfium.PdfDocument.new().save(buf)
    with pytest.raises(InvalidImage):
        read_card(buf.getvalue(), engine=ocr_engine)


@pytest.mark.parametrize("shape", [(1, 1, 3), (40, 40, 3), (1200, 900, 3)], ids=["1px", "tiny", "blank"])
def test_blank_images_are_not_reports(ocr_engine, shape):
    ok, jpg = cv2.imencode(".jpg", np.full(shape, 255, np.uint8))
    r = read_card(jpg.tobytes(), engine=ocr_engine)
    assert not r.extraction.is_soil_test_report
    assert _plan(r.extraction).status != "plan"


def test_recommendation_line_is_never_read_as_the_soil_value(ocr_engine):
    """CI eval regression (seed 3, card test-3-0056): K printed 263 kg/ha was read as
    "Potassium 27 kg/acre" from the fertilizer recommendation line under the table."""
    from app.synth.cards import find_fonts, make_card

    data, label = make_card(2_030_056, find_fonts())
    r = read_card(data, engine=ocr_engine, tau=0.80)
    assert silent_errors(r, label) == []
    assert r.extraction.potassium.value in (None, 263)


def test_demo_samples_read_as_labelled(ocr_engine):
    """The committed sample cards drive the stage demo (scripts/demo). Each one must read as its
    label says: no wrong value anywhere, a plan for the clean cards, a stained card asks for the
    stained value only and in the unit the card prints, the card whose formula OCR gets wrong asks
    which form it prints, and the receipt gets no plan."""
    import json

    samples = Path(__file__).resolve().parent.parent / "samples"
    labels = json.loads((samples / "labels.json").read_text())
    stains = {"synthetic-card-4-stain.jpg": "potassium", "synthetic-card-5-ppm-stain.jpg": "phosphorus"}
    assert set(stains) <= set(labels)
    for name, label in labels.items():
        r = read_card((samples / name).read_bytes(), engine=ocr_engine)
        assert silent_errors(r, label) == [], name
        plan = _plan(r.extraction)
        status = plan.status
        if not label["is_soil_test_report"]:
            assert status != "plan", name
            continue
        if name == "synthetic-card-6-lowered.jpg":
            assert [(q.field, q.unit, q.basis) for q in plan.questions] == [("phosphorus", "kg/ha", None)], name
            continue
        stained = [f for f, t in label["fields"].items() if not t["legible"]]
        if stained:
            field = stains[name]
            assert stained == [field], name
            for f in ("nitrogen", "phosphorus", "potassium"):
                assert (getattr(r.extraction, f).value is None) == (f == field), (name, f)
            unit = "ppm" if label["fields"][field]["unit"] == "ppm" else "kg/ha"
            assert [(q.field, q.unit) for q in plan.questions] == [(field, unit)], name
            assert status == "needs_input", name
        else:
            assert status == "plan", name


# --- P2O5 and K2O with small lowered digits ----------------------------------------------------------------------------
# Formulas are normally set so. OCR gives the digits back as "P_2O{", "P2Os" or not at all, and the reader before
# offline-reader/0.4 then took the oxide for the element: 28 kg/ha of P2O5 became 28 kg/ha of P, 2.29 times too much, and
# the plan left out fertilizer the soil needs. It read 8 of these 12 rows wrong.
LOWERED = (2_030_007, 2_030_014, 2_030_015, 2_030_016, 2_030_026, 2_030_027)


def test_an_oxide_with_small_digits_is_never_taken_for_the_element(ocr_engine):
    from app.synth.cards import find_fonts, make_card

    fonts, read = find_fonts(), 0
    for seed in LOWERED:
        data, label = make_card(seed, fonts, layout="lowered")
        r = read_card(data, engine=ocr_engine)
        assert silent_errors(r, label) == [], f"seed {seed}"
        read += sum(getattr(r.extraction, f).value is not None for f in ("phosphorus", "potassium"))
    assert read >= 8, f"only {read} of 12 read"   # asking about every row would pass the check above


# --- a clear number is never turned upside down ----------------------------------------------------------------------
# RapidOCR's direction step guesses "0 or 180 degrees" for every text line on its own. On this synthetic card it flipped
# the clearly printed 398, which then reads as 868 with a confidence of 0.99. The reader straightens the page first, so
# no line on it may be flipped alone.
CLEAR_398 = Path(__file__).parent / "fixtures" / "synthetic-card-clear-398.jpg"


def test_a_clear_number_is_not_read_upside_down(ocr_engine):
    r = read_card(CLEAR_398.read_bytes(), engine=ocr_engine)
    assert r.extraction.potassium.value == 398.0, r.fields["potassium"]


def test_an_upside_down_photo_gives_no_values(ocr_engine):
    """166 upside down is 991: a photo the wrong way round must lead to a question, never to numbers."""
    samples = Path(__file__).parents[1] / "samples"
    for name in ("synthetic-card-1.jpg", "synthetic-card-3-p2o5.jpg"):
        img = cv2.rotate(cv2.imread(str(samples / name)), cv2.ROTATE_180)
        r = read_card(cv2.imencode(".jpg", img)[1].tobytes(), engine=ocr_engine)
        assert [f for f in DOSE + DISPLAY if getattr(r.extraction, f).value is not None] == [], name
