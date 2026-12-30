"""The engine must reproduce the printed ready-reckoner rows of the source tables.

Each row: (SN, SP, SK, N, P2O5, K2O) in kg/ha, every row printed on that page of
ICAR-IISS "Four Decades of STCR Research", Tamil Nadu rice, at the profile's
tested yield target. The source rounds to whole numbers, so allow +/- 1 kg/ha.
"""
import dataclasses

import pytest

from app.soil import dose as D
from app.soil.models import NutrientDose
from app.soil.profiles import PROFILES, RATING_CHART, Coeff, Range, StcrProfile, rate

READY_RECKONER = {
    "tn-rice-kharif-noyyal": [  # printed page 32, 60 q/ha
        (180, 16, 180, 170, 75, 76), (190, 18, 190, 165, 68, 72), (200, 20, 200, 159, 61, 68),
        (210, 22, 210, 154, 53, 64), (220, 24, 220, 149, 46, 60), (230, 26, 230, 143, 39, 56),
        (240, 28, 240, 138, 32, 52), (250, 30, 250, 133, 24, 49), (260, 32, 260, 128, 19, 45),
        (270, 34, 270, 123, 19, 41), (280, 36, 280, 118, 19, 37),
    ],
    "tn-rice-rabi-noyyal": [  # printed page 33, 60 q/ha
        (180, 16, 180, 177, 68, 78), (190, 18, 190, 172, 62, 74), (200, 20, 200, 166, 55, 70),
        (210, 22, 210, 160, 49, 66), (220, 24, 220, 155, 43, 62), (230, 26, 230, 149, 36, 57),
        (240, 28, 240, 144, 30, 53), (250, 30, 250, 138, 25, 49), (260, 32, 260, 132, 25, 45),
        (270, 34, 270, 127, 25, 41),
    ],
    "tn-rice-kharif-irugur": [  # printed page 34, 60 q/ha
        (150, 8, 150, 178, 100, 98), (160, 10, 160, 169, 91, 93), (170, 12, 170, 160, 82, 87),
        (180, 14, 180, 151, 73, 81), (190, 16, 190, 142, 64, 75), (200, 18, 200, 133, 55, 69),
        (210, 20, 210, 124, 46, 63), (220, 22, 220, 115, 37, 57), (230, 24, 230, 106, 28, 51),
        (240, 26, 240, 97, 19, 45),
    ],
    "tn-rice-rabi-irugur": [  # printed page 35, 60 q/ha
        (150, 8, 150, 191, 100, 103), (160, 10, 160, 184, 94, 98), (170, 12, 170, 177, 89, 94),
        (180, 14, 180, 171, 83, 89), (190, 16, 190, 164, 77, 84), (200, 18, 200, 157, 71, 79),
        (210, 20, 210, 150, 65, 75), (220, 22, 220, 143, 56, 70), (230, 24, 230, 137, 54, 65),
        (240, 26, 240, 130, 48, 61),
    ],
    "tn-rice-kharif-adanur": [  # printed page 36, 70 q/ha
        (180, 16, 180, 144, 74, 99), (190, 18, 190, 141, 72, 95), (200, 20, 200, 138, 69, 91),
        (210, 22, 210, 135, 66, 87), (220, 24, 220, 132, 64, 83), (230, 26, 230, 129, 61, 78),
        (240, 28, 240, 126, 59, 74), (250, 30, 250, 123, 56, 70), (260, 32, 260, 121, 54, 66),
        (270, 34, 270, 118, 51, 62), (280, 36, 280, 115, 48, 57),
    ],
    "tn-rice-kharif-kalathur": [  # printed page 37, 60 q/ha
        (180, 16, 180, 182, 71, 97), (190, 18, 190, 174, 67, 93), (200, 20, 200, 167, 64, 90),
        (210, 22, 210, 159, 60, 86), (220, 24, 220, 152, 57, 82), (230, 26, 230, 144, 53, 79),
        (240, 28, 240, 137, 50, 75), (250, 30, 250, 129, 46, 71), (260, 32, 260, 122, 43, 68),
        (270, 34, 270, 114, 39, 64), (280, 36, 280, 107, 36, 60),
    ],
    "tn-rice-rabi-kalathur": [  # printed page 38, 60 q/ha
        (180, 16, 180, 199, 84, 110), (190, 18, 190, 193, 81, 106), (200, 20, 200, 186, 77, 103),
        (210, 22, 210, 179, 73, 100), (220, 24, 220, 173, 69, 96), (230, 26, 230, 166, 66, 93),
        (240, 28, 240, 159, 62, 90), (250, 30, 250, 152, 58, 86), (260, 32, 260, 146, 55, 83),
        (270, 34, 270, 139, 51, 80), (280, 36, 280, 132, 47, 77),
    ],
    "tn-rice-kharif-manakkarai": [  # printed page 39, 60 q/ha
        (180, 12, 180, 147, 110, 122), (190, 14, 190, 141, 102, 116), (200, 16, 200, 135, 93, 110),
        (210, 18, 210, 129, 84, 104), (220, 20, 220, 123, 75, 98), (230, 22, 230, 117, 66, 92),
        (240, 24, 240, 111, 58, 86), (250, 26, 250, 105, 49, 80), (260, 28, 260, 99, 40, 74),
        (270, 30, 270, 93, 31, 68), (280, 32, 280, 87, 23, 62),
    ],
    "tn-rice-rabi-manakkarai": [  # printed page 40, 60 q/ha
        (180, 12, 180, 164, 115, 128), (190, 14, 190, 158, 108, 121), (200, 16, 200, 152, 101, 115),
        (210, 18, 210, 146, 93, 108), (220, 20, 220, 140, 86, 102), (230, 22, 230, 135, 79, 95),
        (240, 24, 240, 129, 71, 89), (250, 26, 250, 123, 64, 82), (260, 28, 260, 117, 57, 76),
        (270, 30, 270, 111, 50, 69), (280, 32, 280, 106, 42, 63),
    ],
}

