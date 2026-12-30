# AGRIMATE: judge README

**One line:** a rice farmer photographs their Soil Health Card and gets how many bags of urea, DAP
and potash to buy for their own field, read on an ordinary CPU with no cloud AI. When a value is
unclear, the app asks instead of guessing.

**Read this first:** the demo cards are synthetic (drawn by the repo's card generator, with labels
saying exactly what each card prints). The reader, dose engine, API and web app are the real code.
Accuracy on real Soil Health Cards has not been measured, and the app has not been tested with
farmers. The project's own code is released under Apache-2.0 (see `LICENSE`); the demo remains for evaluation.

## Run it (one command; no internet after the first build)

Needs Docker with compose v2 and Python 3 (Linux, macOS, or Windows with WSL2).

```bash
cd agrimate-core    # from the copy you were given
bash scripts/demo/run_demo.sh                 # build, play the story in a browser, record, stop
KEEP=1 BUILD=0 bash scripts/demo/run_demo.sh  # same, and leave the app up for a live demo
AGRIMATE_WEB_PORT=18201 AGRIMATE_API_PORT=18200 AGRIMATE_ML_PORT=18202 \
  bash scripts/demo/run_demo.sh               # if 3000 / 3001 / 8000 are taken (builds again)
```

Output: `out/demo/run-N/` holds `demo.webm`, `demo.mp4` (with ffmpeg) and `run.json` (17 checks);
`out/shots/run-N/` holds screenshots; `out/demo/summary.json` sums all runs. The first run needs the
internet once (Docker images, Playwright and Chromium); after that `BUILD=0` needs none.

Live: open http://localhost:3001/sign-in, pick a demo number on the yellow banner (code `246810`,
no SMS is sent), open **Soil plan**, choose a card from `ml/samples/` and press **Make my plan**.

## What you will see

1. Demo sign-in: the banner says it is a demo and that no SMS is sent.
2. A clean card (phosphorus printed as P2O5): DAP 51.1 kg (about 1 bag) and urea 128 kg (about 2.8
   bags) for 1 acre of kharif rice, no potash, two warnings, and the source with its page number.
   **How the card was read** shows each field and how sure the reader was.
3. A card with a stain over potassium: N and P are read, K is left empty, and the app gives no
   doses. It asks one question, potassium. The farmer types 217 and the plan follows.
4. A fee receipt: "This doesn't look like a soil test report." No plan.

## Why it is built this way

| Choice | Reason |
|---|---|
| Offline OCR + label-anchored parser, no cloud AI by default | A farmer's card should not leave the device's network; it runs on a CPU (ADR-0002, ADR-0007). |
| Refuse a value rather than guess | A wrong number becomes a wrong fertilizer dose. The reader refuses a value when the paper under it is darker or brighter than beside it, its ink is faint, or OCR is unsure; the plan then asks (ADR-0002, ADR-0003). |
| Only published STCR equations | Doses come from TNAU soil-test crop-response equations, and the engine refuses outside them (ADR-0004). |
| Checked against labels, not eyeballed | Each demo run compares what the reader returned with the card's label; a value read wrong fails the run (ADR-0012). |

## Offline fallback

- Recording: `out/demo/run-1/demo.mp4` from any earlier run of the command.
- No browser: the planner from the terminal, with the container cut off from every network:
  `docker run --rm --network none agrimate-demo-ml agrimate plan samples/synthetic-card-4-stain.jpg --area 1 --unit acre`
  (it lists the potassium question instead of doses).

## Check our claims

```bash
python scripts/check_claims.py                       # blocks claims the evidence does not support
python -m pytest -q scripts/tests                    # the demo's own pass/fail logic
(cd ml && python -m pytest -q)                       # reader, dose engine, API, no-network tests
docker run --rm --network none agrimate-demo-ml agrimate bench --image samples/synthetic-card-3-p2o5.jpg
```

Numbers and their limits: [METRICS_CARD.md](METRICS_CARD.md). Three-minute talk track:
[DEMO_SCRIPT.md](DEMO_SCRIPT.md).
