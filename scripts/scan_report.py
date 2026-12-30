"""Read a grype JSON report, print what it found, and fail on what we can fix today.

    python scripts/scan_report.py <image name> <report.json>

Fails on a critical or high finding that has a fixed version: updating removes it. Findings without a
fix are counted and named, not hidden, but do not fail: no change of ours would remove them. An empty
scan looks exactly like a clean one, so scan_images.sh fails an image in which it finds no packages.

ACCEPTED holds the exceptions: one package at one version in one place, with the reason. They stay in
the counts and get their own line. A new version is not covered, so each one ends with the next update.
"""
from __future__ import annotations

import collections
import json
import sys

ORDER = ("Critical", "High", "Medium", "Low", "Negligible", "Unknown")
BLOCKING = ("Critical", "High")
# (package, version, part of its path): reason
ACCEPTED = {
    ("ffmpeg", "9.0.2", "/opencv_python_headless.libs/"):
        "part of OpenCV's wheel, 5.1.0.95 is the newest one (23 Dec 2026). Only OpenCV's video functions use it and "
        "nothing here opens a video: ml/tests/test_no_video.py",
}


def summarize(report: dict) -> tuple[list[str], bool]:
    """Lines to print, and whether the image passes."""
    seen, accepted = {}, collections.defaultdict(set)
    for match in report["matches"]:
        vuln, pkg = match["vulnerability"], match["artifact"]
        fix = vuln.get("fix") or {}
        fixed_in = ", ".join(fix.get("versions") or []) if fix.get("state") == "fixed" else ""
        key = (vuln["id"], pkg["name"], pkg["version"])
        seen[key] = (vuln.get("severity") or "Unknown", fixed_in)
        paths = [place["path"] for place in pkg.get("locations") or []]
        for (name, version, part), reason in ACCEPTED.items():
            if (name, version) == key[1:] and paths and all(part in path for path in paths):
                accepted[(name, version, reason)].add(key)
    skip = set().union(*accepted.values())
    total = collections.Counter(severity for severity, _ in seen.values())
    fixable = collections.Counter(severity for severity, fixed_in in seen.values() if fixed_in)
    lines = ["  " + ", ".join(f"{s.lower()} {total[s]} ({fixable[s]} with a fix)" for s in ORDER if total[s])
             if seen else "  no known vulnerabilities"]
    blocking = sorted((k, v) for k, v in seen.items() if v[0] in BLOCKING and v[1] and k not in skip)
    for (vuln_id, name, version), (severity, fixed_in) in blocking:
        lines.append(f"  FIX NOW {severity}: {vuln_id} in {name} {version}, fixed in {fixed_in}")
    waiting = collections.defaultdict(set)
    for key, (severity, fixed_in) in seen.items():
        if severity in BLOCKING and not fixed_in and key not in skip:
            waiting[key[1]].add(key[0])
    if waiting:
        lines.append("  no fix yet: " + "; ".join(f"{n} {', '.join(sorted(v))}" for n, v in sorted(waiting.items())))
    for (name, version, reason), keys in sorted(accepted.items()):
        serious = sum(seen[key][0] in BLOCKING for key in keys)
        lines.append(f"  accepted: {serious} critical or high in {name} {version}: {reason}")
    return lines, not blocking


def main(argv: list[str]) -> int:
    image, path = argv
    with open(path, encoding="utf-8") as f:
        report = json.load(f)
    lines, ok = summarize(report)
    built = ((report.get("descriptor") or {}).get("db") or {}).get("status", {}).get("built", "unknown")
    print(f"{'PASS' if ok else 'FAIL'}  {image} (vulnerability data of {built})")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
