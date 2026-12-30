import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audit_python import judge  # noqa: E402

ACCEPTED = {"CVE-1": "not reachable"}


def report(**vuln):
    return {"dependencies": [{"name": "pillow", "version": "13.0.0",
                              "vulns": [{"id": "GHSA-x", "aliases": ["CVE-1"], "fix_versions": [], **vuln}]}]}


def test_accepted_advisory_passes_only_while_it_has_no_fix():
    assert judge(report(), ACCEPTED)[0] == []
    fail, _ = judge(report(fix_versions=["13.0.1"]), ACCEPTED)
    assert len(fail) == 1 and "13.0.1" in fail[0]


def test_any_other_advisory_fails():
    assert judge(report(aliases=["CVE-2"]), ACCEPTED)[0]


def test_a_package_that_could_not_be_audited_fails():
    assert judge({"dependencies": [{"name": "x", "skip_reason": "not on PyPI"}]}, {})[0]


def test_an_entry_that_is_no_longer_needed_is_named():
    assert judge({"dependencies": []}, ACCEPTED) == ([], ["CVE-1: no longer reported, delete it from ACCEPTED"])
