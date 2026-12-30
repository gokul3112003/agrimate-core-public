# AGRIMATE

A rice farmer in Tamil Nadu gets a Soil Health Card with a dozen numbers on it. The card does not
tell them how many bags of urea, DAP and potash to buy for their own field. AGRIMATE reads a photo
of the card on an ordinary CPU, with no network and no cloud AI. It turns the values into bags for
the farmer's field size. When a value is unclear, it asks instead of guessing.

Around that sits a small farmer web app: phone sign-in, crop listings, and requests for farm inputs.

<img src="docs/img/demo.gif" width="320" alt="Phone-width demo: demo sign-in, a synthetic card photo becomes 1 bag of DAP and 2.8 bags of urea for one acre, then typed values with potassium missing make the app ask for it">

The demo (22 s, phone width, synthetic card, demo sign-in): photo to bags, how each field was read,
then typed values with potassium missing, where the app asks instead of guessing. A full-page
screenshot is in [docs/img/soil-plan.png](docs/img/soil-plan.png).

## Status (read before demoing or quoting)

**Hackathon prototype. Not field-tested with farmers. Not an agronomy advisory service.**
Every reader number below comes from synthetic cards. Accuracy on real Soil Health Cards has not
been measured.

| Part | State | Evidence |
|---|---|---|
| Card reader (`ml/app/reader`) | OpenCV straightens the card, RapidOCR (ONNX, CPU) finds the words, and a label-anchored parser pairs each label with its value and unit. The parser drops any value it is unsure of: unit unclear, label misread, value out of range, or a printed rating that disagrees. It also refuses a value when the paper under it is darker than the paper beside it, its ink is faint for that card, there is ink beside it that OCR left out, a patch brighter than the paper covers it (a smudge, stain, glare or correction fluid), the paper right beside it differs from the paper under it, or its box is shorter than the card's other values. OCR reads through a translucent smudge at full confidence, and under a darker one it can return only the part of the value it still sees. It needs no network at run time. | 0 silent dose errors on 573 N/P/K fields from 200 synthetic test cards (95% CI upper bound 0.67%). 94.8% of those fields were read; the rest were refused and asked for. The card prints 16 of them as smudged; 0 were read. 9 non-report photos, 0 plans. Stress test on 20 new cards with painted smudges: 1 of 5,568 smudged values read wrong (below). `ml/eval/results/` |
| Dose engine (`ml/app/soil`) | Nine Tamil Nadu rice profiles from published TNAU soil-test crop-response (STCR) equations. The engine is deterministic and asks for any missing or implausible value. | `tests/test_dose.py` reproduces the source's 96 printed ready-reckoner rows to within ±1 kg/ha, one misprint aside. See [ml/SOIL_PLAN.md](ml/SOIL_PLAN.md). |
| CLI | `agrimate read`, `plan`, `profiles`, `synth`, `eval`, `bench`. | `ml/tests/test_cli.py` |
| Phone sign-in | 6-digit OTP via MSG91, or a demo mode that is labelled on screen and sends no SMS. Codes are stored hashed, expire in 5 minutes and allow 5 tries. A number can ask once per 30 s and 5 times an hour; an IP gets 10 sign-in requests per 15 minutes. Each sign-in is a server-side session (HS256 JWT carrying its id): it ends after 7 days, or 72 h unused, or when the farmer signs it out, and every request checks it. Downloading data, deleting the account and signing other devices out need a fresh code first. | `backend/tests/`, plus attack tests against real Postgres ([TEST_REPORT](docs/TEST_REPORT.md)) |
| Marketplace | Farmers post, edit, mark sold or cancel their own listings. Ownership is checked in the SQL, so another farmer's id gets 404. Concurrent state changes have one winner. | `backend/tests/pg/attack.test.ts` |
| Input requests | A **sample** catalogue. A request is stored as a `DRAFT` and the server computes the total. No supplier, ERP or payment is connected: nothing is shipped or charged. | same |
| Web app (`frontend/`) | Next.js: sign-in, own listings, own draft orders, and the soil page (photo or typed values). It needs a connection to its own servers: there is **no** service worker. | 45 unit tests; a 22-step browser test against the running stack |
| Legacy endpoints | `/api/voice` and `/api/soil-score` need paid OpenAI or Anthropic keys and return 503 without them. No page uses them. `/api/soil-score` is an LLM opinion, not a validated index. | `ml/tests/test_api.py` |

