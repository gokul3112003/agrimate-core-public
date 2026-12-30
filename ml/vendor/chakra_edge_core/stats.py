"""Small, dependency-free statistics used by every ledger and benchmark report."""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist
from typing import Optional

Z95 = 1.959963984540054


@dataclass(frozen=True)
class Proportion:
    k: int
    n: int
    point: Optional[float]
    lo: Optional[float]
    hi: Optional[float]

    def to_dict(self) -> dict:
        return {"k": self.k, "n": self.n, "point": self.point, "ci95": [self.lo, self.hi]}


def wilson(k: int, n: int, z: float = Z95) -> Proportion:
    """Wilson score interval. Unlike the Wald interval it behaves at k=0 and k=n."""
    if n < 0 or k < 0 or k > n:
        raise ValueError(f"invalid counts k={k} n={n}")
    if n == 0:
        return Proportion(k, n, None, None, None)
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    # At k=0 the lower bound is exactly 0 and at k=n the upper bound is exactly 1;
    # set them directly so floating-point error cannot leave 0.9999999999999999.
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return Proportion(k, n, p, lo, hi)


def silent_error_rate(wrong_unflagged: int, total: int) -> Proportion:
    """Share of outputs that were wrong AND not flagged: the number a clinician
    cannot see. 0/120 gives a 95% upper bound of about 3.1%, not 'zero errors'."""
    return wilson(wrong_unflagged, total)


def n_per_arm(p1: float, p2: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Patients per arm to detect p1 vs p2 with a two-sided two-proportion z-test."""
    if not (0 < p1 < 1 and 0 < p2 < 1) or p1 == p2:
        raise ValueError("need two different proportions strictly between 0 and 1")
    nd = NormalDist()
    za = nd.inv_cdf(1 - alpha / 2)
    zb = nd.inv_cdf(power)
    pbar = (p1 + p2) / 2
    num = (za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
    return math.ceil(num / (p1 - p2) ** 2)
