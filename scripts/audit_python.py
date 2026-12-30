#!/usr/bin/env python3
"""Known vulnerabilities in ml/requirements.txt, from the PyPI advisory database (needs pip-audit).

    python scripts/audit_python.py        # exit 0 clean, 1 with a finding that needs action

An advisory in ACCEPTED does not fail the run while it has no fixed version. The day one ships, it does:
upgrade, then delete the entry. Anything not listed fails at once. ml/tests/test_dependencies.py checks the reason.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "ml" / "requirements.txt"
ACCEPTED = {
    "CVE-2026-137940": "Pillow ImageMath, moderate. Nothing here loads ImageMath, so no request can reach it.",
}


def judge(report: dict, accepted: dict[str, str] = ACCEPTED) -> tuple[list[str], list[str]]:
    """(findings that must fail the build, notes) from a pip-audit JSON report."""
    fail, note, seen = [], [], set()
    for dep in report["dependencies"]:
        if "skip_reason" in dep:
            fail.append(f"{dep['name']}: not audited ({dep['skip_reason']})")
        for v in dep.get("vulns", []):
            known = {v["id"], *v.get("aliases", [])} & accepted.keys()
            seen |= known
            where = f"{dep['name']} {dep['version']} {v['id']}"
            if v["fix_versions"]:
                fail.append(f"{where}: fixed in {', '.join(v['fix_versions'])}, upgrade")
            elif known:
                note.append(f"{where}: accepted, no fixed version yet. {accepted[known.pop()]}")
            else:
                fail.append(f"{where}: no fixed version, and nobody has looked at it")
    note += [f"{i}: no longer reported, delete it from ACCEPTED" for i in accepted.keys() - seen]
    return fail, note


def main() -> int:
    tool = shutil.which("pip-audit")
    if not tool:
        print("pip-audit is not installed: python -m pip install pip-audit==2.10.1", file=sys.stderr)
        return 1
    run = subprocess.run([tool, "-r", str(REQUIREMENTS), "--progress-spinner", "off", "-f", "json"],
                         capture_output=True, text=True, check=False)
    try:
        report = json.loads(run.stdout)   # exit code 1 only means "found something", so the report decides
    except json.JSONDecodeError:
        print(f"pip-audit gave no report (exit {run.returncode}):\n{run.stderr[-2000:]}", file=sys.stderr)
        return 1
    fail, note = judge(report)
    print(*[f"note  {n}" for n in note], *[f"FAIL  {f}" for f in fail], sep="\n")
    print(f"{len(report['dependencies'])} packages, {len(fail)} to act on")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
