#!/usr/bin/env python3
"""Fail if ml/vendor/chakra_edge_core differs from what VERSION.json recorded (ADR-0006)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

DEST = Path(__file__).resolve().parents[1] / "ml" / "vendor" / "chakra_edge_core"


def main() -> int:
    meta = json.loads((DEST / "VERSION.json").read_text())
    want = meta["files"]
    have = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(DEST.glob("*.py"))}
    bad = sorted(set(want) ^ set(have)) + sorted(n for n in want.keys() & have.keys() if want[n] != have[n])
    if bad:
        print("vendored chakra_edge_core was edited or is incomplete: " + ", ".join(bad))
        print("Change it in chakra-gi and run scripts/sync_vendored.py instead.")
        return 1
    print(f"vendored chakra_edge_core OK ({len(have)} files, chakra-gi {meta['commit'][:7]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
