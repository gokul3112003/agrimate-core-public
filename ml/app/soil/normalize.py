"""Turn printed soil test values into canonical kg/ha (elemental P and K).

Anything uncertain becomes a question for the farmer instead of a guess:
a missing or unreadable value, a missing or unknown unit, or a number outside
any plausible range (usually a misread decimal point or the wrong unit).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

from .models import Conversion, ExtractedValue

NUTRIENTS = ("nitrogen", "phosphorus", "potassium")

P2O5_TO_P = 0.4364        # P / P2O5 molar-mass ratio
K2O_TO_K = 0.8301         # K / K2O molar-mass ratio
PPM_TO_KG_HA = 2.24       # mg/kg over a 0-15 cm furrow slice (~2.24 million kg soil per ha)
KG_ACRE_TO_KG_HA = 2.471

# Plausibility bounds in canonical kg/ha. Wide on purpose: they catch misreads,
# not unusual soils. A farmer can confirm a value outside them.
PLAUSIBLE: dict[str, tuple[float, float]] = {
    "nitrogen": (30.0, 1500.0),
    "phosphorus": (0.5, 300.0),
    "potassium": (15.0, 2500.0),
}

# P₂O₅ is normally set with small lowered digits. OCR gives those back in many ways: "P₂O5", "P_2O{", "P2O_{5}",
# "P₂Os", "P,O5", and it often has a zero for the letter O ("P205"). With the digits made plain and the marks left out,
# these are the ones that can only be the oxide.
_PLAIN = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_MARKS = str.maketrans("", "", "_{}^$\\")
_OXIDE = {
    "phosphorus": re.compile(r"p\s*2\s*[o0]\s*[5s]|(?<![a-z])p\s*[2z]\s*o(?![a-z0-9])|(?<![a-z])p\s?[z,.;:]?\s?o\s?5"),
    "potassium": re.compile(r"k\s*2\s*[o0]|(?<![a-z])k[z,.;:]?o(?![a-z0-9])"),
}
# What is left of an oxide that OCR half lost ("P2", "PO", "P_", "(2Os)"), and the words that stand for both forms.
# "P1" is a soil test (Bray and Kurtz no. 1) and no formula.
_HALF_READ = {
    "phosphorus": re.compile(r"(?<![a-z])p(?=[02-9_{}^$\\]|[z,.;:]?[o0](?![a-z]))|\d\s?[o0]\s?[5s](?![a-z])"
                             r"|(?<![a-z0-9.])[o0][5s](?![a-z0-9])"),
    "potassium": re.compile(r"(?<![a-z])k(?=[\d_{}^$\\])|(?<![a-z0-9.])[2z]\s?o(?![a-z0-9])"),
}
_BOTH_FORMS = {"phosphorus": re.compile(r"phosphate|phosphoric"), "potassium": re.compile(r"potash")}
_ELEMENT = {
    "phosphorus": ("P", re.compile(r"phos|(?<![a-z])p1?(?![a-z0-9])")),
    "potassium": ("K", re.compile(r"potas|(?<![a-z])k(?![a-z0-9])")),
}


def printed_oxide(field: str, label: Optional[str], unit: Optional[str]) -> Optional[str]:
    """'P2O5' or 'K2O' when the label or the unit names the oxide, else None."""
    oxide = _OXIDE.get(field)
    if oxide is None or not oxide.search(f"{label or ''} {unit or ''}".lower().translate(_PLAIN).translate(_MARKS)):
        return None
    return "P2O5" if field == "phosphorus" else "K2O"


def printed_basis(field: str, label: Optional[str], unit: Optional[str]) -> Optional[str]:
    """What the number counts: 'N', 'P', 'P2O5', 'K' or 'K2O'. None when the card's words do not settle it.

    47 kg/ha of P2O5 is 20.5 kg/ha of P. Taking one for the other gives a plan that looks right and holds too little or
    too much fertilizer, so a half-read formula is asked about like an unreadable number."""
    if field == "nitrogen":
        return "N"
    oxide = printed_oxide(field, label, unit)
    if oxide:
        return oxide
    text = (label or "").lower().translate(_PLAIN)
    element, named = _ELEMENT[field]
    if _HALF_READ[field].search(text) or not named.search(_BOTH_FORMS[field].sub(" ", text)):
        return None
    return element


def canonical_unit(unit: str) -> Optional[str]:
    """Map the many ways labs print units onto 'kg/ha', 'ppm' or 'kg/acre'."""
    u = unit.strip().lower().translate(_PLAIN)
    for a, b in (("hectare", "ha"), ("⁻¹", "-1"), ("−", "-"), ("per ", "/"), (" ", ""), (".", "")):
        u = u.replace(a, b)
    # drop an oxide/element qualifier some labs put inside the unit: "kg p2o5/ha", "kg k/ha"
    u = re.sub(r"kg(p2o5|k2o|n|p|k)/", "kg/", u)
    u = re.sub(r"kg(p2o5|k2o|n|p|k)ha-1", "kgha-1", u)
    if u in {"kg/ha", "kgha-1", "kg/ha-1", "kgha"}:
        return "kg/ha"
    if u in {"ppm", "mg/kg", "mgkg-1", "µg/g", "μg/g", "ug/g"}:
        return "ppm"
    if u in {"kg/acre", "kg/ac", "kgacre-1"}:
        return "kg/acre"
    return None


@dataclass
class Normalized:
    value: Optional[float] = None
    reason: Optional[str] = None          # QuestionReason when the value can't be used
    params: Optional[dict] = None         # for the question message
    conversion: Optional[Conversion] = None


def normalize_nutrient(field: str, ev: Optional[ExtractedValue], confirmed: bool = False) -> Normalized:
    if ev is None:
        return Normalized(reason="missing")
    # "Not legible" wins over a number: a reader that is not certain has not read the value.
    if not ev.legible:
        return Normalized(reason="unreadable")
    if ev.value is None:
        return Normalized(reason="missing")
    # No card prints a negative amount, NaN or infinity, so confirming one does not make it usable.
    if not math.isfinite(ev.value) or ev.value < 0:
        return Normalized(reason="unreadable")
    # A printed 0 is a blank in the laboratory's form, not a measurement: every soil holds some N, P and K. In the
    # national Soil Health Card records 1 nitrogen value in 8 is exactly 0 (docs/evidence/REAL_CARD_SEARCH.md). It is
    # really on the card, so "yes, the card says 0" can't make it usable: taken as a soil value it asks for the most
    # fertiliser an equation can give.
    if ev.value == 0:
        return Normalized(reason="not_tested")
    if not ev.unit:
        return Normalized(reason="no_unit")
    unit = canonical_unit(ev.unit)
    if unit is None:
        return Normalized(reason="unknown_unit", params={"unit": ev.unit})

    value = float(ev.value)
    notes: list[str] = []
    if unit == "ppm":
        value *= PPM_TO_KG_HA
        notes.append(f"ppm × {PPM_TO_KG_HA}")
    elif unit == "kg/acre":
        value *= KG_ACRE_TO_KG_HA
        notes.append(f"kg/acre × {KG_ACRE_TO_KG_HA}")

    basis = printed_basis(field, ev.printed_label, ev.unit)
    if basis is None:
        return Normalized(reason="no_basis")
    if basis in ("P2O5", "K2O"):
        factor = P2O5_TO_P if basis == "P2O5" else K2O_TO_K
        value *= factor
        notes.append(("P2O5 → P" if basis == "P2O5" else "K2O → K") + f" × {factor}")

    value = round(value, 1)
    if value == 0:
        return Normalized(reason="not_tested")
    lo, hi = PLAUSIBLE[field]
    if not confirmed and not (lo <= value <= hi):
        return Normalized(reason="implausible", params={"value": f"{ev.value:g}", "unit": ev.unit})

    conversion = None
    if notes:
        conversion = Conversion(field=field, printed_value=float(ev.value), printed_unit=ev.unit,
                                kg_per_ha=value, note="; ".join(notes))
    return Normalized(value=value, conversion=conversion)


def simple_value(ev: Optional[ExtractedValue]) -> Optional[float]:
    """pH, EC and organic carbon are shown to the farmer but don't change the dose."""
    if ev is None or ev.value is None or not ev.legible:
        return None
    return float(ev.value)
