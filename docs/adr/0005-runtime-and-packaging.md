# ADR-0005: One compose command for the whole app; the soil feature also runs alone and offline

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar

## Context

Gate G1 needs a demo in at most three commands; G3 needs numbers from the
reference laptop (Acer Aspire 7, WSL2 + Docker). Today the soil demo needs a
manual `pip install` and `uvicorn`, and the full stack needs four processes
(Postgres, the Node API, the Next.js app, the Python service). ADR-0001 keeps
all four on `main`.

## Decision

1. **Four services in one `docker-compose.yml`**, each with a health check and
   a non-root user: `db` (`postgres:16-alpine`, migrations applied by the API
   on start), `api` (Node 20, `backend/`), `ml` (`python:3.12-slim`, exact pins
   in `ml/requirements.lock`, OCR models inside the wheel, ADR-0002) and `web`
   (Next.js standalone build). Default settings are demo settings
   (`SMS_PROVIDER=demo`, a demo number and code), printed by the API at start.
2. **Demo:** `git clone … && cd agrimate-core && docker compose up --build`,
   then open `http://localhost:3001/` for the app, or
   `http://localhost:8000/` for the soil plan page alone.
3. **The soil feature never depends on the other three:** `docker compose up
   ml` (or `agrimate plan card.jpg`) is the offline demo for a stage with no
   internet and no database.
4. **Offline by construction (soil feature):**
   - The default reader makes no network call, and a test fails if a socket opens.
   - CI runs the CLI inside the image with `docker run --network none` on a
     bundled sample card and checks the plan.
   - The browser path needs a published port, so compose uses a normal network;
     the guarantee there is the code path, not the network.
5. **CLI** (`agrimate`, Typer), the same code path as the API:
   - `agrimate plan card.jpg --profile <id> --acres 1.5 --lang ta [--set potassium=236:kg/ha]`
   - `agrimate read card.jpg` (extraction JSON, with refusal reasons)
   - `agrimate profiles`
   - `agrimate eval <dataset-dir>` (ADR-0003)
   - `agrimate bench` (ADR-0006)
   - `agrimate synth <out-dir> --n 200 --seed 7` (synthetic cards)
6. **Demo fallback** for a stage with no camera: bundled sample cards under
   `samples/` (synthetic, labelled) work with the offline reader. The old
   `AGRIMATE_DEMO_EXTRACTION=1` switch stays for the cloud-reader path and is
   badged "DEMO" in every response and on the page.
7. **CI** (GitHub Actions): ml tests, backend unit tests, backend tests against
   real Postgres, frontend lint and build, claims check, vendored-core check,
   licence check, synthetic eval regression, Docker build +
   `--network none` CLI smoke, and a compose health check of all four services.
8. CORS is limited to configured origins (`CORS_ORIGINS`), defaulting to the
   app's own. The wildcard origin with credentials is removed.

## Alternatives considered

- **Android app or PWA with on-device OCR.** Better for farmers, but weeks of
  work and no measurable gain for the rubric until the reader is validated.
  The page is mobile-friendly and the service runs on a laptop at a KVK or
  dealer counter. A service worker can come later with its own ADR.
- **`network_mode: none` in compose.** Rejected: it also blocks the published
  port the browser needs.

## Consequences

- Four images to build and scan. The `ml` image is the one that gets
  benchmarked (ADR-0006); the others are thin.
- First build downloads Python wheels and the OCR models once; after that the
  service needs no internet.

## How we will know it worked

- From a fresh clone, `docker compose up --build` serves the app, a demo
  number signs in, and a bundled sample card produces a plan, with no keys set.
- The CI job running the CLI under `--network none` passes.
