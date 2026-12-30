"""Report -> canonical values -> questions or plan.

The rule: a plan is produced only when every value the equations need is known
with certainty. Otherwise the farmer gets one plain question per gap.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Optional

from . import dose as D
from .i18n import LANGS, t
from .models import (ExtractedValue, Plan, PlanResult, Question, SoilReportExtraction,
                     SoilValues)
from .normalize import (NUTRIENTS, Normalized, canonical_unit, normalize_nutrient, printed_basis,
                        printed_oxide, simple_value)
from .profiles import PROFILES, SOURCE, SOURCE_URL, rate

ENGINE_VERSION = "soil-plan/0.5"


def _question(lang: str, field: str, reason: str, params: Optional[dict] = None,
              typed_only: bool = False, basis: Optional[str] = "", unit: Optional[str] = None,
              value: Optional[float] = None) -> Question:
    # "Phosphorus (P)", "(P₂O₅)", or "(P / P₂O₅)" when the card does not settle which of the two it prints.
    label = t(lang, f"label_{field}" + ("_open" if basis is None else "_oxide" if basis in ("P2O5", "K2O") else ""))
    # With no report uploaded, "not on the report" makes no sense: just ask for the value.
    key = "q_needed" if (reason == "missing" and typed_only) else f"q_{reason}"
    return Question(field=field, reason=reason, message=t(lang, key, label=label, **(params or {})),
                    unit=canonical_unit(unit) if unit else None, basis=basis or None, value=value)


def _has_number(typed: Optional[dict]) -> bool:
    return typed is not None and typed.get("value") is not None


def build_plan(*, extraction: Optional[SoilReportExtraction], overrides: dict[str, dict],
               profile_id: str, target_q_ha: Optional[float], area: float, area_unit: str,
               lang: str = "en", demo: bool = False) -> PlanResult:
    lang = lang if lang in LANGS else "en"
    questions: list[Question] = []
    conversions = []
    values = SoilValues()

    # 1. Not a soil report at all, and the farmer hasn't typed the values in.
    typed_all = all(_has_number(overrides.get(f)) for f in NUTRIENTS)
    if extraction is not None and not extraction.is_soil_test_report and not typed_all:
        return PlanResult(status="rejected", questions=[_question(lang, "report", "not_a_report")],
                          values=values, extraction=extraction, demo=demo,
                          audit=_audit(profile_id, target_q_ha, values, extraction, overrides))

    # 2. Soil values: typed values win over what was read from the report.
    #    Labs print P and K either as the element or as the oxide (P2O5, K2O). A number the farmer copies
    #    from the card is in the card's own basis, so an answer that names no basis takes the card's, and
    #    the question names that basis. An answer with a label of its own ("P", "K2O") is taken at its word.
    #    The unit works the same way: kg/ha, ppm and kg/acre differ by up to 2.47 times, so an answer that names
    #    no unit takes the unit of the card's row, and is asked again when that row settles none. Only without
    #    a card does a bare number mean kg/ha. An empty box of the typed form ({"value": None, "label": "P2O5"})
    #    is not a value; it only says how the card prints the row.
    for f in NUTRIENTS:
        typed = overrides.get(f)
        card = getattr(extraction, f) if extraction is not None and extraction.is_soil_test_report else None
        # Without a card a bare number is the element, as in the form's own labels. With one, only the row says which.
        basis = printed_basis(f, card.printed_label if card else f, card.unit if card else None)
        unit = "kg/ha" if card is None else card.unit if canonical_unit(card.unit or "") else None
        label = typed.get("label") if typed else None
        no_amount = False
        ev = None
        if _has_number(typed):
            number, unit = typed["value"], typed.get("unit") or unit
            basis = printed_basis(f, str(label), unit) if label else printed_oxide(f, None, unit) or basis
            no_amount = not math.isfinite(number) or number < 0
            if no_amount:
                norm = Normalized(reason="missing")
            else:
                ev = ExtractedValue(printed_label=basis, value=number, unit=unit, legible=True)
                norm = normalize_nutrient(f, ev, confirmed=typed.get("confirmed") is True)
        else:
            if label and card is None:   # an empty box of the typed form; with a card, its own row decides
                basis = printed_basis(f, str(label), None)
            ev = getattr(extraction, f) if extraction else None
            norm = normalize_nutrient(f, ev)
        if norm.reason:
            questions.append(_question(lang, f, norm.reason, norm.params, basis=basis, unit=unit,
                                       typed_only=extraction is None or no_amount,
                                       value=ev.value if ev and norm.reason in ("implausible", "no_unit", "no_basis") else None))
        else:
            setattr(values, f, norm.value)
            if norm.conversion:
                conversions.append(norm.conversion)
    if extraction is not None:
        values.ph = simple_value(extraction.ph)
        values.ec = simple_value(extraction.ec)
        values.organic_carbon = simple_value(extraction.organic_carbon)

    # 3. Profile and yield target.
    profile = PROFILES.get(profile_id)
    target = None
    if profile is None:
        questions.append(_question(lang, "profile", "unknown_profile"))
    else:
        target = profile.target_q_ha if target_q_ha is None else float(target_q_ha)
        if not math.isfinite(target) or target <= 0:
            questions.append(_question(lang, "target", "bad_target"))
        elif target > profile.target_q_ha:
            questions.append(_question(lang, "target", "target_too_high", {"max": f"{profile.target_q_ha:g}"}))

    if questions:
        return PlanResult(status="needs_input", questions=questions, values=values,
                          conversions=conversions, extraction=extraction, demo=demo,
                          audit=_audit(profile_id, target, values, extraction, overrides))

    # 4. Everything is known: compute.
    area_ha = area * D.HA_PER_UNIT[area_unit]
    result = D.compute_doses(profile, target, values.nitrogen, values.phosphorus, values.potassium)
    products, dap_covers_n = D.to_products(result.doses, area_ha)
    names = {p: t(lang, f"product_{p}") for p in ("urea", "dap", "mop")}
    lines_ = D.product_lines(products, names)

    warnings = [t(lang, key, **({**params, "label": t(lang, f"label_{params['field']}")}
                                if "field" in params else params))
                for key, params in result.warnings]
    if dap_covers_n:
        warnings.append(t(lang, "w_dap_covers_n"))

    plan = Plan(
        profile_id=profile.id, target_q_ha=target, area=area, area_unit=area_unit, area_ha=round(area_ha, 4),
        doses=result.doses, products=lines_,
        ratings={f: t(lang, f"rating_{rate(f, getattr(values, f))}") for f in NUTRIENTS},
        summary=t(lang, "summary", area=f"{area:g}", area_unit=t(lang, f"unit_{area_unit}"),
                  crop=t(lang, f"crop_{profile.crop}"), season=t(lang, f"season_{profile.season}"),
                  target=f"{target:g}"),
        lines=[t(lang, "line_one" if p.bags == 1 else "line", name=p.name, kg=f"{p.kg:g}", bags=f"{p.bags:g}", bag_kg=f"{p.bag_kg:g}")
               for p in lines_],
        warnings=warnings, disclaimer=t(lang, "disclaimer"),
        source=SOURCE, source_url=SOURCE_URL, source_page=profile.source_page,
    )
    return PlanResult(status="plan", plan=plan, values=values, conversions=conversions,
                      extraction=extraction, demo=demo,
                      audit=_audit(profile_id, target, values, extraction, overrides))


def _audit(profile_id, target, values: SoilValues, extraction, overrides) -> dict:
    """Enough to reproduce the decision later without storing the farmer's photo."""
    payload = json.dumps({"extraction": extraction.model_dump() if extraction else None,
                          "overrides": overrides}, sort_keys=True, default=str)
    return {
        "engine": ENGINE_VERSION,
        "computed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "profile_id": profile_id,
        "target_q_ha": target,
        "inputs_sha256": hashlib.sha256(payload.encode()).hexdigest(),
        "values_kg_ha": values.model_dump(),
        "typed_fields": sorted(f for f in overrides if _has_number(overrides[f])),
    }
