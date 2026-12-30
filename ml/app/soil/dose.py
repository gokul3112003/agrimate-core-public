"""Deterministic fertilizer dose engine: STCR equations, then bags of fertilizer.

No language model is involved here. Same inputs, same output, every time.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import NutrientDose, ProductLine
from .profiles import P2O5_FLOOR_FRACTION, StcrProfile

# Nutrient content of the three straight fertilizers sold everywhere in India.
UREA_N = 0.46
DAP_N, DAP_P2O5 = 0.18, 0.46
MOP_K2O = 0.60
BAG_KG = {"urea": 45.0, "dap": 50.0, "mop": 50.0}   # urea has been sold in 45 kg bags since 2018

HA_PER_UNIT = {"ha": 1.0, "acre": 0.404686, "cent": 0.00404686}


@dataclass
class DoseResult:
    doses: list[NutrientDose]
    # (warning key, params) pairs, rendered into the farmer's language later
    warnings: list[tuple[str, dict]] = field(default_factory=list)


def compute_doses(profile: StcrProfile, target_q_ha: float,
                  sn: float, sp: float, sk: float) -> DoseResult:
    """Apply the profile's equations. Soil values are canonical kg/ha (elemental P, K)."""
    result = DoseResult(doses=[])
    blanket_n, blanket_p, blanket_k = profile.blanket
    rows = (
        ("N", profile.n, sn, blanket_n, "nitrogen", profile.n_range),
        ("P2O5", profile.p, sp, blanket_p, "phosphorus", profile.p_range),
        ("K2O", profile.k, sk, blanket_k, "potassium", profile.k_range),
    )
    for nutrient, coeff, soil, blanket, soil_field, tested in rows:
        equation = coeff.a * target_q_ha - coeff.b * soil
        dose = max(equation, 0.0)
        floored = False
        if nutrient == "P2O5":
            floor = P2O5_FLOOR_FRACTION * blanket
            if dose < floor:
                dose, floored = floor, True
                result.warnings.append(("w_p_floor", {"floor": _fmt(floor)}))
        elif dose < 0.5 * blanket:
            result.warnings.append(("w_low_dose", {"nutrient": nutrient, "blanket": _fmt(blanket)}))
        if not tested.contains(soil):
            result.warnings.append(("w_outside_range", {"field": soil_field, "value": _fmt(soil),
                                                         "lo": _fmt(tested.lo), "hi": _fmt(tested.hi)}))
        result.doses.append(NutrientDose(nutrient=nutrient, kg_per_ha=round(dose, 1),
                                         equation_kg_per_ha=round(equation, 1), floored=floored))
    return result


def to_products(doses: list[NutrientDose], area_ha: float) -> tuple[list[tuple[str, float]], bool]:
    """Convert N/P2O5/K2O kg/ha into kg of DAP, urea and MOP for the field.

    P2O5 comes from DAP, which also carries N; urea makes up the rest of the N.
    Returns ([(product, kg)], dap_covers_all_n).
    """
    by = {d.nutrient: d.kg_per_ha for d in doses}
    dap = by["P2O5"] / DAP_P2O5
    n_from_dap = dap * DAP_N
    dap_covers_all_n = n_from_dap >= by["N"]
    urea = max(by["N"] - n_from_dap, 0.0) / UREA_N
    mop = by["K2O"] / MOP_K2O
    return [("dap", dap * area_ha), ("urea", urea * area_ha), ("mop", mop * area_ha)], dap_covers_all_n


def product_lines(products: list[tuple[str, float]], names: dict[str, str]) -> list[ProductLine]:
    return [ProductLine(product=p, name=names[p], kg=round(kg, 1),
                        bags=round(kg / BAG_KG[p], 1), bag_kg=BAG_KG[p])
            for p, kg in products]


def _fmt(x: float) -> str:
    return f"{x:g}" if float(x).is_integer() else f"{x:.1f}"