# One printed cell does not follow the equation printed above it: 2.06 x 60 - 2.91 x 22 = 59.6, printed 56.
# The nine other rows of that table do (24 gives 54, 20 gives 65), so it is a misprint and the equation stands.
MISPRINTS = {("tn-rice-rabi-irugur", 22, "P2O5"): 56}

READY_RECKONER_ROWS = [(pid, *row) for pid, rows in READY_RECKONER.items() for row in rows]


def test_every_profile_is_checked_against_its_own_table():
    assert set(READY_RECKONER) == set(PROFILES)
    assert all(len(rows) >= 10 for rows in READY_RECKONER.values())


@pytest.mark.parametrize("profile_id,sn,sp,sk,n,p2o5,k2o", READY_RECKONER_ROWS)
def test_reproduces_source_ready_reckoner(profile_id, sn, sp, sk, n, p2o5, k2o):
    profile = PROFILES[profile_id]
    result = D.compute_doses(profile, profile.target_q_ha, sn, sp, sk)
    printed = {"N": n, "P2O5": p2o5, "K2O": k2o}
    for d in result.doses:
        if MISPRINTS.get((profile_id, sp, d.nutrient)) == printed[d.nutrient]:
            assert d.kg_per_ha == 59.6
            continue
        assert abs(d.kg_per_ha - printed[d.nutrient]) <= 1.0, (
            f"{profile_id} {sn}/{sp}/{sk} {d.nutrient}: got {d.kg_per_ha}, source prints {printed[d.nutrient]}")


def test_phosphorus_floor_is_flagged():
    p = PROFILES["tn-rice-kharif-noyyal"]
    result = D.compute_doses(p, 60, 280, 36, 280)
    p2o5 = result.doses[1]
    assert p2o5.floored and p2o5.kg_per_ha == 19.0 and p2o5.equation_kg_per_ha < 19.0
    assert ("w_p_floor", {"floor": "19"}) in result.warnings


def test_negative_equation_gives_zero_and_warns():
    p = PROFILES["tn-rice-kharif-adanur"]
    result = D.compute_doses(p, 70, 900, 20, 200)      # very N-rich soil
    n = result.doses[0]
    assert n.kg_per_ha == 0.0 and n.equation_kg_per_ha < 0
    keys = [k for k, _ in result.warnings]
    assert "w_low_dose" in keys and "w_outside_range" in keys


