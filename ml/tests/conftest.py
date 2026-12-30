import sys
from pathlib import Path

# Tests import the service the same way main.py does: `from app.soil import ...`
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

# Seeds for QA cards sit outside the dev (1,000,000+) and test (2,000,000+) eval splits.
QA_SEED_OFFSET = 3_000_000


@pytest.fixture(scope="session")
def ocr_engine():
    """One RapidOCR engine for the whole run; model load takes about a second."""
    pytest.importorskip("rapidocr")
    from app.reader.engines import RapidOcrEngine

    return RapidOcrEngine()


@pytest.fixture(scope="session")
def qa_cards():
    """Four synthetic soil cards and one negative (not a soil report), each with its label."""
    from app.synth.cards import find_fonts, make_card

    fonts = find_fonts()
    positive, negative, seed = [], None, QA_SEED_OFFSET
    while len(positive) < 4 or negative is None:
        data, label = make_card(seed, fonts)
        if label["is_soil_test_report"]:
            if len(positive) < 4:
                positive.append((data, label))
        elif negative is None:
            negative = (data, label)
        seed += 1
    return {"positive": positive, "negative": negative}
