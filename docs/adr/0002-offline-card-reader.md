# ADR-0002: Offline OCR + label-anchored parser reads the card; cloud vision is optional and off

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar

## Context

Today the only way to read a photo is Claude vision (`ml/app/soil/extract.py`,
default model `claude-opus-5-5`). That means:

- a paid key and an internet connection for the headline feature (gate G2 fails);
- the farmer's card image leaves the device;
- no measured accuracy: the vision path was tested with a stub only.

What has to be read is narrow. The dose engine needs three numbers with units
(available N, P, K) and shows three more (pH, EC, organic carbon). The national
Soil Health Card reports 12 parameters (N, P, K, S, Zn, Fe, Cu, Mn, B, pH, EC,
OC; informatics.nic.in, Jul 2017). Values are printed digits in a table, not
handwriting.

**What we could not verify:** no public page we read (informatics.nic.in,
india.gov.in, vikaspedia) shows the current printed card's table columns, units
or label wording, and the scheme says cards are generated in 22 languages. So
the reader must not depend on fixed pixel coordinates or one label spelling.

### The error that matters

A misread decimal point is the dangerous failure, and range checks alone don't
catch all of them:

| Printed | Misread as | Caught by plausibility bounds (`normalize.py`)? |
|---|---|---|
| N 212 kg/ha | 21.2 | yes (below 30) |
| P 18.5 kg/ha | 185 | **no** (bounds are 0.5–300) |
| K 236 kg/ha | 23.6 | **no** (bounds are 15–2500) |

The card prints a rating (Low / Medium / High) beside each value. The rating is
a separate word, read independently of the digits, so it is a redundant check:
185 kg P/ha would rate *High* against a printed *Medium*. The repo already has
the rating bands (`profiles.RATING_CHART`: N 280/560, P 10/25, K 108/280 kg/ha).

## Decision

1. **Default reader = offline, on CPU.** Pipeline:
   1. Preprocess with OpenCV: grayscale, find the card's outline and undo
      perspective when a quadrilateral is found, rescale to a fixed height.
   2. OCR with **RapidOCR** (PP-OCR text detection + recognition models on
      ONNX Runtime). Output: text, box, confidence per token.
   3. **Label-anchored parser:** group tokens into rows by vertical overlap;
      find each parameter's row by a synonym table (e.g. `available nitrogen`,
      `nitrogen (n)`, `n`), take the numeric token to the right of the label as
      the value, and the unit from the same row or the column header. The
      synonym table and unit lexicon are data files, extended as real cards
      arrive.
   4. **Refusal rules** (each sets `legible=false`, so the farmer is asked):
      OCR confidence of the value or label below threshold τ; a malformed
      number; two candidate values on one row; a printed rating that disagrees
      with the rating of the read value.
   5. Output is the existing `SoilReportExtraction`, so `normalize.py`,
      `service.py` and the API don't change. Each field also carries a
      `reader_note` (why it was refused) for the audit block.
2. **Engine choice by measurement.** Tesseract 5 (Apache-2.0) is the
   comparison engine. Both run through the ADR-0003 harness; the default is the
   one with the lower **silent-error rate** on dose fields, with coverage as the
   tie-breaker. τ is tuned on the synthetic dev split and re-tuned on real cards
   before any claim.
3. **Claude vision stays as an option**, selected by `AGRIMATE_READER=claude`
   plus a key, never the default, and judged on the same harness (ADR-0007).
4. **Models are baked into the image** and loaded from disk. The reader must
   never download a model at run time; a test fails if it opens a network socket.
5. PDFs: render page 1 to an image (only if a permissive renderer is available;
   otherwise PDFs need the cloud reader and say so).

Versions checked on PyPI, 3 Dec 2026: `rapidocr` 3.10.0 (Apache-2.0, released
8 Oct 2026), `onnxruntime` 1.32.0 (MIT), `opencv-python-headless` 5.1.0.95
(Apache-2.0), `pytesseract` 0.3.13 (Apache-2.0). Pin exact versions.

## Alternatives considered

- **PaddleOCR-VL or another document VLM on CPU.** Not now: a ~0.9B-parameter
  model on a laptop CPU is likely seconds per card, and it is a generator that
  can produce a plausible wrong number with no token confidence to gate on.
  Revisit if the parser's coverage on real cards is poor.
- **Fixed-coordinate template.** Rejected: layout unverified, 22 languages,
  phone photos are skewed.
- **Keep Claude vision as default.** Rejected: paid, online, image leaves the
  device, and no measured silent-error rate.
- **Train a custom detector for the table.** Rejected: no labelled real cards
  yet; the anchor parser needs none.

## Consequences

- G2 passes: the headline path is free and offline.
- Coverage will be lower than a VLM's on messy photos. That is the intended
  trade: an unreadable field becomes a question, which costs the farmer seconds;
  a silent wrong field becomes a wrong fertilizer purchase.
- The synonym table is only as good as the cards it has seen. Until real cards
  arrive, the reader is validated on synthetic cards only, and the README says so.
- Docker image grows by the OCR models (tens of MB) and OpenCV.

## How we will know it worked

- `agrimate read card.jpg` returns the six fields with no network (container run
  with `--network none`).
- On the synthetic test split: dose-field silent-error rate and coverage are in
  a committed results file (ADR-0003). On ≥50 real cards: the same file format,
  and only those numbers appear in the README.