def test_outside_tested_range_warns_but_still_computes():
    p = PROFILES["tn-rice-kharif-noyyal"]
    result = D.compute_doses(p, 60, 300, 20, 200)
    assert ("w_outside_range", {"field": "nitrogen", "value": "300", "lo": "180", "hi": "280"}) in result.warnings


def test_products_from_doses_one_hectare():
    p = PROFILES["tn-rice-kharif-noyyal"]
    doses = D.compute_doses(p, 60, 180, 16, 180).doses       # ~170 : 75 : 76
    products, dap_covers_n = D.to_products(doses, 1.0)
    kg = dict(products)
    n, p2o5, k2o = (d.kg_per_ha for d in doses)
    assert kg["dap"] == pytest.approx(p2o5 / 0.46)
    assert kg["urea"] == pytest.approx((n - kg["dap"] * 0.18) / 0.46)
    assert kg["mop"] == pytest.approx(k2o / 0.60)
    assert not dap_covers_n
    lines = D.product_lines(products, {"dap": "DAP", "urea": "Urea", "mop": "MOP"})
    assert [l.bag_kg for l in lines] == [50.0, 45.0, 50.0]
    assert lines[1].bags == round(kg["urea"] / 45, 1)


def test_products_scale_with_area():
    p = PROFILES["tn-rice-kharif-noyyal"]
    doses = D.compute_doses(p, 60, 200, 20, 200).doses
    one_ha = dict(D.to_products(doses, 1.0)[0])
    one_acre = dict(D.to_products(doses, D.HA_PER_UNIT["acre"])[0])
    for product in one_ha:
        assert one_acre[product] == pytest.approx(one_ha[product] * 0.404686)


def test_dap_covering_all_nitrogen_means_no_urea():
    p = PROFILES["tn-rice-kharif-adanur"]
    doses = D.compute_doses(p, 70, 650, 16, 180).doses       # N need near zero, P high
    products, dap_covers_n = D.to_products(doses, 1.0)
    assert dap_covers_n and dict(products)["urea"] == 0.0


def test_all_profiles_are_internally_consistent():
    for p in PROFILES.values():
        assert p.crop == "rice" and p.season in {"kharif", "rabi"}
        assert p.n_range.lo < p.n_range.hi and p.p_range.lo < p.p_range.hi and p.k_range.lo < p.k_range.hi
        assert all(c.a > 0 and c.b > 0 for c in (p.n, p.p, p.k))
        # At the middle of the tested soil range and the tested target, doses are positive.
        mid = lambda r: (r.lo + r.hi) / 2
        res = D.compute_doses(p, p.target_q_ha, mid(p.n_range), mid(p.p_range), mid(p.k_range))
        assert all(d.kg_per_ha > 0 for d in res.doses), p.id


# ---------------------------------------------------------------- the source pages, digit by digit
# The rows above allow 1 kg/ha, because the source prints whole numbers. That is too coarse for a typing mistake:
# with 4.38 for 4.39, or 279 for 280, they still pass. This is what the nine pages print above and below those rows,
# taken from the text layer of the PDF on 25 Dec 2026 and not from profiles.py. Printed page: series, texture,
# variety, season, yield target, (T, soil value) for N, P2O5 and K2O, tested soil N, P and K, blanket dose, districts.

