"""Synthetic card generator: deterministic, splits never overlap, labels agree with the normaliser."""
import hashlib
import json
from pathlib import Path

import pytest

from app.soil.models import ExtractedValue
from app.soil.normalize import normalize_nutrient
from app.synth.cards import SPLIT_OFFSET, make_card, write_dataset


def test_same_seed_same_card():
    a, la = make_card(4242)
    b, lb = make_card(4242)
    assert a == b and la == lb


def test_different_seed_different_card():
    assert make_card(4242)[0] != make_card(4243)[0]


def test_dev_and_test_seeds_never_overlap(tmp_path):
    seeds = {}
    for split in ("dev", "test"):
        write_dataset(tmp_path / split, 5, seed=1, split=split)
        rows = [json.loads(x) for x in (tmp_path / split / "labels.jsonl").read_text().splitlines()]
        assert all(r["id"].startswith(f"{split}-1-") and r["split"] == split for r in rows)
        seeds[split] = {r["seed"] for r in rows}
    assert not seeds["dev"] & seeds["test"]
    # The offsets leave room for 100 seeds of 10,000 cards each before they could collide.
    assert SPLIT_OFFSET["test"] - SPLIT_OFFSET["dev"] >= 100 * 10_000


def test_unknown_split_rejected(tmp_path):
    with pytest.raises(ValueError):
        write_dataset(tmp_path, 1, seed=1, split="train")


def test_unknown_layout_rejected():
    with pytest.raises(ValueError, match="layout"):
        make_card(1, layout="official")


# --------------------------------------------------------------------------- the government card, redrawn


def test_national_cards_are_labelled_as_drawn_and_never_as_real(tmp_path):
    write_dataset(tmp_path, 2, seed=1, split="dev", layout="national")
    about = json.loads((tmp_path / "DATASET.json").read_text())
    assert about["kind"] == "synthetic" and about["generator"] == "synth-cards-national/0.1"
    assert "Not evidence of accuracy on real cards" in about["note"]
    rows = [json.loads(x) for x in (tmp_path / "labels.jsonl").read_text().splitlines()]
    assert {r["generator"] for r in rows} == {"synth-cards-national/0.1"}


def test_national_card_is_the_same_for_the_same_seed():
    assert make_card(4242, layout="national") == make_card(4242, layout="national")
    assert make_card(4242, layout="national")[0] != make_card(4242)[0]


def test_lowered_cards_print_every_p_and_k_row_as_the_oxide(tmp_path):
    write_dataset(tmp_path, 2, seed=1, split="dev", layout="lowered")
    assert json.loads((tmp_path / "DATASET.json").read_text())["generator"] == "synth-cards-lowered/0.1"
    cards = [make_card(seed, layout="lowered")[1]["fields"] for seed in range(20)]
    cards = [fields for fields in cards if fields]  # some drawn pages are no soil report and have no rows
    assert len(cards) >= 15
    for fields in cards:
        assert "P2O5" in fields["phosphorus"]["label"] and "K2O" in fields["potassium"]["label"], fields


def test_national_values_follow_the_published_quartiles():
    """345,288 real records: half of the drawn values must lie between the 25th and 75th percentile, half below the median."""
    import random

    from app.synth import cards

    rng = random.Random(11)
    drawn = [cards._national_values(rng) for _ in range(3000)]
    for field, (low, middle, high) in cards.NATIONAL_QUARTILES.items():
        values = [d[field]["printed"] for d in drawn]
        if field == "nitrogen":
            zeros = sum(v == 0 for v in values) / len(values)
            assert abs(zeros - cards.NATIONAL_ZERO_NITROGEN) < 0.02
            values = [v for v in values if v]
        inside = sum(low <= v <= high for v in values) / len(values)
        below = sum(v < middle for v in values) / len(values)
        # The real spread is not symmetric, the drawn one is, so this is a wide gate on purpose.
        assert 0.42 < inside < 0.58 and 0.42 < below < 0.58, (field, inside, below)


def test_national_truth_matches_the_normaliser():
    """Same units and factors as the app, and a printed 0 for nitrogen is "not tested", never a value."""
    zeros = checked = 0
    for seed in range(5_000_000, 5_000_030):
        _, label = make_card(seed, layout="national")
        for f in ("nitrogen", "phosphorus", "potassium"):
            t = label["fields"].get(f)
            if not t:
                continue
            n = normalize_nutrient(f, ExtractedValue(printed_label=t["label"], value=t["value"], unit=t["unit"], legible=True),
                                   confirmed=True)
            if t["value"] == 0:
                assert n.value is None, (seed, f)
                zeros += 1
            else:
                assert n.value is not None and abs(n.value - t["kg_ha"]) <= 0.15, (seed, f, t, n.value)
                checked += 1
    assert checked > 50 and zeros >= 1


