"""Paint smudges of known strength over printed N/P/K values and count what the reader commits.

The random eval meets a smudge OCR reads through about once in 160 cards, too rarely to say much
about the smudge check (3 cases). This sweep makes the case on purpose. For each clean synthetic
card it takes the box of every N/P/K value the reader would commit, paints a translucent patch
of opacity a and grey g over it, runs OCR, the parser and the smudge check again, and sorts each
value into:

    read_right        committed, digits equal the printed value
    read_wrong        committed, digits differ: a SILENT ERROR (must be 0)
    check_refused     the parser committed it, the smudge check refused it
    parser_refused    the parser did not commit it (OCR lost it, confidence, rating, ...)

Shapes: the whole value; its last digit; a smudge wide enough to cover the paper the check
compares with on both sides; a band over the lower half of the digits. Greys 40, 90 and 140 are
dirt and shadow, 250 is glare or correction fluid.

A light patch (a = 0.3) leaves the digits readable to a person, so reading it is right and a
refusal there costs a question. A dark patch (a >= 0.75) is what the card generator labels
unreadable; there the reader must refuse.

    python eval/occlusion_sweep.py --cards 12 --clean-cards 200 --out eval/results/occlusion-sweep.json

It also scores every value committed on the unpainted cards, to show how close clean paper
comes to the limit (needless refusals).

Synthetic cards only (ADR-0003): this measures the check against the smudges the generator draws,
not against real stains.
"""
from __future__ import annotations

import argparse
import itertools
import json
import multiprocessing as mp
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.reader.engines import RapidOcrEngine  # noqa: E402
from app.reader.occlusion import CONTRAST_RATIO, OCCLUDED_RATIO, refuse_occluded  # noqa: E402
from app.reader.parse import parse_tokens  # noqa: E402
from app.reader.preprocess import decode, prepare  # noqa: E402
from app.synth.cards import LAYOUTS, make_card  # noqa: E402

DOSE = ("nitrogen", "phosphorus", "potassium")
ALL = DOSE + ("ph", "ec", "organic_carbon")
ALPHAS = (0.3, 0.45, 0.6, 0.75, 0.88, 0.95)
GREYS = (40, 90, 140, 250)
SHAPES = ("whole", "last_digit", "wide", "lower_half")
TAU = 0.80
_engine = None


def paint(img: np.ndarray, box, alpha: float, grey: int, shape: str) -> np.ndarray:
    x0, y0, x1, y1 = box
    h = y1 - y0
    mask = np.zeros(img.shape[:2], np.uint8)
    if shape == "lower_half":          # a band over the lower 45% of the digits, a little past each end
        cv2.rectangle(mask, (int(x0 - 0.15 * h), int(y1 - 0.45 * h)), (int(x1 + 0.15 * h), int(y1)), 255, -1)
    else:
        if shape == "last_digit":      # right 35% of the value: about one digit of "263"
            x0 = x1 - 0.35 * (x1 - x0)
        cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
        ax, ay = int((x1 - x0) / 2 + 0.15 * h), int(0.65 * h)
        if shape == "wide":            # past the reference paper 1 to 3 text heights out on both sides
            ax, ay = int((x1 - x0) / 2 + 4.5 * h), int(1.0 * h)
        cv2.ellipse(mask, (cx, cy), (max(ax, 1), max(ay, 1)), 0, 0, 360, 255, -1)
    out = img.astype(np.float32)
    m = mask > 0
    out[m] = alpha * grey + (1 - alpha) * out[m]
    return out.astype(np.uint8)


def read(img: np.ndarray):
    tokens = _engine.tokens(img)
    parsed = parse_tokens(tokens, tau=TAU)
    ex, notes = refuse_occluded(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), parsed, tokens=tokens)
    return parsed, ex, notes


