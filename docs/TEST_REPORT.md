# AGRIMATE QA report

- Date: 4 Dec 2026; reader and eval rows updated 6 and 8 Dec 2026 (defect #17)
- Branch: `phase3/build` (stacked on PR #4 `docs/phase2-adrs` and PR #3 `cleanup/landmines`)
- Scope: the offline soil-card reader and CLI (`ml/`), the plan API, phone OTP sign-in, the
  marketplace and input orders (`backend/`), the migrations, and the farmer web app (`frontend/`).
- Method: tests written first against each requirement in ADR-0003, ADR-0005, ADR-0009 and ADR-0010,
  then attack tests (IDOR, mass assignment, injection, brute force, races, hostile files), then a
  manual mutation check on the backend.
- Machine: the cloud CI-class VM, not the reference laptop. Timings here are not benchmarks.

## Verdict

Every suite passes. The pass found 17 defects in the new code and its dependencies. All 17 are
fixed, and each one has a test that fails without the fix. Two defects were critical. An OCR quirk
made the app read a P₂O₅ value as elemental P, a 2.3× error in the phosphorus dose with no
warning (#1). A split heading let the fertilizer-recommendation line under the table be read as
the soil potassium value (#16); the CI eval gate caught that one on a fresh set of cards. The reader also read values through smudges, and the scorer counted those reads as correct (#17). The reader's accuracy numbers come from synthetic cards only. They say nothing yet about
real Soil Health Cards (see "What this report does not prove").

## Results

| Suite | Runner | Tests | Result | Coverage |
|---|---|---|---|---|
| Backend unit (mocked DB) | jest + supertest | 186 | 186 pass | lines 82.2%, statements 81.8%, branches 78.7%, functions 76.8% |
| Backend against real Postgres 16 | jest, `npm run test:pg` | 25 | 25 pass | covers `migrate.ts`, `PgOtpStore`, SQL guards (not in the unit number) |
| ML: parser, reader end to end, smudge check, eval scorer, CLI, API, no-network, synth, vendored, dose, normalise | pytest | 234 | 234 pass | 91% of `app/` (parse 99%, smudge check 96%, dose 100%, reader 99%, preprocess 95%, soil_plan API 89%, CLI 75%, engines 78%, legacy endpoints 49%) |
| Frontend helpers (session, sign-in redirect, listing actions, soil plan) | `node --test` | 15 | 15 pass | pure modules only |
| Browser end to end against the running stack | Playwright 1.63, Chromium | 13 steps | 13 pass | sign-in, marketplace, inputs, soil plan, 360 px width, forged token |
| Backend mutation check (manual, 8 mutants) | jest | 8 | 6 killed | 2 survivors are equivalent or unreachable (below) |
| Reader eval, synthetic **test** split, τ 0.80 | `agrimate eval` | 200 cards | 0 / 573 silent dose errors (95% CI 0.000–0.007), coverage 94.8%, 164 plans, 0 wrong, smudged fields read 0 of 16, 0 negatives planned, 2 needless questions in 30 refusals (8 Dec 2026, commit `c89d0c4`, cloud container) | |
| Reader eval, CI gate set (seed 3, the set CI generates), τ 0.80 | `agrimate eval --max-silent-upper 0.015` | 100 cards | 0 / 288 silent dose errors (95% CI 0.000–0.013), coverage 95.5%, 86 plans, 0 wrong, smudged fields read 0 of 8, gate passes (was 1 / 288 before fix #16, upper bound 1.94%, build failed). 3 of its 5 needless questions are one glare card (see limits) (8 Dec 2026, commit `c89d0c4`, cloud container) | |
| Reader eval, test split drawn with the Docker image's 2 fonts, τ 0.80 | `agrimate eval` | 200 cards | 0 / 576 silent dose errors (95% CI 0.000–0.007), coverage 94.4%, 165 plans, 0 wrong, smudged fields read 0 of 16 (8 Dec 2026, commit `c89d0c4`, cloud container); on the same card set on the laptop's Docker image the old reader had 1 / 576 and 1 wrong plan | |
| Reader eval, synthetic **dev** split, τ 0.80 | `agrimate eval` | 200 cards | 0 / 579 silent dose errors (95% CI 0.000–0.007), coverage 96.2%, 173 plans, 0 wrong, smudged fields read 0 of 13, 0 negatives planned (was 3.6% silent before #1–#3) (8 Dec 2026, commit `c89d0c4`, cloud container) | |

Commands:

```bash
cd backend && npm run test:coverage                    # unit + coverage
PG_TEST_URL=postgres://postgres@127.0.0.1:5432/agrimate_test npm run test:pg
cd ml && python -m pytest -q --cov=app                 # needs requirements-dev.txt
agrimate synth --out data/synth-test --n 200 --split test && agrimate eval data/synth-test
```

## Defects found

Severity: **Critical** means a wrong fertilizer dose without a warning, or an auth bypass.
**High** means a wrong value is possible, the service can't start, or a core feature can't be reached.
**Medium** means a crash (HTTP 500) on bad input, a wrong value that a second check catches, or a
security hygiene gap. **Low** means a wrong default or a performance cost.

| # | Sev | Area | Defect | How it was found | Fix and regression test |
|---|---|---|---|---|---|
| 1 | Critical | reader | OCR reads the O in "P2O5"/"K2O" as zero ("P205", "K20"). The oxide was not recognised, so a P₂O₅ figure was taken as elemental P (2.3×) and K₂O as K (1.2×). This produced a silent wrong P or K dose. | dev eval: 3.6% silent errors on dose fields | oxide patterns accept 0 for O; `test_oxide_with_zero_*` |
| 2 | High | reader | A misread "Unit" header (e.g. "Uunit") lost the unit column, so units went missing. | dev eval error triage | fuzzy header match (difflib ≥ 0.8); NPK with no unit now refused (`unit_unresolved`); `test_misread_unit_header`, `test_no_unit_refused` |
| 3 | High | reader | A photo tilted 1.5–3° left rows sloping after the card warp. Labels were then paired with the next row's numbers. | dev eval error triage | row re-levelling from token centres (`residual_skew`); shear tests at −3, −2, 1.5 and 3° |
| 4 | Medium | reader | A dropped decimal point gave pH 68, EC 660 and OC 61, and the reader accepted them. | parser tests | display ranges (pH 2.5–11.5, EC 0–25, OC 0–6) and unit checks; NPK checked against plausible kg/ha |
| 5 | Low | reader | A label split as "P2 O5" was lost: "O5" looked like a broken number. The field came back absent, not wrong. | parser test | malformed-number tokens left of the values count as label; `test_oxide_split_label` |
| 6 | Medium | reader | The fix for #5 dropped a text token sitting nearer the Value header. A long "Available Phosphorus (P2O5)" lost "(P2O5)", and 47.5 kg/ha P₂O₅ was read as 47.5 kg/ha P. The printed-rating check flagged it, so no wrong value reached the plan. | end-to-end test, synthetic card seed 3000002 | text tokens keep their place in the label; `test_oxide_label_spilling_under_value_header_is_kept` |
| 7 | Medium | reader/API | An empty upload hit an OpenCV assertion and returned HTTP 500. | `test_garbage_is_invalid_image[empty]` | `InvalidImage` → 422 |
| 8 | Medium | reader/API | A blank or textless photo (lens cap, white paper) crashed the token loop and returned 500. RapidOCR returns a placeholder `(('', 1.0, None),)` when it finds no text. | `test_blank_images_are_not_reports` | engine returns no tokens when `txts` is empty |
| 9 | High | API | `POST /api/soil-plan` used only the cloud vision reader. The offline reader (the flagship, ADR-0002) was reachable from the CLI alone. | API review | offline reader is the default (`AGRIMATE_READER=cloud` to opt in); one cached engine per process, run in a thread pool; `reader` block in the response; 413/415/422 mapped; 5 API tests |
| 10 | High | ML deps | `openai==1.14.0` passes `proxies=` to httpx, which httpx ≥ 0.28 removed. With `OPENAI_API_KEY` set, the voice modules raised at import and the **whole ML service failed to start**. A fresh `pip install` resolves httpx 0.29. | installing the pinned set; reproduced: `TypeError: AsyncClient.__init__() got an unexpected keyword argument 'proxies'` | `openai==1.109.1`, every dependency pinned exactly; `test_service_starts_with_voice_keys_set` |
| 11 | Medium | ML API | CORS was `allow_origins=["*"]` with `allow_credentials=True`. | code review against ADR-0005 §8 | `CORS_ORIGINS` allowlist, no credentials; `test_cors_allows_named_origin_only` |
| 12 | Low | reader perf | The SHA-256 of the ONNX model files was recomputed for every card. | code review | hashed once per engine |
| 13 | Low | backend | `GET /api/listings?limit=0` returned 20 rows (`parseInt(...) \|\| 20`). | `marketplace.test.ts` | NaN check, clamp to 1–50 |
| 14 | Low | backend | A still-valid token for a deleted user got 500 on writes (foreign key refusal). | `attack.test.ts` | `*_farmer_id_fkey` violations → 401 "account no longer exists"; unit and Postgres tests |
| 15 | Low | plan text | Exactly one bag printed as "about 1 bags" in en, ta and hi. | container check | `line_one` template when bags == 1; `test_plan_lines_use_singular_for_exactly_one_bag` |
| 16 | Critical | reader | On one card OCR split the "Parameter" header and the "Recommendation" heading into two words each. With no label column the potassium row lost its label, and the stop rule missed the split heading, so the line "Nitrogen 57 : Phosphorus 22 : Potassium 27 kg/acre" under the table was read as the soil value: K 263 kg/ha became 27 kg/acre, a silent wrong potash dose. | CI reader-eval gate on a fresh seed (seed 3, 100 test cards): 1 silent error in 288 dose fields, Wilson upper bound 1.94% > 1.5%, build failed | split header words are joined; the stop rule also matches the heading with spaces removed; a line naming two or more nutrients is never a table row; with no Parameter column, text nearest S.No. is the label. `test_a_header_word_split_by_ocr_still_finds_the_label_column`, `test_stops_at_a_recommendation_heading_split_by_ocr`, `test_a_line_naming_several_nutrients_is_not_a_table_row`, `test_recommendation_line_is_never_read_as_the_soil_value` (the failing card) |
| 17 | Critical | reader, eval, generator | The reader returned values for fields the card prints as smudged: phosphorus 40.8 kg/ha (seed 3100001) and potassium 116 (seed 3100087). RapidOCR reads through a translucent smudge at confidence 1.0, the reader never looked at the paper under a value, and the scorer accepted the read when the digits matched, so the CI gate could not see it. The 4 Dec claim of 0 silent errors in 573 fields was wrong for that reason. | `test_smudged_field_never_gets_a_value` failed on the Aspire 7 laptop (40.8 kg/ha) while CI passed: the generator drew fonts from whatever was installed (5 in CI, 2 in Docker), so the same seed made a different card. Rescored, the old reader had 1 silent error in 576 fields and 1 wrong plan on the Docker image's card set. | (1) A fixed font list (DejaVu, Liberation, FreeFont), installed in CI and the Dockerfile; card labels hash the same on the laptop and in the cloud (pixels still differ slightly between Debian and Ubuntu font builds). (2) `ml/app/reader/occlusion.py` runs five tests on every committed N/P/K value and refuses it if any fails or cannot be measured: the darkest digit-sized square of paper at the value against the paper 1–3 text heights left and right (limit 0.70); the value's ink contrast against the median of the card's labels, over its whole box and over the upper and lower 40% of its digit rows and each half (limit 0.50); the box itself: ink beside it that no OCR word accounts for (from 0.03 text heights squared), a faint trace beside it (local contrast above 0.05 and peak below 0.35, at least 0.35 text heights tall and 0.02 text heights squared: what is left of a digit under correction fluid), or a digit-sized square brighter than 1.09 times the row's paper (correction fluid, glare); the value against itself: the paper right beside the box against the paper inside it (refused below 0.88 or above 1.06), the box's height against the median value box on the card (refused below 0.88), and the height of its inked digit rows against the card's median (refused below 0.85: every value is printed in one font); and, when the value sits under a light layer (paper below 0.90 of the row's or ink below 0.80 of the labels'), an OCR confidence of at least 0.97 instead of the parser's 0.80. A layer of opacity a and grey g turns paper P and ink I into a·g + (1−a)·P and a·g + (1−a)·I, so it lowers the first ratio, the second, or both, whatever its width. The third test was added on 8 Dec, when the stress test showed that under a darker layer OCR returns only the part of a value it can still see, at confidence 1.0 and with a smaller box ("57.2" read as "57"), and the first two tests looked only inside that box: 40 of 2,208 painted values on 8 cards were read wrong. The bands of test 2 come from the digit rows, not the box, because RapidOCR pads its box above the digits; measured on the box, they cost 37 needless questions on the four eval sets. Test 4 was added the same day, when the stress test on 20 fresh cards still found 19 of 5,760 painted values read wrong: on dim paper a grey patch over a dropped digit scores above 0.70 against the row, and the hidden digit is lighter than test 3's ink level, but the patch is darker than the paper inside the value's own box. With test 4, all 40 of the first set and 18 of the 19 are refused. Later on 8 Dec (v3.5), 18 more fresh cards still had 6 of 5,184 painted values read wrong: 4 under white correction fluid on near-white paper, where the fluid cut a digit's foot or left a faint trace beside the box, and 2 values that stayed legible under a light grey patch but were misread by OCR at confidence 0.84 and 0.89 (399 as 396, 7.4 as 8). That added the faint trace to test 3, the digit height to test 4, and test 5. The digit-height test first needed a fix: blurred bold digit strokes were taken for a table rule, which cut the digit rows short on clean cards; a rule now needs paper above and below it. With v3.5, 62 of the 65 values that earlier versions read wrong are refused, 2 are read right, and 1 is still read wrong: K 98.1 read as 98, its ".1" under a 0.95-opaque white layer only 8% brighter than the row's paper. (3) The scorer counts any read of a field the card marks unreadable as a silent error and any plan built on it as a wrong plan, and reports "unreadable on card, read anyway". Tests: both seeds end to end, 58 unit tests in `test_reader_occlusion.py` (one for each gap the stress test and the two outside reviews found that the check now closes), 3 scorer tests, `test_a_seed_draws_the_same_card_content_on_every_machine`, and the stress test `ml/eval/occlusion_sweep.py`. |

### Defects on `main`, fixed by the rebuild

Each of these has a test on this branch:

- Phone numbers were not normalised, so "+91 98…" and "98…" became two accounts. Now one user however the number is typed (Postgres test).
- A bad or expired token got 403 instead of 401.
- Error responses carried stack traces outside production.
- The backend used wildcard CORS and had no JSON body limit (now 32 KB → 413).
- Tokens were valid for 30 days (now 7).
- OTPs lived in a process-memory map, were printed to the log and lost on restart, with no expiry, attempt, resend or hourly limits.
- Listing and order SQL referenced columns `schema.sql` never had, and the UI faked success (fixed in PR #3; covered here against real Postgres).

## Container check

The `ml` and `api` images were built and run locally (scratch build context; committed Dockerfiles are clean):

- The `agrimate` CLI inside the `ml` image, run with `docker run --network none`, reads a sample card and prints a plan: the reader works with no network at all.
- The `ml` container goes healthy and `POST /api/soil-plan` reads the P₂O₅ sample as P 20.7 kg/ha.
- The `api` container applies migrations 0001 and 0002 on start, then demo-OTP sign-in and a draft input order work end to end.

The plural "about 1 bags" seen here is fixed (defect #15).

## Browser end to end

`frontend/e2e/smoke.cjs` drives Chromium through the app against the running stack (API in demo
sign-in mode). CI runs it in the `stack` job after `docker compose up --wait`.

1. Signed out, the order and sell buttons link to sign-in.
2. A wrong code is refused; asking again within 30 s shows a countdown.
3. Demo sign-in works, and an off-site `?next=//evil.example` is ignored.
4. Selling a crop shows it in "My listings" and the public feed.
5. Edit price, then "Sale agreed", then "Sold"; a sold listing offers no actions.
6. Cancelling a second listing.
7. Requesting 3 bags of urea shows the server total (₹799.50); cancelling the draft.
8. A card photo gives a plan with product lines, and the reader panel shows P was read.
9. Typed values without K ask for K instead of guessing; answering gives a plan.
10. At 360 px width, no page scrolls sideways.
11. Sign out.
12. A forged token in `localStorage` is dropped on load.
13. No uncaught page errors.

While it was being written, the run found two problems in the new frontend code, both fixed before
the commit. A "wait N seconds" error stayed on screen after the countdown ended. And the test's own
sign-in reused a number that was still inside its 30 s resend gap.

## Attacks that found no defect

All of these run in CI against real Postgres (`backend/tests/pg/attack.test.ts`) or the mocked app:

- **IDOR:** Bob reading, editing, selling or cancelling Alice's listing, and listing or cancelling Alice's order, gets 404 with the same body as a missing id. Non-UUID ids get 404 without a query.
- **OTP brute force:** 30 concurrent wrong guesses spend at most 5 attempts, and the right code is dead afterwards. The 5th try still works if it is the right code.
- **OTP race:** the right code sent 10 times at once signs in exactly once.
- **Expiry and caps:** a code is valid at 5 min − 1 ms and refused at 5 min. 30 s resend gap, 5 codes per number per hour, 10 sign-in requests per IP per 15 min.
- **Stored secrets:** only `sha256(pepper:phone:code)` is stored. A different pepper fails. MSG91 errors never contain the auth key or the code.
- **Tokens:** alg "none", a missing userId, the old hard-coded secret and a deleted user all get 401.
- **Mass assignment:** a body naming `farmer_id`, `status` or a client `total` is refused (strict zod) and nothing is written. Order totals are computed on the server (799.5 for 3 × 266.5).
- **SQL injection:** `Paddy'); DROP TABLE listings; --` in the crop name is stored as text.
- **Lifecycle races:** 20 concurrent "sold" requests produce exactly one winner. "Sold" and "cancelled" at once produce one winner, and the row agrees. 15 concurrent cancels of one draft order produce one success. Every illegal move on the real enum is refused, and the database CHECK refuses a non-positive quantity even if the API were bypassed.
- **Migrations:** two replicas migrating at once are serialised by the advisory lock. A failing migration rolls back fully and names its file. A legacy `schema.sql` database is adopted.
- **HTTP:** a 33 KB body gets 413, malformed JSON gets 400, unknown routes get JSON 404. An incoming request id over 64 characters or with characters outside `[A-Za-z0-9_-]` is replaced. Security headers are set.
- **Hostile files at the reader:** random bytes, text, a one-byte file, a header-only or broken PDF, a PDF with no pages and a ~48 MP decompression bomb all get `InvalidImage`. The bomb is refused from the reduced-size header before a full decode. A truncated JPEG fails safe.
- **Offline guarantee:** with every socket call patched to fail, a fresh RapidOCR engine loads, reads a card and builds a plan. It opens no socket, writes nothing to the working directory and changes nothing in `ml/`.
- **Smudged values:** on 8 Dec, across the four eval sets, the reader read 0 of the 53 N/P/K fields the card prints as smudged. (The 4 Dec version of this line said "never"; that was the scorer's blind spot, defect #17.)
- **Stress test** (`ml/eval/occlusion_sweep.py`, 8 Dec): every smudge shape, opacity (0.3 to 0.95) and grey (40 to 250) painted over the N/P/K values of each card, each version measured on seeds never used to tune it. Painted values read wrong: v3.1 40 / 2,208 (8 cards, seeds from 4000000); v3.3 19 / 5,760 (20 cards, from 4200000); v3.4 6 / 5,184 (18 cards, from 4400000); v3.5 (commit `c89d0c4`) 1 / 5,568 (20 cards, seeds 4600000–4600023): 981 read right, 2,210 refused by the smudge check, 2,376 by the parser. Clean values refused by the smudge check: v3.4 2 / 1,615 (300 cards from 4500000); v3.5 3 / 1,758 (the painted cards' own values and 300 clean cards, seeds 4700000–4700299: two by the paper test at 0.675 and 0.689, one by test 5), none read wrong. The v3.5 miss: seed 4600011, K 177.9 read as 177 at confidence 1.0, its ".9" under a 0.95-opaque white patch on paper of grey 241. The patch is 1.064 times the row's paper, inside what glare gives clean values (up to 1.068 on the tuning cards, 1.071 on the 300 clean cards), and it reaches into the OCR box, so the paper inside the box is as bright as the paper beside it. Summary, plus the wrong and the refused rows: `ml/eval/results/2026-12-08-occlusion-stress-rapidocr.json`.
- **Generator vs app:** for 30 synthetic cards, the generator's ground-truth kg/ha agrees with the app's normaliser to within 0.15 kg/ha. A value printed with no unit is never guessed.

## Mutation check (backend)

Each mutant was applied to the source, both suites were run, and the file was restored.

| Mutant | Result |
|---|---|
| listing status route drops `farmer_id` from its WHERE | killed (3 unit, 4 Postgres failures) |
| listing status route drops the `status = ANY(...)` lifecycle guard | killed (3 unit, 4 Postgres) |
| OTP service no longer burns the challenge after 5 wrong tries | killed (1 unit, 1 Postgres) |
| `PgOtpStore.takeAttempt` ignores the attempt cap | killed by Postgres only (18 failures); the unit suite uses the memory store |
| order cancel drops `farmer_id` from its WHERE | killed (1 unit, 2 Postgres) |
| hourly cap off by one (`>` for `>=`) | killed (1 unit, 14 Postgres) |
| token verify accepts alg "none" | survived: equivalent. jsonwebtoken refuses an unsigned token whenever a secret is passed, and one always is |
| order route trusts a client-sent total | survived: unreachable. The strict schema rejects a `total` field before the route code runs |

## Mutation tests on the dose calculation, 25 Dec 2026

`scripts/mutation/run.py` changes `ml/app/soil/{normalize,dose,service,profiles}.py` one small thing at a time (a number, a
comparison, an operator, a returned value, a text), and runs the dose tests against each changed copy. It runs on every build and
fails when a fault goes unnoticed. The source files themselves are never touched.

| | Faults | Noticed | Accepted, with a reason | Not noticed |
|---|---|---|---|---|
| Before, with the four dose test files of 24 Dec | 946 | 547 | 0 | **399** |
| Now | 1,000 | 988 | 12 | 0 |

269 of the 399 were in the nine soil profiles: a coefficient, a tested range or a blanket dose that is off by one in its last digit,
a wrong district or a wrong variety. The 96 rows of the source's own tables, which the tests already compared, allow 1 kg/ha and so
notice only a coefficient that is further off. All nine profiles are now written out a second time in `ml/tests/test_dose.py`, checked against the
text of the PDF, and compared with the code. The 12 accepted faults change no answer; each one is in `scripts/mutation/accepted.json` with its reason, and the run also
fails when an entry there is out of date.

## One hour of steady traffic, 25 Dec 2026

`scripts/chaos/soak.cjs` against the containers of `docker-compose.prod.yml` (4 CPUs shared with the test itself): 40
signed-in farmers, a new visitor twice a second, two phones that send one card photo after the other (48 synthetic photos,
700 to 3000 pixels wide), and every 4 seconds something wrong. Result file: `docs/e2e/results/soak-60-min-2026-12-25.json`.

| | First part (minute 15 to 25) | Last part (minute 50 to 60) |
|---|---|---|
| API, private memory | 31.5 MB | 32.2 MB |
| Card reader, private memory | 642 MB, moving between 615 and 981 all the time | 661 MB |
| Website, private memory | 48.4 MB | 51.1 MB |
| Database, private memory | 19.4 MB | 19.4 MB |
| API, 95 % of the answers within | 10 ms | 8 ms |
| Website, the same | 29 ms | 23 ms |
| Card photo, the same (two at a time) | 6.0 s | 4.4 s |

40,973 requests, 0 unexpected answers, no restart. Open files and threads did not grow, and the API never had more than 4
database connections. 1,814 card reads: the same photo got the same answer every time. The website's 2.7 MB were looked at again
with 40,000 requests in 90 seconds, a quarter of them for pages that do not exist or have a new query: it went from 51 to about 68 MB and
stayed there.

The API wrote 10 MB of log in that hour. At this traffic the 200 MB that Docker keeps are gone after about 19 hours.

**What it found, before the hour began:** an upload that stops half-way was kept for ever. 23 phones that lost their signal 2.8 MB into a photo
filled the reader's `/tmp`, and then every photo over 1 MB was refused for all farmers with "There was an error parsing the
body", while `/health` was fine. Fixed in `ml/app/services/upload_gate.py` (ADR-0013, addendum). The hour above is with the fix: 124 such
phones, all let go within a minute.

**Can it fail?** Seven minutes with a planted fault in the API (every request keeps 20 KB) and the reader as it was before the fix. The
API's memory check failed (49.9 to 98.9 MB), and so did the reader's open files (21 to 38) and "phones that lost their signal are
let go" (0 of 13). The other checks passed, except the reader's memory, which is still warming up in such a short run.

## What this report does not prove

- **Real-card accuracy.** Every reader number above comes from synthetic cards made by
  `ml/app/synth`. They are a regression gate for CI, not evidence for farmers (ADR-0003). The
  number that matters needs at least 50 real Soil Health Cards, labelled by hand, scored with
  `agrimate eval`.
- **τ.** No wrong read happened at any τ on synthetic data, so τ = 0.80 is a default, not a tuned value.
- **Smudge check limits** (`ml/app/reader/occlusion.py`). Found by the stress test and by two outside reviews on 6 Dec: a Gemini red-team (Deeper analysis, thinking High) and a ChatGPT review (GPT-6.2 Astra, Extra High). Each gap that was fixed was first reproduced in a test. Still not caught (from the reviews' analysis and the stress test; not every one has a test): a digit or decimal under nearly opaque white that is less than 1.09 times as bright as the row's paper, the bright-patch limit that glare forces (clean values reach 1.07), and leaves no faint trace (stress seeds 4400007, K 98.1 read as 98, and 4600011, K 177.9 read as 177; a sharp-edge rule to tell such a patch from glare was tried on v3.3 and let other white-outs through; on paper as white as the fluid nothing is left on the page at all, which `test_reader_occlusion.py` keeps as a documented miss); an OCR misread of a legible value under a layer too light for test 5 (paper at least 0.90 of the row's and ink at least 0.80 of the labels'); an opaque white or glare blot that erases only the stroke telling two digits apart (8 read as 0) while the paper and the other strokes look normal; a whited-out value whose only remaining "ink" is a table rule; pen or stamp strokes that cover under 12% of every digit-sized square; a mark thinner than about a third of a digit. Refused although clean (one extra question each): a strong glare spot on dim paper, which reads as a bright patch (one CI-set card, test-3-0084: N, P and K at 1.18–1.20 of the row's paper; a rule that let glare through also let 4 white-outs through in the stress test, so it was dropped); a clean value on dim or shaded paper (below 0.90 of the row's) that OCR reads at 0.91 to 0.96 confidence, under test 5's 0.97 (4 of the 18 needless questions on the four eval sets, all nitrogen; the limit stays, because the two misreads it stops were at 0.84 and 0.89); a coloured rating column inside the reference band, a value on a shaded cell with white paper beside it, values printed lighter than the labels, heavy JPEG on light print.
- **Frontend components.** Unit tests cover the pure helpers only. The React components are covered
  by the browser run, not by component tests.
- **DAST.** HawkScan was not run: there is no StackHawk API key in this environment.
- **Load.** 30 farmers at once and one hour of steady traffic, on one machine (`docs/e2e/results/`). Nothing longer, and
  nothing on a real host. The reader holds one lock per OCR engine, so one process reads one card at a time.
- **Accepted risk.** The JWT sits in `localStorage` (written down in `SECURITY.md`).
