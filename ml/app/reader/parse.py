"""Turn OCR word tokens from a soil test card into a SoilReportExtraction.

The parser anchors on printed labels, never on positions: real card layouts are
unverified (ADR-0002), so it looks for the results table's header row, assigns
each word to the nearest header column, and reads one row per parameter.

It refuses (returns the field as unreadable, with a reason) instead of guessing:
- the value's OCR confidence is below tau;
- the number is malformed (comma decimal, stray letters);
- two candidate values sit on one row, or a parameter appears on two rows;
- the printed Low/Medium/High rating disagrees with the rating of the read
  value by more than the tolerance (catches a dropped or added decimal point
  that the plausibility bounds miss, e.g. P 18.5 read as 185).
Reason codes come from chakra_edge_core.abstain so every CHAKRA repo counts
refusals the same way.
"""
from __future__ import annotations

import difflib
import math
import re
import statistics
from dataclasses import dataclass, field
from typing import Optional

from vendor.chakra_edge_core import abstain

from ..soil.models import ExtractedValue, SoilReportExtraction
from ..soil.normalize import NUTRIENTS, PLAUSIBLE, canonical_unit, normalize_nutrient, printed_basis
from ..soil.profiles import RATING_CHART
from .tokens import Token

FIELDS = ("ph", "ec", "organic_carbon", "nitrogen", "phosphorus", "potassium")

DEFAULT_TAU = 0.80
RATING_TOLERANCE = 0.25  # fraction of a rating boundary; absorbs labs that rate on a slightly different chart

_LABEL_RE: dict[str, re.Pattern] = {
    "ph": re.compile(r"(?<![a-z])p\s*h(?![a-z])"),
    "ec": re.compile(r"electrical\s*conduct|(?<![a-z])e\.?\s?c\.?(?![a-z])"),
    "organic_carbon": re.compile(r"organic\s*carbon|(?<![a-z])o\.?\s?c\.?(?![a-z])"),
    "nitrogen": re.compile(r"nitrogen|(?<![a-z])n(?![a-z0-9])"),
    # OCR often reads the letter O in P2O5/K2O as a zero: accept both, or the
    # oxide basis (x0.4364 / x0.8301) is silently lost.
    # The same goes for what OCR makes of small lowered digits ("P_2O{"): any formula that starts with P or K
    # finds the row, and normalize.printed_basis decides what it says.
    "phosphorus": re.compile(r"phosph|p\s*2\s*[o0]\s*5|(?<![a-z])p(?![a-z])|(?<![a-z])po5?(?![a-z0-9])"),
    "potassium": re.compile(r"potass|k\s*2\s*[o0]|potash|(?<![a-z])k(?![a-z])|(?<![a-z])ko(?![a-z0-9])"),
}

# pH, EC and OC don't change the dose, but a wrong number on screen still
# misleads. Bounds are wide: they catch a dropped decimal point (pH 83) or a
# value pulled from another row (OC 575), not unusual soils.
DISPLAY_RANGE: dict[str, tuple[float, float]] = {"ph": (2.5, 11.5), "ec": (0.0, 25.0), "organic_carbon": (0.0, 6.0)}
DISPLAY_UNITS: dict[str, set[str]] = {
    "ec": {"ds/m", "dsm-1", "dsm⁻¹", "ms/cm", "mmhos/cm", "mmho/cm"},
    "organic_carbon": {"%"},
}

_HEADER_COLS = {
    "sno": re.compile(r"^s\.?\s*[rl]?\.?\s*no\.?$|^sl\.?$|^sr\.?$|^no\.?$|^#$"),
    "parameter": re.compile(r"^parameters?$|^nutrients?$|^particulars?$|^detail$"),
    "value": re.compile(r"^(test\s*)?values?$|^results?$|^observed$"),
    "unit": re.compile(r"^units?$"),
    "rating": re.compile(r"^ratings?$|^status$|^levels?$|^remarks?$"),
    "range": re.compile(r"^ranges?$"),
}
# The national card prints "Normal Level" (0.51 - 0.75%, 280 - 560 kg/ha) beside the rating. Those numbers are the
# laboratory's reference, never this soil's value, and "Reference Value" must not count as a second value column.
_RANGE_WORD_RE = re.compile(r"^(normal|reference|ref\.?|ideal|optimum|optimal|critical|desired|desirable|standard)$")
_RANGE_TAIL_RE = re.compile(r"^(levels?|ranges?|values?|limits?)$")
_RANGE_JOINED_RE = re.compile(_RANGE_WORD_RE.pattern[:-1] + _RANGE_TAIL_RE.pattern[1:])
# OCR reads two heading cells that nearly touch as one word: "Sr.No.Parameter", "Sr.NdParameter".
_SNO_PARAMETER_RE = re.compile(r"^(s.{1,6}?)((?:parameter|nutrient|particular)s?)$")
_SNO_START_RE = re.compile(r"^(s\.?\s*[rl]?\.?\s*n[o0d]|sl\.?$|sr\.?$|#$)")
_STOP_RE = re.compile(r"recommend|fertili[sz]er\s*dose|fertili[sz]ers?$")
# The fertiliser table of the national card. It ends the results even though the line itself may hold numbers.
_FERTILISER_TABLE_RE = re.compile(r"fertili[sz]ers?combination")
# Fertilisers, not soil: "Urea (46% N) 111 kg/ha", "Single Superphosphate 344 kg/ha", "Muriate of Potash (K2O)".
_PRODUCT_RE = re.compile(r"(?<![a-z])(urea|dap|mop|ssp|npk|muriate|farm\s*yard|fym|compost|gypsum)(?![a-z])"
                         r"|super\s*phosphate|ammonium|n\.\s*p\.\s*k|sulphate\s+of|sulfate\s+of")
