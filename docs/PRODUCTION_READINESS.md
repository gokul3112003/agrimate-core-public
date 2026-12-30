# AGRIMATE: production readiness, 25 Dec 2026

PR #15 (which holds #8 to #14) was merged to `main` on 22 Dec, PR #16 to #20 on 23 Dec, PR #21 to #23 on 24 Dec, PR #24 to #27 on
25 Dec. This page describes `main` with the mutation tests of 25 Dec. Every number was measured in a cloud container between 22 and
25 Dec (4 vCPU, no GPU, Postgres 16, Docker 29). The Docker, database, backup and load rows are from
22 Dec and were not repeated since. GitHub Actions has not run on any of this (the account's billing blocks it), so these runs are the only
evidence there is.

## Verdict

**Ready for a supervised pilot with the labelled demo sign-in. Not ready for real farmers' phone numbers
or real Soil Health Cards until the "needs you" list below is done.** The software gates pass; what is left
is mostly what only the owner can supply: an SMS licence, real cards, an agronomist's sign-off and a
deployment target.

## What was run, and what it showed

| Check | Result |
|---|---|
| Backend `tsc --noEmit`, jest | clean, 344 tests, lines 83.3% |
| Backend against real Postgres 16 (`npm run test:pg`) | 51 tests |
| ML `pytest` | 1,019 tests, 25 Dec (coverage 94%). One can be skipped: it compares the drawn cards pixel by pixel and needs the fonts of the machine that drew them |
| Dose equations against the source PDF (ICAR-IISS, printed pages 32 to 40), 23 Dec | all nine profiles: coefficients, soil ranges, blanket doses and districts match; 287 of 288 printed table values reproduced within 1 kg/ha, and the other one is a misprint (p. 35). This checks the copying, not whether the equations suit a given field |
| Frontend `npm test`, typecheck, lint (0 warnings) | 45 tests, clean |
| Browser end-to-end on the native stack (`scripts/stack_native.sh`) | 22 of 22 steps, 25 Dec, there and on `docker-compose.prod.yml` (new: a nitrogen of 0 is asked about, never used; P₂O₅ with its small digits lost is asked about). Step 10 (a 12-megapixel photo over 5 MB), step 12 (a stained ppm value), step 14 (typing while the account page loads) and steps 16 and 17 (a slow answer from an earlier sign-in) fail without their fixes |
| Phone photos made smaller in the page, 23 Dec: 48 synthetic 12-megapixel photos, sent as they are and at 3000, 2400 and 2000 pixels | 0 wrong values at any size. At 3000 pixels, 138 of 138 N/P/K values and 144 of 144 others read right (136 and 144 from the originals); the middle file went from 2.0 MB to 0.49 MB. Synthetic, not real phone photos |
| Slow answers from an earlier sign-in (`scripts/chaos/late_answers.cjs`), 23 Dec | 6 of 6 cases; 5 of them fail without the fix (defect 16) |
| `scripts/tests` | 114 tests |
| Mutation run on the dose calculation (`scripts/mutation/run.py`, part of every build), 25 Dec | 1,000 small faults planted one at a time in four files of `ml/app/soil`: 988 noticed by the dose tests, 12 change no answer (reasons in `accepted.json`), 0 unnoticed. With the tests of 24 Dec 399 of 946 went unnoticed ([TEST_REPORT.md](TEST_REPORT.md)) |
| Reader regression gate (CI command: 100 synthetic cards, seed 3, `--max-silent-upper 0.015`) | 23 Dec: 0 silent errors in 288 dose fields (95% upper bound 1.3%), 84 plans, 0 wrong; synthetic, not real-card accuracy (ADR-0003). It was 86 plans before PR #17, which asks about two cards whose unit is not read for certain |
| Reader on the larger sets with the direction step off, 23 Dec | 200 test cards (seed 1): 0 silent errors in 573 dose fields (95% upper bound 0.7%), 96.0% read, 170 plans, 0 wrong (94.8% and 164 plans on 8 Dec). Smudge stress test on 4 new cards: 0 of 1,152 painted values read wrong |
| Reader 0.3 on both card layouts, 24 Dec, drawn cards | Our layout: 0 silent errors in 288 (gate) and 573 (test set) dose fields, 94.8% and 96.5% read. The government's layout: 0 in 288 (gate, 95% upper bound 1.3%), 92.0% read and 0 in 573 (200 test cards), 93.2% read. No wrong plan in any set. Synthetic, not real-card accuracy (ADR-0003) |
| Smudge test on both layouts, 24 Dec | Government's: 1 of 2,976 painted values read wrong, then defect 33 fixed and 0 of 1,824 on 13 new cards, with the opacities and greys closest to that miss. Ours: 0 of 2,592 on 9 new cards |
| Reader 0.4, three gates of 100 drawn cards (seed 3), 25 Dec, in the build's own image | Our layout, the government's, and ours with the digits of P₂O₅ and K₂O small and lowered: 0 silent errors in 288 dose fields each (95% upper bound 1.3%), 95.1%, 92.7% and 95.1% read, 85, 67 and 84 plans, 0 wrong. Synthetic, not real-card accuracy (ADR-0003) |
| One real government card (private, not in git), 24 Dec | 6 of 6 values read right (enlarged 3 times: 5 right, 1 asked); the reader before read nothing. One card, and the reader was changed while looking at it: not an accuracy figure |
| Docker: the three images built from the shipped Dockerfiles, `docker compose up --wait` | healthy in 18 s; 16 of 16 smoke steps, 17 of 17 recorded-demo checks; the card reader works with `--network none` |
| `docker-compose.prod.yml` (read-only, no capabilities, internal database network) | healthy in 18 s, 16 of 16 smoke steps; the web container cannot reach the database; idle memory 420 MB in total |
| Database stopped under the running app (`db_outage.cjs`, `ui_chaos.cjs db-outage`, and `docker compose stop db`) | the API stays up and answers 503, then reconnects by itself about 1 s after the database is back; nobody is signed out |
| API killed (`kill -9`) in the production stack | back in about 1 s; in the page test (`ui_chaos.cjs api-restart`) the farmer stays signed in |
| Reader killed with a card in flight; reader 30 s slow; reader that never answers | the page says what happened, the button works again, and a page opened during the outage recovers without a reload |
| Clean stop (`docker compose stop`) | API 0.4 s and reader 1.0 s, both exit 0 |
| Backup and restore drill (`scripts/db/restore_drill.sh`) | 12 of 12: 2,405 rows and the schema identical, an account erased after the backup is erased again, no ended session comes back. The restore steps in DEPLOYMENT.md were also run as written |
| Accessibility (`frontend/e2e/a11y.cjs`, axe-core, WCAG 2.0 to 2.2 A and AA) | no violation on 15 page states at phone and desktop width. A machine finds only part of the problems; nobody has tried it with a screen reader |
| 30 farmers at once (sign in, browse, order, list, 2 card uploads each; `scripts/chaos/farmers.cjs`) | 300 requests, 0 failed; everything except card reads p95 73 ms; reader memory peak 0.9 GB. 60 cards in one burst took 3 min 40 s: half the farmers had an answer within 52 s, the slowest waited 3 min 35 s |
| Hostile uploads (30 MB files, an 800 MB body, bombs, truncated, wrong types, hostile typed values, huge headers), 23 Dec | every case a clean 4xx with a coded body, no 5xx, reader memory back to baseline |
| One hour of steady traffic on the production containers (`scripts/chaos/soak.cjs`), 25 Dec | 40,973 requests, 0 unexpected answers, no restart; memory, open files and database connections do not grow ([TEST_REPORT.md](TEST_REPORT.md)). It found defect 35 before the hour began |
| API restart under traffic (SIGTERM, then `kill -9`) | back in 2.3 s and 2.3 s; sessions, listings and orders survive; a later sign-out still ends the session |
| `npm audit --omit=dev` (backend, frontend) | 0 vulnerabilities |
| `pip-audit` on `ml/requirements.txt` | 1 advisory: Pillow 13.0.0, CVE-2026-137940 (`ImageMath` divide by -1). The service never calls `ImageMath`; Pillow is used only by the synthetic card generator. A test checks that reading a card never loads it. No fixed version exists; `scripts/audit_python.py` accepts this one advisory until one does, then fails CI. |
| `scripts/check_claims.py`, `check_vendored.py`, `make_captions.py --check` | clean |
| `cloudbuild.yaml` (every check of `ci.yml`, both Docker stacks and the image scan), run in a container with the images Google uses, 24 Dec | every step passes; 17 minutes on 4 cores. **The first run on Google Cloud, the same day, stopped at the attack scan** (defect 29), so the card check never finished there. It has not run on Google since the fix |
| Known holes in the four shipped images (`scripts/scan_images.sh`, critical and high with a fix, data of 22 Dec) | database 0 (was 48), API 0 (was 45), web 0 (was 45), reader 13, accepted: they are in the FFmpeg copy inside OpenCV, which nothing here calls (`ml/tests/test_no_video.py`). Holes without a fix are listed on each run |
| Attack scan with ZAP (`scripts/dast/run.sh`), 24 Dec, on `docker-compose.prod.yml`: website, reader, and the API signed in. Repeated with defect 29 fixed, also with two addresses for `localhost` | nothing above "info" without a written reason, and no server error. On the code before PR #22 the same scan found 56 server errors |
| Forms on a slow connection, before the page's script runs (`frontend/e2e/slow-network.cjs`) | nothing typed ends up in the address, on all six pages |
| Licences of the four images, of the browser code and of the models, 24 Dec ([LICENCES.md](LICENCES.md)) | every package has a known licence that we may ship. The website had two gaps, defects 27 and 28 |

Results of the load, hostile-upload, restart and outage runs are in `docs/e2e/results/`.

## Defects found and fixed while getting here

1. Merging PR #10 (privacy notice) with PR #11 (recorded demo) left the demo unable to sign in: no code is sent until the notice box is ticked. Fixed in `scripts/demo/soil_demo.py`.
2. A damaged PDF page tree raised an unhandled `PdfiumError` inside the upload guard instead of a 422. Fixed, found by the fuzz test.
3. Four tests were written against code that had since been rewritten (voice endpoint, route list, filename rule, soil-score body). Rewritten to the current contract.
4. **60 simultaneous card uploads took 100 s each and pushed the reader to 2.1 GB.** Reader work is now admitted through a bounded queue (`AGRIMATE_READ_CONCURRENCY` default 2, `AGRIMATE_READ_QUEUE` default 12): a card waits its turn and anything beyond that gets a coded `429 busy` with `Retry-After`, which the page already shows. Same load afterwards: 0.9 GB peak, every card read.
5. On a container with a CPU quota the OCR thread pool was sized from the host's cores. It now follows the affinity mask and the cgroup quota (`ml/app/reader/cpu.py`), capped at 4. `AGRIMATE_OCR_THREADS` still overrides. **This is a hypothesis for the 17 to 20 s per card seen on Cloud Run (3.5 to 4.8 s on the laptop); it has not been measured there.**
6. The schema trusted the application for phone format, positive sizes and prices, coordinate ranges and money. Migration `0021` adds those rules (added NOT VALID, then validated, so bad old rows stop the migration by name) and three missing foreign-key indexes.
7. `/api/soil-score` no longer calls a paid model: a deterministic rating-class index, labelled as such (ADR-0013). The keyless endpoints, `/api/capabilities` and one error shape are in the same ADR.
8. **Restarting the database killed the API, and nothing started it again.** `docker stop` on Postgres closed the idle connections, the pool's error had no handler, and Node exited. This was in `main` when PR #15 was merged. The API now logs the loss, answers 503 with `Retry-After` and reconnects. Two of the new tests fail without the fix.
9. A page whose request never got an answer waited for ever. Requests now give up after 20 s (120 s for a card), in plain words, and a write that timed out is never reported as "not saved".
10. The API's Docker entrypoint gave the program it starts an empty input, so nothing could be piped into a one-off command.
11. Accessibility: the page blocked zooming, white text on the main green button had a contrast of 3.2:1 (4.5:1 is needed), and Hindi and Tamil text was not marked as such for screen readers. Every page was affected.
12. **A P2O5 or K2O number typed for an unreadable row was taken as P or K** (PR #17): 16.7 kg of DAP an acre instead of 51.1. The question now names the basis and the answer keeps it.
13. **A number typed for an unreadable row was taken as kg/ha whatever unit the card prints.** On a card in ppm or kg/acre the soil looked 2.2 to 2.5 times poorer than it is. Three cards from the generator, 1 acre, right dose against old dose: DAP 16.7 against 59.4 kg (phosphorus in ppm), urea 89.5 against 170.3 kg (nitrogen in kg/acre), potash 60.2 against 81.5 kg (potassium in ppm). The answer box now starts at the card's unit, and asks when the unit can't be read. No synthetic accuracy run could show 12 or 13, because those stop at the question; a browser step now answers one.
14. The reader read a whole request into memory before it looked at the size: one 800 MB upload took it from 160 to 981 MB. It now stops at 33 MB with a 413, and its memory does not move.
15. The reader accepted an infinite field size and `"confirmed": "false"` as a yes, and answered 500 to some broken typed values. All are 422 now. It also sends security headers of its own.
16. **A slow answer from an earlier sign-in could change the current one.** On a slow connection the answer to "is this session still valid" could arrive after the farmer had signed out, or after someone else had signed in on the same phone. The page then showed the first farmer as signed in again and dropped the new sign-in, and a late refusal of an old session signed the new farmer out. After a sign-out the old session is already ended on the server, so this showed the wrong person but did not open their data. A late "profile saved" answer put the first farmer's name on the second one's sign-in. The pages now ignore an answer that belongs to another session.
17. **The reader could turn a clear number upside down and use it.** The OCR library decides for every line whether it is the wrong way up. On 108 upright synthetic cards it turned 13 of 2,524 numbers, and 9 came back as other valid numbers: mostly a row number, once a potassium value, 398 read as 868 at 0.96 confidence. With 868 the plan leaves the potash out on three of the nine soil profiles (up to 25.2 kg an acre in the case tried). The same step turned "ppm" into "udd", which cost a needless question. It is switched off (`offline-reader/0.2`). It did not help with photos that really are upside down either: those give no values, with it or without it, and a test holds that. The 100-card gate had not caught this in 288 values.
18. **The soil page refused every photo over 5 MB**, which many phones exceed. It now scales a photo to 3000 pixels on its long side before it is sent. The camera's data block, with the place, is left behind when that happens. A photo of 3000 pixels or less and 1.5 MB or less goes out as it is, data block included. A photo the browser cannot open also goes out as it is, and the old limits apply to it.
19. The account form could be filled in before the farmer's details had loaded; they then replaced what was typed, and "Save" did nothing. The form now opens once they are there, and confirming the sign-in no longer loads them a second time.
20. The general rate limit counted every IPv6 address by itself, and one subscriber has 2^64 of them. A line counts once now, by its /64 (PR #22, as 21 to 26).
21. A NUL character in any text field gave an error 500. It is a 400 now.
22. A quantity or price that rounds to 0.00 gave an error 500. It is a 400 now.
23. `GET /api/listings?before=` with a year PostgreSQL can't store gave an error 500, on a public route.
24. A bad `%` code in the path, an unknown charset or a broken gzip body gave an error 500.
25. **On a slow connection the browser sent the profile form by itself**, before the page's script ran: name, village, district and land size ended up in the address, and so in the history and in server logs. The form is off until the script runs.
26. The website handed every POST to Next's decoder for server functions, although it has none. Anything but GET and HEAD gets a 405 before that.
27. **The website sent other people's code without their licence texts.** MIT, BSD and Apache-2.0 ask for them, and the build strips them. They are at `/licences.txt` now, linked at the bottom of every page.
28. The website's image contained a picture library that no page uses (45 MB, partly LGPL), and its converter answered anybody at `/_next/image`. Both are gone.
29. The attack scan depended on the machine it ran on. ZAP's rule "HTTP Only Site" was silent here and failed the first build on Google, for the same app: it asks the app's own port for HTTPS, which only the proxy in front speaks, and reports it only where `localhost` has a second address. The rule is off, and a test checks that the ports of `docker-compose.prod.yml` are closed to other machines. The same build showed a second fault: ZAP ran out of its 25 minutes, left out part of the attack on the website and did not count that as a failure. It has 60 minutes now, and running out fails the build.
30. No page or answer told the browser to stay on HTTPS. Website, API and reader now send `Strict-Transport-Security` (one year), so only the very first visit can start in the clear.
31. **The reader could not read the government's Soil Health Card.** It answered "not a soil report": the page holds two tables side by side, its headings run over several lines, and values stand against the line of the next cell. The drawn cards had a layout of our own, so no test could see it. Each layout has its own gate now, and a gate also fails when fewer than 85% of the values are read: a reader that reads nothing makes no silent errors either.
32. **A printed 0 for N, P or K was used as a soil value** and asked for the largest dose: 263 kg of nitrogen per hectare for a Tamil Nadu rice profile, against 159 for a soil with 200. In 345,288 published card records nitrogen is exactly 0 in 12%, most likely "not tested". It is asked about now, also when the farmer confirms the 0.
33. **A clean unit could vouch for smudged digits.** When OCR joined number and unit into one word, the smudge check found its ink in "kg/ha": 160.19 with its lower half covered came back as 160.1 at full confidence. The number is measured alone as well now.
34. The scorer called a correctly read 0 a wrong reading, because it compared usable amounts and a 0 has none. It would have done the same on real cards.
35. **Phones that lost their signal could block photos for everybody.** An upload that stopped half-way was kept for ever. 23 of them filled the reader's `/tmp`, and every photo over 1 MB was refused from then on, while `/health` was fine. An upload now ends after 30 s without a byte or 150 s in total, and all of them together may hold 96 MB (ADR-0013, addendum).
36. **P₂O₅ with small lowered digits was read as P.** That is how the formula is normally set. OCR gives those digits back as `P_2O{`, as `P2Os` or not at all, and the reader then took the oxide for the element: 28 kg/ha of P2O5 counted as 28 of P, 2.29 times too much, and the plan held too little phosphorus. On two sets of 100 drawn cards with such digits, phosphorus was silently wrong in 21 of 98 and 23 of 94 rows and potassium in 3 of 93 and 2 of 94. Now none is (`offline-reader/0.4`, `soil-plan/0.5`); 4 and 5 phosphorus rows and 0 and 2 potassium rows are asked about. The same cards with the digits on the line were read without a mistake before too, which is why no gate showed it; this layout has its own gate now. Drawn cards: no real card with such digits has been tried.
37. **A row whose words do not settle the form counted as the element**: "Available Phosphate", or a formula that OCR only half read. "Potash" on a photo was asked about already, but the answer then counted as K. The question now leaves "P or P₂O₅" open, and neither page sends an answer before the farmer has chosen.

## Measured capacity (one 4-vCPU instance)

- Reader: 2.6 to 3.4 s per card (60 cards took 157 s, 207 s and 222 s in three runs), so roughly 16 to 23 cards a minute. 30 people each uploading two cards in the same minute need 3 to 4 minutes to drain; the queue makes the early ones fast and tells the rest to try again. More CPU or more instances raise this linearly; it has not been measured on any hosting platform.
- API: not the bottleneck. 30 concurrent farmers: p50 21 ms, p95 73 ms; 58 to 72 MB resident.
- Memory at peak: api 71 MB, web 88 MB, reader 0.9 GB. Use at least 1 GB for the reader; 2 GB leaves headroom.

## Not done (engineering)

- **Most of the app is in English only.** The fertilizer plan comes in Tamil and Hindi, and the profile form in five Indian languages. Sign-in, the marketplace, inputs, account and the privacy notice do not. Translations need a native speaker to check them, because a wrong word in a consent notice or a dose is worse than English.
- No Cloud Run or Render service files, no Terraform, no deploy was attempted (no spend or redeploy without approval).
- No alert is set up, because that needs the host: `/health`, `/metrics` (closed until `METRICS_TOKEN` is set) and JSON logs are there to build on. DEPLOYMENT.md lists what to alert on.
- The daily backup is not scheduled anywhere yet, for the same reason.
- No penetration test by a person, and no steady traffic for longer than one hour.
- The card reader has no limit per caller: one caller can take all the places in its queue (SECURITY.md, accepted risk 6).
- Mutation tests cover the dose calculation (`ml/app/soil`, `scripts/mutation/run.py`, on every build) and eight hand-made faults in the API ([TEST_REPORT.md](TEST_REPORT.md)). The reader and the website have none.
- The 12 experimental Paperclip/Codex branches were reviewed on 23 Dec and not merged. Defects 12 to 14 and part of 15 came out of that review.

## Needs you

In order of what blocks real use:

1. **Fix the GitHub billing and run CI once.** Every job is refused at the moment ("recent account payments have failed or your spending limit needs to be increased").
2. **Real SMS.** TRAI DLT registration (about Rs 5,900 once, company PAN plus certificate of incorporation or GST), an approved OTP template, then `SMS_PROVIDER=msg91` with `MSG91_AUTH_KEY` and `MSG91_TEMPLATE_ID`. Until then sign-in is the demo mode with its banner. The MSG91 client is tested against a fake server only, never against MSG91.
3. **At least 50 real Soil Health Cards, hand-labelled** (they carry personal data: keep them out of git). A search of about 90 public documents on 24 Dec found none that can count ([REAL_CARD_SEARCH.md](evidence/REAL_CARD_SEARCH.md)). Five photos with name, phone, address and survey number covered are a useful start. Until then no accuracy figure about real cards exists; every number above is on synthetic cards.
4. **Agronomist sign-off** (TNAU or a KVK) on the nine STCR dose profiles and on the rating chart limits in ADR-0013. The code cites its sources; nobody qualified has checked them. One question for them: the middle half of the real Tamil Nadu cards has 132 to 181 kg/ha of nitrogen, and most profiles start at 180, so about three in four real cards there would get the "outside the tested range" warning.
5. **Native-speaker review** of the existing Hindi, Tamil, Telugu, Punjabi and Marathi strings (the question about a printed 0 reuses the Tamil and Hindi sentence for a missing value), and a decision on which languages the rest of the app needs.
6. **Secrets**: generate `JWT_SECRET` (`openssl rand -hex 32`) and pin `OTP_PEPPER`; rotate `JWT_SECRET` anywhere an old `DEPLOYMENT.md` value was used. Fill `PRIVACY_CONTACT_EMAIL`, `GRIEVANCE_OFFICER_NAME` and `GRIEVANCE_ADDRESS` (the privacy notice shows them; a lawyer should read the notice).
7. **A deployment target and a measurement there.** Run the reader on the real hosting plan and record seconds per card; keep `AGRIMATE_OCR_THREADS` unset to test the quota-aware default, then set it from the result.
8. **Deadlines I could not verify**: Greenzy registration was reported as closing 21 Dec (already past if so); the KJSCE agri hackathon was reported as due 27 Dec. Check both on the organisers' pages.

## Environment variables

Backend (`backend/`): the server refuses to start in production on a weak or missing secret.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` (or `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`) | Postgres. Needed for real SMS (codes and rate limits live there). |
| `JWT_SECRET` | Signs sessions. 32+ characters, not a documented example, entropy checked. Required in production. |
| `JWT_SECRET_PREVIOUS`, `JWT_SECRET_PREVIOUS_UNTIL` | Rotation: old key accepted for verifying until that date (at most 8 days out). |
| `JWT_CLOCK_TOLERANCE_SECONDS` | 0 to 60, default 10. |
| `OTP_PEPPER` | Mixed into stored code hashes. Pin it before rotating `JWT_SECRET`. |
| `SMS_PROVIDER` | `msg91` or `demo`. `demo` is refused in production unless `ALLOW_DEMO_OTP=1`. |
| `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, `MSG91_TIMEOUT_MS` | Real SMS. |
| `OTP_DEMO_NUMBERS`, `OTP_DEMO_CODE`, `ALLOW_DEMO_OTP` | Demo sign-in only. |
| `TRUST_PROXY` | Number of reverse-proxy hops (1 on Cloud Run or Render). `true` is refused. |
| `CORS_ORIGINS` | Comma-separated browser origins allowed to call the API. |
| `MIGRATE_ON_START` | Run migrations at boot (advisory-locked, safe with several replicas). |
| `DB_POOL_MAX`, `DB_CONNECT_TIMEOUT_MS`, `DB_QUERY_TIMEOUT_MS` | Connections per instance (default 10) and time limits (5 s to connect, 15 s per query). |
| `METRICS_TOKEN` | Opens `GET /metrics` to that bearer token (16+ characters). Unset: 404. |
| `LOG_FORMAT` | `json` (default in production) or `text`. |
| `PORT`, `NODE_ENV` | As usual. |
| `PRIVACY_CONTACT_EMAIL`, `GRIEVANCE_OFFICER_NAME`, `GRIEVANCE_ADDRESS` | Shown in the privacy notice. |
| `SESSION_IDLE_HOURS`, `REAUTH_WINDOW_MINUTES`, `RETENTION_DAYS` | Idle sign-out (1 to 168, default 72), step-up window (1 to 60, default 10), log retention (at least 365 with real SMS). |

ML service (`ml/`):

| Variable | Purpose |
|---|---|
| `AGRIMATE_READER` | `offline` (default, no network) or `cloud` (sends the photo to a vision model). |
| `AGRIMATE_OCR_ENGINE`, `AGRIMATE_OCR_THREADS`, `AGRIMATE_READER_TAU` | Reader settings. Threads default to the CPU quota, at most 4. |
| `AGRIMATE_READ_CONCURRENCY`, `AGRIMATE_READ_QUEUE` | Reads at once (default 2) and waiting (default 12); beyond that, 429 `busy`. |
| `AGRIMATE_API_TIMEOUT_S` | Deadline on every outbound provider call, default 30. |
| `AGRIMATE_DEMO_EXTRACTION` | Serve a fixed sample instead of reading (labelled demo). |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `AGRIMATE_EXTRACT_MODEL`, `AGRIMATE_LLM_MODEL` | Only for the opt-in cloud paths. Leave unset on a public deployment. |
| `AGRIMATE_STT_LOCAL`, `AGRIMATE_STT_MODEL_DIR`, `AGRIMATE_STT_THREADS` | Local speech-to-text, off by default (ADR-0013). |
| `CORS_ORIGINS`, `PORT`, `METRICS_TOKEN`, `LOG_FORMAT` | As the backend. |

Web (`frontend/`): `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_ML_URL`, baked in at build time.

## Go-live order

1. Merge, run CI, build the three images. On one VM, `docker-compose.prod.yml` does steps 2 to 4 (DEPLOYMENT.md, Option A).
2. Postgres with backups on: a managed database, or `scripts/db/backup.sh` daily. Do one restore before real data goes in. Apply `backend/migrations` in order (`MIGRATE_ON_START=1`; the migrator takes an advisory lock, so several replicas are safe).
3. Set the secrets above; start the API with `NODE_ENV=production` and check the boot log for refusals.
4. Start the reader with at least 1 GB; call `/api/capabilities` and `/health`.
5. Keep demo sign-in on, labelled, until step 2 of "Needs you" is done.
6. Run `scripts/chaos/farmers.cjs` and `bad_uploads.cjs` against the deployed URLs and keep the output.