WESTERN = "Coimbatore, Dindigul, Erode, Karur, Madurai, Namakkal, Salem, Theni, Tiruchirappalli"
DELTA = "Madurai, Nagapattinam, Perambalur, Thanjavur, Thiruvarur, Tiruchirappalli"
PRINTED = {
    32: ("Noyyal", "Sandy loam", "IR 50", "Kharif", 60, (4.39, 0.52), (2.22, 3.63), (2.44, 0.39),
         (180, 280), (16, 36), (180, 280), (128, 38, 38), "Coimbatore"),
    33: ("Noyyal", "Sandy loam", "IR 20", "Rabi", 60, (4.63, 0.56), (1.98, 3.18), (2.57, 0.42),
         (180, 270), (16, 34), (180, 270), (150, 50, 50), "Coimbatore"),
    34: ("Irugur", "Sandy loam", "IR 50", "Kharif", 60, (5.19, 0.89), (2.27, 4.50), (3.11, 0.59),
         (150, 240), (8, 26), (150, 240), (128, 38, 38), WESTERN),
    35: ("Irugur", "Sandy loam", "ASD 18", "Rabi", 60, (4.88, 0.68), (2.06, 2.91), (2.89, 0.47),
         (150, 240), (8, 26), (150, 240), (150, 50, 50), WESTERN),
    36: ("Adanur", "Clay loam", "CR 1009", "Kharif", 70, (2.80, 0.29), (1.35, 1.28), (2.50, 0.42),
         (180, 280), (16, 36), (180, 280), (150, 50, 50), "Cuddalore, Karur, Thanjavur, Thiruvarur, Nagapattinam"),
    37: ("Kalathur", "Clay loam", "ADT 31", "Kharif", 60, (5.29, 0.75), (1.65, 1.76), (2.73, 0.37),
         (180, 280), (16, 36), (180, 280), (120, 38, 38), DELTA),
    38: ("Kalathur", "Clay loam", "ADT 31", "Rabi", 60, (5.34, 0.67), (1.90, 1.86), (2.81, 0.33),
         (180, 280), (16, 36), (180, 280), (150, 50, 50), DELTA),
    39: ("Manakkarai", "Sandy clay loam", "ASD 16", "Kharif", 60, (4.25, 0.60), (2.71, 4.39), (3.83, 0.60),
         (180, 280), (12, 32), (180, 280), (120, 38, 38), "Tirunelveli"),
    40: ("Manakkarai", "Sandy clay loam", "IR 20", "Rabi", 60, (4.47, 0.58), (2.66, 3.68), (4.08, 0.65),
         (180, 280), (12, 32), (180, 280), (150, 50, 50), "Tirunelveli"),
}


@pytest.mark.parametrize("profile", PROFILES.values(), ids=list(PROFILES))
def test_every_number_and_name_of_a_profile_is_the_printed_one(profile):
    pair = dataclasses.astuple
    series, texture, *rest = PRINTED[profile.source_page]
    assert [profile.variety, profile.season, profile.target_q_ha, pair(profile.n), pair(profile.p), pair(profile.k),
            pair(profile.n_range), pair(profile.p_range), pair(profile.k_range), profile.blanket,
            ", ".join(profile.districts)] == [rest[0], rest[1].lower(), *rest[2:]]
    # The farmer picks a profile by its soil and season: a wrong name there is a wrong dose.
    assert f"{series} series" in profile.soil and texture.lower() in profile.soil
    assert profile.id == f"tn-rice-{profile.season}-{series.lower()}"


def test_every_printed_page_has_its_profile():
    assert sorted(p.source_page for p in PROFILES.values()) == sorted(PRINTED)


