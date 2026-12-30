"""Rating-class index: a deterministic summary of the published low / medium / high classes.

This replaces the LLM "soil health score" that /api/soil-score used to ask a paid model for
(ADR-0007, ADR-0013). It is NOT a validated soil-health index. It does three things only:

  1. puts each printed value into the class a published Indian chart gives it;
  2. gives each class a fixed number of points (the same for every soil, every time);
  3. averages the points of the parameters that were supplied.

No weights were fitted, nothing was calibrated against yield, and nothing here computes a fertilizer
dose or a bag count. Doses come from the STCR equations in dose.py / profiles.py, behind
/api/soil-plan. The chart limits and their sources are listed in docs/adr/0013-keyless-endpoints.md.

Class points, on a 0-6 scale so the arithmetic stays in integers:

    N, P, K, organic carbon     low 0 / medium 3 / high 6
    pH                          acidic 0 / normal 6 / tending alkaline 3 / alkaline 0
    EC                          normal 6 / critical for germination 4 /
                                critical for sensitive crops 2 / injurious 0

score  = round-half-up(100 * sum(points) / (6 * parameters scored)), always an integer in 0..100.
status = "low" (0-33), "medium" (34-66) or "high" (67-100): thirds of the score range.

Properties (tests/test_rating.py): deterministic; bounded 0..100; non-decreasing in N, P, K and
organic carbon; non-increasing in EC. Because classes are steps, the score jumps at a class limit
(a potassium of 119 and of 121 differ by one class) and does not move inside a class.
"""
from __future__ import annotations

import math
from typing import Any, Optional

from .i18n import LANGS, t
from .models import ExtractedValue
from .normalize import NUTRIENTS, normalize_nutrient

METHOD = "rating-class-index/1"
SCALE_MAX = 6  # points per parameter, see module docstring

DISCLAIMER = (
    "Rating-class index: it counts how many of the supplied values fall in the low, medium or high "
    "class of published Indian soil-test rating charts. It is not a validated soil-health index, "
    "says nothing about yield, and is not a fertilizer recommendation. For fertilizer amounts use "
    "the Agrimate soil plan and confirm with your agriculture officer or KVK."
)

# (low_below, high_above) in the chart's own units. Low is value < low_below, high is value > high_above,
# medium is everything between (limits inclusive), as printed on the cards.
NUTRIENT_LIMITS: dict[str, tuple[float, float]] = {
    "nitrogen": (280.0, 560.0),        # kg/ha, alkaline KMnO4
    "phosphorus": (10.0, 25.0),        # kg/ha elemental P, Olsen
    "potassium": (120.0, 280.0),       # kg/ha elemental K, 1N NH4OAc
    "organic_carbon": (0.50, 0.75),    # %
}
NUTRIENT_POINTS = {"low": 0, "medium": 3, "high": 6}

PH_NORMAL = (6.0, 8.5)                 # TNAU: acidic < 6.0, normal 6.0-8.5
PH_TENDING_ALKALINE_MAX = 9.0          # TNAU: tending to become alkaline above 8.5 up to 9.0, alkaline above
PH_POINTS = {"acidic": 0, "normal": 6, "tending_alkaline": 3, "alkaline": 0}

EC_LIMITS = (1.0, 2.0, 4.0)            # dS/m (TNAU prints "milli mhos/cm", numerically the same)
EC_POINTS = {"normal": 6, "critical_for_germination": 4, "critical_for_sensitive_crops": 2, "injurious": 0}

# Sanity bounds that catch misreads and wrong units, like normalize.PLAUSIBLE. A farmer can confirm
# a value outside them with "confirmed": true. They are not agronomic claims.
PLAUSIBLE_OTHER: dict[str, tuple[float, float]] = {
    "ph": (3.0, 11.0),
    "ec": (0.0, 40.0),
    "organic_carbon": (0.01, 10.0),
}

SCORED_ORDER = ("nitrogen", "phosphorus", "potassium", "organic_carbon", "ph", "ec")
REQUIRED = NUTRIENTS  # N, P and K must be supplied; the rest are scored only if present

LABELS = {
    "nitrogen": "Available nitrogen (N)",
    "phosphorus": "Available phosphorus (P)",
    "potassium": "Available potassium (K)",
    "organic_carbon": "Organic carbon",
    "ph": "Soil pH",
    "ec": "Electrical conductivity (EC)",
}
UNITS = {"nitrogen": "kg/ha", "phosphorus": "kg/ha", "potassium": "kg/ha",
         "organic_carbon": "%", "ph": "", "ec": "dS/m"}

