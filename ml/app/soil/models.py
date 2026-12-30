"""Data shapes for the soil-report-to-fertilizer-plan flow."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# What the vision model returns. Every field is required (nullable), which is
# what structured outputs needs; "not printed" and "unreadable" are explicit.
# ---------------------------------------------------------------------------


class ExtractedValue(BaseModel):
    printed_label: Optional[str] = Field(
        description="The parameter name exactly as printed, e.g. 'Available Phosphorus (P2O5)'. "
                    "Null if the parameter is not on the report.")
    value: Optional[float] = Field(
        allow_inf_nan=False,
        description="The number exactly as printed. Null if it is not printed or cannot be read with certainty.")
    unit: Optional[str] = Field(
        description="The unit exactly as printed next to the value or in the column header, e.g. "
                    "'kg/ha', 'ppm', '%', 'dS/m'. Null if no unit is printed.")
    legible: bool = Field(
        description="False when the parameter is printed but its value cannot be read with certainty.")


class SoilReportExtraction(BaseModel):
    is_soil_test_report: bool = Field(description="True only if the image is a soil test report or Soil Health Card.")
    issuer: Optional[str] = Field(description="Lab or scheme name as printed, e.g. 'Soil Health Card', 'KVK Coimbatore'.")
    sample_date: Optional[str] = Field(description="Sampling or report date as printed.")
    ph: ExtractedValue
    ec: ExtractedValue
    organic_carbon: ExtractedValue
    nitrogen: ExtractedValue
    phosphorus: ExtractedValue
    potassium: ExtractedValue


# ---------------------------------------------------------------------------
# Plan result
# ---------------------------------------------------------------------------

QuestionReason = Literal[
    "missing", "unreadable", "no_unit", "unknown_unit", "implausible", "not_tested", "no_basis",
    "not_a_report", "target_too_high", "bad_target", "unknown_profile",
]


class Question(BaseModel):
    field: str
    reason: QuestionReason
    message: str
    unit: Optional[Literal["kg/ha", "ppm", "kg/acre"]] = Field(
        None, description="Unit the answer box starts with: the unit printed on the card's row, or of the value "
                          "asked about. Null when the card does not settle it; the farmer must then choose.")
    basis: Optional[Literal["N", "P", "P2O5", "K", "K2O"]] = Field(
        None, description="What the answer counts: the element or the oxide, as the card's row prints it. Send it back as "
                          "the answer's label. Null when the card does not settle it; the farmer must then choose.")
    value: Optional[float] = Field(None, description="The number asked about, as printed or typed.")


class Conversion(BaseModel):
    field: str
    printed_value: float
    printed_unit: str
    kg_per_ha: float
    note: str


class SoilValues(BaseModel):
    """Canonical soil test values: kg/ha, P and K as elemental."""
    nitrogen: Optional[float] = None
    phosphorus: Optional[float] = None
    potassium: Optional[float] = None
    ph: Optional[float] = None
    organic_carbon: Optional[float] = None
    ec: Optional[float] = None


class NutrientDose(BaseModel):
    nutrient: Literal["N", "P2O5", "K2O"]
    kg_per_ha: float
    equation_kg_per_ha: float
    floored: bool = False


class ProductLine(BaseModel):
    product: Literal["urea", "dap", "mop"]
    name: str
    kg: float
    bags: float
    bag_kg: float


class Plan(BaseModel):
    profile_id: str
    target_q_ha: float
    area: float
    area_unit: str
    area_ha: float
    doses: list[NutrientDose]
    products: list[ProductLine]
    ratings: dict[str, str]
    summary: str
    lines: list[str]
    warnings: list[str]
    disclaimer: str
    source: str
    source_url: str
    source_page: int


class PlanResult(BaseModel):
    status: Literal["plan", "needs_input", "rejected"]
    questions: list[Question] = []
    plan: Optional[Plan] = None
    values: SoilValues
    conversions: list[Conversion] = []
    extraction: Optional[SoilReportExtraction] = None
    demo: bool = False
    audit: dict
    reader: Optional[dict] = None  # offline reader: what was read, what was refused and why
