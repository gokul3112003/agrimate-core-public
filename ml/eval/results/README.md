# Reader eval results (synthetic cards only, ADR-0003)

- `2026-12-24-*`: `offline-reader/0.3`. `synthetic-*` is our own layout (test seed 1, CI gate seed 3), `national-*` the
  government card's layout, redrawn (`agrimate synth --layout national`). They ran just before the commit that adds
  them, so `commit` names its parent, `e92e9ee`. `ocr_ms_median` is not a benchmark: two runs shared the machine.
- `2026-12-24-occlusion-*`: `python eval/occlusion_sweep.py` on both layouts. The first government run read 1 of 2,976
  painted values wrong; the second ran after that fix, on new cards, with opacities 0.6 to 0.95 and greys 110, 140, 165
  and 250. Only the summary and every wrong value are kept.
- `2026-12-23-synthetic-*`: test (seed 1) and CI gate (seed 3) with `offline-reader/0.2`, the reader of commit
  `7e09d19`. Both ran before or outside that commit, so the `commit` field is empty in one file and names the
  parent, `8e0369f`, in the other. `ocr_ms_median` is not a benchmark: other work ran at the same time.
- `2026-12-08-synthetic-*`: the same four sets and command as 6 Dec, rerun on smudge check v3.5,
  commit `c89d0c4`, in the same cloud container. Same caveat on `ocr_ms_median`.
- `2026-12-08-occlusion-stress-rapidocr.json`: `python eval/occlusion_sweep.py` on v3.5, commit
  `c89d0c4`, on seeds never used to tune the check: every painted smudge shape, opacity and grey on
  each painted card, plus clean cards. It keeps the summary and every value read wrong; the per-value
  rows are dropped to keep the file small.
- `2026-12-06-*`: `agrimate eval`, τ 0.80, commit `0dd0953`, run in the cloud container (Ubuntu 24.04,
  4 vCPU Xeon). Sets: test (seed 1), CI gate (seed 3, 100 cards), dev (seed 1), and the test split
  drawn with only the Docker image's two DejaVu fonts. `ocr_ms_median` is not a benchmark: four evals
  ran at once with one OCR thread each.
- `2026-12-04-synthetic-test-rapidocr.json`: kept as history. Its scorer accepted a value read through
  a smudge whenever the digits matched, so its 0 silent errors is not comparable (defect #17 in
  `docs/TEST_REPORT.md`).
