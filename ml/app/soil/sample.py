"""A fixed sample extraction for offline demos (AGRIMATE_DEMO_EXTRACTION=1).

Shaped like a Soil Health Card where the potassium value is smudged, so the demo
shows the reader asking for it before any plan is produced. Responses built from
it are always marked demo=true.
"""
from .models import ExtractedValue, SoilReportExtraction

SAMPLE_EXTRACTION = SoilReportExtraction(
    is_soil_test_report=True,
    issuer="Soil Health Card (sample)",
    sample_date="2026-11-12",
    ph=ExtractedValue(printed_label="pH", value=7.6, unit=None, legible=True),
    ec=ExtractedValue(printed_label="EC", value=0.42, unit="dS/m", legible=True),
    organic_carbon=ExtractedValue(printed_label="Organic Carbon (OC)", value=0.48, unit="%", legible=True),
    nitrogen=ExtractedValue(printed_label="Available Nitrogen (N)", value=212, unit="kg/ha", legible=True),
    phosphorus=ExtractedValue(printed_label="Available Phosphorus (P)", value=18.5, unit="kg/ha", legible=True),
    potassium=ExtractedValue(printed_label="Available Potassium (K)", value=None, unit="kg/ha", legible=False),
)
