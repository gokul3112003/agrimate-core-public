# ADR-0007: No LLM in the default path; photos are never stored

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar

## Context

Two questions every reviewer asks of an "AI for farmers" product: why an LLM
at all (cost per card, offline?), and what happens to the farmer's data.

Today the photo reader defaults to the largest Claude tier (`claude-opus-5-5`),
the image leaves the device, and `/api/soil-score` asks an LLM for a 0–100
"soil health score" that contradicts the repo's own rule that the model only
transcribes. A Soil Health Card photo can carry the farmer's name, mobile
number, survey number and sometimes Aadhaar: personal data under India's DPDP
Act 2023.

## Decision

1. **The default path has no LLM and no network call:** offline reader
   (ADR-0002) → deterministic engine (ADR-0004).
2. **Cloud reader, opt-in only** (`AGRIMATE_READER=claude` plus a key):
   - transcription only, never dosing or advice (unchanged rule);
   - default model moves from the largest tier to the smallest current tier,
     picked from current pricing in Phase 3 and judged on the ADR-0003 harness
     before it may be recommended;
   - the page and the API response say "read by a cloud service" when it is used.
3. `/api/soil-score` is removed (ADR-0001). `/api/voice` (cloud speech-to-text,
   LLM answer, text-to-speech) stays as an **opt-in prototype**: it answers 503
   unless both paid keys are set, sends audio off the device when enabled, and
   the app shows it only when the service reports it as configured. It is
   not evaluated and makes no claim.
4. **Data handling:**
   - The uploaded image is held in memory for the request and never written
     to disk or logs.
   - The response's `audit` block keeps an input fingerprint (SHA-256), the
     engine version and the canonical values, enough to reproduce a decision
     without the photo. No name, phone or location is collected.
   - Real evaluation cards follow ADR-0003: consent, personal fields covered,
     images kept out of git.
5. A test asserts that the default reader opens no socket, and another that
   the request handler writes no file.

## Alternatives considered

- **Keep the cloud reader as default for higher coverage.** Rejected: paid,
  online, sends personal data off-device, and unmeasured.
- **Local LLM for explanations ("why this dose").** Not now: the explanation
  is templated text from the equation, which is exact and translatable. A
  generator adds risk without adding information.

## Consequences

- Cost per card on the default path is zero, and the system works without
  internet once the image is built.
- The cloud reader, when enabled, is a separately evaluated component, not a
  silent fallback.

## How we will know it worked

- With no keys set, `docker compose up` produces plans from photos.
- The no-socket and no-file tests pass in CI.
