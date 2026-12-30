"""Soil-test crop-response (STCR) fertilizer prescription equations.

Every number in this file is transcribed from:
    ICAR-IISS, "Four Decades of STCR Research - Crop Wise Recommendations",
    Tamil Nadu rice entries (TNAU Coimbatore centre and its sub-centres),
    printed pages 32-40.

Equation form (organic-manure terms dropped, i.e. no FYM or green manure applied):
    FN    = a * T - b * SN
    FP2O5 = a * T - b * SP
    FK2O  = a * T - b * SK
where
    T  = yield target in quintals per hectare (q/ha)
    SN = soil available N, kg/ha (alkaline KMnO4)
    SP = soil available P, kg/ha as elemental P (Olsen)
    SK = soil available K, kg/ha as elemental K (NH4OAc)
    F* = fertilizer nutrient to apply, kg/ha of N, P2O5 and K2O

The units were checked against the source's own ready-reckoner tables
(see tests/test_dose.py, which reproduces printed rows). Those tables never
drop P2O5 below 50% of the blanket recommendation, so the engine applies the
same floor. They show no floor for N or K2O inside the tested ranges.
"""
from __future__ import annotations

from dataclasses import dataclass

SOURCE = "ICAR-IISS, Four Decades of STCR Research – Crop Wise Recommendations (Tamil Nadu rice, TNAU)"
SOURCE_URL = "https://iiss.res.in/old/downloads/stcr%20Crop%20wise%20Recommendations.pdf"

P2O5_FLOOR_FRACTION = 0.5  # of the blanket P2O5 dose, as in the source ready reckoners

_WESTERN = ("Coimbatore", "Dindigul", "Erode", "Karur", "Madurai", "Namakkal", "Salem", "Theni",
            "Tiruchirappalli")
_KALATHUR = ("Madurai", "Nagapattinam", "Perambalur", "Thanjavur", "Thiruvarur", "Tiruchirappalli")


@dataclass(frozen=True)
class Coeff:
    a: float  # multiplier on the yield target T (q/ha)
    b: float  # multiplier on the soil test value (kg/ha)


@dataclass(frozen=True)
class Range:
    lo: float
    hi: float

    def contains(self, value: float) -> bool:
        return self.lo <= value <= self.hi


@dataclass(frozen=True)
class StcrProfile:
    id: str
    crop: str
    variety: str
    season: str                      # "kharif" or "rabi"
    soil: str
    districts: tuple[str, ...]
    target_q_ha: float               # yield target the equations were developed and tested for
    n: Coeff
    p: Coeff
    k: Coeff
    n_range: Range                   # soil test ranges covered by the experiment, kg/ha
    p_range: Range
    k_range: Range
    blanket: tuple[float, float, float]  # blanket N : P2O5 : K2O, kg/ha
    source_page: int                 # printed page number in the IISS compilation


_LIST = [
    StcrProfile("tn-rice-kharif-noyyal", "rice", "IR 50", "kharif",
                "Alluvial, Noyyal series (river alluvium, sandy loam)", ("Coimbatore",), 60,
                Coeff(4.39, 0.52), Coeff(2.22, 3.63), Coeff(2.44, 0.39),
                Range(180, 280), Range(16, 36), Range(180, 280), (128, 38, 38), 32),
    StcrProfile("tn-rice-rabi-noyyal", "rice", "IR 20", "rabi",
                "Alluvial, Noyyal series (red sandy loam)", ("Coimbatore",), 60,
                Coeff(4.63, 0.56), Coeff(1.98, 3.18), Coeff(2.57, 0.42),
                Range(180, 270), Range(16, 34), Range(180, 270), (150, 50, 50), 33),
    StcrProfile("tn-rice-kharif-irugur", "rice", "IR 50", "kharif",
                "Red, Irugur series (red sandy loam)", _WESTERN, 60,
                Coeff(5.19, 0.89), Coeff(2.27, 4.50), Coeff(3.11, 0.59),
                Range(150, 240), Range(8, 26), Range(150, 240), (128, 38, 38), 34),
    StcrProfile("tn-rice-rabi-irugur", "rice", "ASD 18", "rabi",
                "Red, Irugur series (red sandy loam)", _WESTERN, 60,
                Coeff(4.88, 0.68), Coeff(2.06, 2.91), Coeff(2.89, 0.47),
                Range(150, 240), Range(8, 26), Range(150, 240), (150, 50, 50), 35),
    StcrProfile("tn-rice-kharif-adanur", "rice", "CR 1009", "kharif",
                "Black alluvial, Adanur series (clay loam)",
                ("Cuddalore", "Karur", "Thanjavur", "Thiruvarur", "Nagapattinam"), 70,
                Coeff(2.80, 0.29), Coeff(1.35, 1.28), Coeff(2.50, 0.42),
                Range(180, 280), Range(16, 36), Range(180, 280), (150, 50, 50), 36),
    StcrProfile("tn-rice-kharif-kalathur", "rice", "ADT 31", "kharif",
                "Black alluvial, Kalathur series (clay loam)", _KALATHUR, 60,
                Coeff(5.29, 0.75), Coeff(1.65, 1.76), Coeff(2.73, 0.37),
                Range(180, 280), Range(16, 36), Range(180, 280), (120, 38, 38), 37),
    StcrProfile("tn-rice-rabi-kalathur", "rice", "ADT 31", "rabi",
                "Black alluvial, Kalathur series (clay loam)", _KALATHUR, 60,
                Coeff(5.34, 0.67), Coeff(1.90, 1.86), Coeff(2.81, 0.33),
                Range(180, 280), Range(16, 36), Range(180, 280), (150, 50, 50), 38),
    StcrProfile("tn-rice-kharif-manakkarai", "rice", "ASD 16", "kharif",
                "Red, Manakkarai series (sandy clay loam)", ("Tirunelveli",), 60,
                Coeff(4.25, 0.60), Coeff(2.71, 4.39), Coeff(3.83, 0.60),
                Range(180, 280), Range(12, 32), Range(180, 280), (120, 38, 38), 39),
    StcrProfile("tn-rice-rabi-manakkarai", "rice", "IR 20", "rabi",
                "Red, Manakkarai series (sandy clay loam)", ("Tirunelveli",), 60,
                Coeff(4.47, 0.58), Coeff(2.66, 3.68), Coeff(4.08, 0.65),
                Range(180, 280), Range(12, 32), Range(180, 280), (150, 50, 50), 40),
]

PROFILES: dict[str, StcrProfile] = {p.id: p for p in _LIST}


# Display-only fertility ratings from the national Soil Health Card chart
# (available N, P, K in kg/ha; P and K as elemental). State charts differ slightly,
# and the dose never depends on these bands - the STCR equations use the raw values.
RATING_CHART: dict[str, tuple[float, float]] = {
    "nitrogen": (280, 560),
    "phosphorus": (10, 25),
    "potassium": (108, 280),
}


def rate(field: str, value: float) -> str:
    low, high = RATING_CHART[field]
    if value < low:
        return "low"
    if value > high:
        return "high"
    return "medium"
