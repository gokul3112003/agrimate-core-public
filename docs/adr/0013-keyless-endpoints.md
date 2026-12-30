# ADR-0013: Legacy ML endpoints work without paid keys, fail with stable codes, and say what they cannot do

- Status: Proposed
- Date: 2026-12-22
- Decider: Gokul Rajasekar
- Numbering: ADR-0011 and ADR-0012 are in PRs #10 and #11; this follows them.

## Context

Four ML endpoints predate the offline reader: `/api/soil-report`, `/api/soil-score`, `/api/transcribe`
and `/api/voice`. On a deployment with no OpenAI or Anthropic key (the normal case today) they either
crashed at import time or returned a 500 whose body was a Python traceback. `/api/soil-score` asked a paid
model for a 0-100 "soil health score": an unvalidated opinion that ADR-0007 already said should not exist.
There was no way for a page to ask "what works here?" and no stable error vocabulary.

## Decision

1. **`GET /api/capabilities`** reports what this deployment can do now, booleans only: never a key, a
   key prefix or a filesystem path. A page uses it to hide or label a feature.
2. **`/api/soil-report`** transcribes a card with the offline reader (the same engine as `/api/soil-plan`).
   Cloud vision is used only when an operator selects it and a key exists, and the response says the image
   left the device.
3. **`/api/soil-score`** is replaced by a deterministic **rating-class index** (`ml/app/soil/rating.py`):
   each printed value is put in the low / medium / high class a published Indian chart gives it, each class
   is worth fixed points, and the score is the integer average of the parameters supplied. No weights were
   fitted and nothing was calibrated against yield. It is **not** a validated soil-health index and the
   response carries that disclaimer. It never produces a dose; doses come only from the STCR engine
   behind `/api/soil-plan` (ADR-0004). Missing values return `needs_input` with the questions to ask, not a guess.
   Chart limits (kg/ha unless noted): N 280 / 560, P 10 / 25, K 120 / 280, organic carbon 0.50 / 0.75 %,
   pH normal 6.0-8.5, EC 1 / 2 / 4 dS/m. Sources are listed in the response and in `rating.py`:
   Rajendiran et al., *Indian Farming* 70(03), 2020, Table 2, and the TNAU Agritech rating chart. The
   limits were taken from those sources by the author of the code and have not been re-checked by an
   agronomist; that review is an open item in `docs/PRODUCTION_READINESS.md`.
4. **`/api/transcribe`** is local speech-to-text, off by default. It turns on only when the operator sets
   `AGRIMATE_STT_LOCAL=1`, installs `faster-whisper` and points `AGRIMATE_STT_MODEL_DIR` at weights already
   on disk. The service never downloads weights. It returns a transcript only: no answer, no advice.
   Tamil accuracy is **not measured**; the response says `evaluated: false` and the page must show the
   transcript for correction.
5. **`/api/voice`** stays an opt-in cloud prototype. Without both keys it answers 503
   `voice_assistant_not_configured` naming the missing variables, before any paid call. Audio is sent from
   memory; no temporary file is written. Only the exception class name is logged, never a transcript.
6. **One error shape**: `{"detail": ..., "code": ...}` with a stable `code` (list in
   `ml/app/services/errors.py`). Validation errors keep FastAPI's location and message but never echo the
   submitted value. Every outbound provider call has a deadline (`AGRIMATE_API_TIMEOUT_S`, default 30 s) and
   a concurrency gate answers 429 `busy` instead of queueing without bound.

## Alternatives considered

- *Delete the four endpoints.* Older callers and the pitch material name them; removing them breaks links
  for no safety gain once they fail honestly.
- *Keep the LLM score.* Needs a key, costs money per call, and gives a different number each time for the
  same card. Rejected in ADR-0007.
- *Bundle Whisper weights.* ~480 MB in the image and an unmeasured Tamil error rate; opt-in is safer.

## Consequences

- With no keys the service starts, `/api/capabilities` is accurate, and no endpoint 500s on a missing key.
- The score is explainable on a whiteboard and identical on every run; it is also coarse (it steps at class limits).
- Callers that branched on the old 400 for an unsupported media type now get 415 with a code.

## Addendum, 25 Dec 2026: uploads that stop half-way

uvicorn has no time limit on a request body, and the part that has arrived is kept in `/tmp`, a 64 MB memory disk in
production. 23 uploads that stopped at 2.8 MB filled it. From then on every photo over 1 MB got
`400 There was an error parsing the body`, until those connections closed. `ml/app/services/upload_gate.py` now:

- ends a body that sends nothing for 30 s, or is not complete after 150 s, with **408 `upload_timeout`**, and closes the
  connection. The page gives up on a card after 120 s by itself, so the longer limit takes nothing from a farmer;
- lets all bodies together hold 96 MB, then answers **429 `busy`**. `/tmp` is 128 MB, so it can't be full first.

If an upload can't be stored for another reason, the answer is **503 `service_unavailable`** and one ERROR line in the log,
no longer a 400. The limits are `AGRIMATE_UPLOAD_IDLE_S`, `AGRIMATE_UPLOAD_TOTAL_S` and `AGRIMATE_UPLOADS_MB`.

Not covered: a connection that never finishes its request *headers*. The proxy in front (DEPLOYMENT.md) only passes on
complete ones, and the reader's port is not reachable from outside. One caller can still use up the 96 MB; a limit per
caller is a separate, open item.
