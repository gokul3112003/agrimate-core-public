#!/usr/bin/env python3
"""Copy chakra-edge-core from a chakra-gi checkout into ml/vendor and record hashes (ADR-0006).

    python3 scripts/sync_vendored.py /path/to/chakra-gi

Never edit ml/vendor/chakra_edge_core by hand: change chakra-gi, then re-sync.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "ml" / "vendor" / "chakra_edge_core"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    src_repo = Path(sys.argv[1]).resolve()
    src = src_repo / "packages" / "chakra-edge-core" / "src" / "chakra_edge_core"
    if not src.is_dir():
        print(f"not found: {src}")
        return 1
    sha = subprocess.run(["git", "-C", str(src_repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                         check=True).stdout.strip()
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    files = {}
    for f in sorted(src.glob("*.py")):
        shutil.copy2(f, DEST / f.name)
        files[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    (DEST / "VERSION.json").write_text(json.dumps(
        {"source": "github.com/Gokzz-glitch/chakra-gi packages/chakra-edge-core", "commit": sha,
         "files": files}, indent=2) + "\n")
    print(f"synced {len(files)} files from chakra-gi {sha[:7]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