def test_label_kg_ha_matches_the_normaliser():
    """The generator's truth (kg_ha) and the app's normaliser must agree, or eval scores are meaningless."""
    checked = 0
    for seed in range(5_000_000, 5_000_030):
        _, label = make_card(seed)
        for f in ("nitrogen", "phosphorus", "potassium"):
            t = label["fields"].get(f)
            if not t:
                continue
            ev = ExtractedValue(printed_label=t["label"], value=t["value"], unit=t["unit"], legible=True)
            n = normalize_nutrient(f, ev, confirmed=True)
            if t["unit"] is None:
                assert n.value is None, (seed, f, t)  # no unit printed: the app must not guess
                continue
            assert n.value is not None, (seed, f, t, n)
            assert abs(n.value - t["kg_ha"]) <= 0.15, (seed, f, t, n.value)
            checked += 1
    assert checked > 50


def test_font_list_is_fixed_not_whatever_is_installed(tmp_path, monkeypatch):
    """TEST_REPORT #17: the generator used to pick from the fonts it found, so one seed drew a
    different card on CI, in the Docker image and on the Aspire 7. Now the list is fixed."""
    from app.synth import cards

    fonts = cards.find_fonts()
    assert [(Path(f.regular).name, Path(f.bold).name) for f in fonts] == cards.CARD_FONTS
    # A machine missing one of them gets an error that names it, never a smaller list.
    only = tmp_path / "fonts"
    only.mkdir()
    for f in fonts[:2]:
        (only / Path(f.regular).name).write_bytes(Path(f.regular).read_bytes())
    monkeypatch.setattr(cards, "_FONT_DIRS", [str(only)])
    with pytest.raises(RuntimeError, match="LiberationSans-Regular.ttf"):
        cards.find_fonts()


# The published test set was drawn with Ubuntu 24.04's builds of the CARD_FONTS files (as on CI).
# Debian's builds of the same font versions (the Docker image) differ byte for byte, so glyph
# pixels differ there while the card content (layout, values, smudges) is the same.
PUBLISHED_FONTS_SHA256 = "1d62d9e45b5ec43bf329d239fdfbcecc99e7b0b671732e0a7d99816cea8e0734"
PUBLISHED_LABELS_SHA256 = "c966b2fea08c576913ed4622917f55847267ec7f42b42c3b601a6bce9f8dce06"
PUBLISHED_SEEDS = [SPLIT_OFFSET["test"] + 1 * 10_000 + i for i in (0, 1, 2, 7, 13)]


def _fonts_fingerprint() -> str:
    from app.synth import cards

    h = hashlib.sha256()
    for name in sorted({n for pair in cards.CARD_FONTS for n in pair}):
        h.update(hashlib.sha256(Path(cards._font_path(name)).read_bytes()).digest())
    return h.hexdigest()


def test_a_seed_draws_the_same_card_content_on_every_machine():
    """TEST_REPORT #17: one seed used to draw a different card on CI, the Docker image and the
    Aspire 7. The content (layout, fonts chosen, values, smudges) must now agree everywhere."""
    h = hashlib.sha256()
    for seed in PUBLISHED_SEEDS:
        _, label = make_card(seed)
        h.update(json.dumps(label, sort_keys=True).encode())
    assert h.hexdigest() == PUBLISHED_LABELS_SHA256


def test_published_eval_cards_redraw_byte_for_byte():
    """The test split behind the README's numbers comes back bit-identical from its seeds.

    Needs the same font files as the published run (Ubuntu builds, as on CI). Elsewhere the card
    content is checked by the test above and the pixels are not comparable, so this skips.
    """
    if _fonts_fingerprint() != PUBLISHED_FONTS_SHA256:
        pytest.skip("font files are other builds than the published set's (e.g. Debian in the Docker image)")
    results = Path(__file__).resolve().parents[1] / "eval" / "results" / "2026-12-04-synthetic-test-rapidocr.json"
    ds = json.loads(results.read_text())["dataset"]
    assert ds["split"] == "test" and ds["seed"] == 1
    for seed, i in zip(PUBLISHED_SEEDS, (0, 1, 2, 7, 13)):
        data, _ = make_card(seed)
        assert hashlib.sha256(data).hexdigest() == ds["images_sha256"][f"test-1-{i:04d}"], f"test-1-{i:04d}"
