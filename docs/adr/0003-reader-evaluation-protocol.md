# ADR-0003: Reader quality = per-field accuracy and silent-error rate, synthetic for CI, real cards for claims

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar
- Follows: chakra-gi ADR-0002 (no number without an evaluation file)

## Context

The README says reading accuracy on real cards is unmeasured, and that is true.
A judge's first two questions will be "how often does it misread?" and "how do
you know?". Accuracy alone is the wrong headline: a reader that refuses half the
fields and gets the rest right is safe; one that reads everything and is wrong
2% of the time sends a farmer to buy the wrong fertilizer without warning.

## Decision

### Metrics, per field and per card

For each dose field (N, P, K) and display field (pH, EC, OC) present on a card:

| Metric | Definition |
|---|---|
| **Silent-error rate (headline)** | returned as legible **and** wrong (value or canonical unit differs from the label) ÷ fields present |
| Coverage | returned as legible ÷ fields present |
| Exact-match accuracy | correct ÷ fields returned as legible |
| Needless-question rate | refused although the read value was right ÷ refused |
| **Plan-level silent error** | cards where a plan was produced and its bag counts differ from the plan built from the labelled values ÷ cards with a plan |

"Wrong" means any difference after parsing the number: 18.5 vs 18.6 is wrong.
Every rate is reported with its Wilson 95% interval (`chakra_edge_core.stats`).

### What a sample size can claim

With zero silent errors in *n* fields, the Wilson 95% upper bound is
z²/(n + z²), z = 1.96:

| Real cards | Dose fields (n = 3 × cards) | Best possible claim |
|---|---|---|
| 50 | 150 | silent-error rate < 2.5% |
| 100 | 300 | < 1.3% |
| 130 | 390 | < 1.0% |

So 50 cards is the minimum for a first claim, not a proof of safety, and the
README will say exactly that.

### Two datasets with different jobs

1. **Synthetic cards (CI regression only).** A seeded generator renders a
   12-parameter results table from a layout spec, with values drawn from
   plausible ranges, unit variants (kg/ha, ppm, kg/acre, P2O5/K2O labels) and
   phone-photo damage: rotation, perspective, blur, JPEG compression, uneven
   light, glare, low resolution. Labels are known exactly. Split: `dev` (tune
   τ) and `test` (report). Results are labelled **synthetic** wherever shown.
   The layout spec is an assumption until real cards confirm it.
   *24 Dec 2026:* one real government card did not confirm it: the reader found
   nothing on it ([REAL_CARD_SEARCH.md](../evidence/REAL_CARD_SEARCH.md)). The
   generator now draws two layouts, `simple` and `national`, and each has its
   own gate. A gate also fails when fewer than 85% of the dose fields are read,
   because a reader that reads nothing makes no silent errors either.
2. **Real cards (the only source of public claims).** ≥50 Soil Health Cards
   or lab reports, collected with the farmer's consent. Personal fields (name,
   mobile, Aadhaar, survey number, address) are covered before the photo is
   taken or blacked out before the file is shared. **Images stay out of git**:
   the repo holds labels, a SHA-256 per image and the results; the owner keeps
   the images. Two people label each card independently; disagreements are
   resolved and logged. Labels are frozen before the reader is tuned on them;
   if τ is re-tuned on real cards, a held-out half reports the numbers.

### Results files

`eval/results/<date>-<dataset>-<reader>.json`: reader name and version, OCR
model SHA-256s, τ, commit, dataset ID and size, every metric with its interval,
and the per-field confusion (which field, what was printed, what was read).
`agrimate eval <dir>` writes it. CI runs the synthetic test split and fails if
the dose-field silent-error rate rises above the committed baseline's upper bound.

## Alternatives considered

- **Character error rate (CER) as the headline.** Rejected: CER weights a
  wrong letter in a label the same as a wrong digit in a dose value.
- **Commit real card images.** Rejected: personal data (DPDP Act), and the
  repo may go public.
- **Report synthetic numbers as accuracy.** Rejected: synthetic cards share
  the generator's assumptions with the parser, so they flatter it.

## Consequences

- Until real cards exist the README has no accuracy number, only synthetic
  regression results, labelled as such.
- Plan-level silent error is the number a farmer cares about; it can be lower
  than field-level error (a misread that doesn't cross a rounding step changes
  no bag count) and is reported separately so that can't hide a field error.

## How we will know it worked

- A results file exists for the synthetic test split, produced in CI.
- The README's only accuracy claims cite a real-card results file.
