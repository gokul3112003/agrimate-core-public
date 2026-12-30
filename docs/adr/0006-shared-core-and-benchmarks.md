# ADR-0006: Vendor `chakra-edge-core`; follow the portfolio benchmark protocol

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar
- Follows: chakra-gi ADR-0008 (shared core), ADR-0009 (benchmark protocol)

## Context

chakra-gi incubates `chakra-edge-core` (abstain, ledger, stats, bench,
runner); edge-sentinel vendors it. The portfolio rubric rewards at least three
repos sharing one core, and AGRIMATE's `needs_input` is the same idea as the
core's abstain decision.

## Decision

1. Vendor `chakra-edge-core` from chakra-gi commit `ac7a9f5` into
   `vendor/chakra_edge_core/` with a `VERSION` file (source repo, commit),
   copied by `scripts/sync_vendored.py`. `scripts/check_vendored.py` fails CI
   if the vendored files differ from the recorded hashes. Changes are made
   upstream, never here.
2. What AGRIMATE uses, stated honestly:
   - `stats`: Wilson intervals and silent-error rate for the eval harness;
   - `bench`: host fingerprint, 30 warm-up + 300 timed runs, p50/p95/p99, JSON;
   - `abstain`: refusal reasons map onto the core's closed reason set where
     they match, so ledgers across repos read the same way.
   - `runner` is **not** used: RapidOCR manages its own ONNX Runtime sessions.
     The bench file records the OCR model SHA-256s instead.
3. **Benchmarks** (`agrimate bench`, results in `bench/results/`):
   - reader latency per card (preprocess, OCR, parse, total);
   - end-to-end `POST /api/soil-plan` latency for a photo;
   - peak RSS;
   - single-thread and all-threads; p95 is the headline;
   - FP32 vs INT8 OCR models only if INT8 models are published under a
     permissive licence, with silent-error rate re-measured for INT8.
4. Cloud-VM numbers are labelled "cloud VM, not the Aspire 7". Only an Aspire 7
   results file may be quoted as the reference latency.

## Alternatives considered

- **Copy only the functions needed into `ml/`.** Rejected: that is the drift
  the shared core exists to prevent.
- **Depend on chakra-gi through a git URL.** Rejected: needs a cross-repo
  token in CI for a private repo (same reasoning as chakra-gi ADR-0008).

## Consequences

- AGRIMATE becomes the third consumer of the core, which meets the rubric's
  shared-core criterion with real imports, not a slide.
- Vendored code can go stale; the sync script shows the gap.

## How we will know it worked

- `python -c "import chakra_edge_core"` works inside the image; the eval harness
  imports `stats` from it.
- A `bench/results/*.json` file has the same schema as chakra-gi's and edge-sentinel's.

## Amendment (4 Dec 2026, during the build)

- The core is vendored at `ml/vendor/chakra_edge_core/`, not `vendor/` at the repo root. The `ml`
  image's build context is `ml/`, so the vendored code has to live inside it to be copied into the
  image.
- Benchmark results go to `ml/bench/results/` (the CLI default is `bench/results` relative to `ml/`).
  The first file is from a cloud VM and is labelled that way; see `ml/bench/README.md`.