# Full nutrient names. A row naming two or more is a recommendation or summary line
# ("Nitrogen 57 : Phosphorus 22 : Potassium 27 kg/acre"), never a results-table row.
_NUTRIENT_NAME_RE = {"nitrogen": re.compile(r"nitrogen"), "phosphorus": re.compile(r"phosph"),
                     "potassium": re.compile(r"potass")}

_NUM_RE = re.compile(r"^[<>≤≥]?\d+(?:\.\d+)?$")
_NUM_UNIT_RE = re.compile(r"^(\d+(?:\.\d+)?)([a-zA-Z%/].*)$")
_MALFORMED_NUM_RE = re.compile(r"^\d+,\d+$|^\d+\.\d+\.\d*$|^\d+[oOlIsS]\d*$|^\d*[oOlI]\d+$")
_UNIT_RE = re.compile(r"^(kg/?ha(-1)?|kg|/ha|ha|ha-1|ppm|mg/kg|%|ds/m|dsm-1|ms/cm|kg/acre|kg/ac|acre|-|—|–)$", re.I)
_RATING_WORDS = {
    "low": "low", "l": "low", "deficient": "low", "verylow": "low",
    "medium": "medium", "med": "medium", "m": "medium", "moderate": "medium",
    "high": "high", "h": "high", "veryhigh": "high",
    "sufficient": "sufficient", "normal": "normal", "acidic": "acidic", "alkaline": "alkaline",
    "neutral": "neutral", "slightlyacidic": "acidic", "slightlyalkaline": "alkaline", "saline": "saline",
}
_SERIAL_RE = re.compile(r"^\(?[\divx]+[a-z]?[.)]*$", re.I)
_LABEL_UNIT_RE = re.compile(r"\(([^()]*)\)")
_DATE_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b")


@dataclass
class FieldNote:
    """What the reader saw for one field; goes into the API's `reader` block."""
    state: str                       # value | flagged | absent
    reason: Optional[str] = None     # abstain reason code when flagged
    detail: Optional[str] = None     # human-readable why
    candidate: Optional[float] = None
    confidence: Optional[float] = None
    printed_rating: Optional[str] = None
    source_text: Optional[str] = None
    paper_ratio: Optional[float] = None  # paper under the value vs beside it (occlusion.py)
    ink_contrast: Optional[float] = None  # value's ink contrast vs the card's labels (occlusion.py)
    bright_ratio: Optional[float] = None  # brightest square at the value vs the row's paper (occlusion.py)
    stray_ink: Optional[float] = None  # unexplained ink beside the value, text heights squared (occlusion.py)
    side_paper: Optional[float] = None  # darkest paper right beside the value vs its own paper (occlusion.py)
    side_bright: Optional[float] = None  # brightest paper right beside the value vs its own paper (occlusion.py)
    box_height: Optional[float] = None  # value box height vs the median of the card's value boxes (occlusion.py)
    glyph_height: Optional[float] = None  # value's digit height vs the median over the card's value boxes (occlusion.py)
    faint_trace: Optional[float] = None  # digit-tall marks fainter than print beside the value, text heights squared (occlusion.py)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class ParseResult:
    extraction: SoilReportExtraction
    notes: dict[str, FieldNote] = field(default_factory=dict)
    header_found: bool = False
    residual_skew_deg: float = 0.0
    # Where each committed value sits in the input image, (x0, y0, x1, y1), with
    # the boxes of its row's label words, and, when OCR joined the number and its unit into one word, the
    # number's part of that box ("number"). The parser never looks at pixels; the
    # reader uses these to check that the value is printed on clean paper.
    boxes: dict[str, dict] = field(default_factory=dict)


# --------------------------------------------------------------------------- rows


