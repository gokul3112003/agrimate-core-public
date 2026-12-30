"""Benchmark protocol from chakra-gi ADR-0009.

30 warm-up runs, then at least 300 timed runs with perf_counter_ns. Report
p50/p95/p99 (p95 is the headline), always next to a host fingerprint, and write
one JSON file per run to bench/results/<date>-<host>-<what>.json.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import os
import platform
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

WARMUP = 30
RUNS = 300


def _read(path: str) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def host_fingerprint() -> dict:
    cpuinfo = _read("/proc/cpuinfo")
    model = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.M)
    meminfo = _read("/proc/meminfo")
    mem = re.search(r"^MemTotal:\s*(\d+)\s*kB", meminfo, re.M)
    version = _read("/proc/version")
    fp = {
        "hostname": socket.gethostname(),
        "os": platform.system(),
        "kernel": platform.release(),
        "wsl": "microsoft" in version.lower(),
        "in_container": Path("/.dockerenv").exists(),
        "python": platform.python_version(),
        "cpu_model": model.group(1).strip() if model else platform.processor() or None,
        "logical_cpus": os.cpu_count(),
        "ram_gib": round(int(mem.group(1)) / 1048576, 2) if mem else None,
    }
    try:
        import onnxruntime as ort  # noqa: F401
        fp["onnxruntime"] = ort.__version__
    except Exception:
        fp["onnxruntime"] = None
    try:
        fp["git_sha"] = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                                       timeout=3, check=True).stdout.strip() or None
    except Exception:
        fp["git_sha"] = None
    return fp


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear interpolation between closest ranks (NumPy's default method)."""
    if not sorted_values:
        raise ValueError("no samples")
    if not 0 <= q <= 100:
        raise ValueError("q must be in [0, 100]")
    pos = (len(sorted_values) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return float(sorted_values[lo])
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo))


def summarize_ms(samples_ns: Sequence[int]) -> dict:
    ms = sorted(s / 1e6 for s in samples_ns)
    return {
        "n": len(ms),
        "p50_ms": round(percentile(ms, 50), 4),
        "p95_ms": round(percentile(ms, 95), 4),
        "p99_ms": round(percentile(ms, 99), 4),
        "mean_ms": round(sum(ms) / len(ms), 4),
        "min_ms": round(ms[0], 4),
        "max_ms": round(ms[-1], 4),
    }


def time_fn(fn: Callable[[], object], warmup: int = WARMUP, runs: int = RUNS) -> list:
    if runs < 1:
        raise ValueError("runs must be >= 1")
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(runs):
        t0 = time.perf_counter_ns()
        fn()
        samples.append(time.perf_counter_ns() - t0)
    return samples


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "host"


def write_result(results_dir, what: str, metrics: dict, *, config: Optional[dict] = None,
                 fingerprint: Optional[dict] = None, today: Optional[_dt.date] = None) -> Path:
    fp = fingerprint or host_fingerprint()
    day = (today or _dt.date.today()).isoformat()
    out = Path(results_dir) / f"{day}-{_slug(fp.get('hostname') or 'host')}-{_slug(what)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = {"what": what, "date": day, "protocol": {"warmup": WARMUP, "min_runs": RUNS, "headline": "p95"},
           "host": fp, "config": config or {}, "metrics": metrics}
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    return out
