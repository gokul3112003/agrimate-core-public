"""ADR-0005: the reader makes no outside request, including ONNX Runtime's own.

Official onnxruntime builds (1.32.0 here) send usage telemetry to Microsoft
(mobile.events.data.microsoft.com) unless ORT_DISABLE_TELEMETRY is set before onnxruntime is
first imported; setting it later does nothing. That traffic comes from native code, so the socket
patch in test_no_network.py cannot see it. The same switch also stops ONNX Runtime writing a device
ID to ~/.cache/Microsoft/DeveloperTools/.onnxruntime the moment a session opens, which is what
these tests look for, in a throwaway HOME and a fresh interpreter for each entry point.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ML = Path(__file__).resolve().parents[1]
DEVICE_ID_DIR = Path(".cache/Microsoft/DeveloperTools/.onnxruntime")
SAMPLE = ML / "samples" / "synthetic-card-3-p2o5.jpg"


# ONNX Runtime also switches itself off on CI (it reads GITHUB_ACTIONS and TF_BUILD), and keeps the
# device ID under XDG_CACHE_HOME when that is set. Without these the tests would pass on CI whatever
# the code does, so each check runs as on a farmer's or judge's laptop.
CI_AND_CACHE_VARS = ("ORT_DISABLE_TELEMETRY", "GITHUB_ACTIONS", "TF_BUILD", "CI", "XDG_CACHE_HOME")


def _python(code: str, home: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in CI_AND_CACHE_VARS}
    env.update(HOME=str(home), PYTHONPATH=str(ML))
    subprocess.run([sys.executable, "-c", code], cwd=ML, env=env, check=True, timeout=180)


@pytest.mark.parametrize("entry", ["app.reader.engines", "main", "app.cli"])
def test_entry_points_turn_off_onnxruntime_telemetry(tmp_path, entry):
    pytest.importorskip("rapidocr")
    _python(f"import {entry}\n"
            "import sys\n"
            "from app.reader.engines import RapidOcrEngine\n"
            "from app.reader.reader import read_card\n"
            f"read_card(open({str(SAMPLE)!r}, 'rb').read(), engine=RapidOcrEngine())\n"
            "assert 'onnxruntime' in sys.modules, 'the read never opened an ONNX Runtime session'",
            tmp_path)
    assert not (tmp_path / DEVICE_ID_DIR).exists(), \
        f"importing {entry} first left ONNX Runtime telemetry on (it wrote a device ID)"


def test_control_onnxruntime_alone_has_telemetry_on(tmp_path):
    """Without the switch the same check does fire, so the test above can fail. If a new
    onnxruntime stops writing the device ID, re-check how it reports usage before changing this."""
    pytest.importorskip("rapidocr")
    _python("import pathlib, rapidocr, onnxruntime as ort\n"
            "m = sorted(pathlib.Path(rapidocr.__file__).parent.rglob('*.onnx'))[0]\n"
            "ort.InferenceSession(str(m), providers=['CPUExecutionProvider'])", tmp_path)
    assert (tmp_path / DEVICE_ID_DIR).exists()
