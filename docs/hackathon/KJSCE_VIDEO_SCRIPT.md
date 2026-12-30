# AGRIMATE KJSCE video script

Target runtime: **6:00 (360 seconds)**. Record the existing demo first, then method, limits and close. Use deliberate pointing and the indicated pauses while the interface is visible; rehearse to these timings. Do not cut away before a question, warning or source can be read.

Production notes: use the existing local demo setup and recording fallback in `docs/mvp/JUDGE_README.md`. Keep the demo sign-in banner visible. Whenever any card photo, card thumbnail, receipt fixture or screenshot containing a card is shown, keep an on-screen **synthetic card** label visible and say it aloud. Use synthetic fixtures only. Event rules as read on the KJSCE event page on 10 Dec 2026: a 5 to 7 minute video, shared as an unlisted link, with the abstract by 27 Dec 2026, 11:59 PM IST. Re-check the page before uploading.

## 0:00 to 0:25 — Problem

**On-screen shot:** Title, then the soil-plan landing view without a card.

**Narration:** “A rice farmer in Tamil Nadu receives a Soil Health Card with nutrient values. At the fertilizer counter, the question is how many bags to buy for their own field. AGRIMATE connects those steps: read the values, check the units, and show a source-linked bag plan. When a value is unclear, it asks.”

## 0:25 to 0:45 — Demo sign-in

**On-screen shot:** Yellow demo banner, pick a demo number, send code, enter the displayed demo code and sign in. No card shown.

**Narration:** “This is the labelled demo sign-in. It sends no SMS. We are showing the existing prototype in a phone-width browser connected to services on this laptop. This demonstration uses generated examples, not a farmer's personal card.”

## 0:45 to 1:30 — Clean card

**On-screen shot:** Choose `synthetic-card-3-p2o5.jpg`, press **Make my plan**. Point to field area, product lines, warnings and source; open **How the card was read**. Overlay: **synthetic card** throughout, including thumbnails.

**Narration:** “This is a synthetic card. Phosphorus is printed as P two O five, so the unit conversion matters. The reader straightens the image and pairs each label with a value and unit. For one acre of this rice profile, the existing demo gives about one bag of DAP and about two point eight bags of urea, with no potash. Notice the warnings: the soil value and calculated dose need attention. The plan prints its source and page. Here is how each field was read. The synthetic card gives us known labels to check against; it does not tell us how this performs on real cards.”

**Action hold:** Leave the warnings and extraction panel visible long enough to read.

## 1:30 to 2:20 — Stain, question and answer

**On-screen shot:** Choose `synthetic-card-4-stain.jpg`, make the plan, point to empty K and the question. After a pause, enter `217` and continue. Overlay: **synthetic card** throughout.

**Narration:** “This is another synthetic card, with a stain over potassium. OCR can read through a translucent smudge with high confidence, or return only the digits it can still see. A confident number can still be wrong. Here AGRIMATE reads nitrogen and phosphorus, leaves potassium empty and gives no doses. It asks for potassium. We pause here because this is the key behaviour. Now the demonstrator enters the labelled fixture value, two hundred and seventeen, and continues. The plan follows. That typed answer is supplied by us for the demonstration; the reader did not recover it from the stain. In actual use, an unclear value would need confirmation.”

**Action hold:** Show the question before typing, then the resulting plan and source.

## 2:20 to 2:40 — Refused receipt

**On-screen shot:** Choose `synthetic-not-a-report.jpg` and make the plan. Overlay: **synthetic card**; subtitle: “Generated non-report receipt fixture.”

**Narration:** “This synthetic card label also covers our generated receipt fixture. It is not a soil report. The application refuses it and produces no plan. Recognising that the input is unsuitable matters as much as returning an answer.”

## 2:40 to 3:00 — Demo evidence

**On-screen shot:** Text-only metrics excerpt from `docs/mvp/METRICS_CARD.md`; no card shown.

**Narration:** “On the laptop, five of five fixed-card demo runs passed, with seventeen checks per run. The browser gate saw no outside requests. That gate did not inspect container traffic, and these runs predated the telemetry fix. These are repeatability checks on synthetic examples, not real-card accuracy.”

## 3:00 to 3:45 — Reader method

**On-screen shot:** Architecture diagram and text-only reader stages from the abstract, without the interface figure or card imagery. Highlight preprocessing, OCR, parser and refusal in turn.

**Narration:** “The reader method follows our offline-reader design record. OpenCV decodes and straightens the image. RapidOCR runs text detection and recognition on the CPU, producing boxes, words and confidence. A parser anchors on parameter labels rather than fixed page coordinates. It pairs values with their units, checks for ambiguity and compares against printed ratings where available. Later checks examine paper and ink around the value because confidence alone missed smudges in our tests. Uncertain fields become questions. The models load from disk. The command-line reader and planner can run with container networking disabled after installation. The browser interface still needs its local services; this is not an offline phone application.”

## 3:45 to 4:30 — Dose method

**On-screen shot:** Text-only equation F = a·T − b·S, then units → profile → equations → products → warnings/source. Cite `docs/adr/0004-dose-engine-rules.md` on screen. No card shown.

**Narration:** “The dose engine is deterministic arithmetic using published TNAU soil-test crop-response equations. It converts units before combining the yield target with available soil nutrients. Product composition translates nutrient requirements into kilograms and bags. Missing, unreadable or implausible inputs trigger questions. A target above the tested range blocks the plan; soil values outside the tested range produce warnings. Profiles cite their source pages and need printed worked rows to check the units. The plan assumes no farmyard or green manure, and asks the user to consult an agriculture officer or KVK before buying. We are applying published equations, not claiming to invent or agronomically validate them.”

## 4:30 to 5:30 — Limits and next steps

**On-screen shot:** Text-only columns headed “Already built”, “Event build” and “Future evaluation”. Use `PRIOR_WORK.md` as the disclosure basis. No card shown.

**Narration:** “All cards in this demonstration are synthetic. No farmer has used this prototype in a field test, and real-card accuracy has not been measured. Our stress testing still found a wrong read under a painted smudge. We have not measured comprehension, fertilizer savings or yield changes. Consent, removal of personal information, independent labelling and held-out scoring are required for the real-card evaluation.

“For the event, we propose three additions: thread-setting comparisons to investigate laptop timing variability, a view comparing a typed printed recommendation with the engine output, and a printable Tamil counter-plan prototype. Language review remains pending. The reader, equations, sign-in and recorded demo already exist. We will disclose that prior work. Real-card collection and agronomic field validation are future work, not outcomes promised from a short build.”

## 5:30 to 6:00 — Close

**On-screen shot:** Title, [NAME] / [ROLE] team placeholders for replacement, and “Seeking evaluation partners”. No card shown.

**Narration:** “Our hypothesis is that a source-linked bag plan, with visible questions and warnings, can help people translate soil values into a purchase they can review with an agriculture officer. That needs testing with farmers and agronomists. We are seeking an FPO or KVK evaluation partner in Tamil Nadu. AGRIMATE's next milestone is evidence from real cards and people. Thank you.”

Before recording the final close, replace team placeholders and confirm the AI-use statement: [TODO: Gokul].

Sources: `docs/mvp/DEMO_SCRIPT.md` supplies the opening demo sequence; `docs/mvp/METRICS_CARD.md` governs measurements and telemetry qualification; ADR-0002 and ADR-0004 supply methods; ADR-0003, `docs/TEST_REPORT.md`, `docs/HACKATHON_PITCH.md` and `docs/business.md` supply limits and proposed next steps.
