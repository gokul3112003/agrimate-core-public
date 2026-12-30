# AGRIMATE: interview defence

Hard questions a judge or interviewer will ask, with straight answers. Every number points to the
file that produces it. Where there is no evidence yet, the answer says so.

## The 30-second version

A Soil Health Card gives a farmer numbers, not a shopping list. AGRIMATE reads a photo of the card
on a CPU with no network: OpenCV, then RapidOCR, then a parser that pairs labels with values by
position. The values feed published TNAU soil-test crop-response equations, which give kilograms of
N, P₂O₅ and K₂O. Those become bags of DAP, urea and potash for the farmer's field. The design rule is
that a wrong number with no warning is the only unacceptable outcome. The reader refuses any value
it is unsure of, including one printed under a smudge, and the app asks for it. On 200 synthetic
test cards that gave 0 silent errors on 573 dose fields (95% upper bound 0.67%), with 94.8% of
fields read. Real-card accuracy is not
measured yet, and that is the next job.

## Product

**Q: The Soil Health Card already prints a fertilizer recommendation. Why does this exist?**
The printed recommendation is per hectare and assumes the state's blanket yield target. The farmer
still has to convert it to their own field size and to bag counts of the products the shop sells.
IFPRI/CGIAR's 2026 review found that the information alone did not change practice. AGRIMATE does
the last step: kilograms per hectare become "1 bag of DAP, 2.8 bags of urea" for 1 acre. That this
changes behaviour is a hypothesis; no farmer study has been run.

**Q: ICAR already has a fertilizer calculator app. What is new?**
The equations are not new, and the README says so. What is new is reading the card from a photo
offline, and refusing with a named reason instead of guessing. ICAR's calculator needs typed
values. Typing a dozen numbers is where errors and drop-off happen.

**Q: Who pays?**
Not proven. Candidates: input dealers (a plan becomes an order), FPOs, and state extension
programmes. The marketplace and input-request screens exist to test that loop. The input catalogue
is a sample, and no supplier is connected.

## The reader

**Q: Why classical OCR and a parser instead of a vision-language model?**
Four reasons, in ADR-0002:
1. It runs on the reference laptop's CPU with no network and no per-card API bill.
2. It is deterministic: the same photo gives the same reading.
3. A VLM's wrong digit looks exactly like a right one. The parser's failures have names from a
   closed set shared with the other CHAKRA repos (`low_confidence`, `competing_values`,
   `unit_unresolved`, `out_of_range`). A printed Low/Medium/High rating that disagrees with the read
   value is also refused; it catches a dropped decimal point (P 18.5 read as 185).
4. Card layouts are a table, which is a geometry problem, not a language problem.
The earlier version used a cloud VLM, and it is still available with `AGRIMATE_READER=cloud`.

**Q: How does it pair a label with its number?**
It finds the header row ("Parameter", "Value", "Unit", "Rating") by fuzzy match. It re-levels rows
from the token centres, which corrects a 1.5–3° tilt left after the card warp. Then it assigns each
token to a column by x-position. A value counts only if its row has a recognised label, a
parseable number and a resolvable unit.
Evidence: `ml/app/reader/parse.py`, `ml/tests/test_reader_parse.py`.

**Q: What was the worst bug you found?**
OCR read the letter O in "P2O5" as a zero ("P205"). The oxide label was not recognised, so a P₂O₅
value was treated as elemental P. P = 0.4364 × P₂O₅, so that is a 1/0.4364 = 2.29× phosphorus
dose, with no warning. The dev eval showed it as 3.6% silent errors. The fix accepts 0 for O in
oxide patterns, and a regression test covers it. Defect #1 in `docs/TEST_REPORT.md`.

**Q: Has the eval gate ever caught anything real?**
Yes, on the first push of this branch. CI generates its own set of 100 test cards (seed 3), not
the 200-card sets used during development. One card had its printed potassium (263 kg/ha) read as 27 kg/acre. OCR had split
"Parameter" and "Recommendation" into two words each, so the label column and the stop rule were
both lost. The line "Nitrogen 57 : Phosphorus 22 : Potassium 27 kg/acre" under the table was then
taken as the soil value. That is 1 silent error in 288 fields, a Wilson upper bound of 1.94%, over
the 1.5% gate, so the build failed. The fix joins split header words, matches the heading with
spaces removed, and never treats a line naming two or more nutrients as a table row. That card is
now an end-to-end test. Defect #16 in `docs/TEST_REPORT.md`.

**Q: Where do 0.4364 and 0.8301 come from?**
Molar masses: P/P₂O₅ = 2(30.974) / (2(30.974) + 5(15.999)) = 61.948 / 141.943 = 0.4364.
K/K₂O = 2(39.098) / 94.195 = 0.8301. Labs print either form, so the reader keeps the printed label
and the normaliser converts it (`ml/app/soil/normalize.py`).

