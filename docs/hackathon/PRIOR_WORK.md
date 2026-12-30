# AGRIMATE prior-work disclosure

Prepared 2026-12-10. Baseline: `feat/mvp-soil-demo` at `6be0b83`; submission branch: `stage2/kjsce-pack`. Dates below distinguish ADR document dates from implementation commits. An ADR marked Proposed is a design record, not proof that every planned item shipped.

## Already exists before the event

- **2026-12-04 — design records:** ADR-0001 through ADR-0010 carry this date. They cover whole-app scope, offline reading, reader evaluation, published dose equations, packaging, shared core and benchmarks, LLM/data policy, languages/licence, phone sign-in and marketplace rules. The ADR commit `2aff3f2` is dated 2026-12-03; report the document dates separately rather than treating them as implementation dates. Sources: `git log`; `docs/adr/*.md`.
- **2026-12-04 — implemented baseline:** `96f55f8` adds offline soil-card reading, phone sign-in, marketplace rules and tests; `689d14c` adds frontend integration and browser checks; `bb6a50d` records QA fixes. Reader and deterministic dose method: `docs/adr/0002-offline-card-reader.md`, `docs/adr/0004-dose-engine-rules.md`; scope and limitations: `docs/TEST_REPORT.md`.
- **2026-12-05 — integration:** `75d9a58` merges the reader, sign-in, marketplace and QA work. This is prior work, not a feature to be credited to the event. Source: `git log`.
- **2026-12-06 — smudge handling and corrected evaluation:** `4b9fa04` adds refusal for smudged values and fixes the scorer/generator; `fcff2df` documents the corrected historical claim. The test report describes the earlier scorer blind spot and remaining limitations. Sources: `git log`; `docs/TEST_REPORT.md`.
- **2026-12-08 — later smudge checks:** `48ae6ac`, `39cc123`, `826c68f` and `c89d0c4` add checks around OCR boxes, paper, faint traces, digit height and confidence under a layer; `11812ed` records results. These checks still have documented misses. Sources: `git log`; `docs/TEST_REPORT.md`.
- **2026-12-09 — recorded demo and judge pack:** `ad7caf7` adds the stained synthetic sample, `1038a9f` adds the recorded demo, `c910c87` adds judge documents and sandbox results, and `fa5321e` renumbers the decision to ADR-0012. ADR-0012 is dated 2026-12-09. The demo already shows sign-in, a clean synthetic card, a stained synthetic card with a potassium question, an answer and a refused receipt. Sources: `git log`; `docs/adr/0012-recorded-soil-card-demo.md`; `docs/mvp/JUDGE_README.md`.
- **2026-12-09 — telemetry switch and laptop evidence:** `9f36a06` disables reader telemetry, `3916a48` adjusts its test, and baseline `6be0b83` adds laptop measurements. The recorded demo runs predate the telemetry fix; the browser gate did not observe container traffic. Sources: `git log`; `docs/mvp/METRICS_CARD.md`; `docs/mvp/results/*.json`.

The current task prepares submission prose and document checks before the event. It does not create the baseline application or constitute event implementation.

## Planned during the 24-hour event only

These are proposed increments, not existing features or promised field outcomes:

- Build configurable OCR thread settings and a comparison runner to investigate laptop timing variability. Basis: `docs/mvp/METRICS_CARD.md`; benchmark design: `docs/adr/0006-shared-core-and-benchmarks.md`.
- Build a view comparing a typed printed nutrient recommendation with the engine output using synthetic examples; keep disagreements visible and coefficients unchanged. Basis: agreement-table plan in `docs/adr/0004-dose-engine-rules.md`.
- Build a printable Tamil counter-plan prototype and regression checks for the added views. Retain source, warnings and unanswered inputs. Native-speaker review remains pending. Basis: counter-mode hypothesis in `docs/business.md`; language-review limitation in `docs/HACKATHON_PITCH.md`.

## Outside the event build and evidence still needed

Real-card evaluation, consented collection, independent labelling and held-out scoring remain future work under ADR-0003. Farmer comprehension, adoption, agronomic outcomes and customer willingness to pay are unmeasured. Team names, roles and a verified AI-use disclosure must be supplied before submission: [TODO: Gokul].
