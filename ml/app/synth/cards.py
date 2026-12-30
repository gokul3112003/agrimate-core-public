"""Seeded synthetic soil test cards with exact labels (ADR-0003, dataset 1).

CI regression only. The layout is an assumption until real cards confirm it,
and the parser was written against the same assumption, so numbers from this
set flatter the reader. Every result built on it is labelled "synthetic".

    agrimate synth --out data/synth-dev --n 200 --seed 1 --split dev
    agrimate synth --out data/synth-national --n 200 --seed 1 --split dev --layout national

Three layouts. "simple" is the assumption above. "national" is redrawn from the one filled
government Soil Health Card we found in an open-access paper, with values drawn from published
national statistics (docs/evidence/REAL_CARD_SEARCH.md). It is still a drawing: closer to a real
card, not a real card. "lowered" is the simple card with every P and K row printed as P₂O₅ and K₂O,
digits small and lowered: OCR often loses or changes those digits.

Writes <out>/images/<id>.jpg and <out>/labels.jsonl (one card per line).
"""
from __future__ import annotations

import json
import math
import os
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..soil.normalize import K2O_TO_K, KG_ACRE_TO_KG_HA, P2O5_TO_P, PPM_TO_KG_HA
from ..soil.profiles import rate

GENERATOR_VERSION = "synth-cards/0.1"
NATIONAL_VERSION = "synth-cards-national/0.1"
FIELD_NAMES = ("ph", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium")

_FONT_DIRS = [os.getenv("AGRIMATE_SYNTH_FONTS", ""), "/usr/share/fonts/truetype/dejavu",
              "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/truetype/freefont",
              "/usr/share/fonts/dejavu", "/usr/share/fonts/liberation", "/usr/share/fonts/gnu-free",
              "/usr/share/fonts/TTF", "/Library/Fonts", "C:/Windows/Fonts"]
# (regular, bold), in the order make_card picks from. The list is fixed, not "whatever is
# installed": rng.choice over a different list picks a different font and shifts every
# random draw after it, so the same seed drew a different card on each machine. CI and
# the Aspire 7 then tested different cards, and a reader defect that only the laptop's
# cards showed passed CI (TEST_REPORT #17).
# Debian/Ubuntu: apt-get install fonts-dejavu-core fonts-liberation fonts-freefont-ttf
CARD_FONTS = [
    ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
    ("DejaVuSerif.ttf", "DejaVuSans-Bold.ttf"),
    ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
    ("LiberationSerif-Regular.ttf", "LiberationSans-Bold.ttf"),
    ("FreeSans.ttf", "FreeSansBold.ttf"),
]

DISTRICTS = ["Coimbatore", "Erode", "Salem", "Madurai", "Thanjavur", "Tiruchirappalli", "Dindigul",
             "Namakkal", "Karur", "Theni", "Thiruvarur", "Nagapattinam", "Perambalur"]

LABELS = {
    "ph": ["pH", "Soil pH", "pH (1:2)", "Soil Reaction (pH)"],
    "ec": ["Electrical Conductivity (EC)", "EC", "Electrical Conductivity"],
    "organic_carbon": ["Organic Carbon (OC)", "Organic Carbon", "OC"],
    "nitrogen": ["Available Nitrogen (N)", "Nitrogen (N)", "Available N"],
    "phosphorus": ["Available Phosphorus (P)", "Phosphorus (P)", "Available P"],
    "potassium": ["Available Potassium (K)", "Potassium (K)", "Available K"],
}
OXIDE_LABELS = {
    "phosphorus": ["Available Phosphorus (P2O5)", "Phosphorus (P2O5)"],
    "potassium": ["Available Potassium (K2O)", "Potassium (K2O)"],
}
MICROS = [("Available Sulphur (S)", (4, 30)), ("Zinc (Zn)", (0.3, 2.5)), ("Boron (B)", (0.2, 1.4)),
          ("Iron (Fe)", (2, 25)), ("Manganese (Mn)", (1, 20)), ("Copper (Cu)", (0.1, 3.0))]
KG_HA = ["kg/ha", "kg/ha", "kg ha-1", "Kg/Ha"]


@dataclass
class Fonts:
    regular: str
    bold: str

    def get(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(self.bold if bold else self.regular, size)


def _font_path(name: str) -> Optional[str]:
    for d in filter(None, _FONT_DIRS):
        p = Path(d) / name
        if p.is_file():
            return str(p)
    return None


def find_fonts() -> list[Fonts]:
    """The card fonts, always the same five in the same order, or an error naming what is missing."""
    paths = {n: _font_path(n) for pair in CARD_FONTS for n in pair}
    missing = sorted(n for n, p in paths.items() if p is None)
    if missing:
        raise RuntimeError(
            "synthetic cards need these fonts, so that a seed draws the same card on every machine: "
            + ", ".join(missing) + ". Install fonts-dejavu-core fonts-liberation fonts-freefont-ttf, "
            "or put the files in a folder and set AGRIMATE_SYNTH_FONTS to it.")
    return [Fonts(paths[r], paths[b]) for r, b in CARD_FONTS]


def _fmt(v: float, decimals: int) -> str:
    return f"{v:.{decimals}f}"


def _field_values(rng: random.Random, oxides_only: bool = False) -> dict:
    """Canonical values plus how each is printed (label, unit, decimals)."""
    n = rng.uniform(110, 600)
    p = rng.uniform(4, 45)
    k = rng.uniform(70, 460)
    out: dict[str, dict] = {}

    # nitrogen: kg/ha, 5% kg/acre
    if rng.random() < 0.05:
        out["nitrogen"] = dict(printed=round(n / KG_ACRE_TO_KG_HA), unit="kg/acre", dec=0)
    else:
        out["nitrogen"] = dict(printed=round(n), unit=rng.choice(KG_HA), dec=0)
    out["nitrogen"]["label"] = rng.choice(LABELS["nitrogen"])

    # phosphorus: elemental kg/ha; 20% P2O5 label; 15% ppm
    r = rng.random()
    if r < 0.20:
        out["phosphorus"] = dict(printed=round(p / P2O5_TO_P, 1), unit=rng.choice(KG_HA), dec=1,
                                 label=rng.choice(OXIDE_LABELS["phosphorus"]))
    elif r < 0.35:
        out["phosphorus"] = dict(printed=round(p / PPM_TO_KG_HA, 1), unit="ppm", dec=1,
                                 label=rng.choice(LABELS["phosphorus"]))
    else:
        out["phosphorus"] = dict(printed=round(p, 1), unit=rng.choice(KG_HA), dec=1,
                                 label=rng.choice(LABELS["phosphorus"]))

    # potassium: 20% K2O label; 5% ppm
    r = rng.random()
    if r < 0.20:
        out["potassium"] = dict(printed=round(k / K2O_TO_K), unit=rng.choice(KG_HA), dec=0,
                                label=rng.choice(OXIDE_LABELS["potassium"]))
    elif r < 0.25:
        out["potassium"] = dict(printed=round(k / PPM_TO_KG_HA, 1), unit="ppm", dec=1,
                                label=rng.choice(LABELS["potassium"]))
    else:
        out["potassium"] = dict(printed=round(k), unit=rng.choice(KG_HA), dec=0,
                                label=rng.choice(LABELS["potassium"]))

    ph = round(rng.uniform(5.0, 8.8), 1)
    out["ph"] = dict(printed=ph, unit="-", dec=1, label=rng.choice(LABELS["ph"]))
    out["ec"] = dict(printed=round(rng.uniform(0.05, 1.8), 2), unit="dS/m", dec=2, label=rng.choice(LABELS["ec"]))
    out["organic_carbon"] = dict(printed=round(rng.uniform(0.15, 1.2), 2), unit="%", dec=2,
                                 label=rng.choice(LABELS["organic_carbon"]))

    if oxides_only:
        out["phosphorus"]["label"] = re.sub(r"\bP\b", "P2O5", out["phosphorus"]["label"])
        out["potassium"]["label"] = re.sub(r"\bK\b", "K2O", out["potassium"]["label"])

    for f in ("nitrogen", "phosphorus", "potassium"):
        d = out[f]
        canon = _canonical(f, d["printed"], d["unit"], d["label"])
        d["kg_ha"] = canon
        d["rating"] = rate(f, canon).capitalize()
    out["ph"]["rating"] = "Acidic" if ph < 6.5 else ("Alkaline" if ph > 7.5 else "Neutral")
    out["ec"]["rating"] = "Normal" if out["ec"]["printed"] < 1.0 else "Saline"
    oc = out["organic_carbon"]["printed"]
    out["organic_carbon"]["rating"] = "Low" if oc < 0.5 else ("Medium" if oc <= 0.75 else "High")
    return out


def _canonical(field: str, printed: float, unit: str, label: str) -> float:
    v = float(printed)
    if unit == "ppm":
        v *= PPM_TO_KG_HA
    elif unit == "kg/acre":
        v *= KG_ACRE_TO_KG_HA
    if "P2O5" in label:
        v *= P2O5_TO_P
    if "K2O" in label:
        v *= K2O_TO_K
    return round(v, 1)


# --------------------------------------------------------------------------- render


def _bar(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int):
    draw.rectangle([x, y, x + w, y + h], fill=(15, 15, 15))  # covered personal field (PII)


def _lowered(d: ImageDraw.ImageDraw, x: float, y: float, text: str, font, ink) -> None:
    """The text with the digits of P2O5 and K2O small and lowered, as typeset reports print them."""
    small = ImageFont.truetype(font.path, max(8, int(font.size * 0.65)))
    for part in re.split(r"(?<=P)(2)(?=O5)|(?<=K)(2)(?=O)|(?<=P2O)(5)", text):
        if not part:
            continue
        digit = part in ("2", "5")
        d.text((x, y + (font.size * 0.53 if digit else 0)), part, font=small if digit else font, fill=ink)
        x += (small if digit else font).getlength(part)


def _render_card(rng: random.Random, fonts: Fonts, values: dict, smudge: Optional[str],
                 lowered: bool = False) -> tuple[Image.Image, dict]:
    W = 1400
    fs = rng.randint(24, 30)
    row_h = int(fs * rng.uniform(1.75, 2.1))
    rows = ["ph", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium"]
    micros = list(MICROS)
    order: list = rows + micros
    if rng.random() < 0.2:
        rng.shuffle(order)
    H = 520 + row_h * (len(order) + 1) + 260
    bg = tuple(rng.randint(238, 255) for _ in range(3))
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    ink = tuple([rng.randint(0, 40)] * 3)

    title = rng.choice(["SOIL HEALTH CARD", "Soil Health Card", "SOIL TEST REPORT", "Soil Test Report"])
    district = rng.choice(DISTRICTS)
    tf = fonts.get(fs + 14, bold=True)
    tw = d.textlength(title, font=tf)
    d.text(((W - tw) / 2, 40), title, font=tf, fill=ink)
    sub = f"Soil Testing Laboratory, {district}"
    sf = fonts.get(fs)
    d.text(((W - d.textlength(sub, font=sf)) / 2, 40 + fs + 30), sub, font=sf, fill=ink)

    y = 190
    f = fonts.get(fs)
    d.text((80, y), "Farmer Name:", font=f, fill=ink)
    _bar(d, 80 + int(d.textlength("Farmer Name:", font=f)) + 15, y - 2, 360, fs + 8)
    d.text((780, y), "Survey No.:", font=f, fill=ink)
    _bar(d, 780 + int(d.textlength("Survey No.:", font=f)) + 15, y - 2, 220, fs + 8)
    y += row_h
    sample_no = f"Sample No.: {district[:3].upper()}/{rng.randint(1000, 9999)}"
    day, mon, yr = rng.randint(1, 28), rng.randint(1, 12), rng.choice([2024, 2025, 2026])
    date = f"{day:02d}/{mon:02d}/{yr}"
    d.text((80, y), sample_no, font=f, fill=ink)
    d.text((780, y), f"Date of Sampling: {date}", font=f, fill=ink)

    # results table
    swap = rng.random() < 0.3  # Unit column before Value
    value_hdr = rng.choice(["Test Value", "Value", "Result"])
    rating_hdr = rng.choice(["Rating", "Status"])
    cols = ["S.No.", "Parameter", value_hdr, "Unit", rating_hdr]
    xs = [80, 190, 760, 980, 1160] if not swap else [80, 190, 980, 760, 1160]
    y = 330
    hf = fonts.get(fs, bold=True)
    grid = rng.random() < 0.7
    for c, x in zip(cols, xs):
        d.text((x, y), c, font=hf, fill=ink)
    if grid:
        d.line([70, y - 10, W - 70, y - 10], fill=ink, width=2)
        d.line([70, y + row_h - 12, W - 70, y + row_h - 12], fill=ink, width=2)
    smudge_box = None
    for i, item in enumerate(order, start=1):
        y += row_h
        if isinstance(item, str):
            v = values[item]
            label, txt, unit, rating = v["label"], _fmt(v["printed"], v["dec"]), v["unit"], v["rating"]
        else:
            name, (lo, hi) = item
            val = rng.uniform(lo, hi)
            label, txt, unit = name, _fmt(val, 2 if hi < 5 else 1), "ppm"
            rating = "Sufficient" if rng.random() < 0.7 else "Deficient"
        cells = [f"{i}", label, txt, unit, rating]
        for c, x in zip(cells, xs):
            if lowered and c is label:
                _lowered(d, x, y, c, f, ink)
            else:
                d.text((x, y), c, font=f, fill=ink)
        if grid:
            d.line([70, y + row_h - 12, W - 70, y + row_h - 12], fill=(150, 150, 150), width=1)
        if smudge and item == smudge:
            vx = xs[2]
            smudge_box = (vx - 10, y - 8, vx + int(d.textlength(txt, font=f)) + 14, y + fs + 10)

    # recommendation section with distractor numbers and nutrient words
    y += row_h + 30
    rf = fonts.get(fs, bold=True)
    d.text((80, y), rng.choice(["Fertilizer Recommendation", "Fertiliser Recommendations",
                                "Recommendations for Paddy"]), font=rf, fill=ink)
    y += row_h
    crop = rng.choice(["Paddy (Kharif)", "Paddy (Rabi)", "Sugarcane", "Maize"])
    d.text((80, y), f"{crop}: Urea {rng.randint(40, 140)} kg, DAP {rng.randint(20, 80)} kg, "
                    f"MOP {rng.randint(15, 60)} kg per acre", font=f, fill=ink)
    y += row_h
    d.text((80, y), f"Nitrogen {rng.randint(30, 70)} : Phosphorus {rng.randint(10, 30)} : "
                    f"Potassium {rng.randint(10, 30)} kg/acre", font=f, fill=ink)
    d.text((W - 480, H - 70), "Signature of Soil Testing Officer", font=fonts.get(fs - 4), fill=ink)

    if smudge_box:
        x0, y0, x1, y1 = smudge_box
        ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        g = rng.randint(60, 140)
        od.ellipse([x0, y0, x1, y1], fill=(g, g - 10, g - 20, rng.randint(225, 250)))
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")

    meta = {"title": title, "swap_unit_value": swap, "value_header": value_hdr, "grid": grid,
            "shuffled": order[:6] != rows, "font": Path(fonts.regular).name, "font_size": fs,
            "sample_date": date}
    return img, meta


# --------------------------------------------------------------------------- national layout

# 25th percentile, median, 75th percentile of 345,288 topsoil records of the Soil Health Card programme, 2015-2026.
# Gupta & Sisaudia (2026), India-SHC-quality-assessment v1.0.0, doi:10.5281/zenodo.24269013, CC BY 4.0.
NATIONAL_QUARTILES = {
    "ph": (6.57, 7.30, 7.70), "ec": (0.19, 0.337, 0.56), "organic_carbon": (0.33, 0.49, 0.69),
    "nitrogen": (151.0, 219.52, 306.0), "phosphorus": (13.44, 20.80, 35.0), "potassium": (165.0, 232.96, 327.0),
    "Sulphur (S)": (8.96, 13.59, 21.757), "Zinc (Zn)": (0.47, 0.72, 1.15), "Boron (B)": (0.22, 0.51, 0.82),
    "Iron (Fe)": (4.4, 7.14, 13.65), "Manganese (Mn)": (2.8, 4.98, 9.524), "Copper (Cu)": (0.426, 0.78, 1.45)}
# Share of those records with nitrogen printed as exactly 0: not analysed.
NATIONAL_ZERO_NITROGEN = 0.1228
# Limits outside which the same study treats a value as an error.
_NATIONAL_LIMITS = {"ph": (3.0, 11.0), "ec": (0.01, 20.0), "organic_carbon": (0.01, 5.0), "nitrogen": (30.0, 1500.0),
                    "phosphorus": (0.5, 300.0), "potassium": (15.0, 2500.0)}
_NATIONAL_ROWS = [("ph", "pH", ""), ("ec", "EC", "dS/m"), ("organic_carbon", "Organic Carbon (OC)", "%"),
                  ("nitrogen", "Available Nitrogen (N)", "kg/ha"), ("phosphorus", "Available Phosphorus (P)", "kg/ha"),
                  ("potassium", "Available Potassium (K)", "kg/ha"), ("Sulphur (S)", "Available Sulphur (S)", "ppm"),
                  ("Zinc (Zn)", "Available Zinc (Zn)", "ppm"), ("Boron (B)", "Available Boron (B)", "ppm"),
                  ("Iron (Fe)", "Available Iron (Fe)", "ppm"), ("Manganese (Mn)", "Available Manganese\n(Mn)", "ppm"),
                  ("Copper (Cu)", "Available Copper (Cu)", "ppm")]
_NORMAL_LEVEL = {"ph": "7,  Neutral", "ec": "0 - 1 dS/m", "organic_carbon": "0.51 - 0.75%", "nitrogen": "280 - 560\nkg/ha",
                 "phosphorus": "10-25 kg/ha", "potassium": "145 - 337\nkg/ha", "Sulphur (S)": "> 10 ppm",
                 "Zinc (Zn)": "> 0.6 ppm", "Boron (B)": "> 0.5 ppm", "Iron (Fe)": "> 4.5 ppm",
                 "Manganese (Mn)": "> 2.0 ppm", "Copper (Cu)": "> 0.2 ppm"}
_NATIONAL_CLASSES = {"organic_carbon": (0.5, 0.75), "nitrogen": (280, 560), "phosphorus": (10, 25), "potassium": (145, 337)}
_DEFICIENT = {"Sulphur (S)": 10, "Zinc (Zn)": 0.6, "Boron (B)": 0.5, "Iron (Fe)": 4.5, "Manganese (Mn)": 2.0,
              "Copper (Cu)": 0.2}


def _national_values(rng: random.Random) -> dict:
    out: dict[str, dict] = {}
    for f, label, unit in _NATIONAL_ROWS:
        lo, mid, hi = NATIONAL_QUARTILES[f]
        bounds = _NATIONAL_LIMITS.get(f, (0.01, 300.0))
        while True:  # normal for pH, log-normal for the rest, through the published quartiles
            v = rng.gauss(mid, (hi - lo) / 1.349) if f == "ph" else \
                math.exp(rng.gauss(math.log(mid), math.log(hi / lo) / 1.349))
            if bounds[0] <= v <= bounds[1]:
                break
        if f == "nitrogen" and rng.random() < NATIONAL_ZERO_NITROGEN:
            v = 0.0
        v = round(v, 2)
        if f == "ph":
            rating = "Neutral" if 6.5 <= v <= 7.5 else ("Moderately\nalkaline" if v > 7.5 else "Moderately\nacidic")
        elif f == "ec":
            rating = "Normal" if v <= 1 else "Saline"
        elif f in _NATIONAL_CLASSES:
            a, b = _NATIONAL_CLASSES[f]
            rating = "Low" if v < a else ("Medium" if v <= b else "High")
        else:
            rating = "Sufficient" if v > _DEFICIENT[f] else "Deficient"
        out[f] = dict(printed=v, unit=unit or "-", dec=2, label=label.replace("\n", " "), text=label, rating=rating)
        if f in ("nitrogen", "phosphorus", "potassium"):
            out[f]["kg_ha"] = _canonical(f, v, "kg/ha", label)
    return out


def _render_national(rng: random.Random, fonts: Fonts, values: dict, smudge: Optional[str]) -> tuple[Image.Image, dict]:
    """The page as the portal prints it: results on one half, the farmer's block on the other, fertilisers below."""
    W, half = 2200, 1090
    fs = 31
    # The portal's names just fill their cell. A wider font than its own gets a smaller size, not an overlap.
    while fonts.get(fs).getlength("Available Phosphorus (P)") > 318 or fonts.get(fs).getlength("0000.00") > 104:
        fs -= 1
    line = int(fs * 1.28)
    f, b = fonts.get(fs), fonts.get(fs, bold=True)
    img = Image.new("RGB", (W, 1560), (255, 255, 255))
    d = ImageDraw.Draw(img)
    ink, rule = tuple([rng.randint(0, 30)] * 3), (150, 170, 140)
    green, yellow, pale = (142, 196, 112), (255, 250, 10), (224, 237, 215)
    results_right = rng.random() < 0.3
    left, other = (half + 20, 0) if results_right else (0, half + 20)

    def band(x, y, w, h, text, fill, font=b, centre=True):
        d.rectangle([x, y, x + w, y + h], fill=fill)
        tx = x + (w - d.textlength(text, font=font)) / 2 if centre else x + 6
        d.text((tx, y + (h - fs) / 2 - 3), text, font=font, fill=ink)

    # results half
    x0 = left + 8
    w = half - 16
    y = 26
    band(x0, y, w, line, "General Recommendations", (166, 210, 140))
    y += line + 6
    d.text((x0 + 6, y), "1", font=f, fill=ink)
    d.text((x0 + 84, y), "Lime / Gypsum", font=f, fill=ink)
    y += line + 24
    band(x0, y, w, line, "Soil Test Results", yellow)
    y += line
    band(x0, y, w, line, f"District Agriculture Office, {rng.choice(DISTRICTS).upper()}", (166, 210, 140))
    y += line
    band(x0, y, w, line, "Soil Type: " + rng.choice(["Red sandy soil", "Black soil", "Alluvial soil"]), yellow, centre=False)
    y += line
    edges = [0, 84, 416, 524, 700, 868, w]  # Sr.No. | Parameter | Test Value | Unit | Rating | Normal Level
    h = 2 * line + 4
    d.rectangle([x0, y, x0 + w, y + h], fill=green)
    for k, text in enumerate(("Sr.No.", "Parameter", "Test\nValue", "Unit", "Rating", "Normal Level")):
        for j, part in enumerate(text.split("\n")):
            cell = edges[k + 1] - edges[k]
            tx = edges[k] + (4 if k in (0, 1) else (cell - d.textlength(part, font=b)) / 2)
            d.text((x0 + tx, y + 2 + j * line), part, font=b, fill=ink)
    y += h
    smudge_box = None
    for i, (key, _, _) in enumerate(_NATIONAL_ROWS, start=1):
        v = values[key]
        txt, unit = _fmt(v["printed"], 2), "" if v["unit"] == "-" else v["unit"]
        lines = max(t.count("\n") + 1 for t in (v["text"], v["rating"], _NORMAL_LEVEL[key]))
        h = lines * line + 8
        d.rectangle([x0, y, x0 + w, y + h], fill=pale)
        colour = {"Low": (255, 188, 0), "Deficient": (255, 188, 0), "Normal": (0, 176, 80), "Sufficient": (0, 176, 80),
                  "Moderately\nalkaline": (155, 194, 230)}.get(v["rating"], (255, 255, 255))
        d.rectangle([x0 + edges[4], y, x0 + edges[5], y + h], fill=colour)
        for e in edges:
            d.line([x0 + e, y, x0 + e, y + h], fill=rule, width=2)
        d.line([x0, y + h, x0 + w, y + h], fill=rule, width=2)
        d.text((x0 + (84 - d.textlength(str(i), font=f)) / 2, y + 2), str(i), font=f, fill=ink)
        for j, part in enumerate(v["text"].split("\n")):
            d.text((x0 + edges[1] + 5, y + 2 + j * line), part, font=f, fill=ink)
        vx = x0 + edges[3] - 5 - d.textlength(txt, font=f)  # the value ends where its cell does
        d.text((vx, y + 2), txt, font=f, fill=ink)
        d.text((x0 + edges[3] + 5, y + 2), unit, font=f, fill=ink)
        for k, text in ((4, v["rating"]), (5, _NORMAL_LEVEL[key])):
            for j, part in enumerate(text.split("\n")):
                d.text((x0 + edges[k] + 5, y + 2 + j * line), part, font=f, fill=ink)
        if smudge == key:
            smudge_box = (vx - 10, y - 4, x0 + edges[3] + 2, y + line + 8)
        y += h
    end = y

    # the farmer's half: personal fields covered, as the study asks for
    x0 = other + 8
    d.rectangle([x0, 26, x0 + w, end], fill=pale)
    y = 40
    for text in ("Department of Agriculture and Farmers Welfare", "Government of India"):
        d.text((x0 + (w - d.textlength(text, font=b)) / 2, y), text, font=b, fill=ink)
        y += line
    y += 40
    band(x0, y, w, line, "Soil Health Card", (255, 188, 0))
    y += line
    d.text((x0 + 6, y), "Soil Health Card Number -", font=b, fill=ink)
    _bar(d, x0 + 420, y + 4, 300, fs)
    y += line + 6
    band(x0, y, w, line, "Farmer's Details", yellow)
    y += line
    date = f"{rng.randint(1, 28):02d}-{rng.randint(1, 12):02d}-{rng.choice([2024, 2025, 2026])}"
    for name in ("Farmer Name", "Father's/Husband Name", "Address", "Mobile No.", "Gender", "Category"):
        d.text((x0 + 6, y), name, font=f, fill=ink)
        _bar(d, x0 + 360, y + 4, rng.randint(120, 300), fs)
        y += line + 4
    band(x0, y, w, line, "Soil Sample Details", yellow)
    y += line
    for name, text in (("Date of Sample Collection", date), ("Survey No., Khasra No./ Dag No.", None),
                       ("Farm Size", f"{rng.uniform(0.2, 4):.2f} Hectares    Rainfed"), ("Geo Position (GPS)", None)):
        d.text((x0 + 6, y), name, font=f, fill=ink)
        if text is None:
            _bar(d, x0 + 470, y + 4, 330, fs)
        else:
            d.text((x0 + 470, y), text, font=f, fill=ink)
        y += line + 4
    y += 14
    sb = fonts.get(fs - 5, bold=True)
    for text in ("Excess use of Fertilizer is injurious to soil health and plant growth.", "Treat acidic soil with Lime",
                 "Organic Manures improve Soil Health"):
        if y + line < end:
            d.text((x0 + 6, y), text, font=sb, fill=(20, 110, 40))
        y += line

    # fertilisers: numbers in kg/ha beside names that hold an N, a P or a K
    y = end + 24
    d.text((60, y), "Fertilizer Recommendations for Reference Yield (Please use option 1 or option 2, not both.)", font=b, fill=ink)
    y += line + 8
    for ox, option in ((8, 1), (half + 30, 2)):
        band(ox, y, half - 40, line, f"Fertilizer Combination-{option} (kg/ha)", (255, 170, 40))
        rows = [("Urea (46% N) (While free flowing)", rng.randint(40, 260)),
                ("Single Superphosphate" if option == 1 else "N.P.K(12-32-16)", rng.randint(60, 340)),
                ("Muriate of Potash (K2O 60%)", rng.randint(20, 140))]
        for j, (name, qty) in enumerate(rows, start=1):
            d.text((ox + 150, y + j * line), name, font=f, fill=ink)
            d.text((ox + 760, y + j * line), f"{qty} kg/ha", font=f, fill=ink)
    H = y + 5 * line
    img = img.crop((0, 0, W, min(H, img.height)))

    if smudge_box:
        ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
        g = rng.randint(60, 140)
        ImageDraw.Draw(ov).ellipse(smudge_box, fill=(g, g - 10, g - 20, rng.randint(225, 250)))
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    whole = rng.random() < 0.4
    if not whole:  # a close photo of the results half
        img = img.crop((left, 0, left + half, end + 20))
    return img, {"title": "Soil Health Card", "layout": "national", "whole_page": whole, "results_right": results_right,
                 "font": Path(fonts.regular).name, "font_size": fs, "sample_date": date if whole else None}


def _render_negative(rng: random.Random, fonts: Fonts) -> tuple[Image.Image, dict]:
    W, H = 1400, 1000
    img = Image.new("RGB", (W, H), tuple(rng.randint(238, 255) for _ in range(3)))
    d = ImageDraw.Draw(img)
    fs = rng.randint(24, 30)
    f, b = fonts.get(fs), fonts.get(fs + 12, bold=True)
    kind = rng.choice(["fee_receipt", "electricity_bill"])
    if kind == "fee_receipt":
        d.text((380, 50), "RECEIPT - Soil Sample Testing Fee", font=b, fill=(10, 10, 10))
        items = [("pH and EC test fee", 20), ("N P K analysis fee", 50), ("Organic Carbon test fee", 15),
                 ("Micronutrient fee", 60)]
    else:
        d.text((480, 50), "ELECTRICITY BILL", font=b, fill=(10, 10, 10))
        items = [("Energy charges", rng.randint(200, 900)), ("Fixed charges", 50), ("Meter rent", 10),
                 ("Tax", rng.randint(10, 80))]
    y = 200
    for c, x in zip(["S.No.", "Description", "Amount", "Unit"], [80, 190, 900, 1100]):
        d.text((x, y), c, font=fonts.get(fs, bold=True), fill=(10, 10, 10))
    for i, (desc, amt) in enumerate(items, start=1):
        y += int(fs * 2)
        for c, x in zip([str(i), desc, str(amt), "Rs"], [80, 190, 900, 1100]):
            d.text((x, y), c, font=f, fill=(10, 10, 10))
    return img, {"title": kind}


# --------------------------------------------------------------------------- damage


def _photo_damage(rng: random.Random, card: Image.Image, widths: tuple[int, int] = (900, 1600)) -> tuple[np.ndarray, dict]:
    a = cv2.cvtColor(np.asarray(card), cv2.COLOR_RGB2BGR)
    h, w = a.shape[:2]
    pad_x, pad_y = int(w * rng.uniform(0.06, 0.2)), int(h * rng.uniform(0.06, 0.2))
    bgc = [rng.randint(40, 160) for _ in range(3)]
    canvas = np.empty((h + 2 * pad_y, w + 2 * pad_x, 3), np.uint8)
    canvas[:] = bgc
    noise = np.random.default_rng(rng.randint(0, 2**31)).normal(0, 8, canvas.shape)
    canvas = np.clip(canvas + noise, 0, 255).astype(np.uint8)
    canvas[pad_y:pad_y + h, pad_x:pad_x + w] = a
    H, W = canvas.shape[:2]

    src = np.float32([[pad_x, pad_y], [pad_x + w, pad_y], [pad_x + w, pad_y + h], [pad_x, pad_y + h]])
    jit = 0.05
    dst = src + np.float32([[rng.uniform(-jit, jit) * w, rng.uniform(-jit, jit) * h] for _ in range(4)])
    angle = math.radians(rng.uniform(-6, 6))
    c, s = math.cos(angle), math.sin(angle)
    ctr = np.float32([W / 2, H / 2])
    dst = (dst - ctr) @ np.float32([[c, -s], [s, c]]).T + ctr
    M = cv2.getPerspectiveTransform(src, dst.astype(np.float32))
    out = cv2.warpPerspective(canvas, M, (W, H), borderMode=cv2.BORDER_REPLICATE)

    # uneven light: a plane from lo..hi across the frame
    lo, hi = rng.uniform(0.6, 0.85), rng.uniform(0.95, 1.05)
    gx, gy = rng.uniform(-1, 1), rng.uniform(-1, 1)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    plane = gx * xx / W + gy * yy / H
    plane = (plane - plane.min()) / max(plane.max() - plane.min(), 1e-6)
    out = out.astype(np.float32) * (lo + (hi - lo) * plane)[..., None]

    glare = rng.random() < 0.3
    if glare:
        cx, cy, sg = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(60, 200)
        blob = np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * sg * sg)))
        out += blob[..., None] * rng.uniform(40, 90)
    blur = rng.uniform(0, 1.6)
    out = np.clip(out, 0, 255).astype(np.uint8)
    if blur > 0.3:
        out = cv2.GaussianBlur(out, (0, 0), blur)
    sigma = rng.uniform(0, 8)
    out = np.clip(out + np.random.default_rng(rng.randint(0, 2**31)).normal(0, sigma, out.shape), 0, 255)
    out = out.astype(np.uint8)
    target_w = rng.randint(*widths)
    out = cv2.resize(out, (target_w, int(out.shape[0] * target_w / out.shape[1])), interpolation=cv2.INTER_AREA)
    q = rng.randint(35, 92)
    return out, {"rotation_deg": round(math.degrees(angle), 2), "blur_sigma": round(blur, 2),
                 "noise_sigma": round(sigma, 2), "glare": glare, "width": target_w, "jpeg_quality": q,
                 "light": [round(lo, 2), round(hi, 2)]}