**Q: And ppm to kg/ha?**
The 0–15 cm plough layer of one hectare weighs about 2.24 × 10⁶ kg. So 1 mg/kg (1 ppm) is about
2.24 kg/ha. That depth and bulk density are an assumption, and the code comments it.

**Q: How fast is it?**
On the reference laptop (Acer Aspire 7, i5-12450H) with 4 OCR threads, a whole card read is
2.92 s at the median and 3.88 s at p95 (30 warm-up and 300 timed runs, `ml/bench/README.md`).
Preprocessing is 58 ms and the parser 8 ms; the rest is OCR. Peak memory is 693 MiB. Two caveats,
both in the bench notes: it ran on native Windows, not in the WSL2 container the app ships in, and
other programs were using the laptop (whole-machine CPU load averaged 75%), so the p95 is probably
pessimistic. With the default thread count the p95 was 8.24 s there, which is why the laptop
setting is `AGRIMATE_OCR_THREADS=4`. A 4-vCPU cloud VM gives 2.24 s and 2.44 s.

## Evaluation

**Q: You report 0 errors. Isn't that suspicious?**
It is 0 out of 573, so the claim is an interval, not "perfect". With k = 0 the Wilson 95% upper
bound is z² / (n + z²) = 3.84 / 576.8 = 0.67%. The rule of three gives 3/n = 0.52% one-sided. CI
fails the build if the upper bound on its 100-card synthetic test set goes above 1.5%. One silent
error in 288 fields gives 1.94%, so the gate trips. It did once; see "Has the eval gate ever caught
anything real?" above. My first eval also said 0, and it was wrong: see the next question.

**Q: Your first eval said 0 silent errors. Was it wrong?**
Yes. The scorer accepted a value whenever its digits matched, even when the card marked the field
unreadable, and the cards were drawn with whatever fonts the machine had, so CI and Docker scored
different cards. Rescored on the Docker image, the old reader read a smudged phosphorus value
(40.8 kg/ha) in 576 fields and built 1 wrong plan on it. The scorer now counts any read of an
unreadable field as a silent error and any plan built on it as a wrong plan, and the font list is
fixed. On the new test set the reader read 0 of 16 smudged fields. Defect #17.

**Q: OCR read the smudged digits correctly. Why refuse them?**
Because nothing can check them. A translucent layer of opacity a and grey g turns paper P and ink I
into a·g + (1−a)·P and a·g + (1−a)·I. OCR still reads the shapes at confidence 1.0, so confidence
can't tell a clean value from a buried one, and a darker layer changes a digit (a stress test turned
"344" into "340"). So the reader measures the page, not only OCR's confidence: the darkest digit-sized square of paper at
the value against the paper beside it (refuse below 0.70), and the value's ink contrast against
the card's own labels, over the whole value and over each band and half of its digits (refuse
below 0.50). The layer lowers one ratio or both. A darker layer can also make OCR return only part
of the value, at confidence 1.0 with a smaller box ("57.2" read as "57"), so the reader also
refuses ink beside the box that OCR left out, paper beside the box that differs from the paper
inside it, a faint trace of a digit beside the box, and a value shorter than the card's other values
(one font, one height). And because OCR misreads a value under a light smudge at confidences the
parser accepts (399 read as 396 at 0.84), a value under a measurable layer needs confidence 0.97.
A refused value costs the farmer one question.

**Q: Why silent-error rate, not accuracy?**
The two errors cost different amounts. A refused value costs the farmer one question. A wrong value
read with confidence costs a wrong dose. So three numbers are reported:
- silent-error rate: wrong and not flagged;
- coverage: how many fields were read rather than asked for;
- needless-question rate: refused, although the candidate value was right.
For dose fields on the test split those are 0/573, 94.8%, and 2 of 30 refusals.

**Q: The cards are synthetic. What does that prove?**
That the reader handles the layouts, fonts, tilt, blur and unit variations the generator produces,
and that a regression would be caught. It says nothing about real cards: real smudges, stamps,
folds, phone cameras and lab-specific layouts. ADR-0003 forbids quoting the synthetic number as
accuracy. The real number needs at least 50 hand-labelled Soil Health Cards, which the owner is
collecting. They stay out of git because they are personal data.

**Q: How do you know the generator's ground truth is right?**
For 30 synthetic cards the generator's kg/ha agrees with the app's own normaliser to within
0.15 kg/ha. A value printed without a unit is never guessed (`ml/tests/test_synth.py`). The
generator and the reader were written separately, but by the same author. That shared blind spot
is another reason real cards are needed.

**Q: What about photos that are not soil cards?**
Nine negative images (soil-testing fee receipts and electricity bills, which share words like
"N P K" and "pH") are in the test split. None was flagged as a report, and none got a plan. Blank
and textless photos are separate unit tests (`test_blank_images_are_not_reports`).

