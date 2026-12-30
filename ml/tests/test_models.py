"""ml/models/MODELS.md names the source and licence of every model file. A new rapidocr can bring other files, whose
licence nobody has read yet (ADR-0008)."""
import hashlib
import re
from pathlib import Path

import rapidocr


def test_the_model_files_are_the_ones_whose_licence_was_read():
    record = (Path(__file__).resolve().parents[1] / "models/MODELS.md").read_text(encoding="utf-8")
    listed = dict(re.findall(r"^\| `([^`]+\.onnx)` \|.*\| `([0-9a-f]{64})` \|$", record, re.M))
    shipped = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(rapidocr.__file__).parent.rglob("*.onnx")}
    assert len(shipped) == 3 and shipped == listed
