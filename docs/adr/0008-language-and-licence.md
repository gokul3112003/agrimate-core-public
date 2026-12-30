# ADR-0008: Farmer-facing text needs a named native reviewer; permissive dependencies only

- Status: Proposed
- Date: 2026-12-04
- Decider: Gokul Rajasekar

## Context

Plans, questions and warnings are shown in English, Tamil and Hindi
(`ml/app/soil/i18n.py`). The Tamil and Hindi strings were drafted without a
native speaker's review. In this product a mistranslated unit, nutrient or
"do not exceed" is an agronomy error, not a style issue.

The repository is proprietary. Portfolio rule (chakra-gi ADR-0005): no AGPL
code (e.g. Ultralytics) in shipped code.

## Decision

### Language

1. Every non-English string set carries a review record: reviewer name,
   date and the commit reviewed, in `ml/app/soil/i18n_review.json`.
2. Until a language has a review record, the page and the CLI show
   "Draft translation, not yet reviewed" in that language and in English.
3. Numbers, units and product names (DAP, urea, MOP) are rendered from data,
   never translated by hand inside sentences, so a reviewer checks wording
   only once.
4. The owner names the reviewers: one Tamil and one Hindi speaker, ideally
   with extension or agronomy experience.

### Licence

1. Shipped dependencies must be under permissive licences (Apache-2.0, MIT,
   BSD, PSF, ISC). A CI step lists installed licences and fails on GPL, LGPL or
   AGPL in the runtime image.
2. OCR model files: record source URL, licence and SHA-256 in
   `ml/models/MODELS.md`. RapidOCR is Apache-2.0 (PyPI, checked 3 Dec 2026);
   the licence of the exact PP-OCR model files it loads is checked in Phase 3
   before they are baked into the image.
3. The repo stays proprietary. Making it public is a separate decision after
   real-card evaluation, together with whether the reader becomes Apache-2.0.

**Amended on 24 Dec 2026, when the check was built.** Rule 1 as written can't hold for a whole image: every Debian or
Alpine image contains GPL programs, such as its shell. It now applies to what our code is built from:

- npm and Python packages: the permissive list, with a written reason for each exception (`certifi` and `tqdm`, MPL-2.0).
- Libraries inside a Python package: a known licence each. FFmpeg (in OpenCV) and GEOS (in Shapely) are LGPL. We accept
  that, because they are separate files that can be replaced, and both packages are needed by the card reader.
- System packages: everything except licences that reach a service used over the network (AGPL, SSPL) or forbid
  commercial use.

The website's image had an LGPL picture library that no page used (libvips, 45 MB). It is taken out. The models'
licence is checked and recorded (rule 2). [docs/LICENCES.md](../LICENCES.md) says what the licences ask of us.

**Amended on 28 Dec 2026:** The copyright holder approved releasing the repository’s own code under Apache-2.0. This supersedes the proprietary licensing decision in rule 3; dependency and translation requirements remain unchanged. Real-card evaluation is still outstanding and the change in licensing makes no new claim about validation.

## Alternatives considered

- **Machine translation at run time.** Rejected: needs a network or a large
  model, and nobody has reviewed the output.
- **English only.** Rejected: the target users read Tamil or Hindi first, and
  the vernacular plan is part of the killer feature.

## Consequences

- The Tamil and Hindi pages carry a visible "draft" label until reviewed.
  That costs some polish in a demo and is the honest state.
- Adding a language means adding a reviewer, not just strings.

## How we will know it worked

- `i18n_review.json` has entries for Tamil and Hindi with real reviewer names.
- The licence check passes on the built image.
