"""The licence check of the images we ship: what it must refuse, and that no exception outlives its package."""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import licence_report  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _package(name, *licences, kind="npm", files=()):
    return {"name": name, "version": "1", "type": kind, "licenses": [{"value": v, "spdxExpression": v} for v in licences],
            "metadata": {"files": [{"path": p} for p in files]}}


def _run(*packages, image="agrimate-prod-api"):
    return licence_report.report(image, {"artifacts": list(packages)})


@pytest.mark.parametrize("kind,licence,passes", [
    ("npm", "MIT", True),
    ("npm", "MIT OR GPL-3.0-only", True),               # the choice is ours
    ("npm", "MIT AND LGPL-3.0-or-later", False),        # what sharp's image library had
    ("npm", "LGPL-3.0-or-later", False),
    ("python", "MIT License", True),
    ("python", "GPL-2.0-only", False),
    ("python", "MPL-2.0", False),                       # only with a named exception
    ("python", "Some licence of my own", False),
    ("python", "(MIT OR GPL-2.0-only) AND GPL-2.0-only", False),
    ("deb", "GPL-2.0-only", True),
    ("apk", "AGPL-3.0-or-later", False),
    ("deb", "CC-BY-NC-4.0", False),
    ("apk", "SSPL-1.0", False),
    ("go-module", "MIT", False),                        # a kind nobody has thought about
])
def test_each_kind_of_package_has_its_rule(kind, licence, passes):
    lines, _, ok = _run(_package("thing", licence, kind=kind))
    assert ok is passes
    assert any("thing" in line for line in lines) is not passes


@pytest.mark.parametrize("kind", ["npm", "python", "deb", "apk", "binary"])
def test_a_package_without_a_licence_fails(kind):
    assert not _run(_package("thing", kind=kind))[2]
    assert not _run(_package("thing", "sha256:abc", kind=kind))[2]      # syft could not name the text
    assert _run(_package("libgcc-s1", "sha256:abc", kind="deb"))[2]


def test_one_bad_licence_among_good_ones_is_enough():
    assert not _run(_package("a", "MIT"), _package("b", "MIT", "GPL-3.0-only"))[2]


def test_an_empty_list_is_not_a_pass():
    lines, _, ok = _run()
    assert not ok and "nothing was checked" in lines[1]


def test_a_library_inside_a_wheel_must_be_known():
    geos = "../../shapely.libs/libgeos-0a1b2c3d.so.3.14.0"
    lines, full, ok = _run(_package("shapely", "BSD-3-Clause", kind="python", files=[geos, "shapely/lib.so"]))
    assert ok and "library geos (inside shapely): LGPL-2.1-only" in full
    lines, _, ok = _run(_package("wheel", "MIT", kind="python", files=["wheel.libs/libx264-0a1b2c3d.so.164"]))
    assert not ok and any("x264, a library inside wheel" in line for line in lines)


def test_an_exception_counts_in_one_image_and_ends_with_its_package():
    both = [_package("certifi", "MPL-2.0", kind="python"), _package("tqdm", "MPL-2.0 AND MIT", kind="python")]
    assert _run(*both, image="agrimate-build-42-prod-ml")[2]
    assert not _run(*both, image="agrimate-prod-api")[2]
    lines, _, ok = _run(both[0], image="agrimate-prod-ml")
    assert not ok and any("tqdm is no longer needed" in line for line in lines)


def test_the_list_is_written_and_the_exit_code_says_the_verdict(tmp_path, capsys):
    source, target = tmp_path / "sbom.json", tmp_path / "list.txt"
    source.write_text(json.dumps({"artifacts": [_package("a", "MIT"), _package("b", "GPL-3.0-only")]}), encoding="utf-8")
    assert licence_report.main(["agrimate-prod-api", str(source), str(target)]) == 1
    assert target.read_text(encoding="utf-8").splitlines() == ["npm     a 1: MIT", "npm     b 1: GPL-3.0-only"]
    assert capsys.readouterr().out.startswith("FAIL  agrimate-prod-api")


def test_no_library_in_the_table_is_gpl_without_an_exception():
    for table in (licence_report.BUNDLED, licence_report.KNOWN):
        assert not [n for n, v in table.items() if re.match("GPL", v) and "WITH" not in v and n != "debian-archive-keyring"]


def test_every_shipped_image_goes_through_the_check():
    scan = (ROOT / "scripts/scan_images.sh").read_text(encoding="utf-8")
    assert 'python3 scripts/licence_report.py "$name" "$work/sbom.json" "$out/$name.licences.txt" || failed=1' in scan