def work(job: tuple[int, bool, str]) -> list[dict]:
    """Score every value the parser commits on the unpainted card ("clean" rows: how close clean
    paper comes to the limit), then, if asked, paint the N/P/K values and read again."""
    global _engine
    seed, do_paint, layout = job
    if _engine is None:
        _engine = RapidOcrEngine(threads=1)
    data, label = make_card(seed, layout=layout)
    if not label["is_soil_test_report"]:
        return []
    img = prepare(decode(data)).image
    parsed, ex, notes = read(img)
    rows = []
    for f in ALL:
        n, t = notes.get(f), label["fields"].get(f)
        if n is None or t is None or f not in parsed.boxes:
            continue                    # the parser committed nothing here
        rows.append({"seed": seed, "field": f, "shape": "clean", "alpha": 0.0, "grey": None,
                     "legible": t["legible"], "outcome": "kept" if n.state == "value" else "check_refused",
                     "paper_ratio": n.paper_ratio, "ink_contrast": n.ink_contrast,
                     "bright_ratio": n.bright_ratio, "stray_ink": n.stray_ink,
                     "side_paper": n.side_paper, "side_bright": n.side_bright, "box_height": n.box_height,
                     "glyph_height": n.glyph_height, "faint_trace": n.faint_trace})
    truth = {f: label["fields"][f] for f in DOSE if f in label["fields"]}
    if not do_paint or any(not t["legible"] for t in truth.values()):
        return rows                     # paint only cards whose N/P/K are clean
    clean = [f for f in truth if getattr(ex, f).value is not None and f in parsed.boxes]
    for alpha, grey, shape in itertools.product(ALPHAS, GREYS, SHAPES):
        painted = img
        for f in clean:
            b = parsed.boxes[f]
            painted = paint(painted, b.get("number") or b["value"], alpha, grey, shape)   # the digits, not their unit
        p2, ex2, notes2 = read(painted)
        for f in clean:
            v, note = getattr(ex2, f).value, notes2.get(f)
            right = lambda x: x is not None and abs(float(x) - float(truth[f]["value"])) < 1e-9  # noqa: E731
            if v is not None:
                outcome = "read_right" if right(v) else "read_wrong"
            elif p2.notes.get(f) is not None and p2.notes[f].state == "value":
                outcome = "check_refused"      # the parser committed it; the smudge check took it back
            else:
                outcome = "parser_refused"
            cand = note.candidate if note is not None else None
            rows.append({"seed": seed, "field": f, "alpha": alpha, "grey": grey, "shape": shape,
                         "outcome": outcome, "candidate_right": right(cand) if cand is not None else None,
                         "paper_ratio": note.paper_ratio if note is not None else None,
                         "ink_contrast": note.ink_contrast if note is not None else None,
                         "bright_ratio": note.bright_ratio if note is not None else None,
                         "stray_ink": note.stray_ink if note is not None else None,
                         "side_paper": note.side_paper if note is not None else None,
                         "side_bright": note.side_bright if note is not None else None,
                         "box_height": note.box_height if note is not None else None,
                         "glyph_height": note.glyph_height if note is not None else None,
                         "faint_trace": note.faint_trace if note is not None else None,
                         "confidence": note.confidence if note is not None else None})
    return rows


def summarise(rows: list[dict]) -> dict:
    cl = [r for r in rows if r["shape"] == "clean" and r["legible"]]
    out = {"clean": {"values": len(cl), "refused_by_check": sum(r["outcome"] == "check_refused" for r in cl)}}
    for k in ("paper_ratio", "ink_contrast", "side_paper", "box_height", "glyph_height"):   # these refuse when low
        v = sorted(r[k] for r in cl if r.get(k) is not None)
        out["clean"][f"{k}_min"] = v[0] if v else None
        out["clean"][f"{k}_p1"] = v[len(v) // 100] if v else None
    for k in ("bright_ratio", "stray_ink", "side_bright", "faint_trace"):   # these refuse when high
        v = sorted(r[k] for r in cl if r.get(k) is not None)
        out["clean"][f"{k}_max"] = v[-1] if v else None
        out["clean"][f"{k}_p99"] = v[-1 - len(v) // 100] if v else None
    rows = [r for r in rows if r["shape"] != "clean"]
    for shape, pale, alpha in itertools.product(SHAPES, (False, True), ALPHAS):
        sel = [r for r in rows if r["shape"] == shape and r["alpha"] == alpha and (r["grey"] == 250) == pale]
        c = {k: sum(r["outcome"] == k for r in sel)
             for k in ("read_right", "read_wrong", "check_refused", "parser_refused")}
        c["check_refused_candidate_wrong"] = sum(r["outcome"] == "check_refused" and r["candidate_right"] is False
                                                 for r in sel)
        out[f"{shape}{' pale' if pale else ''} a={alpha}"] = {"values": len(sel), **c}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", type=int, default=12, help="cards to paint")
    ap.add_argument("--clean-cards", type=int, default=0, help="more cards scored unpainted only")
    ap.add_argument("--first-seed", type=int, default=4_000_000)
    ap.add_argument("--layout", choices=LAYOUTS, default="simple")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    rows = []
    painted = lambda: len({r["seed"] for r in rows if r["shape"] != "clean"})  # noqa: E731
    s = a.first_seed
    with mp.Pool(a.workers) as pool:
        while painted() < a.cards:
            rows += [r for rs in pool.map(work, [(x, True, a.layout) for x in range(s, s + a.workers)]) for r in rs]
            s += a.workers
        last_painted = s
        if a.clean_cards:
            rows += [r for rs in pool.map(work, [(x, False, a.layout) for x in range(s, s + a.clean_cards)], chunksize=4)
                     for r in rs]
            s += a.clean_cards
    seeds = [a.first_seed, s - 1]
    summary = summarise(rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"note": "SYNTHETIC cards (ADR-0003): smudges painted on purpose, see the docstring.",
                                 "layout": a.layout, "tau": TAU, "limit": OCCLUDED_RATIO, "contrast_limit": CONTRAST_RATIO, "cards_painted": painted(), "seeds": seeds,
                                 "painted_seeds_below": last_painted, "summary": summary, "rows": rows},
                                indent=1) + "\n")
    print(f"{'patch':<26}{'values':>7}{'right':>7}{'WRONG':>7}{'check':>7}{'parser':>7}")
    print("clean:", summary["clean"])
    for k, v in list(summary.items())[1:]:
        print(f"{k:<26}{v['values']:>7}{v['read_right']:>7}{v['read_wrong']:>7}{v['check_refused']:>7}"
              f"{v['parser_refused']:>7}")
    wrong = sum(r["outcome"] == "read_wrong" for r in rows)
    print(f"silent errors (committed with wrong digits): {wrong} of {sum(r['shape'] != 'clean' for r in rows)} painted")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