## Try it

Docker, one command (the first build takes a few minutes):

```bash
docker compose up --build
# app        http://localhost:3001
# plan API   http://localhost:8000/docs
```

Sign in with a demo number from the yellow banner (`9999900001` or `9999900002`, code `246810`). No
SMS is sent, and the banner says so. Then open **Soil plan**, choose a card photo from
`ml/samples/` and press **Make my plan**.

The recorded hackathon demo, one command (ADR-0012): a fresh stack, then a browser at phone width
signs in, reads a clean card, a card with a stain over potassium (the app asks for K) and a receipt
(refused), records it and checks the reader's numbers against each card's label.

```bash
bash scripts/demo/run_demo.sh            # out/demo/run-1/demo.mp4 + run.json (17 checks)
RUNS=5 BUILD=0 bash scripts/demo/run_demo.sh
```

Judge pack: [docs/mvp/JUDGE_README.md](docs/mvp/JUDGE_README.md),
[METRICS_CARD.md](docs/mvp/METRICS_CARD.md), [DEMO_SCRIPT.md](docs/mvp/DEMO_SCRIPT.md).

The reader and planner from the terminal, with the container cut off from every network:

```bash
docker build -t agrimate-ml ml
docker run --rm --network none agrimate-ml \
  agrimate plan samples/synthetic-card-3-p2o5.jpg --area 1 --unit acre
```

Without Docker:

```bash
cd ml && pip install -r requirements.txt
python -m app.cli read samples/synthetic-card-3-p2o5.jpg
python -m app.cli plan samples/synthetic-card-3-p2o5.jpg --profile tn-rice-kharif-noyyal --area 2 --unit acre
python -m app.cli profiles
```

## How it works

```
phone browser ─► web  (Next.js, :3001)
                  ├─ sign-in, listings, orders ─► api (Express, :3000) ─► Postgres
                  └─ card photo / typed values ─► ml  (FastAPI, :8000)
                                                    reader: decode → find + warp card → RapidOCR (CPU)
                                                            → pair label / value / unit by position
                                                            → refuse unsure values (closed reason set)
                                                    plan:   P₂O₅→P ×0.4364, K₂O→K ×0.8301, ppm→kg/ha
                                                            → STCR equations → DAP, urea, MOP bags
                                                            → "needs_input" questions instead of guesses
```

Design decisions and the alternatives that were rejected are recorded in [docs/adr/](docs/adr/README.md).
The main ones:

- **Classical OCR plus a parser, not a vision-language model** (ADR-0002). It runs on the reference
  laptop's CPU with no network or API bill, and every refusal has a named reason.
- **Silent-error rate is the metric** (ADR-0003). A refused value costs the farmer one question.
  A wrong value read with confidence costs a wrong dose. The eval counts both and reports a Wilson
  95% interval.
- **The dose is arithmetic, never a model** (ADR-0004). The same card always gives the same plan.

## Results

Reader regression on synthetic cards (`agrimate synth` + `agrimate eval`, τ = 0.80, 8 Dec 2026, commit `c89d0c4`, cloud container: Ubuntu 24.04, 4 vCPU Xeon):

