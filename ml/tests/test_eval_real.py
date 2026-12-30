"""Synthetic stand-ins exercise the real-study workflow without participant data."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from app.cli import app
from app.eval import harness

FIXTURE = Path(__file__).parent / "fixtures" / "real-card-study"


@pytest.fixture
def study(tmp_path):
    dataset, images = tmp_path / "dataset", tmp_path / "external-images"
    dataset.mkdir()
    images.mkdir()
    for path in FIXTURE.glob("*.jsonl"):
        (dataset / path.name).write_bytes(path.read_bytes())
    for path in (Path(__file__).parents[1] / "samples").glob("*.jpg"):
        data = path.read_bytes()
        (images / hashlib.sha256(data).hexdigest()).write_bytes(data)
    return dataset, images


def fake_reader(monkeypatch):
    monkeypatch.setattr(harness, "get_engine", lambda _: SimpleNamespace(name="fake", describe=lambda: {}))
    blank = harness._truth_extraction({"is_soil_test_report": True, "fields": {}})
    monkeypatch.setattr(harness, "read_card", lambda *a, **k: SimpleNamespace(extraction=blank))


def test_blinding_and_consent_skip(study, tmp_path, monkeypatch):
    dataset, images = study
    fake_reader(monkeypatch)
    consent = harness._jsonl(dataset / "consent.jsonl")
    # A denied card must never be opened, even if its image is missing.
    (images / consent[-1]["sha256"]).unlink()
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.name not in {"labels.jsonl", "agronomist.jsonl"}, "reference opened during prediction"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    sealed = tmp_path / "sealed.json"
    digest = harness.predict_real(dataset, images, sealed, seed=7)
    artifact = json.loads(sealed.read_text())
    assert len(artifact["predictions"]) == 4
    assert artifact["skipped_without_consent"] == 1
    assert len(digest) == 64
    assert ".jpg" not in sealed.read_text()
    second = tmp_path / "second.json"
    assert harness.predict_real(dataset, images, second, seed=7) == digest
    with pytest.raises(FileExistsError):
        harness.predict_real(dataset, images, sealed)


@pytest.mark.parametrize("total,accepted,silent,upper", [(10, 10, 0, 0.2775328), (10, 5, 1, 0.6244654)])
def test_known_wilson_counts(total, accepted, silent, upper):
    rates = harness._real_rates(total, accepted, silent)
    assert rates["coverage"]["n"] == total
    assert rates["refusal_rate"]["k"] == total - accepted
    assert rates["silent_error_rate"]["n"] == accepted
    assert rates["silent_error_rate"]["ci95"][1] == pytest.approx(upper, abs=1e-6)
    assert harness._real_rates(0, 0, 0)["coverage"]["ci95"] == [None, None]


def test_score_counts_errors_refusals_and_rater_disagreement(study, tmp_path, monkeypatch):
    dataset, images = study
    fake_reader(monkeypatch)
    sealed = tmp_path / "sealed.json"
    harness.predict_real(dataset, images, sealed)
    artifact = json.loads(sealed.read_text())
    references = harness._jsonl(dataset / "agronomist.jsonl")
    primary = {r["id"]: r for r in references if r["reviewer"] == "primary"}
    for row in artifact["predictions"]:
        row["fields"]["nitrogen"] = harness._truth_extraction({**primary[row["id"]], "is_soil_test_report": True}).nitrogen.model_dump()
    artifact["predictions"][0]["fields"]["nitrogen"]["value"] = 999
    # One disagreement, with both reviewers present.
    references[1]["fields"]["nitrogen"]["value"] += 1
    (dataset / "agronomist.jsonl").write_text(''.join(json.dumps(r)+'\n' for r in references))
    altered = tmp_path / "controlled.json"
    altered.write_text(json.dumps(artifact))
    digest = hashlib.sha256(altered.read_bytes()).hexdigest()
    result = harness.score_real(dataset, altered, digest)
    assert result["overall"]["coverage"]["n"] == 24
    assert result["overall"]["coverage"]["k"] == 4
    assert result["overall"]["refusal_rate"]["k"] == 20
    assert result["overall"]["silent_error_rate"]["k"] == 1
    assert result["overall"]["silent_error_rate"]["n"] == 4
    assert result["per_field"]["nitrogen"]["inter_rater_agreement"]["k"] == 3
    with pytest.raises(ValueError, match="seal mismatch"):
        harness.score_real(dataset, altered, "0" * 64)
    artifact["predictions"].pop()
    altered.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="cohort"):
        harness.score_real(dataset, altered, hashlib.sha256(altered.read_bytes()).hexdigest())


def test_cli_end_to_end_synthetic_fixture(study, tmp_path, ocr_engine, monkeypatch):
    dataset, images = study
    monkeypatch.setattr(harness, "get_engine", lambda _: ocr_engine)
    sealed = tmp_path / "sealed.json"
    runner = CliRunner()
    prediction = runner.invoke(app, ["eval-real", str(dataset), "--images", str(images), "--sealed", str(sealed)])
    assert prediction.exit_code == 0, prediction.output
    score = runner.invoke(app, ["score-real", str(dataset), "--sealed", str(sealed),
                                "--seal-sha256", prediction.stdout.strip()])
    assert score.exit_code == 0, score.output
    result = json.loads(score.stdout)
    assert result["cards"] == 4 and result["skipped_without_consent"] == 1
    assert set(result["per_field"]) == set(harness.DOSE + harness.DISPLAY)
    assert result["overall"]["coverage"]["k"] > 0