def test_a_profile_cannot_be_changed_while_the_service_runs():
    p = PROFILES["tn-rice-kharif-noyyal"]
    for part, name in ((p, "target_q_ha"), (p.n, "a"), (p.n_range, "lo")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(part, name, 1)


# ---------------------------------------------------------------- limits, on the line and one step beside it
# A made-up soil whose N, P2O5 and K2O need is simply the yield target, so that each limit can be hit exactly.

LEVEL = StcrProfile("test", "rice", "none", "rabi", "none", (), 100, Coeff(1, 0), Coeff(1, 0), Coeff(1, 0),
                    Range(180, 280), Range(16, 36), Range(150, 240), (120, 50, 60), 0)
INSIDE = dict(sn=200, sp=20, sk=200)


def warned(result, key):
    return [params for k, params in result.warnings if k == key]


@pytest.mark.parametrize("target,below", [(60, []), (59.9, [("N", "120")]), (30, [("N", "120")]),
                                          (29.9, [("N", "120"), ("K2O", "60")])])
def test_less_than_half_the_blanket_dose_is_a_warning_and_half_is_not(target, below):
    result = D.compute_doses(LEVEL, target, **INSIDE)
    assert [(w["nutrient"], w["blanket"]) for w in warned(result, "w_low_dose")] == below


@pytest.mark.parametrize("target,dose,floored", [(25.1, 25.1, False), (25, 25.0, False), (24.9, 25.0, True)])
def test_phosphorus_is_lifted_to_half_the_blanket_dose_and_only_from_below(target, dose, floored):
    result = D.compute_doses(LEVEL, target, **INSIDE)
    n, p, k = result.doses
    assert (p.kg_per_ha, p.equation_kg_per_ha, p.floored) == (dose, target, floored)
    assert warned(result, "w_p_floor") == ([{"floor": "25"}] if floored else [])
    assert not n.floored and not k.floored      # the source's tables have no floor for N and K2O


@pytest.mark.parametrize("arg,name,lo,hi", [("sn", "nitrogen", 180, 280), ("sp", "phosphorus", 16, 36),
                                            ("sk", "potassium", 150, 240)])
def test_a_soil_value_outside_the_tested_range_is_named_with_the_range(arg, name, lo, hi):
    for soil, outside in ((lo, False), (hi, False), (lo - 0.1, True), (hi + 0.1, True)):
        found = warned(D.compute_doses(LEVEL, 100, **{**INSIDE, arg: soil}), "w_outside_range")
        assert found == ([{"field": name, "value": f"{soil:.1f}", "lo": str(lo), "hi": str(hi)}] if outside else [])


def test_a_warning_shows_one_decimal_at_most():
    found = warned(D.compute_doses(LEVEL, 100, **{**INSIDE, "sn": 300.26}), "w_outside_range")
    assert found[0]["value"] == "300.3"


# ---------------------------------------------------------------- one plan worked out by hand
# Page 32, target 60 q/ha, soil N 201, P 20, K 201:
#   N    = 4.39 x 60 - 0.52 x 201 = 158.88      P2O5 = 2.22 x 60 - 3.63 x 20 = 60.6      K2O = 2.44 x 60 - 0.39 x 201 = 68.01
#   DAP  = 60.6 / 0.46 = 131.74 kg, which brings 23.71 kg N;  urea = (158.9 - 23.71) / 0.46 = 293.88 kg;  MOP = 68 / 0.6 = 113.33 kg

def test_doses_are_given_to_a_tenth_of_a_kilogram():
    result = D.compute_doses(PROFILES["tn-rice-kharif-noyyal"], 60, 201, 20, 201)
    assert [(d.nutrient, d.kg_per_ha, d.equation_kg_per_ha, d.floored) for d in result.doses] == [
        ("N", 158.9, 158.9, False), ("P2O5", 60.6, 60.6, False), ("K2O", 68.0, 68.0, False)]
    assert result.warnings == []


def test_kilograms_and_bags_are_given_to_a_tenth():
    doses = D.compute_doses(PROFILES["tn-rice-kharif-noyyal"], 60, 201, 20, 201).doses
    lines = D.product_lines(D.to_products(doses, 1.0)[0], {"dap": "a", "urea": "b", "mop": "c"})
    assert [(l.product, l.name, l.kg, l.bags, l.bag_kg) for l in lines] == [
        ("dap", "a", 131.7, 2.6, 50.0), ("urea", "b", 293.9, 6.5, 45.0), ("mop", "c", 113.3, 2.3, 50.0)]


def test_dap_that_brings_exactly_the_nitrogen_needed_is_said_to_cover_it():
    doses = [NutrientDose(nutrient=n, kg_per_ha=kg, equation_kg_per_ha=kg) for n, kg in
             (("N", 18.0), ("P2O5", 46.0), ("K2O", 60.0))]
    products, dap_covers_n = D.to_products(doses, 1.0)
    assert dict(products) == {"dap": 100.0, "urea": 0.0, "mop": 100.0} and dap_covers_n


def test_area_units():
    acre = 43_560 * 0.3048 ** 2 / 10_000        # 43,560 square feet, in hectares
    assert D.HA_PER_UNIT == {"ha": 1.0, "acre": pytest.approx(acre, rel=1e-6), "cent": pytest.approx(acre / 100, rel=1e-6)}


# ---------------------------------------------------------------- the low / medium / high shown beside the values

@pytest.mark.parametrize("field,low,high", [("nitrogen", 280, 560), ("phosphorus", 10, 25), ("potassium", 108, 280)])
def test_ratings_shown_on_the_plan(field, low, high):
    assert RATING_CHART[field] == (low, high)
    assert [rate(field, v) for v in (low - 0.1, low, high, high + 0.1)] == ["low", "medium", "medium", "high"]
