"""How many CPUs this process may really use, and a sensible OCR thread count from it.

ONNX Runtime sizes its thread pool from the machine's core count. In a container with a CPU quota
(Cloud Run, Kubernetes limits, `docker run --cpus`) that count is the host's, not the quota's, so a
1-vCPU instance on a 16-core host starts 16 threads that are throttled to one core's time. This module
reads the limit the kernel enforces: the CPU affinity mask, and the cgroup v2 `cpu.max` or v1 CFS quota.
It reads files only; nothing leaves the machine.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Optional

CGROUP_V2 = Path("/sys/fs/cgroup/cpu.max")
CGROUP_V1_QUOTA = Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
CGROUP_V1_PERIOD = Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
# Measured on an i5-12450H (4 performance + 4 efficiency cores): 4 threads was fastest, more was slower.
MAX_DEFAULT_THREADS = 4


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text().strip()
    except (OSError, ValueError):
        return None


def cgroup_cpu_limit(v2: Path = CGROUP_V2, v1_quota: Path = CGROUP_V1_QUOTA,
                     v1_period: Path = CGROUP_V1_PERIOD) -> Optional[float]:
    """CPUs the cgroup allows (may be fractional), or None when there is no quota."""
    raw = _read(v2)
    if raw:
        quota, _, period = raw.partition(" ")
        if quota != "max":
            try:
                q, p = float(quota), float(period or 100000)
                if q > 0 and p > 0:
                    return q / p
            except ValueError:
                pass
        return None
    q_raw, p_raw = _read(v1_quota), _read(v1_period)
    if q_raw and p_raw:
        try:
            q, p = float(q_raw), float(p_raw)
            if q > 0 and p > 0:  # -1 means no limit
                return q / p
        except ValueError:
            pass
    return None


def effective_cpus(**paths) -> float:
    """The smaller of the affinity mask and the cgroup quota; at least 1."""
    try:
        n = float(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        n = float(os.cpu_count() or 1)
    limit = cgroup_cpu_limit(**paths)
    if limit is not None:
        n = min(n, limit)
    return max(1.0, n)


def default_ocr_threads(**paths) -> int:
    """Whole CPUs the quota grants (a 1.5-CPU quota gets 1, not 2: the half CPU only causes throttling),
    capped where more threads stopped helping."""
    return max(1, min(MAX_DEFAULT_THREADS, math.floor(effective_cpus(**paths))))
