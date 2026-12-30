# AGRIMATE: three-minute demo script

Setup before you go on: `KEEP=1 BUILD=0 bash scripts/demo/run_demo.sh` (one recorded run, then the
app stays up), a phone-width browser window on http://localhost:3001, and `out/demo/run-1/demo.mp4`
open in a player as the fallback. Say "synthetic card" every time you show one.

## 0:00 to 0:25 — the problem

"A rice farmer in Tamil Nadu gets a Soil Health Card with a dozen numbers on it. It does not say how
many bags of urea, DAP and potash to buy for their own field. AGRIMATE turns a photo of the card
into bags, for the farmer's field size."

## 0:25 to 0:45 — sign in

Pick a demo number on the yellow banner, **Send code**, type `246810`, **Sign in**.
"Phone OTP through MSG91 in production. This is the labelled demo mode, and it sends no SMS."

## 0:45 to 1:30 — a clean card

**Soil plan**, choose `synthetic-card-3-p2o5.jpg`, **Make my plan**.
"A few seconds on an ordinary CPU, no GPU. No cloud: OpenCV straightens the card, RapidOCR reads it, and
a parser pairs every label with its value and unit. This card prints phosphorus as P2O5, and it is
converted. One acre of kharif rice: one bag of DAP, about 2.8 bags of urea, no potash. The warnings
come from the equations' own tested range. The source and page are printed under the plan."

Open **How the card was read**: "Every field, and how sure the reader was."

## 1:30 to 2:20 — a stained card (the point of the demo)

Choose `synthetic-card-4-stain.jpg`, **Make my plan**.
"There is a stain over potassium. In our tests OCR read values through translucent smudges at full
confidence, and a wrong number becomes a wrong dose. AGRIMATE checks the paper under every value against the paper
beside it. Here it reads N and P, leaves K empty, and gives no doses at all. It asks one question."

Type `217`, **Continue**. "Now the plan."

## 2:20 to 2:40 — not a soil card

Choose `synthetic-not-a-report.jpg`, **Make my plan**. "A fee receipt. No plan."

## 2:40 to 3:00 — evidence and limits

"Every run of this demo checks the reader's numbers against the labels the card generator wrote:
17 checks, 5 out of 5 runs passed, and no request left the machine. On 200 synthetic test cards the
reader made 0 silent dose errors; on 20 cards with painted smudges, 1 of 5,568 smudged values was
read wrong, and we publish that. What we have not done yet: real cards from farmers, with a
Krishi Vigyan Kendra. That is the next step."

## If something breaks

- The app does not load: play `out/demo/run-1/demo.mp4` and narrate over it, using the same lines.
- A port is taken: `AGRIMATE_WEB_PORT=18201 AGRIMATE_API_PORT=18200 AGRIMATE_ML_PORT=18202 KEEP=1 bash scripts/demo/run_demo.sh`.
- No browser: `docker run --rm --network none agrimate-demo-ml agrimate plan samples/synthetic-card-4-stain.jpg --area 1 --unit acre`.
