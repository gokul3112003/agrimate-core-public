#!/usr/bin/env python3
"""Fail if user-facing text or app code makes a claim the repo does not back up.

Checked: README.md, DEPLOYMENT.md, ml/SOIL_PLAN.md, the frontend source, the
backend source, the ML service code and its static page.
Not checked: tests, PROVENANCE.md (history), the PRD and task-list documents
(plans, not claims).

A match is ignored when "not", "no", "never", "without" or "isn't" appears in the
40 characters before it ("Not offline", "no supplier is connected"). To keep a line
that quotes a claim on purpose, add the marker "claims-ok" to that line.

    python scripts/check_claims.py      # exit 0 clean, 1 with findings
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INCLUDE = re.compile(
    r"^(README\.md|DEPLOYMENT\.md|SECURITY\.md|ml/SOIL_PLAN\.md|frontend/src/.+\.(tsx?|css)|frontend/public/manifest\.json|"
    r"backend/src/.+\.ts|ml/main\.py|ml/app/.+\.(py|html)|docs/security/.+\.md)$"
)

DENY = [
    (r"(?:>|&gt;|≥|over\s+)\s*\d+(?:\.\d+)?\s*%\s*(?:accura|precis|recall)", "threshold accuracy claim"),
    (r"\d+(?:\.\d+)?\s*%\s*(?:accura|precis|recall)", "accuracy figure (none is measured)"),
    (r"(?:accura\w*|precision)\s*(?:of|:|=)\s*\d+(?:\.\d+)?\s*%", "accuracy figure (none is measured)"),
    (r"offline[- ]first|works? offline|offline (?:support|mode|access|capab)|uninterrupted access",
     "offline claim (no service worker)"),
    (r"out of 100", "soil health score (an unvalidated LLM opinion)"),
    (r"soil health score", "soil health score (an unvalidated LLM opinion)", r"^(README|DEPLOYMENT|frontend/)"),
    (r"state[- ]of[- ]the[- ]art|\bSOTA\b|highly accurate|production[- ]ready|enterprise[- ]grade",
     "readiness/quality claim"),
    (r"\bcertified\b|verified suppliers?|sent to the supplier|order confirmed",
     "supplier claim (sample catalogue, no supplier)"),
    (r"OTP sent successfully", "SMS claim (no SMS provider)"),
    (r"Claude 3\b", "stale model name"),
    (r"super[-_]secret", "hardcoded secret"),
    (r"\bmock\b", "mock data in app code"),
    # Standards and security (ADR-0011): we build to standards; nobody has audited or certified us.
    (r"\b(?:DPDP(?:A| Act)?|GDPR|HIPAA|ISO(?:/IEC)?\s*27001|SOC\s*2|ASVS|OWASP|CERT-In|PCI[- ]DSS)\W{0,3}"
     r"(?:fully\s+)?(?:compliant|certified|approved|accredited)\b", "compliance claim (no audit or certificate exists)"),
    (r"\bfully compliant\b|\b100\s*%\s*(?:secure|safe|compliant|private)\b|\b(?:bank|military)[- ]grade\b|\bunhackable\b",
     "security superlative"),
    (r"end[- ]to[- ]end encrypt", "encryption claim (TLS to the server only, not end-to-end)"),
    (r"\b(?:never|cannot|can't) be (?:hacked|breached)\b", "security superlative"),
]
# Optional third item: only check paths matching this regex.
DENY = [(re.compile(d[0], re.IGNORECASE), d[1], re.compile(d[2]) if len(d) > 2 else None) for d in DENY]
NEGATION = re.compile(r"\b(?:not|no|never|without|isn't)\b", re.IGNORECASE)


def tracked_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / f for f in sorted(set(out.splitlines())) if INCLUDE.match(f) and (ROOT / f).is_file()]


def scan(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    findings = []
    rel = path.relative_to(ROOT).as_posix()
    for rx, why, only in DENY:
        if only and not only.match(rel):
            continue
        for m in rx.finditer(text):
            lineno = text.count("\n", 0, m.start()) + 1
            line = lines[lineno - 1] if lineno <= len(lines) else ""
            if "claims-ok" in line:
                continue
            if NEGATION.search(text[max(0, m.start() - 40):m.start()]):
                continue
            findings.append(f"{rel}:{lineno}: {why}: {line.strip()[:120]}")
    return findings


SELF_TEST_BAD = [
    "Agrimate is DPDP compliant.", "ISO 27001 certified hosting", "We are fully compliant with Indian law.",
    "100% secure sign-in", "bank-grade security", "end-to-end encrypted chats", "OWASP ASVS-compliant API",
]
SELF_TEST_GOOD = [
    "Built to be DPDP compliance-ready; not certified.", "Mapped to OWASP ASVS 5.0 level 1 (self-assessed).",
    "This app is not ISO 27001 certified.", "TLS between the browser and the server.",
]


def self_test() -> int:
    """The rules catch the claims they are for and pass the honest wording next to them."""
    def hits(line: str) -> bool:
        return any(rx.search(line) and not NEGATION.search(line[:rx.search(line).start()][-40:])
                   for rx, _, _ in DENY)
    bad = [l for l in SELF_TEST_BAD if not hits(l)]
    good = [l for l in SELF_TEST_GOOD if hits(l)]
    for l in bad:
        print(f"self-test: missed a claim: {l}")
    for l in good:
        print(f"self-test: flagged honest wording: {l}")
    print("claims self-test: " + ("ok" if not (bad or good) else "FAILED"))
    return 1 if bad or good else 0


def main() -> int:
    if "--self-test" in sys.argv:
        return self_test()
    findings = [f for p in tracked_files() for f in scan(p)]
    for f in findings:
        print(f)
    if findings:
        print(f"\n{len(findings)} unsupported claim(s). See README.md 'Status'.")
        return 1
    print("claims check: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
