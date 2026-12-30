"""/api/soil-score: the deterministic rating-class index (ADR-0013).

The paid-LLM "soil health score" that lived here is gone: it needed a key nobody had set, it
returned an unvalidated 0-100 opinion, and ADR-0007 already said it should not exist. Nothing in
this module calls a network service.
"""
from app.soil.rating import rate_soil_data


def calculate_soil_health(soil_data: dict, language: str = "en") -> dict:
    return rate_soil_data(soil_data, language)