def residual_skew(tokens: list[Token], max_deg: float = 6.0) -> float:
    """Angle (degrees) that best lines the token centres up into rows.

    The image deskew works on pixels and can miss by a few degrees on a cut-off
    or perspective-warped card. Across a 1000 px table, 2 degrees is 35 px of
    drift: more than half a row, enough to pair one row's label with the next
    row's value. So the rows are re-levelled on the OCR boxes themselves: the
    angle whose projected centres pile up into the sharpest peaks wins.
    """
    if len(tokens) < 8:
        return 0.0
    med_h = statistics.median(t.h for t in tokens) or 1.0
    bin_h = max(med_h * 0.25, 1.0)
    best_score, best_deg = -1.0, 0.0
    steps = int(round(max_deg / 0.1))
    # Smallest angles first, and only a strictly better score replaces: a level
    # table stays exactly level.
    for i in sorted(range(-steps, steps + 1), key=abs):
        ta = math.tan(math.radians(i * 0.1))
        hist: dict[int, float] = {}
        for t in tokens:
            b = int((t.cy - ta * t.cx) // bin_h)
            hist[b] = hist.get(b, 0.0) + t.w
        score = sum(v * v for v in hist.values())
        if score > best_score * (1 + 1e-6):
            best_score, best_deg = score, round(i * 0.1, 1)
    return best_deg


def level_tokens(tokens: list[Token], angle_deg: float) -> list[Token]:
    """Shear token boxes so rows tilted by `angle_deg` become horizontal."""
    if not angle_deg:
        return tokens
    ta = math.tan(math.radians(angle_deg))
    out = []
    for t in tokens:
        dy = ta * t.cx
        out.append(Token(t.text, t.x0, t.y0 - dy, t.x1, t.y1 - dy, t.conf))
    return out


def level_fan(tokens: list[Token], gain: float = 1.05) -> list[Token]:
    """Straighten rows that fan out: in a photo taken at a slant the top rows tilt one way and the bottom rows another,
    so no single angle levels them all. Tries a tilt that changes evenly from top to bottom on tokens that are already
    level on average, and keep it only when the rows get clearly sharper: a flat scan is left alone."""
    if len(tokens) < 8:
        return tokens
    med_h = statistics.median(t.h for t in tokens) or 1.0
    bin_h = max(med_h * 0.25, 1.0)
    ys, xs = [t.cy for t in tokens], [t.cx for t in tokens]
    mid, half = (min(ys) + max(ys)) / 2, max((max(ys) - min(ys)) / 2, 1.0)
    x_mid = (min(xs) + max(xs)) / 2

    def drop(t: Token, a: float, b: float) -> float:
        return math.tan(math.radians(a + b * (t.cy - mid) / half)) * (t.cx - x_mid)

    def score(a: float, b: float) -> float:
        hist: dict[int, float] = {}
        for t in tokens:
            k = int((t.cy - drop(t, a, b)) // bin_h)
            hist[k] = hist.get(k, 0.0) + t.w
        # Neighbouring bins count half: a row that falls on the edge between two bins is still one row.
        return sum(v * (v + hist.get(k + 1, 0.0)) for k, v in hist.items())

    grid = sorted(((i * 0.2, j * 0.2) for i in range(-5, 6) for j in range(-10, 11)), key=lambda p: abs(p[0]) + abs(p[1]))
    base = score(0.0, 0.0)
    best, at = base, (0.0, 0.0)
    for a, b in grid:
        sc = score(a, b)
        if sc > best * (1 + 1e-6):
            best, at = sc, (a, b)
    if at == (0.0, 0.0) or best < gain * base:
        return tokens
    out = []
    for t in tokens:
        d = drop(t, *at)
        out.append(Token(t.text, t.x0, t.y0 - d, t.x1, t.y1 - d, t.conf))
    return out


def _heading(low: str) -> Optional[str]:
    """Column of a heading word standing alone, for finding the table on the page. "No." alone is no serial number
    here ("Mobile No."), and "Normal" is also a rating, so only its second word counts."""
    if _SNO_START_RE.match(low):
        return "sno"
    if low == "test":
        return "value"
    name = _header_col(low)
    return None if name == "sno" else name


def _table_only(tokens: list[Token]) -> list[Token]:
    """The tokens in the results table's own strip of the page, or all of them when no heading marks it.

    The government card prints the farmer's details beside the results. The two halves have rows of different heights,
    so a line across the page joins a result to somebody's farm size. The table's strip runs from its "Sr.No." or
    "Parameter" heading to its last heading on the right, a little wider further down for a slanted photo."""
    words = [(name, t) for t in tokens if (name := _heading(_norm(t.text).lower()))]
    best: tuple[int, list[Token]] = (0, [])
    for name, s in words:
        if name not in ("sno", "parameter"):
            continue
        line = [(other, t) for other, t in words
                if other in ("value", "unit", "rating", "range") and t.x0 > s.x0
                and abs(t.cy - s.cy) <= math.tan(math.radians(6)) * (t.cx - s.cx) + 1.2 * s.h]
        right: dict[str, Token] = {}
        for other, t in sorted(line, key=lambda p: p[1].x0):
            # "Level" of "Normal Level" reads as a second rating heading: the table goes on to it.
            if other not in right or (other == "rating" and t.x0 - right[other].x1 < 8 * s.h):
                right[other] = t
        rank = len(right) * 2 + (name == "sno")
        if "value" in right and len(right) >= 3 and rank > best[0]:
            best = (rank, [s, *right.values()])
    if not best[1]:
        return tokens
    s, last = best[1][0], max(best[1][1:], key=lambda t: t.x1)

    def inside(t: Token) -> bool:
        slack = s.h + 0.09 * abs(t.cy - s.cy)
        return s.x0 - slack <= t.cx <= last.x1 + 2 * slack
    return [t for t in tokens if inside(t)]


def _rows(tokens: list[Token]) -> list[list[Token]]:
    """Group tokens into text rows by vertical centre."""
    if not tokens:
        return []
    med_h = statistics.median(t.h for t in tokens) or 1.0
    rows: list[list[Token]] = []
    for t in sorted(tokens, key=lambda t: t.cy):
        if rows:
            row = rows[-1]
            cy = sum(r.cy for r in row) / len(row)
            if abs(t.cy - cy) <= 0.55 * med_h:
                row.append(t)
                continue
        rows.append([t])
    return [sorted(r, key=lambda t: t.x0) for r in rows]


def _norm(text: str) -> str:
    return text.strip().strip(":;|").strip()


_HEADER_WORDS = {"parameter": "parameter", "parameters": "parameter", "nutrient": "parameter",
                 "value": "value", "values": "value", "result": "value", "unit": "unit", "units": "unit",
                 "rating": "rating", "status": "rating", "remarks": "rating"}


def _header_col(word: str) -> Optional[str]:
    for name, rx in _HEADER_COLS.items():
        if rx.match(word):
            return name
    # One OCR slip in a header word ("Uunit", "Valuc") must not drop a column:
    # a missing unit column sends every unit to the rating column.
    if len(word) >= 4:
        close = difflib.get_close_matches(word, _HEADER_WORDS, n=1, cutoff=0.8)
        if close:
            return _HEADER_WORDS[close[0]]
    return None


def _joined(a: Token, b: Token) -> Token:
    return Token(a.text + b.text, a.x0, min(a.y0, b.y0), b.x1, max(a.y1, b.y1), min(a.conf, b.conf))


def _header_words(row: list[Token]) -> list[tuple[Optional[str], Token]]:
    """Header column of each word, joining a word OCR split in two ("Param" + "eter").

    A lost "Parameter" column sends every label to the S.No. column, where it is
    ignored, and a field silently goes missing or is taken from another line.
    """
    out: list[tuple[Optional[str], Token]] = []
    i = 0
    while i < len(row):
        t = row[i]
        low = _norm(t.text).lower()
        nxt = row[i + 1] if i + 1 < len(row) else None
        touching = nxt is not None and nxt.x0 - t.x1 < 0.8 * max(t.h, nxt.h)
        if _RANGE_JOINED_RE.match(low):
            out.append(("range", t))
            i += 1
            continue
        if touching and _RANGE_WORD_RE.match(low) and (
                _RANGE_TAIL_RE.match(_norm(nxt.text).lower())
                or difflib.get_close_matches(_norm(nxt.text).lower(), ("level", "range", "limit"), n=1, cutoff=0.8)):
            out.append(("range", _joined(t, nxt)))
            i += 2
            continue
        both = _SNO_PARAMETER_RE.match(low)
        if not both and touching and _SNO_PARAMETER_RE.match(low + _norm(nxt.text).lower()):
            t = _joined(t, nxt)
            low = _norm(t.text).lower()
            both = _SNO_PARAMETER_RE.match(low)
            i += 1
        if both:
            cut = t.x0 + (t.x1 - t.x0) * len(both.group(1)) / len(low)
            out.append(("sno", Token(both.group(1), t.x0, t.y0, cut, t.y1, t.conf)))
            out.append(("parameter", Token(both.group(2), cut, t.y0, t.x1, t.y1, t.conf)))
            i += 1
            continue
        name = _header_col(low)
        if name is None and nxt is not None:
            joined = _header_col(low + _norm(nxt.text).lower())
            if joined and _header_col(_norm(nxt.text).lower()) is None and touching:
                out.append((joined, _joined(t, nxt)))
                i += 2
                continue
        out.append((name, t))
        i += 1
    return out


def _header(rows: list[list[Token]]) -> tuple[Optional[int], dict[str, float]]:
    """Index of the results-table's last header row and the x-centre of each column.

    A card can print several tables with the same headings (main nutrients, then secondary nutrients). The results
    table is the one with our parameters under it; the number of recognised headings only settles a tie.
    """
    found: list[tuple[int, int, dict[str, float]]] = []
    named = []
    for row in rows:
        cols: dict[str, list[Token]] = {}
        for name, t in _header_words(row):
            if name:
                cols.setdefault(name, []).append(t)
        named.append(cols)
    for i, cols in enumerate(named):
        last = i
        for j in (i + 1, i + 2):
            # A narrow heading cell breaks in two: "Test" on this line, "Value" on the next. On a slanted photo
            # "Sr.No." and "Parameter" can fall on a lower line too.
            if "value" in cols or len(cols) < 2 or j >= len(rows) or not named[j]:
                break
            cols = {**{k: v for k, v in named[j].items() if k in ("sno", "parameter")}, **cols}
            values = named[j].get("value", [])
            heading = [t for v in cols.values() for t in v]
            if (len(values) == 1 and min(t.x0 for t in heading) < values[0].cx < max(t.x1 for t in heading)
                    and values[0].cy - statistics.mean(t.cy for t in heading) <= 2 * values[0].h):
                cols, last = {**cols, "value": values}, j
        score = len(cols)
        if "value" in cols and score >= 3:
            # "Test Value": the word "Test" sits left of "Value"; centre the column on both.
            # Any other heading printed twice belongs to a second block on the right ("Farmer's Details"); the
            # table's own is the first. Two value columns are averaged, so that neither can pass for the only one.
            found.append((score, last, {k: sum(t.cx for t in v) / len(v) if k == "value" else v[0].cx
                                        for k, v in cols.items()}))

    def under(k: int) -> int:
        end = found[k + 1][1] if k + 1 < len(found) else len(rows)
        fields = [_label_field(" ".join(_norm(t.text) for t in row if _classify(t.text) == "text"))
                  for row in rows[found[k][1] + 1:end]]
        return len({f[0] for f in fields if len(f) == 1})

    if not found:
        return None, {}
    k = max(range(len(found)), key=lambda k: (under(k), found[k][0], -k))
    return found[k][1], found[k][2]


def _column(t: Token, centres: dict[str, float]) -> Optional[str]:
    if not centres:
        return None
    cx = t.cx
    m = _NUM_UNIT_RE.match(_norm(t.text))
    if m and _classify(t.text) == "numunit":
        # "219.52kg/ha" is two cells OCR read as one word: the number says which column it starts in.
        cx = t.x0 + (t.x1 - t.x0) * len(m.group(1)) / len(_norm(t.text)) / 2
    return min(centres, key=lambda k: abs(centres[k] - cx))


# --------------------------------------------------------------------------- tokens


def _classify(text: str) -> str:
    w = _norm(text)
    if _NUM_RE.match(w):
        return "num"
    if _MALFORMED_NUM_RE.match(w):
        return "badnum"
    if _NUM_UNIT_RE.match(w) and _UNIT_RE.match(_NUM_UNIT_RE.match(w).group(2).strip()):
        return "numunit"
    if _UNIT_RE.match(w):
        return "unit"
    if re.sub(r"[^a-z]", "", w.lower()) in _RATING_WORDS and len(w) > 1:
        return "rating"
    return "text"


def _kinds(row: list[Token]) -> list[tuple[Token, str]]:
    """Kind of each word on a row. A number with a comparison sign, or one end of a "140 - 280", is a limit."""
    kinds = [_classify(t.text) for t in row]
    for i, t in enumerate(row):
        if kinds[i] not in ("num", "numunit"):
            continue

        def touches(j: int, mark: str) -> bool:
            if not 0 <= j < len(row) or not re.match(mark, row[j].text.strip()):
                return False
            a, b = (row[j], t) if j < i else (t, row[j])
            return b.x0 - a.x1 < t.h
        dash = r"^[–—-]$"
        ends = (touches(i + 1, dash) and i + 2 < len(row) and kinds[i + 2] in ("num", "numunit", "limit")
                and row[i + 2].x0 - row[i + 1].x1 < t.h)
        if _norm(t.text)[0] in "<>≤≥" or touches(i - 1, r"^[<>≤≥–—-]$") or ends:
            kinds[i] = "limit"
    return list(zip(row, kinds))


def _label_unit(f: str, label: str) -> Optional[str]:
    """The unit a card prints with the name, "Available Phosphorus (kg/ha)", or None."""
    for text in _LABEL_UNIT_RE.findall(label):
        if f in NUTRIENTS and canonical_unit(text):
            return text.strip()
        if re.sub(r"[\s.]", "", text.lower()) in DISPLAY_UNITS.get(f, ()):
            return text.strip()
    return None


def _to_float(text: str) -> float:
    return float(re.sub(r"^[<>≤≥]", "", _norm(text)))


def _label_field(label: str) -> list[str]:
    low = label.lower()
    return [f for f, rx in _LABEL_RE.items() if rx.search(low)]


def _rating_ok(field_name: str, canonical: float, printed: str) -> bool:
    lo, hi = RATING_CHART[field_name]
    tol = RATING_TOLERANCE
    if printed == "low":
        return canonical < lo * (1 + tol)
    if printed == "medium":
        return lo * (1 - tol) <= canonical <= hi * (1 + tol)
    if printed == "high":
        return canonical > hi * (1 - tol)
    return True  # a rating word we can't compare (e.g. "sufficient") never blocks


# --------------------------------------------------------------------------- main


def parse_tokens(tokens: list[Token], tau: float = DEFAULT_TAU) -> ParseResult:
    full_text = " ".join(t.text for t in tokens).lower()
    printed = _table_only(tokens)
    skew = residual_skew(printed)
    tokens = level_fan(level_tokens(printed, skew))
    on_image = {id(t): p for t, p in zip(tokens, printed)}  # levelling moves the words; the page did not move
    rows = _rows(tokens)
    header_idx, centres = _header(rows)

    if header_idx is not None:
        body = rows[header_idx + 1:]
        if any(_classify(t.text) in ("num", "numunit") for t in rows[header_idx]):
            # On a slanted photo the heading's second line ("Value") can fall on the level of the first result.
            body = [[t for t in rows[header_idx] if _heading(_norm(t.text).lower()) is None], *body]
    else:
        body = rows
    table: list[list[Token]] = []
    for row in body:
        row_text = " ".join(_norm(t.text) for t in row).lower()
        # Compact text too: OCR splits long words ("Recom" + "mendation").
        compact = re.sub(r"\s+", "", row_text)
        if ((_STOP_RE.search(row_text) or re.search(r"recommend|fertili[sz]erdose", compact))
                and not any(_classify(t.text) in ("num", "numunit") for t in row)):
            break  # the recommendation section repeats nutrient names with other numbers
        if header_idx is not None and _FERTILISER_TABLE_RE.search(compact):
            break
        if sum(bool(rx.search(row_text)) for rx in _NUTRIENT_NAME_RE.values()) >= 2:
            continue  # a recommendation or summary line, wherever it sits
        table.append(row)

    # Collect candidate rows per field.
    hits: dict[str, list[dict]] = {f: [] for f in FIELDS}
    for row in table:
        kinds = _kinds(row)
        # The label is the text left of the first value/unit token. Taking it by
        # column instead would drop a long label's tail, e.g. "(P2O5)", and with
        # it the oxide basis the conversion depends on.
        lead = row[0]
        boundary = None
        for t, k in kinds:
            if k not in ("num", "numunit", "unit", "badnum", "limit"):
                continue
            col = _column(t, centres)
            if centres and col not in ("value", "unit"):
                continue
            if not centres and t is lead and k == "num":
                continue  # S.No.
            boundary = t.x0 if boundary is None else min(boundary, t.x0)
        # "O5" of a split "P2 O5" looks like a malformed number; left of the
        # values it is part of the label.
        # A text token keeps its place in the label even when a long name spills
        # under the value header ("(P2O5)" sits nearer "Value" than "Parameter").
        # With no "Parameter" header the label sits nearest the S.No. column; text there
        # is the label (serial numbers are numbers).
        skip_cols = ("sno", "rating", "range") if "parameter" in centres or not centres else ("rating", "range")
        # A short name ("pH") printed at the left edge of its cell sits nearer to the serial number's heading than to
        # its own centred one. It is still the name when it stands right of the serial number. Text further left
        # belongs to another block of the card: "N. Raman" must not turn a row into nitrogen.

        def names(t: Token) -> bool:
            col = _column(t, centres)
            return col not in skip_cols or (col == "sno" and t.cx > centres["sno"]
                                            and not _SERIAL_RE.match(_norm(t.text)))
        label_toks = [t for t, k in kinds if (boundary is None or t.cx < boundary)
                      and ((k == "text" and names(t))
                           or (k == "badnum" and _column(t, centres) not in ("sno", "rating", "range", "value", "unit")))]
        label = " ".join(_norm(t.text) for t in label_toks).strip()
        if not label or _PRODUCT_RE.search(label.lower()):
            continue
        matched = _label_field(label)
        if len(matched) != 1:
            continue
        f = matched[0]

        nums: list[tuple[Token, float, Optional[str]]] = []
        bad: list[Token] = []
        limits: list[Token] = []
        units: list[str] = []
        ratings: set[str] = set()
        unit_tokens: list[Token] = []
        label_x1 = max(t.x1 for t in label_toks)
        if boundary is not None:
            label_x1 = min(label_x1, boundary)
        for t, k in kinds:
            col = _column(t, centres)
            w = _norm(t.text)
            if k in ("num", "numunit"):
                if centres and col not in ("value",):
                    continue  # S.No. or a stray number in another column
                if not centres and t.cx < label_x1:
                    continue  # S.No. left of the label
                if k == "numunit":
                    m = _NUM_UNIT_RE.match(w)
                    nums.append((t, float(m.group(1)), m.group(2).strip()))
                else:
                    nums.append((t, _to_float(w), None))
            elif k == "limit":
                limits.append(t)
            elif k == "badnum":
                if not centres or col == "value":
                    bad.append(t)
            elif k == "unit":
                # A unit word is unambiguous by its text; take it from any column
                # right of the label, so a misread "Unit" header can't lose it. The reference column
                # has units of its own.
                if not centres or col not in ("sno", "parameter", "range"):
                    units.append(w)
                    unit_tokens.append(t)
            elif k == "rating":
                if not centres or col == "rating":
                    ratings.add(_RATING_WORDS[re.sub(r"[^a-z]", "", w.lower())])
        rating = next(iter(ratings)) if len(ratings) == 1 else None
        unit = " ".join(units).strip() or None
        if unit and re.fullmatch(r"[-—–]", unit):
            unit = None
        printed = _label_unit(f, label)
        if printed and unit is None:
            unit = printed
        elif printed and canonical_unit(printed) != canonical_unit(unit):
            unit = f"{unit} / {printed}"  # two different units on one row: no unit, so the reader asks
        hits[f].append({"label": label, "nums": nums, "bad": bad, "limits": limits, "unit": unit, "rating": rating,
                        "label_toks": label_toks, "unit_tokens": unit_tokens,
                        "rating_conflict": len(ratings) > 1})

    extraction_fields: dict[str, ExtractedValue] = {}
    notes: dict[str, FieldNote] = {}
    boxes: dict[str, dict] = {}

    def image_box(t: Token) -> tuple[float, float, float, float]:
        p = on_image[id(t)]
        return (p.x0, p.y0, p.x1, p.y1)

    for f in FIELDS:
        cands = hits[f]
        if not cands:
            extraction_fields[f] = ExtractedValue(printed_label=None, value=None, unit=None, legible=True)
            notes[f] = FieldNote(state=abstain.State.ABSENT.value)
            continue
        if len(cands) > 1:
            label = cands[0]["label"]
            # The unit starts the answer box, so it is kept only when every row prints the same one.
            sure = not any(_weak(f, c, tau) for c in cands)
            same = sure and len({canonical_unit(c["unit"] or "") for c in cands}) == 1
            # So does the label, which says whether the number is P or P2O5.
            one = f not in NUTRIENTS or (sure and len({printed_basis(f, c["label"], c["unit"]) for c in cands}) == 1)
            extraction_fields[f] = ExtractedValue(printed_label=label if one else None, value=None,
                                                  unit=cands[0]["unit"] if same else None, legible=False)
            notes[f] = FieldNote(state="flagged", reason="competing_values",
                                 detail=f"parameter printed on {len(cands)} rows",
                                 source_text=" | ".join(c["label"] for c in cands))
            continue
        c = cands[0]
        ev, note = _decide(f, c, tau)
        extraction_fields[f] = ev
        notes[f] = note
        if note.state == "value":
            word = c["nums"][0][0]
            boxes[f] = {"value": image_box(word), "label": [image_box(t) for t in c["label_toks"]]}
            joined = _NUM_UNIT_RE.match(_norm(word.text))
            if joined:                   # "160.19kg/ha": the number's own part, without the unit
                x0, y0, x1, y1 = boxes[f]["value"]
                share = (len(joined.group(1)) - 0.5) / len(_norm(word.text))   # half a character short of the unit
                boxes[f]["number"] = (x0, y0, x0 + share * (x1 - x0), y1)

    matched_fields = sum(1 for f in FIELDS if hits[f])
    is_report = matched_fields >= 3 and "soil" in full_text
    issuer = None
    if "soil health card" in full_text:
        issuer = "Soil Health Card"
    elif "soil test" in full_text:
        issuer = "Soil test report"
    sample_date = None
    m = _DATE_RE.search(full_text)
    if m:
        sample_date = m.group(0)

    extraction = SoilReportExtraction(is_soil_test_report=is_report, issuer=issuer, sample_date=sample_date,
                                      **extraction_fields)
    return ParseResult(extraction=extraction, notes=notes, header_found=header_idx is not None,
                       residual_skew_deg=skew, boxes=boxes)


def _weak(f: str, c: dict, tau: float) -> bool:
    """A nutrient row whose label or unit was read below the confidence limit."""
    return f in NUTRIENTS and min(t.conf for t in c["label_toks"] + c["unit_tokens"]) < tau


def _decide(f: str, c: dict, tau: float) -> tuple[ExtractedValue, FieldNote]:
    label, nums, bad, unit, rating = c["label"], c["nums"], c["bad"], c["unit"], c["rating"]
    shown = label
    if _weak(f, c, tau):
        # Also for the refusals below: an uncertain unit, or an uncertain "P" that may be P2O5, must not start the answer box.
        shown = unit = None

    def refuse(reason: str, detail: str, candidate=None, conf=None) -> tuple[ExtractedValue, FieldNote]:
        abstain.flagged(reason)  # validates the reason code against the shared closed set
        return (ExtractedValue(printed_label=shown, value=None, unit=unit, legible=False),
                FieldNote(state="flagged", reason=reason, detail=detail, candidate=candidate,
                          confidence=conf, printed_rating=rating, source_text=label))

    if bad and not nums:
        return refuse("invalid_input", f"malformed number {bad[0].text!r}")
    if bad:
        return refuse("competing_values", "a number and a malformed number on one row")
    if not nums:
        return refuse("low_confidence", "label found, no value read"
                      + (", only the limits of a rating chart" if c["limits"] else ""))
    if len(nums) > 1:
        return refuse("competing_values", "two numbers in the value column: "
                      + ", ".join(f"{v:g}" for _, v, _ in nums))
    tok, value, inline_unit = nums[0]
    if f in NUTRIENTS and inline_unit and unit:
        inline = canonical_unit(inline_unit)
        if inline is None or inline != canonical_unit(unit):
            # Do not prefill either unit when the printed sources conflict.
            unit = None
            return refuse("unit_unresolved", "inline and column units cannot be reconciled")
    if c["rating_conflict"]:
        return refuse("competing_values", "multiple different ratings on this row")
    if inline_unit and not unit:
        unit = inline_unit
    if f in NUTRIENTS and printed_basis(f, label, unit) is None:
        # "Potash" is used for K2O in fertilisers and for K in soil reports, and the small digits of P₂O₅ are easily lost.
        # The two differ by 1.2 and 2.3 times, so neither is assumed.
        both = "K or K2O" if f == "potassium" else "P or P2O5"
        return refuse("unit_unresolved", f"“{label}” can mean {both}, and the reader can't tell which", value,
                      round(tok.conf, 3))
    confidence = tok.conf
    if f in NUTRIENTS:
        weakest = min(t.conf for t in c["label_toks"] + c["unit_tokens"])
        if weakest < tau:
            unit = None  # an inline unit may have filled it
            return refuse("low_confidence", "uncertain nutrient label or unit",
                          conf=round(min(confidence, weakest), 3))
        confidence = min(confidence, weakest)
    if tok.conf < tau:
        return refuse("low_confidence", f"OCR confidence {tok.conf:.2f} < {tau:.2f}", value, round(tok.conf, 3))

    conf = round(confidence, 3)
    if f in DISPLAY_RANGE:
        lo, hi = DISPLAY_RANGE[f]
        if not lo <= value <= hi:
            return refuse("out_of_range", f"{value:g} is outside {lo:g}-{hi:g} for {f}; likely a misread "
                          "decimal point or a value from another row", value, conf)
        allowed = DISPLAY_UNITS.get(f)
        if allowed is not None:
            key = re.sub(r"[\s.]", "", (unit or "").lower())
            if not key:
                return refuse("unit_unresolved", "no unit read on this row", value, conf)
            if key not in allowed:
                return refuse("unit_unresolved", f"unit {unit!r} is not a unit for {f}", value, conf)

    if f in NUTRIENTS:
        if not unit:
            # kg/ha, kg/acre and ppm differ by up to 2.47x: never assume one.
            return refuse("unit_unresolved", "no unit read on this row", value, conf)
        if canonical_unit(unit) is None:
            return refuse("unit_unresolved", f"unit {unit!r} not recognised", value, conf)
        n = normalize_nutrient(f, ExtractedValue(printed_label=label, value=value, unit=unit, legible=True),
                               confirmed=True)
        lo, hi = PLAUSIBLE[f]
        # A printed 0 is read as 0: it stands for "not analysed" and the plan asks about it (normalize.py).
        if n.value is not None and value != 0 and not lo <= n.value <= hi:
            return refuse("out_of_range", f"{value:g} {unit} (= {n.value:g} kg/ha) is outside the plausible "
                          f"{lo:g}-{hi:g} kg/ha", value, conf)
        if rating in ("low", "medium", "high"):
            if n.value is not None and not _rating_ok(f, n.value, rating):
                return refuse("out_of_range",
                              f"printed rating {rating!r} disagrees with {value:g} {unit} "
                              f"(= {n.value:g} kg/ha); likely a misread decimal point",
                              value, conf)

    return (ExtractedValue(printed_label=label, value=value, unit=unit, legible=True),
            FieldNote(state="value", confidence=conf, printed_rating=rating, source_text=label))