# --------------------------------------------------------------------------- dataset


# "lowered" is the simple card with every P and K row printed as P₂O₅ and K₂O, digits small and lowered.
LAYOUTS = {"simple": GENERATOR_VERSION, "national": NATIONAL_VERSION, "lowered": "synth-cards-lowered/0.1"}


def make_card(seed: int, fonts_list: Optional[list[Fonts]] = None, layout: str = "simple") -> tuple[bytes, dict]:
    """One card: JPEG bytes and its label record. The same seed draws the same card."""
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {list(LAYOUTS)}")
    rng = random.Random(seed)
    fonts = rng.choice(fonts_list or find_fonts())
    negative = rng.random() < 0.05
    widths = (900, 1600)
    if negative:
        card, meta = _render_negative(rng, fonts)
        fields = {}
    else:
        lowered = layout == "lowered"
        values = _national_values(rng) if layout == "national" else _field_values(rng, oxides_only=lowered)
        smudge = rng.choice(["nitrogen", "phosphorus", "potassium"]) if rng.random() < 0.10 else None
        card, meta = (_render_national(rng, fonts, values, smudge) if layout == "national"
                      else _render_card(rng, fonts, values, smudge, lowered))
        if layout == "national":  # the page asks a phone for a full-size photo and scales it to 3,000 px
            widths = (1800, 3000) if meta["whole_page"] else (1200, 2400)
        fields = {}
        for f, v in values.items():
            if f not in FIELD_NAMES:
                continue
            fields[f] = {"label": v["label"], "value": float(v["printed"]),
                         "value_text": _fmt(v["printed"], v["dec"]),
                         "unit": None if v["unit"] == "-" else v["unit"], "rating": v["rating"].replace("\n", " "),
                         "legible": f != smudge, "kg_ha": v.get("kg_ha")}
    img, damage = _photo_damage(rng, card, widths)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), damage["jpeg_quality"]])
    if not ok:
        raise RuntimeError("JPEG encode failed")
    label = {"seed": seed, "is_soil_test_report": not negative, "fields": fields, "layout": meta,
             "damage": damage, "generator": LAYOUTS[layout]}
    return buf.tobytes(), label


SPLIT_OFFSET = {"dev": 1_000_000, "test": 2_000_000}


def write_dataset(out: Path, n: int, seed: int, split: str, layout: str = "simple") -> Path:
    if split not in SPLIT_OFFSET:
        raise ValueError(f"split must be one of {sorted(SPLIT_OFFSET)}")
    out = Path(out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    fonts_list = find_fonts()
    labels_path = out / "labels.jsonl"
    with open(labels_path, "w") as fh:
        for i in range(n):
            s = SPLIT_OFFSET[split] + seed * 10_000 + i
            data, label = make_card(s, fonts_list, layout)
            cid = f"{split}-{seed}-{i:04d}"
            (out / "images" / f"{cid}.jpg").write_bytes(data)
            label.update({"id": cid, "image": f"images/{cid}.jpg", "split": split})
            fh.write(json.dumps(label, sort_keys=True) + "\n")
    (out / "DATASET.json").write_text(json.dumps(
        {"kind": "synthetic", "generator": LAYOUTS[layout], "split": split, "seed": seed, "n": n,
         "note": "CI regression only. Not evidence of accuracy on real cards (ADR-0003)."}, indent=2) + "\n")
    return labels_path
