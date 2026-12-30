# Reader benchmarks

Protocol (ADR-0006, from chakra-gi ADR-0009): 30 warm-up runs, then 300 timed runs per stage with
`perf_counter_ns`. p95 is the headline. Every results file records the host, the git commit and the
SHA-256 of each OCR model.

```bash
cd ml
agrimate bench --image samples/synthetic-card-3-p2o5.jpg               # all threads
agrimate bench --image samples/synthetic-card-3-p2o5.jpg --threads 1   # single thread
agrimate bench --image samples/synthetic-card-3-p2o5.jpg --threads 4   # the setting to use on the Aspire 7
```

Results go to `bench/results/<date>-<host>-reader-<engine>-t<threads>.json`.

## Results

The reference machine is the Acer Aspire 7. Only its results files may be quoted as AGRIMATE's
latency (ADR-0006 §4). The cloud VM numbers further down are for comparison only.

### Acer Aspire 7, 12–13 Dec 2026: reference laptop, native Windows, other programs running

Files: `2026-12-12-gokul-reader-rapidocr-t4.json`, `2026-12-13-gokul-reader-rapidocr-tall.json`,
`2026-12-13-gokul-reader-rapidocr-t1.json`, and the whole-machine CPU load for every minute of the
runs in `2026-12-12-gokul-cpu-load-1min.csv`.

Host: Intel Core i5-12450H (4 performance cores with 2 threads each, 4 efficiency cores: 12 logical
CPUs), 31.7 GiB RAM, Windows 11 build 26300, on AC power, Acer power plan. Native Windows Python
3.14.6 (CI uses 3.13), ONNX Runtime 1.32.0, RapidOCR 3.10.0, the same three model hashes as the VM.
**Not WSL2 and not Docker.** The compose `ml` service runs under WSL2 on this laptop and has not
been timed. Commit `615573e`. Same synthetic card, 1038 × 1042 px. The bench opted out of Windows
power throttling (`windows_power_throttling: "off"` in each file).

| OCR threads | Whole read p50 | Whole read p95 | p99 | OCR p50 | OCR p95 | Peak RSS | Machine CPU load, mean |
|---|---|---|---|---|---|---|---|
| **4** (`AGRIMATE_OCR_THREADS=4`) | **2.92 s** | **3.88 s** | 4.27 s | 2.69 s | 4.11 s | 693 MiB | 75% |
| ONNX Runtime default (file suffix `tall`) | 5.01 s | 8.24 s | 11.24 s | 4.41 s | 6.65 s | 695 MiB | 99% |
| 1 | 6.48 s | 10.43 s | 12.57 s | 7.46 s | 9.24 s | 677 MiB | 54% |

Each row is 30 warm-up and 300 timed runs per stage. Preprocess p50 is 58 ms and parse 8 ms at 4
threads. The stages are timed one after another, so they don't add up exactly; read the whole-read
columns as the result.

How to read these:

- **The laptop was not idle.** The run started only after the machine's CPU load averaged below 25%
  for a minute. Other work then started again: the owner's Docker Desktop containers and coding
  agents run on this laptop. At 4 threads the bench can occupy at most 4 of the 12 logical CPUs for
  OCR (33%) plus one Python thread, but the mean machine load was 75%, so other programs used much
  of the rest.
- **The median holds up, the tail probably doesn't.** An idle quick check on 6 Dec (table below) gave
  a 3.04 s OCR median at 4 threads; this run's OCR median is 2.69 s. The p95 of 3.88 s is likely
  inflated by the other load. Quote it as what a read costs on this laptop while it does other work,
  not as its best case.
- **Don't use the default thread count on this laptop.** Its threads compete with everything else
  (the machine sat at 99% for the whole run), and whole-read p95 more than doubles against 4 threads.
  Set `AGRIMATE_OCR_THREADS=4` here.
- Peak memory was 677–695 MiB, below the VM's 738 MiB.

**Why 4 threads.** Quick checks on 6 Dec, idle laptop, throttling off. Each is the median of 6 OCR
calls on one card, not the ADR-0006 protocol:

| OCR threads | 1 | 4 | 6 | 8 | 12 | ONNX Runtime default |
|---|---|---|---|---|---|---|
| OCR median | 8.18 s | 3.04 s | 3.08 s | 5.80 s | 8.39 s | 3.49 s |

**Windows power throttling.** Windows 11 runs a process started from a hidden window on the
efficiency cores. With 1 thread, the OCR median was 20.01 s under Windows' default and 8.18 s once
the process opted out (6 calls each). `agrimate bench` now opts out itself and records it.

**Run 1, 6 Dec: invalid, not committed.** Default threads, whole read p50 3.13 s and p95 3.50 s,
peak RSS 682 MiB. But the separately timed OCR stage swung from 2.96 s to 62.9 s (p95 46.5 s): the
bench ran throttled from a hidden window while containers restarted. Thrown away. It is listed here
only so nobody quotes it.

### Cloud VM, 4 Dec 2026: `2026-12-04-vm-reader-rapidocr-tall.json`

Host: Intel Xeon @ 2.10 GHz, 4 logical CPUs, 15.7 GiB RAM, Linux, Python 3.13, ONNX Runtime 1.32.0,
not WSL, not in a container. Commit `fb4df59`. One synthetic card, 1038 × 1042 px. All threads.

| Stage | p50 | p95 | p99 | n |
|---|---|---|---|---|
| Preprocess (decode, find the card, warp, deskew) | 43.1 ms | 55.1 ms | 71.8 ms | 300 |
| OCR (RapidOCR detection + recognition) | 2272.9 ms | 2659.4 ms | 2764.4 ms | 300 |
| Parse (pair labels with values, refuse) | 6.8 ms | 7.2 ms | 7.7 ms | 300 |
| **Whole read** (`read_card`) | **2244.9 ms** | **2444.9 ms** | 2564.8 ms | 300 |

- OCR is about 99% of the time. Preprocess and parse are noise next to it.
- The OCR row's p95 is above the whole read's. The stages were timed one after another, so this
  is run-to-run variation on a shared VM, not a measurement of the stages adding up. Read the
  whole-read row as the result.
- Peak resident memory of the bench process: **738 MiB**. A running ML service on the same VM
  peaked at 810 MiB after the browser test and a demo capture, and settled at about 310 MiB.

### Models

| File | Size | Role |
|---|---|---|
| `PP-OCRv6_det_small.onnx` | 9.9 MB | text detection |
| `PP-OCRv6_rec_small.onnx` | 21.2 MB | text recognition |
| `ch_ppocr_mobile_v2.0_cls_mobile.onnx` | 0.6 MB | text-direction classifier (shipped with RapidOCR) |

All three ship inside the `rapidocr==3.10.0` wheel. FP32 only.

## Not measured yet

- The `ml` container under WSL2 on the Aspire 7, which is how compose runs it. The Windows numbers
  above may differ from it.
- The full protocol on an idle Aspire 7, to tighten the p95.
- The reader with the per-value smudge check (PR #9) once it merges. That check adds work per
  value, so time the whole read again.
- `POST /api/soil-plan` end to end over HTTP (adds upload, JSON and the dose engine).
- INT8 OCR models. ADR-0006 allows them only if published under a permissive licence, and only with
  the silent-error rate measured again on the INT8 models.
