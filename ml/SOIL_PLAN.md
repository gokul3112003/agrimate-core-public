# Soil report → fertilizer plan

A farmer photographs a Soil Health Card or lab report and gets a crop-specific
fertilizer plan in Tamil, Hindi or English: kilograms and bags of DAP, urea and
potash for their field.

## How it decides

```
photo / PDF ──► Claude vision ──► values exactly as printed (or "unreadable")
                                        │
typed values ─────────────────────────► ├─► normalise to kg/ha (P2O5→P, K2O→K, ppm, kg/acre)
                                        │       │
                                        │       ├─ anything missing, unreadable, unitless or implausible
                                        │       │      └─► ask the farmer (needs_input). No guessing.
                                        │       ▼
                                        └─► TNAU STCR equations ──► N, P2O5, K2O kg/ha ──► DAP, urea, MOP bags
```

* **The language model only transcribes.** It never computes or recommends a dose.
  Doses come from published equations in `app/soil/profiles.py`, applied by
  deterministic code in `app/soil/dose.py`.
* **It refuses to guess.** A smudged value, a missing unit or a number outside any
  plausible range (often a misread decimal point) becomes a question in the
  farmer's language. The plan appears only when every input is certain.
* **It keeps the card's basis.** Cards print phosphorus and potassium either as the
  element (P, K) or as the oxide (P2O5, K2O), and the same number means a different dose.
  If the row says P2O5 but its number can't be read, the question asks for
  "Phosphorus (P₂O₅)" and the typed answer is converted like the printed one.
  When the row does not settle it (a formula that was only half read, or the bare words
  "phosphate" and "potash"), the number is not used: the question asks which of the two is
  printed, and the page sends no answer before one is chosen.
* **It keeps the card's unit.** The answer box starts at the unit printed on that row
  (kg/ha, ppm or kg/acre). If that can't be read either, the farmer picks it: 18.1 ppm of
  phosphorus taken as 18.1 kg/ha would ask for 59 kg of DAP an acre where 17 kg is right.
* **It says where the numbers come from.** Each plan names its source and page.

## Agronomy source

All nine profiles are Tamil Nadu rice equations from ICAR-IISS, *Four Decades of
STCR Research – Crop Wise Recommendations* (TNAU Coimbatore, Bhavanisagar,
Aduthurai and Killikulam centres), printed pages 32–40:
<https://iiss.res.in/old/downloads/stcr%20Crop%20wise%20Recommendations.pdf>

| Unit | Meaning |
|---|---|
| T | yield target, **q/ha** (not t/ha) |
| SN | soil available N, kg/ha (alkaline KMnO4) |
| SP | soil available P, kg/ha as **elemental P** (Olsen) |
| SK | soil available K, kg/ha as **elemental K** (NH4OAc) |

`tests/test_dose.py` reproduces all 96 rows printed in the source's ready-reckoner
tables to within ±1 kg/ha (one printed cell is a misprint and is marked there), which is
how the units and coefficients were confirmed. As in those
tables, P2O5 is never set below 50% of the blanket recommendation. Doses for a
target above the tested target are refused; soil values outside the tested range
produce a plan with a warning.

## API

`GET /api/soil-plan/profiles` lists the supported soil type + season profiles.

`POST /api/soil-plan` (multipart form):

| Field | |
|---|---|
| `profile_id` | required, from the profiles list |
| `file` | JPG, PNG, WEBP (≤ 5 MB) or PDF (≤ 32 MB) |
| `values` | typed values as JSON, e.g. `{"potassium": {"value": 236, "unit": "kg/ha"}}`; these win over the photo. Add `"confirmed": true` to accept an unusual value; a negative or non-finite number is never accepted. Add `"label": "P2O5"` or `"K2O"` for an oxide value; without a label the answer takes the basis printed on the card, is asked again if the card does not settle it, and is the element if there is no card. `unit` is `kg/ha`, `ppm` or `kg/acre`; without it the answer takes the unit of the card's row, is asked again if the card does not settle it, and is kg/ha if there is no card. `{"value": null, "label": "P2O5"}` is an empty box that only says which basis to ask for |
| `extraction` | the `extraction` from a previous response, to answer questions without sending the photo again |
| `target_q_ha` | defaults to the profile's tested target |
| `area`, `area_unit` | above 0, at most 1,000,000; `acre` (default), `cent` or `ha` |
| `lang` | `en`, `ta` or `hi` |

The response's `status` is `plan`, `needs_input` (with `questions`) or `rejected`
(not a soil report). A question about a nutrient carries `unit`, the unit an answer
should start from (`null`: the farmer has to choose it), and `value`, the number asked about
if there is one, and `basis`: what that number counts (`N`, `P`, `P2O5`, `K` or `K2O`; `null` for
phosphorus or potassium: the farmer has to choose, and the choice goes back as `label`). Every response carries an `audit` block with an input
fingerprint, the engine version and the canonical values, so a decision can be
reproduced later without storing the photo.

If the reader isn't configured or reachable the API returns **503**. It never
substitutes made-up values. A request over 33 MB gets **413** before its body is held in
memory; typed values that are not what the table says get **422**.

## Run it

```bash
cd ml
pip install -r requirements-dev.txt
cp .env.example .env              # add ANTHROPIC_API_KEY for photo reading
uvicorn main:app --port 8077      # demo page: http://127.0.0.1:8077/soil
pytest -q
```

**Demo without an API key:** set `AGRIMATE_DEMO_EXTRACTION=1`. Any uploaded photo is replaced
by a fixed sample card whose potassium value is unreadable, so the demo shows the
refusal and the follow-up question. Responses are marked `demo: true` and the page
shows a DEMO badge. Typed values need no API key, with or without demo mode.

## Not done yet

* Only Tamil Nadu rice. Next: add more crops and states from the same IISS compilation.
* Organic-manure terms of the equations are not used (assumes no FYM or green manure).
* The live vision path has been tested with a stub, not yet on real report photos.
  Next: collect 50 real cards and lab reports and measure per-field accuracy.
* Tamil and Hindi text needs review by a native speaker with extension experience.
* N and K split schedules are referred to TNAU, not computed.