## Dose engine

**Q: What equation, exactly?**
STCR targeted-yield equations: fertilizer nutrient dose = a × T − b × S, where T is the yield
target (q/ha) and S is the soil-test value (kg/ha). There is one (a, b) pair per nutrient, per
crop, season and soil series. The coefficients are from ICAR-IISS "Four Decades of STCR Research"
(Tamil Nadu rice). Negative doses clip to 0. P₂O₅ never goes below half the blanket dose, as in the
source ready reckoners. A soil value outside the tested range adds a warning.
`tests/test_dose.py` reproduces all 96 printed ready-reckoner rows of the nine profiles to within ±1 kg/ha,
except one printed cell that contradicts its own equation (p. 35, a misprint).

**Q: Why DAP first, then urea?**
DAP (18-46-0) is the only P source in the plan, so the P₂O₅ dose fixes the DAP amount. DAP also
brings N, and urea (46% N) makes up the rest. Potash comes from MOP (60% K₂O). Bags are 50 kg,
except urea at 45 kg (sold that way since 2018).

**Q: Could the model change a dose?**
No. No language model is involved anywhere between the card and the bags. The dose is arithmetic.

## Backend and security

**Q: How do you stop OTP brute force?**
A 6-digit code allows 5 tries and lives 5 minutes. A number can get 5 codes an hour, 30 s apart, and
an IP gets 10 sign-in requests per 15 minutes. The worst case is 25 guesses an hour at one number,
or 2.5 × 10⁻⁵ per hour. Over a year of nonstop guessing that is 1 − e^(−0.219), about 20%. Each code
also texts the real owner. SECURITY.md lists this as an accepted risk, with the fix (lock out after
N failed codes). Attempts are counted with one conditional `UPDATE ... AND attempts < 5 RETURNING`,
so 30 parallel wrong guesses spend at most 5 (tested against Postgres).

**Q: Why hash a 6-digit code? Anyone can brute-force 10⁶ hashes.**
True offline. The hash keeps a database dump from showing live codes, and the pepper (not stored in
the database) makes offline guessing need a second secret. The real defence is the attempt counter.
The code is compared in constant time.

**Q: How do you prevent IDOR?**
The owner is in the `WHERE` clause of every write, not checked in application code after a read.
Another farmer's id and a missing id give the same 404, so ids cannot be probed. Tested in
`backend/tests/pg/attack.test.ts`.

**Q: Two requests mark the same listing sold at once. What happens?**
Both run `UPDATE ... WHERE id = $1 AND farmer_id = $2 AND status = ANY($allowed) RETURNING id`.
Postgres row locking lets one win. The other sees 0 rows and gets 409. The test fires 20 at once and
expects exactly one success.

**Q: The JWT is in localStorage. Isn't that an XSS risk?**
Yes, and SECURITY.md says so. Output is escaped and no page injects raw HTML. Every page carries a
strict Content-Security-Policy with a per-request nonce, so an injected `<script>` tag without the
nonce does not run, and the browser test fails on any CSP violation. Each token names a server-side
session that is checked on every request and can be ended from `/account`, and the risky actions
(download, delete, sign out other devices) need a fresh SMS code, so a stolen token alone cannot
take the data or delete the account. The proper fix is an `httpOnly` cookie with a CSRF token. That
waits until the web app and API share a site, because on Vercel plus Render they are cross-site.

## Engineering

**Q: How do I run it?**
`docker compose up --build`, then open http://localhost:3001 and use a demo number from the banner.
The CLI runs alone: `docker run --network none agrimate-ml agrimate plan samples/…`.

**Q: What does CI prove?**
Every push runs:
- backend unit tests with coverage, and the backend against Postgres 16;
- ML tests with coverage, and the synthetic eval gate;
- frontend tests, typecheck, lint and build;
- a claims check that fails on unsupported accuracy or offline wording;
- a stack job: `docker compose up --wait`, the CLI with `--network none`, then a 22-step browser test
  through sign-in, selling, ordering, the soil plan and the privacy pages, failing on any CSP
  violation.

**Q: Why is there a `vendor/chakra_edge_core`?**
It is a shared core across three portfolio repos: Wilson statistics, the benchmark protocol and the
abstain vocabulary. It is copied with a hash check in CI (ADR-0006), not imported through a
cross-repo git URL that would need a token.

## Weaknesses (say them before they are found)

1. Real-card accuracy is unmeasured. Everything above is synthetic.
2. Only rice in Tamil Nadu (nine profiles).
3. No field test with a farmer, and no evidence yet that bag counts change behaviour.
4. Real SMS is blocked on DLT registration and an MSG91 template.
5. Tamil and Hindi text has not been reviewed by native speakers.
6. The laptop latency was measured on native Windows with other programs running, not in the
   WSL2 container the app ships in.
