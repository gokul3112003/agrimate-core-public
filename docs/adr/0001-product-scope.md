# ADR-0001: Agrimate is a farmer app led by Soil-Card-to-Bags; the marketplace stays and is hardened

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar
- Revised: 2026-12-04. The first draft cut the app down to the soil feature.
  On the scope decision the owner chose "upgrade the whole farmer app"
  instead, and this text records that choice.

## Context

The repository holds two codebases of very different quality (Phase 1 audit,
3 Dec 2026, scored 41/100):

| Part | Written | Evidence it works |
|---|---|---|
| `ml/app/soil` + `/api/soil-plan`: soil report → fertilizer plan | Dec 2026 | 79 pytest cases; ten printed TNAU STCR ready-reckoner rows reproduced within ±1 kg/ha; refuses missing, unreadable or implausible values |
| `backend/` (OTP + JWT, listings, input orders), `frontend/` marketplace and inputs pages, `/api/voice`, `/api/soil-score` | Mar 2026 | Listings and orders only began to work in PR #3 (their SQL never matched `schema.sql`). No SMS provider, no sign-in UI, sample input catalogue, voice needs two paid keys, soil-score is an LLM opinion |

Market check (Phase 1 audit): ICAR already ships typed-entry soil-test
fertilizer calculators, so dose maths alone isn't novel. IFPRI/CGIAR (Aug 2026)
found that Soil Health Card information alone does not change practice. The
gap nobody fills: **the card the farmer already holds → bags of DAP, urea and
potash for this field, in their language, offline, with a published error
rate.** The marketplace is not novel on its own, but it is where the bags get
bought and the crop gets sold, so the owner keeps it in the product.

The recommended alternative (cut to the soil feature only) was put to the
owner with its cost: the whole app adds roughly 4–6 days. The owner chose the
whole app.

## Decision

1. **The lead feature is Soil-Card-to-Bags**: photo or typed values →
   canonical kg/ha → TNAU STCR doses → bag counts, in English, Tamil or Hindi,
   with a question instead of a guess whenever an input is uncertain. It works
   offline on its own (ADR-0002, ADR-0005).
2. **The farmer app stays on `main` and is upgraded**, not archived:
   - phone OTP sign-in with a real SMS provider behind a switch, and a sign-in
     screen (ADR-0009);
   - marketplace hardening: ownership checks, status rules, validation,
     migrations, tests against real Postgres (ADR-0010);
   - the inputs catalogue stays sample data and orders stay drafts until a
     supplier is connected, and both say so on screen.
3. Removed from `main`, because no screen uses them and they carry no evidence:
   `/api/soil-score` (an unvalidated LLM 0–100 opinion) and `/api/soil-report`
   (superseded by `/api/soil-plan`, which returns the same extraction plus the
   plan). Voice (`/api/voice`) stays as an opt-in prototype: off unless both
   paid keys are set, and labelled as such (ADR-0007).
4. Branch `archive/pre-scope-cut-2026-12` keeps a snapshot of the tree from
   before this upgrade. The owner creates the tag of the same name, because the
   sandbox cannot push tags.
5. The PRD and P0 task list move to `docs/history/`, marked as March 2026
   planning documents, not as the current specification.

## Alternatives considered

- **Soil-Card-to-Bags only; archive the marketplace.** Recommended in the
  first draft: one Python service, demo in one command, every feature measured.
  Not chosen: the owner wants the full farmer journey (read card → buy inputs
  → sell crop) in one app.
- **Keep the scaffold on `main`, labelled "prototype", upgrade only the soil
  feature.** Rejected: the reviewer still finds code with no evidence behind
  it, and the rubric scores the repo, not the slice.

## Consequences

- Four processes (Postgres, Node API, Next.js app, Python service) must start
  with one command. Compose does it (ADR-0005); the soil feature also runs
  alone with `agrimate` and its own page, so the offline demo never depends on
  the other three.
- CI keeps the `backend`, `backend-db` and `frontend` jobs and adds the reader
  evaluation, Docker and licence jobs.
- Real SMS cannot be zero-cost in India: every legitimate route needs TRAI DLT
  registration or a billed account (ADR-0009). Until the owner registers,
  sign-in works in demo mode only, and says so.
- The Render service built from the original public `AGRIMATE` repo is
  unaffected: it builds from that repo, not from `agrimate-core`.

## How we will know it worked

- `docker compose up --build` from a fresh clone starts all four services, and
  a farmer can sign in (demo mode), read a card into a plan, list a crop and
  save a draft input order.
- `scripts/check_claims.py` finds no reference on `main` to a feature that
  isn't there.
