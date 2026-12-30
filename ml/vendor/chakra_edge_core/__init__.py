"""chakra-edge-core: shared offline primitives for CHAKRA repositories (ADR-0008).

Modules:
    abstain  - value / flagged(reason) / absent field states (ADR-0003)
    ledger   - append-only, hash-chained SQLite event ledger (ADR-0007, ADR-0008)
    stats    - Wilson intervals, silent-error rate, two-proportion sample size
    bench    - host fingerprint, warm-up + timed runs, p50/p95/p99, results JSON (ADR-0009)
    runner   - thin ONNX Runtime CPU wrapper with model hashing (optional extra)
"""

__version__ = "0.1.0"