| Split | Cards | N/P/K fields | Silent errors | 95% CI | Read | Smudged fields read | Plans | Wrong plans | Plans on non-reports |
|---|---|---|---|---|---|---|---|---|---|
| test (seed 1) | 200 | 573 | 0 | 0 – 0.67% | 94.8% | 0 of 16 | 164 | 0 | 0 of 9 |
| CI gate (seed 3) | 100 | 288 | 0 | 0 – 1.32% | 95.5% | 0 of 8 | 86 | 0 | 0 of 4 |
| dev (seed 1) | 200 | 579 | 0 | 0 – 0.66% | 96.2% | 0 of 13 | 173 | 0 | 0 of 7 |
| test, Docker image's 2 fonts | 200 | 576 | 0 | 0 – 0.66% | 94.4% | 0 of 16 | 165 | 0 | 0 of 8 |

**Repeated on 23 Dec with `offline-reader/0.2`** (the OCR library's direction step is off, defect 17 in [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md)): test 0 silent errors in 573 fields, 96.0% read, 170 plans, 0 wrong; CI gate 0 in 288, 94.8% read, 84 plans, 0 wrong. Smudge stress test on 4 new cards: 0 of 1,152 painted values read wrong. The other two rows were not repeated.

**Repeated on 24 Dec with `offline-reader/0.3`**, which can also read the layout of the government's Soil Health Card:

| Layout | Set | N/P/K fields | Silent errors | 95% CI | Read | Plans | Wrong plans |
|---|---|---|---|---|---|---|---|
| ours | test (seed 1), 200 cards | 573 | 0 | 0 – 0.67% | 96.5% | 171 | 0 |
| ours | CI gate (seed 3), 100 cards | 288 | 0 | 0 – 1.32% | 94.8% | 84 | 0 |
| government's | CI gate (seed 3), 100 cards | 288 | 0 | 0 – 1.32% | 92.0% | 62 | 0 |
| government's | test (seed 1), 200 cards | 573 | 0 | 0 – 0.67% | 93.2% | 135 | 0 |

The government layout gives fewer plans because 1 in 8 of its nitrogen values is a printed 0, as on the real cards, and a 0 is not a measurement. Smudge test on the government layout: 1 of 2,976 painted values was read wrong; after that fix 0 of 1,824 on 13 new cards. On our layout: 0 of 2,592 on 9 new cards.

**Repeated on 25 Dec with `offline-reader/0.4`**, which no longer takes P₂O₅ for P when OCR loses its small lowered digits (defect 36). In the build's own image, 100 cards each (seed 3):

| Layout | N/P/K fields | Silent errors | 95% CI | Read | Plans | Wrong plans |
|---|---|---|---|---|---|---|
| ours | 288 | 0 | 0 – 1.32% | 95.1% | 85 | 0 |
| government's | 288 | 0 | 0 – 1.32% | 92.7% | 67 | 0 |
| ours, digits of P₂O₅ and K₂O small and lowered | 288 | 0 | 0 – 1.32% | 95.1% | 84 | 0 |

The reader before gave 25 wrong phosphorus and potassium values on the third set (drawn with the cloud container's fonts, not in the build's image).

**Real cards: 1 seen, 0 that count.** A search of public sources found one filled government card that may be looked at: all 6 of its values were read right, after the reader had been changed while looking at it. That is no accuracy figure. See [docs/evidence/REAL_CARD_SEARCH.md](docs/evidence/REAL_CARD_SEARCH.md).

**The 4 Dec table (0 silent errors in 573 fields) was wrong.** The scorer accepted a value read through a smudge whenever the digits matched, and the generator drew fonts from whatever the machine had, so the same seed made a different card in CI (5 fonts) and in Docker (2). Rescored on the laptop's Docker image, the old reader read a smudged phosphorus value (40.8 kg/ha) in 576 fields and built 1 wrong plan on it. The fix, the stress test and two outside reviews are defect #17 in [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

**Stress test (8 Dec).** `ml/eval/occlusion_sweep.py` paints every smudge shape (whole value, last digit, wide, lower half), opacity from 0.3 to 0.95 and grey from 40 to 250 (white) over the N/P/K values of each card and reads it again. Each version of the smudge check was tuned on cards already used and then measured on cards it had never seen. Smudged values read wrong: v3.1 40 of 2,208 (8 cards), v3.3 19 of 5,760 (20 cards), v3.4 6 of 5,184 (18 cards), v3.5 1 of 5,568 (20 cards). The one v3.5 miss is potassium 177.9 read as 177: its ".9" is under a 0.95-opaque white patch only 6% brighter than the row's paper, which glare also does to clean cards. On 300 new clean cards, 3 of 1,630 clean values were refused (one question each) and none was read wrong. Summary: `ml/eval/results/2026-12-08-occlusion-stress-rapidocr.json`.

Synthetic cards are a regression gate, not evidence about real cards (ADR-0003). The real-card
number needs at least 50 hand-labelled Soil Health Cards.

Tests (all pass; details and the 17 defects they caught in [docs/TEST_REPORT.md](docs/TEST_REPORT.md)):

| Suite | Count | Coverage |
|---|---|---|
| Backend unit (jest) | 344 | lines 83.3% |
| Backend against real Postgres 16 (IDOR, races, OTP brute force, migrations, constraints, privacy rights, database restart) | 51 | |
| ML (pytest: parser, reader, smudge check, eval scorer, CLI, API, upload guard, admission queue, request limits, no-network, dose) | 1,019 | 94% of `app/` |
| Frontend unit (`node --test`) | 45 | pure helpers |
| Repo scripts (`scripts/tests`: demo checks, claims, advisory check, attack scan, mutation run) | 114 | |
| Mutation run on the dose calculation | 1,000 planted faults | 988 noticed, 12 change no answer, 0 unnoticed |
| Browser end-to-end (Playwright, Chromium, live stack) | 22 steps | |
| Accessibility (axe-core, WCAG 2.2 A and AA rules, 15 page states, phone and desktop) | no violation found | not tested with a screen reader user |
| Backup and restore drill (`scripts/db/restore_drill.sh`) | 12 checks | every row and the schema |

Latency on the reference laptop (Acer Aspire 7, i5-12450H, 4 OCR threads, 300 runs,
[ml/bench/README.md](ml/bench/README.md)): a whole card read takes 2.92 s median and 3.88 s at p95,
and OCR is nearly all of it. Peak memory was 693 MiB. That run was native Windows with other programs
using the laptop, not the WSL2 container the app ships in, so the p95 is probably pessimistic. Set
`AGRIMATE_OCR_THREADS=4` on that laptop: the default thread count doubles the p95 there. For
comparison, a 4-vCPU cloud VM: 2.24 s median, 2.44 s p95.

## Run without Docker

```bash
# 1. Postgres
createdb agrimate                 # tables are created by the API on start (backend/migrations)

# 2. ML service
cd ml && pip install -r requirements.txt
uvicorn main:app --port 8000      # standalone plan page: http://localhost:8000/soil

# 3. API
cd backend && npm ci && cp .env.example .env    # set DATABASE_URL and JWT_SECRET (openssl rand -hex 32)
npm run dev                                     # demo sign-in by default, no SMS

# 4. Web
cd frontend && npm ci
NEXT_PUBLIC_API_URL=http://localhost:3000 NEXT_PUBLIC_ML_URL=http://localhost:8000 npm run dev -- -p 3001
```

With `NODE_ENV=production` the API refuses to start unless `JWT_SECRET` is at least 32 characters.
Real SMS needs `SMS_PROVIDER=msg91`, `MSG91_AUTH_KEY` and `MSG91_TEMPLATE_ID` (ADR-0009). Hosting
notes: [DEPLOYMENT.md](DEPLOYMENT.md).

## Tests and CI

```bash
cd backend  && npm ci && npm test && npm run build
cd frontend && npm ci && npm test && npm run typecheck && npm run lint -- --max-warnings 0 && npm run build
cd ml       && pip install -r requirements-dev.txt && pytest -q
python scripts/check_claims.py         # fails on unsupported accuracy, offline or supplier claims
BASE_URL=http://localhost:3001 node frontend/e2e/smoke.cjs   # against a running stack, needs playwright
```

GitHub Actions runs all of these on every push and pull request. It also runs the backend against
Postgres 16, the synthetic reader eval gate, and a `stack` job. That job runs
`docker compose up --wait`, then the CLI with `--network none`, then the browser test. CI uses no
API keys.

## Known gaps

- Real-card accuracy is unmeasured. The next step is at least 50 hand-labelled Soil Health Cards
  (they stay out of git: personal data).
- The smudge check has known misses on painted test smudges: a digit under nearly opaque white that is less than 1.09 times as bright as the paper (glare reaches 1.07 on clean cards) and leaves no faint trace (two values in the stress tests: 98.1 read as 98, 177.9 read as 177), an OCR misread of a value under a layer too light to measure, an opaque blot that erases only the stroke telling two digits apart, a value whited out down to a table rule, and pen strokes or marks thinner than about a third of a digit. A strong glare spot on dim paper is refused as a bright patch, and a clean value on dim paper that OCR reads below 0.97 confidence is refused as possibly smudged; each costs the farmer a question. See "What this report does not prove" in [docs/TEST_REPORT.md](docs/TEST_REPORT.md).
- Rice in Tamil Nadu only (nine profiles).
- Real SMS needs DLT registration, an MSG91 template and credits.
- Only the fertilizer plan (Tamil, Hindi) and the profile form (five languages) are translated. Sign-in, the
  marketplace, inputs, account and the privacy notice are in English only.
- No translation has been reviewed by a native speaker.
- The session token lives in `localStorage` (a strict nonce CSP limits what script can run), and the
  per-IP request cap is per process. Both are explained in [SECURITY.md](SECURITY.md).
- There is no buyer messaging: "Contact seller" is disabled. Listings show `seller_name` from
  `users.full_name`, which nothing sets yet.
- The farmer profile page saves to the browser only.

## Security and privacy

The standards map ([docs/security/README.md](docs/security/README.md)) lists what the app does
against India's DPDP Act and Rules 2025, CERT-In directions, the IT Rules, the E-Commerce Rules,
OWASP ASVS 5.0 and ISO/IEC 27001:2022 Annex A, with the open gaps. It is a self-assessment: no
auditor has checked it and it holds no certificate. Farmers can see, download and delete their
data and end sessions (`/account`); the decisions are in
[ADR-0011](docs/adr/0011-privacy-rights-and-sessions.md). Run it with real farmers' data only after
the steps in [DEPLOYMENT.md](DEPLOYMENT.md#running-it-with-real-farmers-data).

## Roadmap

1. Label at least 50 real Soil Health Cards and publish the real-card silent-error rate and
   coverage (ADR-0003).
2. Time the `ml` container under WSL2 on an idle Aspire 7, and `POST /api/soil-plan` over HTTP.
3. Have native speakers review the Tamil and Hindi text, then add voice playback of the plan.
4. Add profiles for the next crops in Tamil Nadu from the published STCR equations.
5. Run a counter pilot with input retailers ([who might pay](docs/business.md)).

More: [interview defence](docs/INTERVIEW_DEFENSE.md) (hard questions, straight answers), the
[hackathon pitch](docs/HACKATHON_PITCH.md), and [who might pay](docs/business.md) (untested
hypotheses).

## About this repository

This public edition starts with a snapshot of AgriMate Core from 28 December 2026.
It includes the application, tests, synthetic examples and documentation. Earlier development
history stays private to protect contributor contact details. See [PROVENANCE.md](PROVENANCE.md)
for the project's origins and the changes made for publication.

## Licence

Copyright 2026 Gokul Rajasekar. The project’s own code is licensed under the [Apache License, Version 2.0](LICENSE). Third-party components retain their respective licences (see [docs/LICENCES.md](docs/LICENCES.md)). See [SECURITY.md](SECURITY.md) for responsible vulnerability reporting.
