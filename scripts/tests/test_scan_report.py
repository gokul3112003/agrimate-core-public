"""The verdict of the image scan: the failure cases are the point, a check that cannot fail is no check."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scan_report  # noqa: E402


def _match(vuln, severity, state, versions=(), name="libssl3", version="1", paths=("/lib/x.so",)):
    return {"vulnerability": {"id": vuln, "severity": severity, "fix": {"state": state, "versions": list(versions)}},
            "artifact": {"name": name, "version": version, "locations": [{"path": p} for p in paths]}}


@pytest.mark.parametrize("severity,state,versions,passes", [
    ("Critical", "fixed", ["2"], False),
    ("High", "fixed", ["2"], False),
    ("High", "wont-fix", [], True),
    ("Critical", "not-fixed", [], True),
    ("Medium", "fixed", ["2"], True),
])
def test_only_what_an_update_would_remove_fails_the_scan(severity, state, versions, passes):
    lines, ok = scan_report.summarize({"matches": [_match("CVE-1", severity, state, versions)]})
    assert ok is passes
    assert any("CVE-1" in line for line in lines) or severity == "Medium"  # never hidden when serious


def test_scan_counts_a_finding_once_per_package():
    m = _match("CVE-1", "High", "fixed", ["2"])
    lines, _ = scan_report.summarize({"matches": [m, m, _match("CVE-1", "High", "fixed", ["2"], name="libcrypto3")]})
    assert lines[0] == "  high 2 (2 with a fix)"


WHEEL = "/usr/local/lib/python3.12/site-packages/opencv_python_headless.libs/libavcodec.so"


@pytest.mark.parametrize("version,paths,passes", [
    ("9.0.2", [WHEEL], True),
    ("9.0.3", [WHEEL], False),                          # an exception ends with the next version
    ("9.0.2", ["/usr/bin/ffmpeg"], False),              # the same package anywhere else is not covered
    ("9.0.2", [WHEEL, "/usr/bin/ffmpeg"], False),
    ("9.0.2", [], False),
])
def test_an_exception_covers_one_version_in_one_place(version, paths, passes):
    lines, ok = scan_report.summarize({"matches": [
        _match("CVE-1", "Critical", "fixed", ["9.1"], "ffmpeg", version, paths)]})
    assert ok is passes
    assert lines[0] == "  critical 1 (1 with a fix)"    # still counted
    assert any(line.startswith("  accepted: 1 critical or high in ffmpeg") for line in lines) is passes


def test_an_exception_hides_nothing_else():
    lines, ok = scan_report.summarize({"matches": [
        _match("CVE-1", "Critical", "fixed", ["9.1"], "ffmpeg", "9.0.2", [WHEEL]), _match("CVE-2", "High", "fixed", ["2"])]})
    assert not ok and any("CVE-2 in libssl3" in line for line in lines)
