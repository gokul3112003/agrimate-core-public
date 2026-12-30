# ADR-0012: One-command recorded soil-card demo, checked against the card labels

- Status: Proposed
- Date: 2026-12-09
- Decider: Gokul Rajasekar
- Numbering: ADR-0011 is taken by the privacy and sessions decision in PR #10.

## Context

Corporate hackathon judges give a demo about three minutes and often watch a recording instead of
a live run. The app already has a 13-step browser test (`frontend/e2e/smoke.cjs`) and a GIF capture
script, but neither is a demo a person can start with one command and trust:

- the smoke test checks that pages work, not that the reader returned the printed numbers;
- the GIF capture does not check anything and does not show the strongest behaviour: a card with a
  stain over one value, where the app asks instead of guessing;
- nothing proves a passing demo needed no internet;
- the host ports are fixed at 3000 / 3001 / 8000, and the Aspire 7 already runs another demo on 8000.

## Decision

1. `scripts/demo/run_demo.sh` runs `RUNS` demos. Each run brings the whole stack up under its own
   compose project (`AGRIMATE_PROJECT`, default `agrimate-demo`), plays the story, and takes the
   stack down with its volumes, so every run starts from an empty database. It never stops or
   removes another project's containers. `BUILD=0` reuses the built images (no internet).
2. The compose file takes its host ports from `AGRIMATE_WEB_PORT`, `AGRIMATE_API_PORT` and
   `AGRIMATE_ML_PORT` (defaults 3001 / 3000 / 8000). The browser URLs baked into the web image and
   the CORS origins follow them. `run_demo.sh` spells all of them out, so an older compose that
   does not expand nested defaults still gets the right values.
3. `scripts/demo/soil_demo.py` drives the real web app in Chromium at phone width (412 x 860) and
   records it: demo sign-in; a clean card (phosphorus printed as P2O5) gives a plan in kg and bags;
   a card with a stain over potassium makes the app ask for K, the farmer types it, the plan
   follows; a fee receipt is refused. A network gate lets requests through only to the three local
   services and counts the rest.
4. A run passes only if all 17 checks pass. The reader checks compare the JSON the page received
   with the label the card generator wrote (`ml/samples/labels.json`): N, P and K exactly as printed
   on the clean card; on the stained card N and P exactly as printed, K empty, and potassium the only
   question; no plan for the receipt; no demo fixtures; every plan names its source and page. Five
   screen checks, no blocked request and no page error complete the list.
5. The stained card is a new committed sample, `ml/samples/synthetic-card-4-stain.jpg`
   (generator seed 3000074). `ml/tests/test_reader_e2e.py::test_demo_samples_read_as_labelled`
   keeps every committed sample reading as its label says, so a reader change that would break the
   stage demo fails CI first.
6. CI runs the demo once against the images the stack job built, and uploads the recording,
   screenshots and `run.json`.

## Alternatives considered

- **Extend `smoke.cjs`.** It tests sign-in, the marketplace and orders against one long-lived
  database; mixing a recorded story into it would make both harder to read. The demo reuses its
  selectors instead.
- **A screen recording by hand.** Faster once, but it proves nothing and goes stale with the UI.
- **Pick the stained card at random each run.** Five runs would show five different cards, but a
  failure would be hard to reproduce. One fixed card, plus the reader's own sweeps
  (`ml/eval/occlusion_sweep.py`), is the better split.

## Consequences

- The numbers in `docs/mvp/METRICS_CARD.md` come from synthetic cards. They show the app does what
  it says on these cards; they are not a measure of how often it reads real Soil Health Cards right.
- Changing a host port means building the web image again (`BUILD=1`), because Next.js bakes the
  API and reader URLs into the browser bundle.
- Playwright and Chromium are a demo-only dependency (`.venv-demo/`, created on first use); the app
  images do not contain them.

## How we will know it worked

- `RUNS=5 bash scripts/demo/run_demo.sh` passes 5 / 5 with 0 blocked requests in the cloud sandbox
  and on the Acer Aspire 7.
- The CI stack job runs the demo on every pull request and stays green.
