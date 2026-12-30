"""The image scan accepts known holes in the FFmpeg libraries inside OpenCV's wheel (scripts/scan_report.py), because
only OpenCV's video functions call them. That holds as long as nothing here opens a video."""
import re
from pathlib import Path

import rapidocr

ML = Path(__file__).resolve().parents[1]
VIDEO = re.compile(r"VideoCapture|VideoWriter|videoio|CAP_FFMPEG")


def test_nothing_opens_a_video():
    files = [ML / "main.py"]
    for folder in (ML / "app", ML / "vendor", Path(rapidocr.__file__).parent):
        found = list(folder.rglob("*.py"))
        assert found, folder
        files += found
    assert [str(f) for f in files if VIDEO.search(f.read_text(encoding="utf-8"))] == []