ALIASES = {
    "nitrogen": "nitrogen", "n": "nitrogen", "available_nitrogen": "nitrogen", "available_n": "nitrogen",
    "phosphorus": "phosphorus", "p": "phosphorus", "available_phosphorus": "phosphorus",
    "available_p": "phosphorus", "phosphorous": "phosphorus",
    "potassium": "potassium", "k": "potassium", "available_potassium": "potassium", "available_k": "potassium",
    "organic_carbon": "organic_carbon", "oc": "organic_carbon", "organiccarbon": "organic_carbon",
    "ph": "ph", "soil_ph": "ph",
    "ec": "ec", "electrical_conductivity": "ec",
}

SOURCES = [
    {"parameter": "nitrogen, phosphorus, potassium, organic carbon",
     "source": "Rajendiran, Dotaniya and Vassanda Coumar, Paradigm shift in soil fertility ratings for "
               "sustainable crop production and environmental quality, Indian Farming 70(03), Mar 2020, "
               "Table 2 (national Soil Health Card limits); same limits in ICAR-IISS, Harit Dhara 4(1), 2021",
     "url": "https://epubs.icar.org.in/index.php/IndFarm/article/download/105423/41277/273019"},
    {"parameter": "pH, EC",
     "source": "TNAU Agritech Portal, Rating Chart for Soil Test Data",
     "url": "https://agritech.tnau.ac.in/agriculture/agri_soil_soilratingchart.html"},
]


# --------------------------------------------------------------------------- classification


def classify_nutrient(field: str, value: float) -> str:
    low, high = NUTRIENT_LIMITS[field]
    if value < low:
        return "low"
    if value > high:
        return "high"
    return "medium"


def classify_ph(value: float) -> str:
    if value < PH_NORMAL[0]:
        return "acidic"
    if value <= PH_NORMAL[1]:
        return "normal"
    if value <= PH_TENDING_ALKALINE_MAX:
        return "tending_alkaline"
    return "alkaline"


def classify_ec(value: float) -> str:
    one, two, four = EC_LIMITS
    if value < one:
        return "normal"
    if value < two:
        return "critical_for_germination"
    if value <= four:
        return "critical_for_sensitive_crops"
    return "injurious"


def classify(field: str, value: float) -> tuple[str, int]:
    """(class name, points 0..6) for one parameter in its canonical unit."""
    if field == "ph":
        cls = classify_ph(value)
        return cls, PH_POINTS[cls]
    if field == "ec":
        cls = classify_ec(value)
        return cls, EC_POINTS[cls]
    cls = classify_nutrient(field, value)
    return cls, NUTRIENT_POINTS[cls]


def score_from_points(points: list[int]) -> int:
    """Integer 0..100: round-half-up of the mean of 0..6 points, rescaled."""
    n = len(points)
    if n == 0:
        raise ValueError("no parameters to score")
    return (100 * sum(points) + 3 * n) // (6 * n)


def status_for(score: int) -> str:
    if score <= 33:
        return "low"
    if score <= 66:
        return "medium"
    return "high"


def score_values(values: dict[str, float]) -> dict:
    """Pure scoring of canonical values (kg/ha, %, dS/m, pH units). Keys must be in SCORED_ORDER."""
    per_param = []
    for field in SCORED_ORDER:
        if field not in values:
            continue
        cls, pts = classify(field, float(values[field]))
        per_param.append({"field": field, "value": float(values[field]), "class": cls, "points": pts})
    score = score_from_points([p["points"] for p in per_param])
    return {"score": score, "status": status_for(score), "parameters": per_param}


# --------------------------------------------------------------------------- input handling


def _msg(lang: str, key: str, fallback: str, **params: Any) -> str:
    try:
        return t(lang, key, **params)
    except KeyError:  # i18n was reorganised: fall back to English rather than fail the request
        return fallback.format(**params)


