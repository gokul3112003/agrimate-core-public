# AGRIMATE: Soil Card to Fertilizer Bags, with Questions When Values Are Unclear

## Problem

A rice farmer in Tamil Nadu receives soil nutrient values but needs fertilizer quantities for their own field. Turning a card into a purchase requires reading the values, checking their units, selecting a supported crop profile and scaling the result to field area. A misread decimal can survive plausibility checks and change a dose. AGRIMATE addresses this last step with explicit questions when the evidence is insufficient. [docs/mvp/JUDGE_README.md; docs/adr/0002-offline-card-reader.md]

## Solution

The existing prototype accepts a card photograph or typed values and produces a source-linked plan in kilograms and approximate bags of DAP, urea and potash. It shows how fields were read, leaves uncertain fields empty and asks for missing inputs before computing doses. The demonstration uses labelled synthetic cards, a working reader, dose engine, API and browser interface. Demo sign-in is visibly labelled and sends no SMS. [docs/mvp/JUDGE_README.md]

## What is new

The contribution is the integration of CPU card reading, unit-aware parsing, refusal checks and a deterministic bag plan with a visible source. The published fertilizer equations are prior work, not an invention of this project. Refusal is observable behaviour: a stained potassium value becomes a question rather than a plausible-looking dose. The recorded demonstration checks returned values against generator labels rather than relying on a presenter to inspect the screen. Novelty relative to other systems has not been independently established. [docs/HACKATHON_PITCH.md; docs/adr/0012-recorded-soil-card-demo.md]

## Architecture

```mermaid
flowchart TD
    Browser[Phone-width browser] --> Web[Next.js web app]
    Web --> API[Express API: sign-in, listings, draft orders]
    API --> DB[(Postgres)]
    Web --> Service[FastAPI soil service]
    CLI[Offline CLI] --> Reader
    Service --> Reader[OpenCV preprocessing and RapidOCR on CPU]
    Reader --> Parser[Label, value and unit pairing; refusal checks]
    Parser --> Engine[Normalize units; published STCR equations]
    Service --> Typed[Typed values and answers]
    Typed --> Engine
    Engine --> Result[Questions or source-linked bag plan with warnings]
```

![Existing phone-width soil plan interface; synthetic card demonstration](../img/soil-plan.png)

Figure: existing interface, `docs/img/soil-plan.png`. Architecture follows the packaging decision and judge runbook. The CLI can run with networking disabled. The browser connects to local services on the laptop; it is not an installed offline phone app. [docs/adr/0005-runtime-and-packaging.md; docs/mvp/JUDGE_README.md; docs/HACKATHON_PITCH.md]

## Method

The offline card reader follows ADR-0002. OpenCV decodes and straightens the image; RapidOCR supplies text, boxes and confidence. A label-anchored parser groups rows and pairs parameter names with numeric values and units. It checks confidence, ambiguous candidates, plausible units and agreement with printed ratings. The later smudge checks inspect paper and ink around values because OCR confidence alone can remain high when a value is obscured. Models load from disk rather than being downloaded during a read. [docs/adr/0002-offline-card-reader.md; docs/TEST_REPORT.md]

The dose engine follows ADR-0004: F = a·T − b·S, using published TNAU soil-test crop-response equations, with yield target T and available soil nutrient S in the profile's units. Oxide values are converted to elemental nutrients before the equations are applied. Product composition and bag sizes translate nutrient requirements into purchases. Missing, unreadable, unitless or implausible inputs trigger questions; an excessive yield target blocks the plan. Soil values outside the equation's tested range produce visible warnings. The plan assumes no farmyard or green manure, identifies its source page and asks the user to consult an agriculture officer or KVK before buying. The engine uses arithmetic, not an LLM. [docs/adr/0004-dose-engine-rules.md; docs/mvp/DEMO_SCRIPT.md]

## Evaluation

All measurements below concern synthetic cards and the existing prototype. Fixed-card demo repetitions test reproducibility of that story; they do not estimate accuracy on unseen real cards.

| Check | Observed result and denominator | Scope | Source |
|---|---|---|---|
| Laptop end-to-end demo | 5 of 5 runs passed; each run requires 17 checks | Acer laptop, fresh stack per run, fixed synthetic examples | [docs/mvp/METRICS_CARD.md] |
| Browser request gate | 0 outside requests across 5 laptop runs | Browser traffic only; container traffic was not covered | [docs/mvp/METRICS_CARD.md] |
| Clean synthetic card, laptop server read | 3.52 to 4.84 seconds over 5 runs | Decode, straighten, OCR and parse; not stack startup | [docs/mvp/METRICS_CARD.md] |
| Stained synthetic card, laptop server read | 2.83 to 4.22 seconds over 5 runs | Potassium left empty; a question replaces doses | [docs/mvp/METRICS_CARD.md] |
| Whole-read CPU benchmark, laptop | Median 3907 ms; ninety-fifth percentile 5967 ms; 300 timed reads | Same synthetic card, container networking disabled | [docs/mvp/METRICS_CARD.md] |
| Benchmark memory | Peak 760 MiB over 300 timed reads | Benchmark process peak, distinct from container samples | [docs/mvp/METRICS_CARD.md] |

