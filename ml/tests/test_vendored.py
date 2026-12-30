"""scripts/check_vendored.py catches an edited copy of chakra_edge_core (ADR-0006)."""
import importlib.util
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("check_vendored", ROOT / "scripts" / "check_vendored.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_vendored_copy_matches_record():
    assert _load().main() == 0


def test_edited_vendored_file_is_caught(tmp_path, monkeypatch):
    mod = _load()
    copy = tmp_path / "chakra_edge_core"
    shutil.copytree(mod.DEST, copy, ignore=shutil.ignore_patterns("__pycache__"))
    f = copy / "abstain.py"
    f.write_text(f.read_text() + "\n# local edit\n")
    monkeypatch.setattr(mod, "DEST", copy)
    assert mod.main() == 1


def test_missing_vendored_file_is_caught(tmp_path, monkeypatch):
    mod = _load()
    copy = tmp_path / "chakra_edge_core"
    shutil.copytree(mod.DEST, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "stats.py").unlink()
    monkeypatch.setattr(mod, "DEST", copy)
    assert mod.main() == 1