def _question(lang: str, field: str, reason: str, params: Optional[dict] = None) -> dict:
    label = LABELS[field]
    if field in NUTRIENTS:
        label = _msg(lang, f"label_{field}", label)
    params = params or {}
    if reason == "missing":
        text = _msg(lang, "q_needed", "{label} is needed. Please type the value from your report.", label=label)
    elif reason == "unreadable":
        text = _msg(lang, "q_unreadable", "{label} can't be read clearly. Please type the value.", label=label)
    elif reason == "no_unit":
        text = _msg(lang, "q_no_unit", "{label} has no unit printed. Is it kg/ha or ppm?", label=label)
    elif reason == "unknown_unit":
        text = _msg(lang, "q_unknown_unit",
                    "{label} is in “{unit}”, which isn't recognised. Please type the value in kg/ha.",
                    label=label, unit=params.get("unit", ""))
    elif reason == "implausible":
        text = _msg(lang, "q_implausible",
                    "{label} = {value} {unit} looks unusual. Please check the report and confirm the value.",
                    label=label, value=params.get("value", ""), unit=params.get("unit", ""))
    elif reason == "not_tested":
        text = _msg(lang, "q_not_tested", "{label} is 0 on the report. A 0 usually means it was not tested.", label=label)
    elif reason == "not_a_number":
        text = f"{label} must be a number."
    else:
        text = f"{label} needs another look."
    return {"field": field, "reason": reason, "message": text}


def _entry(raw: Any) -> tuple[Any, Optional[str], bool]:
    """(value, unit, confirmed) from 212, "212", or {"value": 212, "unit": "kg/ha", "confirmed": true}."""
    if isinstance(raw, dict):
        return raw.get("value"), (str(raw["unit"]) if raw.get("unit") not in (None, "") else None), \
            bool(raw.get("confirmed", False))
    return raw, None, False


def _number(raw: Any) -> Optional[float]:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        try:
            value = float(raw.strip())
        except ValueError:
            return None
    else:
        return None
    return value if math.isfinite(value) else None


def _key(name: str) -> str:
    return str(name).strip().lower().replace(" ", "_").replace("-", "_")


_EC_UNITS = {"ds/m": 1.0, "ms/cm": 1.0, "mmho/cm": 1.0, "mmhos/cm": 1.0, "s/m": 10.0,
             "µs/cm": 0.001, "μs/cm": 0.001, "us/cm": 0.001}
_OC_UNITS = {"%": 1.0, "percent": 1.0, "g/kg": 0.1}


def _convert_simple(field: str, value: float, unit: Optional[str]) -> tuple[Optional[float], Optional[str]]:
    """pH has no unit; EC and organic carbon accept a few spellings. (value, reason) - reason set on failure."""
    if field == "ph":
        return value, None
    table = _EC_UNITS if field == "ec" else _OC_UNITS
    if unit is None:
        return value, None  # assume the chart's own unit (dS/m, %), as /api/soil-plan assumes kg/ha
    factor = table.get(unit.strip().lower().replace(" ", ""))
    if factor is None:
        return None, "unknown_unit"
    return value * factor, None


