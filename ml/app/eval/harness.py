"""Reader evaluation per ADR-0003: silent-error rate first, with Wilson 95% intervals.

    agrimate eval data/synth-test --reader rapidocr

A dataset is a directory with labels.jsonl (one card per line, the format the
synthetic generator writes; real-card labels use the same format) and the
images it points to. Real-card images never enter git: only labels, SHA-256s
and results do.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Optional

from vendor.chakra_edge_core.stats import silent_error_rate, wilson

from ..reader.engines import get_engine
from ..reader.preprocess import InvalidImage
from ..reader.reader import READER_VERSION, read_card
from ..soil.models import ExtractedValue, SoilReportExtraction
from ..soil.normalize import NUTRIENTS, canonical_unit, normalize_nutrient
from ..soil.service import build_plan

DOSE = ("nitrogen", "phosphorus", "potassium")
DISPLAY = ("ph", "ec", "organic_carbon")
PLAN_PROFILE = "tn-rice-kharif-noyyal"


def _unit_key(unit: Optional[str]) -> Optional[str]:
    if unit is None or unit.strip() in ("", "-", "—", "–"):
        return None
    return canonical_unit(unit) or unit.strip().lower().replace(" ", "")


def _truth_extraction(label: dict) -> SoilReportExtraction:
    fields = {}
    for f in DOSE + DISPLAY:
        t = label["fields"].get(f)
        if t is None:
            fields[f] = ExtractedValue(printed_label=None, value=None, unit=None, legible=True)
        else:
            fields[f] = ExtractedValue(printed_label=t["label"], value=t["value"] if t["legible"] else None,
                                       unit=t["unit"], legible=t["legible"])
    return SoilReportExtraction(is_soil_test_report=label["is_soil_test_report"], issuer=None, sample_date=None,
                                **fields)


def _correct(f: str, read: ExtractedValue, truth: dict) -> bool:
    # A value the card marks unreadable (smudge, stain) must be asked for, never read. Reading it is a
    # silent error even when the digits happen to match: the next smudge can hide one digit
    # (TEST_REPORT #17). Before this rule the eval scored such reads as correct and could not see them.
    if not truth.get("legible", True):
        return False
    if read.value is None or abs(float(read.value) - float(truth["value"])) > 1e-9:
        return False
    if f in NUTRIENTS:
        a = normalize_nutrient(f, read, confirmed=True)
        b = normalize_nutrient(f, ExtractedValue(printed_label=truth["label"], value=truth["value"],
                                                 unit=truth["unit"], legible=True), confirmed=True)
        if a.reason == b.reason == "not_tested":
            # The card prints 0 and the reader returned that 0: read right. It has no kg/ha to compare, because a
            # printed 0 is not a measurement and never reaches a plan (ADR-0004).
            return _unit_key(read.unit) == _unit_key(truth["unit"])
        return a.value is not None and b.value is not None and abs(a.value - b.value) < 0.05
    return _unit_key(read.unit) == _unit_key(truth["unit"])


def _plan(extraction: SoilReportExtraction):
    return build_plan(extraction=extraction, overrides={}, profile_id=PLAN_PROFILE, target_q_ha=None,
                      area=1.0, area_unit="acre")


def _bags(result) -> Optional[tuple]:
    if result.status != "plan" or result.plan is None:
        return None
    return tuple(sorted((p.product, p.bags) for p in result.plan.products))


def _git_sha() -> Optional[str]:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=3,
                              check=True).stdout.strip() or None
    except Exception:
        return None


def evaluate(dataset: Path, reader: str = "rapidocr", tau: Optional[float] = None,
             limit: Optional[int] = None, progress=None, keep_records: bool = False) -> dict:
    dataset = Path(dataset)
    labels = [json.loads(line) for line in (dataset / "labels.jsonl").read_text().splitlines() if line.strip()]
    if limit:
        labels = labels[:limit]
    engine = get_engine(reader)
    meta_path = dataset / "DATASET.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}

    counts = {g: {"present": 0, "returned": 0, "correct": 0, "silent": 0, "refused": 0, "needless": 0,
                  "illegible": 0, "illegible_read": 0}
              for g in ("dose", "display")}
    per_field = {f: {"present": 0, "returned": 0, "silent": 0, "refused": 0} for f in DOSE + DISPLAY}
    reasons: dict[str, int] = {}
    confusion: list[dict] = []
    plan = {"cards": 0, "with_plan": 0, "covered": 0, "silent": 0, "truth_plans": 0, "negatives_with_plan": 0,
            "negatives": 0, "negatives_flagged_as_report": 0}
    images_sha: dict[str, str] = {}
    ocr_ms: list[float] = []
    failures = 0
    records: list[dict] = []

    for i, lab in enumerate(labels):
        img_path = dataset / lab["image"]
        data = img_path.read_bytes()
        images_sha[lab["id"]] = hashlib.sha256(data).hexdigest()
        try:
            res = read_card(data, engine=engine, tau=tau)
            read_ex, notes = res.extraction, res.fields
            ocr_ms.append(res.timings_ms.get("ocr", 0.0))
            used_tau = res.tau
        except InvalidImage:
            failures += 1
            read_ex, notes, used_tau = None, {}, tau

        plan["cards"] += 1
        if not lab["is_soil_test_report"]:
            plan["negatives"] += 1
            if read_ex is not None and read_ex.is_soil_test_report:
                plan["negatives_flagged_as_report"] += 1

        for f in DOSE + DISPLAY:
            truth = lab["fields"].get(f)
            if truth is None:
                continue
            g = "dose" if f in DOSE else "display"
            c, pf = counts[g], per_field[f]
            c["present"] += 1
            pf["present"] += 1
            ev = getattr(read_ex, f) if read_ex is not None else None
            returned = ev is not None and ev.value is not None and ev.legible
            if not truth["legible"]:
                c["illegible"] += 1
                c["illegible_read"] += returned
            if keep_records:
                note = notes.get(f, {})
                cand = ev.value if returned else note.get("candidate")
                records.append({"id": lab["id"], "field": f, "returned": returned,
                                "reason": note.get("reason"), "confidence": note.get("confidence"),
                                "right": cand is not None and abs(float(cand) - float(truth["value"])) < 1e-9,
                                "legible_on_card": truth["legible"]})
            if returned:
                c["returned"] += 1
                pf["returned"] += 1
                if _correct(f, ev, truth):
                    c["correct"] += 1
                else:
                    c["silent"] += 1
                    pf["silent"] += 1
                    confusion.append({"id": lab["id"], "field": f, "printed": truth["value_text"],
                                      "printed_unit": truth["unit"], "printed_label": truth["label"],
                                      "legible_on_card": truth["legible"], "read": ev.value, "read_unit": ev.unit,
                                      "read_label": ev.printed_label})
            else:
                c["refused"] += 1
                pf["refused"] += 1
                note = notes.get(f, {})
                reason = note.get("reason") or ("absent" if note.get("state") == "absent" else "unread")
                reasons[reason] = reasons.get(reason, 0) + 1
                cand = note.get("candidate")
                if truth["legible"] and cand is not None and abs(float(cand) - float(truth["value"])) < 1e-9:
                    c["needless"] += 1

        truth_bags = _bags(_plan(_truth_extraction(lab))) if lab["is_soil_test_report"] else None
        if truth_bags is not None:
            plan["truth_plans"] += 1
        read_bags = _bags(_plan(read_ex)) if read_ex is not None else None
        if read_bags is not None:
            plan["with_plan"] += 1
            plan["covered"] += truth_bags is not None
            if read_bags != truth_bags:
                plan["silent"] += 1
                if not lab["is_soil_test_report"]:
                    plan["negatives_with_plan"] += 1
        if progress:
            progress(i + 1, len(labels))

    def group(c: dict) -> dict:
        return {
            "fields_present": c["present"],
            "silent_error_rate": silent_error_rate(c["silent"], c["present"]).to_dict(),
            "coverage": wilson(c["returned"], c["present"]).to_dict(),
            "exact_match_accuracy": wilson(c["correct"], c["returned"]).to_dict(),
            "needless_question_rate": wilson(c["needless"], c["refused"]).to_dict(),
            # Fields the card marks unreadable, and how many of them were read anyway (each is also a
            # silent error above). Must be 0.
            "unreadable_on_card": {"fields": c["illegible"], "read_anyway": c["illegible_read"]},
        }

    ms = sorted(ocr_ms)
    return {
        "reader": {"name": READER_VERSION, "engine": engine.name, "tau": used_tau if labels else tau,
                   "models": engine.describe()},
        "commit": _git_sha(),
        "date": dt.date.today().isoformat(),
        "dataset": {"path": dataset.name, "kind": meta.get("kind", "unknown"), "split": meta.get("split"),
                    "seed": meta.get("seed"), "generator": meta.get("generator"), "cards": len(labels),
                    "images_sha256": images_sha},
        "metrics": {
            "dose_fields": group(counts["dose"]),
            "display_fields": group(counts["display"]),
            "plan_level_silent_error": wilson(plan["silent"], plan["with_plan"]).to_dict(),
            # Plans made on cards that can have one. A plan where the truth has none (a negative, or a
            # card with a dose value smudged out) is a silent plan error above, not coverage.
            "plan_coverage": wilson(plan["covered"], plan["truth_plans"]).to_dict(),
            "negatives": {"cards": plan["negatives"], "flagged_as_report": plan["negatives_flagged_as_report"],
                          "got_a_plan": plan["negatives_with_plan"]},
            "unreadable_images": failures,
            "per_field": per_field,
            "refusal_reasons": dict(sorted(reasons.items())),
            "ocr_ms_median": ms[len(ms) // 2] if ms else None,
        },
        "silent_errors": confusion,
        **({"records": records} if keep_records else {}),
        "note": ("SYNTHETIC cards: CI regression only, not evidence of accuracy on real cards (ADR-0003)."
                 if meta.get("kind") == "synthetic" else None),
    }


def write_results(result: dict, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ds = result["dataset"]
    name = f"{result['date']}-{ds['kind']}-{ds.get('split') or ds['path']}-{result['reader']['engine']}.json"
    out = out_dir / name
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return out


def run_timed(dataset: Path, **kw) -> tuple[dict, float]:
    t0 = time.perf_counter()
    r = evaluate(dataset, **kw)
    return r, time.perf_counter() - t0


# Real studies deliberately have separate prediction and scoring entry points. Prediction
# reads only consent.jsonl; labels.jsonl and agronomist.jsonl belong to the custodian.
def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _consented(dataset: Path) -> tuple[list[dict], int]:
    rows = _jsonl(dataset / "consent.jsonl")
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate consent id")
    eligible = []
    for row in rows:
        if row.get("consent_given") != "yes" or "evaluation" not in row.get("allowed_uses", []):
            continue
        if not row.get("collector") or not row.get("date"):
            raise ValueError("consent requires collector and date")
        dt.date.fromisoformat(row["date"])
        digest = row["sha256"]
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("invalid image SHA-256")
        eligible.append(row)
    return eligible, len(rows) - len(eligible)


def predict_real(dataset: Path, images: Path, sealed: Path, seed: int = 42,
                 reader: str = "rapidocr", tau: Optional[float] = None) -> str:
    """Read consented images by hash, never open references, exclusively seal predictions.

    Return the artifact SHA-256 for the custodian to record before unblinding.
    The caller must give the reader account no access to the reference files.
    """
    import os
    import random

    rows, skipped = _consented(Path(dataset))
    random.Random(seed).shuffle(rows)
    engine = get_engine(reader)
    predictions = []
    for row in rows:
        # No original filenames or paths are accepted or passed to the reader.
        data = (Path(images) / row["sha256"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("image SHA-256 mismatch")
        try:
            res = read_card(data, engine=engine, tau=tau)
            fields = {f: getattr(res.extraction, f).model_dump() for f in DOSE + DISPLAY}
        except InvalidImage:
            fields = {f: {"printed_label": None, "value": None, "unit": None, "legible": False}
                      for f in DOSE + DISPLAY}
        predictions.append({"id": row["id"], "sha256": row["sha256"], "fields": fields})
    payload = {"version": 1, "seed": seed, "skipped_without_consent": skipped,
               "reader": {"version": READER_VERSION, "engine": engine.name, "tau": tau,
                          "models": engine.describe()}, "predictions": predictions}
    data = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
    # Refuse overwrite: results cannot accidentally be replaced after seeing references.
    fd = os.open(sealed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
    return hashlib.sha256(data).hexdigest()


def _real_rates(total: int, accepted: int, silent: int) -> dict:
    return {"coverage": wilson(accepted, total).to_dict(),
            "refusal_rate": wilson(total - accepted, total).to_dict(),
            "silent_error_rate": wilson(silent, accepted).to_dict()}


def score_real(dataset: Path, sealed: Path, seal_sha256: str) -> dict:
    """Custodian-only scoring; verify the digest recorded before unblinding."""
    data = Path(sealed).read_bytes()
    if hashlib.sha256(data).hexdigest() != seal_sha256:
        raise ValueError("prediction seal mismatch")
    artifact = json.loads(data)
    consent, skipped = _consented(Path(dataset))
    eligible = {r["id"]: r["sha256"] for r in consent}
    predictions = artifact["predictions"]
    if (len(predictions) != len(eligible) or {r["id"] for r in predictions} != set(eligible)
            or any(r["sha256"] != eligible[r["id"]] for r in predictions)
            or artifact["skipped_without_consent"] != skipped):
        raise ValueError("prediction cohort differs from consent manifest")
    references: dict[str, list[dict]] = {}
    for row in _jsonl(Path(dataset) / "agronomist.jsonl"):
        if row["id"] in eligible:
            refs = references.setdefault(row["id"], [])
            if not row.get("reviewer") or any(r["reviewer"] == row["reviewer"] for r in refs) or len(refs) == 2:
                raise ValueError("require one or two distinct reviewer pseudonyms per card")
            refs.append(row)
    per_field = {f: {"total": 0, "accepted": 0, "silent": 0, "confusion": [],
                     "paired": 0, "agreed": 0} for f in DOSE + DISPLAY}
    for prediction in predictions:
        refs = references.get(prediction["id"])
        if not refs:
            raise ValueError("missing agronomist reference")
        # First row is the predesignated primary, never selected based on predictions.
        for f, counts in per_field.items():
            truth = refs[0]["fields"].get(f)
            if len(refs) == 2:
                second = refs[1]["fields"].get(f)
                if truth is not None and second is not None:
                    counts["paired"] += 1
                    ev = ExtractedValue(printed_label=second["label"], value=second["value"],
                                        unit=second["unit"], legible=second["legible"])
                    counts["agreed"] += (truth == second or
                                          (second["legible"] and _correct(f, ev, truth)))
            # Missing reference fields remain in the denominator. Any accepted value
            # for an absent/unreadable field is a silent error.
            counts["total"] += 1
            ev = ExtractedValue(**prediction["fields"][f])
            accepted = ev.value is not None and ev.legible
            correct = accepted and truth is not None and _correct(f, ev, truth)
            counts["accepted"] += accepted
            counts["silent"] += accepted and not correct
            counts["confusion"].append({"id": prediction["id"], "reference": truth,
                                        "prediction": ev.model_dump(),
                                        "outcome": "correct" if correct else "silent" if accepted else "refused"})
    return {"cards": len(predictions), "skipped_without_consent": skipped,
            "seal_sha256": seal_sha256,
            "overall": _real_rates(sum(c["total"] for c in per_field.values()),
                                   sum(c["accepted"] for c in per_field.values()),
                                   sum(c["silent"] for c in per_field.values())),
            "per_field": {f: {**_real_rates(c["total"], c["accepted"], c["silent"]),
                              "confusion": c["confusion"],
                              "inter_rater_agreement": wilson(c["agreed"], c["paired"]).to_dict()}
                          for f, c in per_field.items()}}
