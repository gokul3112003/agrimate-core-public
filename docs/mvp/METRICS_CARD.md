# Metrics card: AGRIMATE MVP (9 Dec 2026)

Every number here comes from **synthetic Soil Health Cards** drawn by the repo's card generator
(`ml/app/synth`, labels in `ml/samples/labels.json`) going through the real reader, dose engine,
API and web app. None comes from a real card or a farmer. Accuracy on real Soil Health Cards has
not been measured. Raw files: `docs/mvp/results/`.

## What the demo shows (same on every run)

| Card | What the app does | Checked against |
|---|---|---|
| Clean card, phosphorus printed as P2O5 (`synthetic-card-3-p2o5.jpg`) | Reads N 183, P2O5 47.5, K 453, exactly as printed, and gives a plan for 1 acre: DAP 51.1 kg (about 1 bag of 50 kg), urea 128 kg (about 2.8 bags of 45 kg), no potash, with two printed warnings (K above the tested range, K dose below half the blanket rate) | the card's label |
| Stain over potassium (`synthetic-card-4-stain.jpg`, new) | Reads N 428 and P 18.6 exactly as printed, leaves K empty, gives **no doses**, and asks one question: potassium. The farmer types 217, the plan follows | the card's label |
| Fee receipt (`synthetic-not-a-report.jpg`) | "This doesn't look like a soil test report." No plan | the card's label |

Each plan names its source and page (TNAU STCR equations, ICAR-IISS compilation, page 32). The
cards are fixed, so these values are the same in every run: they show the app does what it says on
these cards, not how often it reads real cards right. The reader's error rates on synthetic test
sets are in the main README and `ml/eval/results/`.

## End-to-end demo runs

`RUNS=5 bash scripts/demo/run_demo.sh`: a fresh stack per run (empty database), the web app driven
in headless Chromium at phone width (412 x 860), every request that is not to the three local
services blocked. A run passes only if all 17 checks in `run.json` pass (10 checks against the
card labels and plan responses, 5 screen checks, no blocked request, no page error).

| Where | Runs passed | Outside requests from the browser | Seconds per run (browser part) |
|---|---|---|---|
| Cloud sandbox (4 vCPU Xeon 2.30 GHz), 9 Dec 2026 | **5 / 5** | **0** | 32.2 to 32.8 |
| Acer Aspire 7 (i5-12450H, Docker in WSL2), 9 Dec 2026 | **5 / 5** | **0** | 33.4 to 37.0 |

Stack start (containers up and healthy) is not in the seconds per run; every run starts fresh.

The browser gate does not see the containers' own traffic. ONNX Runtime 1.32.0, which runs the
reader's OCR models, sends usage telemetry to Microsoft by default: the moment a session opens it
writes a device ID under `~/.cache/Microsoft` and opens a connection to `mobile.events.data.microsoft.com`
(seen with `strace` on 9 Dec). The runs in this card were on `fa5321e`, before that was switched
off, and the ml container has internet access, so such a ping may have left the machine. From the
commit that adds this note, the ml image and every reader entry point set `ORT_DISABLE_TELEMETRY=1` before ONNX
Runtime loads, and `ml/tests/test_no_telemetry.py` fails if a read writes that device ID.

## Time to read a card

Server-side read time (`reader.timings_ms.total` in each plan response: decode, straighten, OCR,
parse), and the browser's wait from pressing **Make my plan** to the answer, over the 5 runs:

| Card | Read on the server, min to max | Browser wait, min to max | Where |
|---|---|---|---|
| Clean card | 2.58 to 3.16 s | 3.19 to 3.71 s | Cloud sandbox |
| Stained card | 2.24 to 2.52 s | 2.30 to 2.57 s | Cloud sandbox |
| Receipt | 1.21 to 1.38 s | 1.26 to 1.43 s | Cloud sandbox |
| Typed answer for K (no new read) | | 0.04 to 0.05 s | Cloud sandbox |
| Clean card | 3.52 to 4.84 s | 4.14 to 5.60 s | Acer Aspire 7 |
| Stained card | 2.83 to 4.22 s | 2.88 to 4.28 s | Acer Aspire 7 |
| Receipt | 1.71 to 2.18 s | 1.76 to 2.23 s | Acer Aspire 7 |
| Typed answer for K (no new read) | | 0.04 to 0.06 s | Acer Aspire 7 |

On the laptop the reads were slower than in the sandbox, and the first three runs slower than the
last two (clean card 4.04, 4.84, 4.74, then 3.55, 3.52 s); the cause was not measured. Aspire 7
run: commit `fa5321e`, kit `run_mvp.sh agrimate`, 13:13 to 13:19 UTC on 9 Dec, with the CHAKRA-GI
desktop launcher stack idle in the background. Peak memory per container over the five runs
(`docker stats`, sampled once a second): reader 463 MiB, web 50 MiB, database 37 MiB, API 26 MiB;
576 MiB summed. Raw files: `results/2026-12-09-aspire7-*.json`.

Reader benchmark (ADR-0006 protocol: 30 warm-up runs, then 300 timed runs per stage with
`perf_counter_ns`; `agrimate bench` inside the ml image, `--network none`):

| Stage (one card, 1038 x 1042 px, all threads) | Cloud sandbox (4 vCPU Xeon 2.30 GHz, in Docker), p50 / p95 | Acer Aspire 7 |
|---|---|---|
| Preprocess (decode, find the card, warp, deskew) | 44.8 / 53.7 ms | 46.0 / 72.8 ms |
| OCR (RapidOCR detection + recognition) | 2312 / 2736 ms | 3126 / 5524 ms |
| Parse (pair labels with values, refuse) | 8.0 / 9.6 ms | 9.6 / 22.3 ms |
| **Whole read** (`read_card`) | **2284 / 2748 ms** | **3907 / 5967 ms** |
| Peak resident memory of the bench process | 747 MiB | 760 MiB |

n = 300 per stage. Reader code as on `11812ed`; this branch adds only the telemetry switch in
`reader/engines.py` after these runs (both benches ran with `--network none`). One OCR run took
5.6 s while another container ran a plan on the same CPU; it is inside the p99, not the p95. Raw
file: `results/2026-12-09-sandbox-reader-bench.json`. Aspire 7: i5-12450H (12 threads), Docker in
WSL2, same image and card, 13:18 to 14:02 UTC on 9 Dec; raw file
`results/2026-12-09-aspire7-reader-bench.json`. The laptop was slower than the sandbox and far
less steady (whole read 2.9 s fastest, 8.1 s slowest; p99 7.1 s). The cause was not measured;
pinning ONNX Runtime threads to fewer cores is the first thing to try. The 4 Dec cloud-VM figures in
`ml/bench/README.md` (2245 / 2445 ms whole read, outside Docker) are from a different VM (Xeon 2.10 GHz).

OCR is nearly all of the read time. These are compute times on a CPU with no GPU. The reader is
not tuned for speed: the ONNX models are FP32 (ADR-0006).

## Not measured (and not claimed)

- Accuracy on real Soil Health Cards, or on real stains, folds and phone photos.
- Whether farmers understand or follow the plan; agronomic outcome of any dose.
- Peak memory in the sandbox (the Aspire 7 figures are above).
- SMS delivery: the demo uses the labelled demo sign-in, which sends no SMS.