The demo runs predate the telemetry fix. ONNX Runtime could have sent usage telemetry from the container despite the browser gate. The metrics card documents the subsequent disable setting and regression test. The benchmark used a container with networking disabled. None of these observations measures farmer understanding, field outcomes or real-card accuracy. [docs/mvp/METRICS_CARD.md]

## Limits

The cards are synthetic; no farmer has used the prototype in a field test, and real-card accuracy has not been measured. Synthetic layouts share assumptions with the parser. The stress test records a remaining smudge-related wrong read, so refusal checks do not establish safety on real damage. Crop support is limited to Tamil Nadu rice profiles. Native-speaker review of the translated plan is still planned. [docs/mvp/JUDGE_README.md; docs/adr/0003-reader-evaluation-protocol.md; docs/TEST_REPORT.md; docs/HACKATHON_PITCH.md]

ADR-0003 sets the conditions for a real-card study: consent, removal of personal fields, independent labels, logged disagreements and held-out evaluation; real images stay out of git. These are future evaluation requirements, not completed field evidence. [docs/adr/0003-reader-evaluation-protocol.md]

## Feasibility and cost

The reader and planner run offline on a laptop CPU after installation, without a GPU or a paid inference API. The full browser demonstration uses local containers and demo sign-in. Initial image and demo-tool installation requires downloads; subsequent runs can reuse the built images. Laptop measurements are reported above rather than extrapolated from a cloud machine. [docs/mvp/JUDGE_README.md; docs/mvp/METRICS_CARD.md; docs/adr/0005-runtime-and-packaging.md]

Reading consumes local CPU time; deployment still has hardware, maintenance and operator costs. Actual SMS has a per-message cost, and hosted operation adds infrastructure costs. A retailer counter is an untested distribution hypothesis, not an established customer channel. No operating budget or validated selling price is claimed. [docs/business.md]

## Impact hypothesis

If farmers and extension staff can understand source-linked bag plans and correct refused inputs, the workflow may reduce mistakes when translating soil values into purchases. This is a hypothesis requiring comprehension and agronomist review, followed by field evaluation. No fertilizer saving, yield improvement or adoption outcome has been measured. Retailer incentives could instead encourage larger purchases; the business hypotheses explicitly identify this as a reason to stop that channel. [docs/business.md; docs/mvp/METRICS_CARD.md]

## Plan for the 24-hour round

These are proposed event deliverables built on the declared baseline, not work already completed. They are scoped increments to the roadmap in the permitted sources; field recruitment and agronomic validation are outside the event build.

| Event window | New work to build at the event | Reviewable output |
|---|---|---|
| Opening quarter | Configurable OCR thread settings and a comparison runner | Laptop timing comparison using the existing benchmark protocol; investigate the variability identified in the metrics card |
| Middle half | A comparison view for a card's typed printed nutrient recommendation beside the engine output | Synthetic examples that expose disagreements without changing coefficients to hide them, following ADR-0004 |
| Closing quarter | A printable Tamil counter-plan prototype and regression checks for the new views | Labelled synthetic print example with source, warnings and questions retained; translation remains pending native-speaker review |

Planning sources: `docs/mvp/METRICS_CARD.md` (thread tuning), `docs/adr/0004-dose-engine-rules.md` (agreement table), `docs/business.md` (printed Tamil counter mode). Existing OCR, parser, equations, sign-in and recorded demo are prior work and will be disclosed as such.

## Team

- [NAME] — [ROLE]
- [NAME] — [ROLE]
- [NAME] — [ROLE]
- [NAME] — [ROLE] (optional)

## AI-use statement

[TODO: Gokul] Replace with the team's verified AI-use disclosure: tools, tasks assisted, human review and attribution required by the event. Do not submit this placeholder as a completed disclosure.

## References

- `docs/mvp/METRICS_CARD.md` and its raw `docs/mvp/results/*.json` measurements.
- `docs/mvp/JUDGE_README.md`; `docs/mvp/DEMO_SCRIPT.md`.
- `docs/adr/0002-offline-card-reader.md`; `docs/adr/0003-reader-evaluation-protocol.md`.
- `docs/adr/0004-dose-engine-rules.md`; `docs/adr/0005-runtime-and-packaging.md`.
- `docs/adr/0012-recorded-soil-card-demo.md`.
- `docs/TEST_REPORT.md`; `docs/HACKATHON_PITCH.md`; `docs/business.md`.
- `docs/img/soil-plan.png` (existing interface figure).