def rate_soil_data(soil_data: dict, lang: str = "en") -> dict:
    """Parse legacy-shaped `soil_data`, then either ask for what is missing or score.

    Never guesses: a missing, non-numeric, unitless-ambiguous or implausible N, P or K (and a bad
    optional value that was supplied) comes back as a question, with no score.
    """
    lang = lang if lang in LANGS else "en"

    # 1. Map the caller's keys onto canonical fields; refuse conflicting duplicates, list the rest.
    supplied: dict[str, Any] = {}
    ignored: list[str] = []
    conflicts: list[str] = []
    for name, raw in (soil_data or {}).items():
        field = ALIASES.get(_key(name))
        if field is None:
            ignored.append(str(name))
        elif field in supplied:
            conflicts.append(field)
        else:
            supplied[field] = raw
    questions: list[dict] = []
    for field in sorted(set(conflicts)):
        questions.append({"field": field, "reason": "conflicting_fields",
                          "message": f"{LABELS[field]} was given more than once. Send it once."})

    # 2. Canonical values; every problem becomes a question.
    values: dict[str, float] = {}
    conversions: list[dict] = []
    for field in SCORED_ORDER:
        if field not in supplied:
            if field in REQUIRED:
                questions.append(_question(lang, field, "missing"))
            continue
        raw_value, unit, confirmed = _entry(supplied[field])
        number = _number(raw_value)
        if raw_value is None:
            questions.append(_question(lang, field, "missing"))
            continue
        if number is None:
            questions.append(_question(lang, field, "not_a_number"))
            continue
        if field in NUTRIENTS:
            norm = normalize_nutrient(
                field, ExtractedValue(printed_label=field, value=number, unit=unit or "kg/ha", legible=True),
                confirmed=confirmed)
            if norm.reason:
                questions.append(_question(lang, field, norm.reason, norm.params))
                continue
            values[field] = float(norm.value)
            if norm.conversion:
                conversions.append(norm.conversion.model_dump())
            continue
        converted, reason = _convert_simple(field, number, unit)
        if reason:
            questions.append(_question(lang, field, reason, {"unit": unit}))
            continue
        if converted == 0 and field != "ec":  # EC does round to 0.00; a pH or organic carbon of 0 was not measured
            questions.append(_question(lang, field, "not_tested"))
            continue
        lo, hi = PLAUSIBLE_OTHER[field]
        if not confirmed and not (lo <= converted <= hi):
            questions.append(_question(lang, field, "implausible", {"value": f"{number:g}", "unit": unit or UNITS[field]}))
            continue
        values[field] = round(converted, 4)

    base = {"method": METHOD, "disclaimer": DISCLAIMER, "sources": SOURCES, "text_language": "en",
            "language_requested": lang, "ignored_fields": ignored, "conversions": conversions}
    if questions:
        return {**base, "status": "needs_input", "score": None, "questions": questions,
                "parameters": [], "deficiencies": [], "recommendations": [], "not_scored": []}

    # 3. Score and explain.
    result = score_values(values)
    parameters = []
    deficiencies: list[str] = []
    pointers: list[str] = []
    for p in result["parameters"]:
        field = p["field"]
        entry = {**p, "label": LABELS[field], "unit": UNITS[field], "class_score": round(100 * p["points"] / SCALE_MAX, 1)}
        if field in NUTRIENT_LIMITS:
            entry["low_below"], entry["high_above"] = NUTRIENT_LIMITS[field]
        parameters.append(entry)
        text = _explain(field, p["class"], p["value"])
        if text:
            deficiencies.append(text)
    nutrient_low = any(p["class"] == "low" and p["field"] in NUTRIENTS for p in result["parameters"])
    if nutrient_low:
        pointers.append("One or more of nitrogen, phosphorus and potassium is rated low. For the fertilizer "
                        "amount, use the Agrimate soil plan (/api/soil-plan) with your crop and season, and show "
                        "the plan to your agriculture officer or KVK before buying.")
    if any(p["class"] == "low" and p["field"] == "organic_carbon" for p in result["parameters"]):
        pointers.append("Organic carbon is rated low. Ask your agriculture officer or KVK what suits your field.")
    if any(p["field"] in ("ph", "ec") and p["points"] < SCALE_MAX for p in result["parameters"]):
        pointers.append("pH or salinity is outside the normal class. Ask your agriculture officer or KVK for a "
                        "field-specific recommendation before changing anything.")
    if not pointers:
        pointers.append("No parameter was rated low or outside the normal class. For the fertilizer amount for "
                        "your crop, use the Agrimate soil plan (/api/soil-plan).")
    return {**base, "status": result["status"], "score": result["score"], "questions": [],
            "parameters": parameters, "deficiencies": deficiencies, "recommendations": pointers,
            "not_scored": [f for f in SCORED_ORDER if f not in values]}


def _explain(field: str, cls: str, value: float) -> Optional[str]:
    """One plain sentence for each parameter that is not in its middle/normal class. No doses."""
    if field in NUTRIENT_LIMITS:
        low, _ = NUTRIENT_LIMITS[field]
        unit = UNITS[field]
        if cls == "low":
            return f"{LABELS[field]} is rated low ({value:g} {unit}; low is below {low:g} {unit})."
        return None
    if field == "ph" and cls != "normal":
        return {"acidic": f"Soil pH {value:g} is acidic (below 6.0).",
                "tending_alkaline": f"Soil pH {value:g} is tending towards alkaline (above 8.5).",
                "alkaline": f"Soil pH {value:g} is alkaline (above 9.0)."}[cls]
    if field == "ec" and cls != "normal":
        return {"critical_for_germination": f"EC {value:g} dS/m is critical for germination (1 to 2).",
                "critical_for_sensitive_crops": f"EC {value:g} dS/m is critical for sensitive crops (2 to 4).",
                "injurious": f"EC {value:g} dS/m is injurious to most crops (above 4)."}[cls]
    return None
