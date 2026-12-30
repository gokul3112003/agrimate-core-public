"""The `agrimate` command line: exit codes, output and the eval regression gate."""
import json

import pytest
from typer.testing import CliRunner

from app.cli import app

runner = CliRunner()


@pytest.fixture(scope="module")
def card_files(tmp_path_factory, qa_cards):
    d = tmp_path_factory.mktemp("cards")
    pos, neg = d / "card.jpg", d / "bill.jpg"
    pos.write_bytes(qa_cards["positive"][0][0])
    neg.write_bytes(qa_cards["negative"][0])
    junk = d / "junk.jpg"
    junk.write_bytes(b"not an image at all")
    return {"pos": pos, "neg": neg, "junk": junk}


@pytest.fixture(scope="module")
def tiny_dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("synth")
    r = runner.invoke(app, ["synth", "--out", str(out), "--n", "3", "--seed", "9", "--split", "dev"])
    assert r.exit_code == 0, r.output
    return out


def test_profiles_lists_the_default():
    r = runner.invoke(app, ["profiles"])
    assert r.exit_code == 0
    assert "tn-rice-kharif-noyyal" in r.output


def test_no_args_shows_help():
    r = runner.invoke(app, [])
    assert "Usage" in r.output


def test_read_json(ocr_engine, card_files):
    r = runner.invoke(app, ["read", str(card_files["pos"]), "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.stdout)
    assert out["extraction"]["is_soil_test_report"] is True
    assert out["reader"]["engine"] == "rapidocr"


def test_read_text(ocr_engine, card_files):
    r = runner.invoke(app, ["read", str(card_files["pos"])])
    assert r.exit_code == 0, r.output
    assert "nitrogen" in r.output and "soil test report: True" in r.output


def test_read_junk_exits_2(card_files):
    r = runner.invoke(app, ["read", str(card_files["junk"])])
    assert r.exit_code == 2
    assert "error:" in r.output


def test_read_missing_file_exits_2(tmp_path):
    r = runner.invoke(app, ["read", str(tmp_path / "nope.jpg")])
    assert r.exit_code == 2


def test_read_unknown_engine_fails(card_files):
    r = runner.invoke(app, ["read", str(card_files["pos"]), "--engine", "magic"])
    assert r.exit_code != 0


def test_plan_on_card(ocr_engine, card_files):
    r = runner.invoke(app, ["plan", str(card_files["pos"]), "--area", "2", "--unit", "acre"])
    # 0 with a plan, or 1 with the questions to answer first; never a crash.
    assert r.exit_code in (0, 1), r.output
    assert ("Source:" in r.output) if r.exit_code == 0 else ("Answer these first" in r.output)


def test_plan_on_non_report_exits_1(ocr_engine, card_files):
    r = runner.invoke(app, ["plan", str(card_files["neg"])])
    assert r.exit_code == 1
    assert "No plan yet" in r.output


def test_plan_json_has_reader_block(ocr_engine, card_files):
    r = runner.invoke(app, ["plan", str(card_files["pos"]), "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.stdout)
    assert "reader" in out and "status" in out


def test_synth_writes_dataset(tiny_dataset):
    labels = (tiny_dataset / "labels.jsonl").read_text().splitlines()
    assert len(labels) == 3
    assert len(list((tiny_dataset / "images").glob("*.jpg"))) == 3
    meta = json.loads((tiny_dataset / "DATASET.json").read_text())
    assert meta["kind"] == "synthetic" and "Not evidence" in meta["note"]


def test_synth_rejects_unknown_split(tmp_path):
    r = runner.invoke(app, ["synth", "--out", str(tmp_path), "--n", "1", "--split", "train"])
    assert r.exit_code != 0


def test_eval_gate_passes_and_fails(ocr_engine, tiny_dataset, tmp_path):
    ok = runner.invoke(app, ["eval", str(tiny_dataset), "--out", str(tmp_path / "a"), "--max-silent-upper", "1.0"])
    assert ok.exit_code == 0, ok.output
    assert "silent errors" in ok.output
    assert list((tmp_path / "a").glob("*.json"))
    # With 3 cards the Wilson upper bound is far above 0.0001, so the gate must trip.
    bad = runner.invoke(app, ["eval", str(tiny_dataset), "--out", str(tmp_path / "b"),
                              "--max-silent-upper", "0.0001"])
    assert bad.exit_code == 1
    assert "FAIL" in bad.output


def test_eval_gate_fails_a_reader_that_reads_nothing(tiny_dataset, tmp_path, monkeypatch):
    """It makes no error, so the silent-error gate alone lets it through."""
    from app.eval import harness

    def blind(data, engine=None, tau=None):
        raise harness.InvalidImage("nothing found")

    monkeypatch.setattr(harness, "read_card", blind)
    gate = ["eval", str(tiny_dataset), "--out", str(tmp_path), "--max-silent-upper", "0.9"]
    assert runner.invoke(app, gate).exit_code == 0
    r = runner.invoke(app, [*gate, "--min-coverage", "0.85"])
    assert r.exit_code == 1 and "FAIL: only 0 of" in r.output


def test_peak_rss_mib_is_a_plausible_size():
    from app.cli import peak_rss_mib

    mib = peak_rss_mib()
    assert 10 < mib < 64 * 1024  # a running Python with numpy loaded, well under 64 GiB


def test_host_info_keeps_the_core_fingerprint_fields():
    from app.cli import host_info

    fp = host_info()
    for key in ("hostname", "os", "kernel", "wsl", "in_container", "python", "cpu_model", "logical_cpus", "ram_gib"):
        assert key in fp
    assert fp["cpu_model"] and fp["ram_gib"] and fp["ram_gib"] > 0


def test_disable_power_throttling_is_windows_only():
    import sys

    from app.cli import disable_power_throttling

    result = disable_power_throttling()
    assert result is None if sys.platform != "win32" else result in ("off", "unchanged")
