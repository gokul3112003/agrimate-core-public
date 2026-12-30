# AGRIMATE: hackathon pitch

**One line:** photograph a Soil Health Card and get the number of fertilizer bags for your field.
It is read on a CPU with no internet, and it asks instead of guessing.

Fits these tracks: agritech, sustainability (less over-fertilizing), AI for social good, edge or
offline AI, vernacular access (Tamil, Hindi, English).

## 3-minute script

**0:00–0:20 The problem**
> "India has issued over 25 crore Soil Health Cards. Each one is a table of numbers: nitrogen,
> phosphorus, potassium, pH. The farmer standing in the fertilizer shop needs something else: how
> many bags of urea, DAP and potash to buy for *their* field. IFPRI found that the card alone
> doesn't change what farmers apply. The last step is missing."

**0:20–1:30 Live demo** (runbook below)
1. Phone-sized browser, signed in. Open **Soil plan**.
2. Pick "rice, kharif, Noyyal series", 1 acre. Upload `synthetic-card-3-p2o5.jpg`.
3. **Make my plan** → "DAP 51 kg, about 1 bag. Urea 128 kg, 2.8 bags. Potash: none needed." Point at
   the warnings: "this soil value is outside the range the equations were tested on, so check with
   your agriculture officer."
4. Open **How the card was read**: every field, how it was read, and "rapidocr, offline".
5. **Type the values instead**, enter N and P only, then **Make my plan** → it asks for potassium
   instead of inventing one. Type 250, then **Continue** → plan.

> "That question is the product. A wrong number with no warning is the one thing this app must
> never do."

**1:30–2:15 Why you can trust it**
> "No AI model touches the dose. The card is read with classical OCR on the laptop's CPU. A parser
> pairs every label with its value and unit, and drops anything it isn't sure of. The dose is
> arithmetic: Tamil Nadu Agricultural University's published soil-test equations, checked against
> ten printed rows of their own tables. We found and fixed a bug where OCR read P₂O₅ as 'P205'. That
> would have meant 2.3 times the phosphorus with no warning. It's now a test that runs on every
> commit."

**2:15–2:45 Numbers, honestly**
> "On 200 synthetic test cards: zero silent errors on 573 dose fields, so under 0.67% at 95%
> confidence. 94.8% of fields read, the rest asked, and all 16 smudged values refused. Nine
> non-report photos, zero plans. These are synthetic cards. Real-card accuracy is our next
> milestone: 50 hand-labelled cards. 460 automated tests, Docker for the whole app, and a browser test in CI."

**2:45–3:00 Ask**
> "We're looking for an FPO or KVK partner in Tamil Nadu to label 50 real cards and run the first
> field test."

Adjust the ask to the event: mentors, a pilot district, or cloud credits for the real-card eval.

## Demo runbook

**Thirty minutes before:**

```bash
docker compose up -d --build --wait          # Postgres, api :3000, ml :8000, web :3001
curl -fsS localhost:3000/health && curl -fsS localhost:8000/health
```

- Open http://localhost:3001 in a narrow window (360–400 px wide). Sign in with `9999900002`,
  code `246810`. The demo banner says no SMS is sent; leave it visible, don't hide it.
- Run one plan once, so the OCR models are warm. The first read loads the models in about a
  second.
- Keep `ml/samples/` open in the file picker.

**If something fails, in this order:**

1. **Web app down:** use the standalone plan page at http://localhost:8000/soil (served by the ml
   service alone).
2. **Docker down:** run the terminal version with the network off, which makes the point better:
   ```bash
   cd ml && python -m app.cli plan samples/synthetic-card-3-p2o5.jpg --area 1 --unit acre
   ```
3. **Laptop down:** show `docs/img/soil-plan.png` and walk through it.

Don't demo real SMS. It needs DLT registration and an MSG91 template, and the demo numbers exist so
the sign-in step can't fail on stage.

## Judging criteria

| Criterion | What to show |
|---|---|
| Innovation | Photo → bags offline, with refusal by design. The equations are not new (ICAR has calculators); reading the card and refusing to guess are. |
| Impact | Over 25 crore cards issued; the missing step is turning values into a shopping list. Less over-application of urea is the sustainability angle. |
| Technical depth | CPU OCR plus a geometric parser, a closed set of refusal reasons, molar-mass oxide conversion, Wilson intervals, OTP attempt counting that survives 30 parallel guesses. |
| Feasibility | `docker compose up` on a laptop, no API keys, no per-card cost. |
| Completeness | Sign-in, marketplace, input requests and the soil plan, with 460 automated tests and a 13-step browser test in CI. |

## Don't say

- Any accuracy number for real cards. None exists yet.
- "Works offline" about the web app. The *reader* needs no network; the web app has no service
  worker.
- That orders reach a supplier. The catalogue is a sample and orders stay drafts.
- That farmers use it. No field test has been run.

Judges' hard questions and the answers: [INTERVIEW_DEFENSE.md](INTERVIEW_DEFENSE.md).

## Sources

- Over 25 crore Soil Health Cards issued: [All India Radio News, 31 Jan 2026](https://www.newsonair.gov.in/over-25-crore-soil-health-cards-distributed-to-farmers-across-country-says-govt);
  [IANS, Aug 2025](https://ianslive.in/over-25-crore-soil-health-cards-distributed-to-farmers-rs-1706-crore-released-for-scheme--20250817094814).
- The card alone did not change practice: [CGIAR / IFPRI, Aug 2026](https://www.cgiar.org/news-events/news/understanding-soil-health-practice-insights-indias-soil-health-card-scheme).
- Equations: ICAR-IISS, *Four Decades of STCR Research: Crop Wise Recommendations* (Tamil Nadu rice), cited in `ml/SOIL_PLAN.md`.
