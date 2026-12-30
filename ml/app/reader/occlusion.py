"""Refuse a value printed under a smudge, stain, stamp, shadow or glare.

OCR confidence scores how well glyph shapes match the recogniser's alphabet. It
says nothing about the page under them. A translucent smudge leaves enough ink
contrast for PP-OCR to read "40.8" at confidence 1.0 (TEST_REPORT #17), and a
digit half under the same smudge can be misread with the same confidence. So
before a value is committed, the reader measures the page at the value twice.

The physics. A layer of opacity a and grey g over paper P and ink I leaves

    P' = a*g + (1 - a)*P        I' = a*g + (1 - a)*I

Lighting multiplies every pixel by L(x, y), which changes slowly across a row.

Test 1, paper (catches a patch over part or all of the value). The page is cut
into squares about one digit wide (0.35 text heights). Ink fills under 88% of
any such square, so a square's 88th-percentile grey is its paper level, and a
patch of at least that size anywhere on the value, at any height, darkens its
square. The darkest square is divided by the paper 1 to 3 text heights left and
right on the row (their mean when they agree, which cancels lighting; the
brighter side when they don't, so a dark cell beside the value can't pass for
paper). Clean paper scores about 1 and a smudge a*g/P + (1 - a).

Test 2, ink contrast (catches what test 1 can't: a smudge wide enough to cover
the paper on both sides as well, and pale layers such as glare, dust or
correction fluid, which don't darken the paper). (P' - I') / P' falls with any
translucent layer, by a factor (1 - a)*P / P'. Lighting cancels in the ratio.
The value's contrast is divided by the median contrast of the card's labels, so
a faded or low-contrast print is compared with itself.

Test 3, the box itself (catches a patch that made OCR read only part of the
value). Under a smudge over its last digit or lower half, OCR can return the
part it could still read, at full confidence and with a box around that part
only: "57.2" came back as "57", "193" as "103" (stress test, 8 Dec). So the
squares of test 1 also run over the text height OCR left out (a box shorter
than the row's label grows by the difference), and two more checks look
around the box: ink next to it, left or right, that no OCR word explains
(darker than 0.65 of the row's paper, at least 0.03 text heights squared, not a
table rule), and a patch brighter than the paper (a square's median over 1.09
of the row's paper: correction fluid or glare on a tinted cell). Ink seen
through a layer is fainter than 0.65 of the paper, so a third check looks for
digit-tall traces fainter than print beside the box (local contrast over 0.05
against the paper around them, at least 0.35 text heights tall, at least 0.02
text heights squared): "19.4" came back as "19" with ".4" under a white layer
on grey paper, its trace still 0.19 darker than the layer.

Test 4, the value against its own paper and its own column (catches what test
3 misses on dim or tinted paper, stress test on fresh cards, 8 Dec). Under a
grey patch on dim paper the hidden digit's ink, a*g + (1 - a)*I, is lighter than
0.65 of the paper, and the patch scores above 0.70 against the row: "12.1" came
back as "12" and passed. But the patch is darker than the paper inside the
value's own box, which is the same cell: the darkest digit-sized square beside
the box (from 0.12 text heights out, where a dropped digit sits) must score at
least 0.88 of the box's paper (its 90th percentile), and its brightest at most
1.06 (correction fluid). Clean values on synthetic cards score 0.93 to 1.04: a
tinted cell is tinted on both sides of the box edge, so the ratio cancels it.
And every value on a card is printed in one font, so OCR's boxes around them
are as tall as each other: a box under 0.88 of the median value box on the
card (at least 3 of them) read only part of the digits' height ("430" came back
as "420" with its lower half whited out). Clean values score 0.92 and up.
OCR pads its boxes, so the digits themselves are measured too: the rows that
hold their ink must span at least 0.85 of the card's median ("186" came back as
"196" with its lower half under a white layer on white paper, its box at 0.95
and its digits at 0.54). Clean values score 0.94 to 1.06.

Test 5, OCR's confidence under a layer. A light layer leaves the value
legible and passes tests 1 to 4, but the recogniser's confidence is calibrated
on clean print: under one, "7.4" came back as "8" at 0.89 and "399" as "396" at
0.84 (stress test, 8 Dec). Clean values on synthetic cards read at 0.996 or more
(1st percentile). So a value on paper under 0.90 of the row's, or with ink
under 0.80 of the labels', needs OCR confidence of at least 0.97. A tinted cell
also scores under 0.90; on clean cards that costs about 1 value in 270.

OCR sometimes joins a number and its unit into one word ("160.19kg/ha"). The
unit's clean letters would then stand in for the digits: with the lower half of
"160.19" under a grey band on dim paper, the word came back as "160.10kg/ha" at
confidence 1.0, and the ink test found its ink in the feet of "kg/ha" (smudge
test, 24 Dec). So the ink of test 2 and the digit height of test 4 are measured
on the number's part of the word too, and the lower ink counts.

Two things that stand right beside a value on the government card are not
layers, and the tests that look around the box leave them out. The first is the
table's vertical line, which the value nearly touches: it is taken off only
where it runs on past the value's rows, straight, thin and unbroken, which no
digit does (lift_rules). The second is the unit, when OCR read exactly a unit:
test 4 looks at the paper up to that word and not through it. A smudge over the
line or the unit is still seen, because its dark paper stays.

A value is kept only if test 1 scores at least 0.70, test 2 at least 0.50,
test 3 finds no unexplained ink, faint trace or bright patch, test 4 passes,
and test 5 finds no layer or OCR is confident through it.
A value either test can't measure is refused: missing evidence is not
evidence of a clean page. Measured spread on synthetic cards: see
ml/eval/results/ (occlusion sweep) and docs/TEST_REPORT.md.

Not caught (by design or physics): a whole digit whited out on white or near-
white paper (under a white layer at 0.95 the digit keeps a local contrast of
0.04, and the layer is within 1.07 of the paper: both inside what clean paper
does), a mark thinner than about a third of a digit (it looks like a
stroke), an opaque mark that erases a decimal point without darkening a
digit-sized square, and stamp or pen strokes that cover under 12% of every
square. The parser's range and printed-rating cross-checks are the
next line of defence there.

A refused value goes back to the farmer as a question, which costs one tap. A
committed wrong value costs a wrong fertiliser dose.
"""
from __future__ import annotations

import math
import re
from typing import Optional

import cv2
import numpy as np

from ..soil.models import ExtractedValue, SoilReportExtraction
from ..soil.normalize import canonical_unit
from .parse import FieldNote, ParseResult

OCCLUDED_RATIO = 0.70   # test 1: refuse below this
CONTRAST_RATIO = 0.50   # test 2: refuse a value whose ink contrast is under this share of the labels'
DIGIT_WIDTH = 0.35      # paper is judged over squares this many text heights wide: about one digit
PAPER_PCT = 88          # a square's paper level: ink covers less than this share of any digit-sized square
NEAR = 1.0              # squares run from this far left of the value box to this far right, in text heights
                        # (= REF_GAP: no strip between the squares and the reference paper goes unread)
REF_GAP = 1.0           # reference windows start this many text heights from the value box...
REF_SPAN = 2.0          # ...and run for this many
SIDES_AGREE = 0.85      # left and right paper closer than this: lighting; further apart: a dark cell or patch
V_SLACK = 0.1           # squares run this many text heights above and below the box (plus any height OCR left out)
LOST = 0.15             # a box this much shorter than the row's label (share of its height) lost part of the value
INK_LEVEL = 0.65        # test 3: a pixel darker than this share of the row's paper is ink
STRAY_AREA = 0.03       # test 3: unexplained ink next to the value, in text heights squared, refused from here
STRAY_LEFT, STRAY_RIGHT = 0.6, 1.0   # where test 3 looks for ink OCR skipped, in text heights from the box
BRIGHT_RATIO = 1.09     # test 3: a digit-sized square this much brighter than the row's paper is a patch
EXTENT_LEVEL = 0.85     # a pixel darker than this share of its box's paper counts toward the glyphs' rows
SIDE_GAP = 0.12         # test 4 looks beside the box from this far out (a tight box clips its glyphs this much)
SIDE_DARK = 0.88        # test 4: paper beside the value darker than this share of the value's own paper is a patch
SIDE_BRIGHT = 1.06      # test 4: ...and brighter than this share is correction fluid
SHORT_BOX = 0.88        # test 4: a value box shorter than this share of the card's median value box lost height
SHORT_MIN_BOXES = 3     # the median needs at least this many value boxes on the card
SHORT_GLYPHS = 0.85     # test 4: digits shorter than this share of the card's median digit height lost their top or foot
FAINT_LEVEL = 0.05      # test 3: a trace this much darker than the paper around it (local contrast)...
FAINT_PRINT = 0.35      # ...with no pixel this dark (print is darker: the stray-ink test judges it)...
FAINT_TALL = 0.35       # ...and at least this many text heights tall (a digit's trace, not paper grain)...
FAINT_AREA = 0.02       # ...is refused from this area, in text heights squared, beside the box
RULE_WIDTH = 0.3        # a table's vertical line is no wider than this, in text heights...
RULE_PAST = 0.6         # ...runs on past the value's rows by this much, above or below (no digit does)...
RULE_COVER = 0.95       # ...without a gap...
RULE_TILT = 0.12        # ...and leans at most this much (7 degrees) in a slanted photo
LAYER_PAPER = 0.90      # test 5: a value on paper darker than this share of the row's...
LAYER_INK = 0.80        # ...or with ink fainter than this share of the labels' (a layer that passed tests 1 to 4)...
LAYER_CONF = 0.97       # ...needs at least this OCR confidence: under a layer OCR misreads at 0.83 to 0.89


def _box(gray: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> Optional[np.ndarray]:
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        return None
    h, w = gray.shape[:2]
    a, b = max(0, int(round(x0))), min(w, int(round(x1)))
    c, d = max(0, int(round(y0))), min(h, int(round(y1)))
    if b - a < 2 or d - c < 2:
        return None
    return gray[c:d, a:b]


def _whole_box(gray: np.ndarray, box) -> bool:
    """The OCR box is finite and lies entirely on the image: a clipped box is partial evidence."""
    if box is None or len(box) != 4 or not all(math.isfinite(v) for v in box):
        return False
    x0, y0, x1, y1 = box
    h, w = gray.shape[:2]
    return 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h


def _row(gray: np.ndarray, box, text_h: Optional[float]):
    """(h, y_top, y_bottom) for a value box: the text height to judge squares by, and the rows to search.

    A smudge over the lower or upper part of a value can leave OCR a box around the rest only, so a
    box shorter than the row's label is searched over the height it lost, above and below.
    None when the box is not evidence (off the image, a sliver).
    """
    if not _whole_box(gray, box):
        return None
    x0, y0, x1, y1 = box
    hb = y1 - y0
    tv = text_h if text_h and math.isfinite(text_h) and text_h > 1 else None
    # The label's height; a smudge can stretch the value's own box. If the label is much taller
    # than the value (it wrapped onto two lines), the value's box is the better guess.
    h = tv if tv and tv <= 1.3 * hb else hb
    if hb < 8 or (tv and hb < 0.4 * tv):
        return None                     # a sliver of a box, not a word: no evidence either way
    lost = min(tv - hb, 1.2 * hb) if tv and tv - hb > LOST * tv else 0.0
    v = lost + V_SLACK * h
    return h, y0 - v, y1 + v


def _ref_paper(gray: np.ndarray, box, h: float) -> Optional[float]:
    """The row's paper level beside the value: 1 to 3 text heights left and right of the box."""
    x0, y0, x1, y1 = box
    refs = []
    for lo, hi in ((x0 - (REF_GAP + REF_SPAN) * h, x0 - REF_GAP * h),
                   (x1 + REF_GAP * h, x1 + (REF_GAP + REF_SPAN) * h)):
        side = _box(gray, lo, y0, hi, y1)
        # Under half a window left (value near the page edge): not a fair sample.
        if side is not None and side.shape[1] >= 0.5 * REF_SPAN * h:
            refs.append(float(np.median(side)))
    if not refs:
        return None
    # Light changes slowly along a row, so the two sides agree and their mean is what clean paper
    # under the value would read. When they disagree, one side is a dark cell or a patch, and the
    # brighter side is the paper.
    ref = max(refs) if min(refs) < SIDES_AGREE * max(refs) else sum(refs) / len(refs)
    return ref if ref >= 1.0 else None


def measure(gray: np.ndarray, box, text_h: Optional[float] = None, explained=()) -> Optional[dict]:
    """Test 1 and test 3 for one value box. None when the page can't be measured.

    `explained` are boxes of other OCR words (labels, units, ratings): ink inside them is accounted
    for. Returns paper (darkest square / row paper), bright (brightest square / row paper) and
    stray (unexplained ink next to the box, in text heights squared).
    """
    row = _row(gray, box, text_h)
    if row is None:
        return None
    h, ya, yb = row
    x0, y0, x1, y1 = box
    ref = _ref_paper(gray, box, h)
    # From a little left of the value to a little right of it, and over the height OCR may have
    # left out: OCR can drop a digit or the lower half of the digits under a patch, and then the
    # patch is just outside the box it returns.
    crop = _box(gray, x0 - NEAR * h, ya, x1 + NEAR * h, yb)
    if crop is None or ref is None:
        return None
    k = max(2, int(round(DIGIT_WIDTH * h)))
    paper = _square_level(crop, k, PAPER_PCT, brightest=False) / ref
    bright = _square_level(crop, k, 50, brightest=True) / ref
    return {"paper": paper, "bright": bright, "stray": _stray_ink(gray, box, h, ya, yb, ref, explained)}


def paper_ratio(gray: np.ndarray, box: tuple[float, float, float, float],
                text_h: Optional[float] = None) -> Optional[float]:
    """Darkest digit-wide window of paper at the value, relative to the paper beside it on the row.

    `text_h` is the row's text height (the label's box height). A smudge can stretch the value's
    own OCR box, so that is only the fallback. None when it can't be measured (box off the image,
    no paper on either side).
    """
    m = measure(gray, box, text_h)
    return m["paper"] if m else None


def _local_contrast(crop: np.ndarray, h: float, around: float = 0.3) -> np.ndarray:
    """How much darker each pixel is than the paper around it (a closing over `around` text heights), as a share."""
    crop = cv2.GaussianBlur(crop.astype(np.float32), (0, 0), 1.0)
    ks = max(3, int(round(around * h)) | 1)
    bg = cv2.morphologyEx(crop, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (ks, ks)))
    return (bg - crop) / np.maximum(bg, 1.0)


def lift_rules(gray: np.ndarray, box, h: float) -> np.ndarray:
    """The page with the table's vertical lines beside the value taken off, for the tests that look there.

    The government card prints a value right against the line of its unit cell. What tells that line from a digit is
    its length: it crosses the whole table, so it runs on past the value's rows, straight, thin and unbroken, while a
    "1" ends with its row and there is paper before the next one. A photo tilts it by a few degrees, so each tilt is
    tried. Only the line's own width is filled, with the brighter of its two sides: a digit or a smudge that touches
    it stays, and where a smudge covers the line both sides are dark, so the line's place stays dark too."""
    if not (_whole_box(gray, box) and h and math.isfinite(h) and h >= 8):
        return gray
    x0, y0, x1, y1 = box
    H, W = gray.shape[:2]
    past, pad = RULE_PAST * h, 0.4 * h
    X0, X1 = int(max(0, x0 - STRAY_LEFT * h - pad)), int(min(W, x1 + STRAY_RIGHT * h + pad))
    Y0, Y1 = int(max(0, y0 - past)), int(min(H, y1 + past))
    top, bottom = int(round(y0)) - Y0, min(int(round(y1)), H) - Y0
    if X1 - X0 < 8 or bottom - top < 8:
        return gray
    # Paper from further around than a digit's trace needs: a line squeezed in between two words must not fade.
    dark = _local_contrast(gray[Y0:Y1, X0:X1], h, around=1.0) > FAINT_LEVEL
    near = cv2.dilate(dark.astype(np.uint8), np.ones((1, 3), np.uint8)).astype(bool)
    n_rows, n_cols = dark.shape
    mid, cols = (top + bottom) / 2, np.arange(n_cols)
    out, patch = None, None
    # OCR's box starts a little above the digits, and there the line of the first result can end in the heading's band.
    spare = int(0.15 * h)
    for rows in (np.arange(0, bottom - spare), np.arange(top + spare, n_rows)):
        if len(rows) < (bottom - top - spare) + 0.8 * past:
            continue                     # the page ends here: nothing to see the line run on into
        found: list[tuple[float, float, int]] = []
        for slope in np.linspace(-RULE_TILT, RULE_TILT, 25):
            at = cols[None, :] + np.round(slope * (rows - mid)).astype(int)[:, None]
            ok = (at >= 0) & (at < n_cols)
            cover = (near[rows[:, None], np.clip(at, 0, n_cols - 1)] & ok).mean(axis=0)
            found += [(float(cover[x]), float(slope), int(x)) for x in np.flatnonzero(cover >= RULE_COVER)]
        done: list[int] = []
        for cover, slope, x in sorted(found, key=lambda f: (-f[0], abs(f[1]))):
            if x0 - X0 <= x <= x1 - X0 or any(abs(x - d) <= 0.3 * h for d in done):
                continue
            reach = []
            for r in rows:
                c = min(max(x + int(round(slope * (r - mid))), 0), n_cols - 1)
                c = next((k for k in (c, c - 1, c + 1) if 0 <= k < n_cols and dark[r, k]), None)
                if c is None:
                    continue
                a = b = c
                while a > 0 and dark[r, a - 1]:
                    a -= 1
                while b < n_cols - 1 and dark[r, b + 1]:
                    b += 1
                off = x + slope * (r - mid)
                reach.append((off - a, b - off))
            # The line's width where nothing touches it: between the rows of text.
            left, right = (float(np.percentile([p[k] for p in reach], 15)) for k in (0, 1))
            if left + right + 1 > max(RULE_WIDTH * h, 4):
                continue                 # as wide as a digit: a smudge's edge, not a line
            done.append(x)
            if out is None:
                out = gray.copy()
                patch = out[Y0:Y1, X0:X1]
            for r in rows:
                c = x + slope * (r - mid)
                a, b = int(math.floor(c - left)) - 1, int(math.ceil(c + right)) + 1
                if a - 1 < 0 or b + 1 >= n_cols:
                    continue
                patch[r, a:b + 1] = max(patch[r, a - 1], patch[r, b + 1])
    return gray if out is None else out


def _stray_ink(gray, box, h, ya, yb, ref, explained) -> float:
    """Ink beside the value box that no OCR word accounts for, in text heights squared.

    Looks from STRAY_LEFT text heights left of the box to STRAY_RIGHT right of it, over the rows
    `ya`..`yb`. Each blob is judged whole first: one that reaches into the box is the value's own
    glyph overrunning a tight box, and table rules (as tall as the strip and thin, or as wide and
    flat) are not digits. Only then is ink inside other words' boxes discounted: cutting the blobs
    at those boxes first would chop a rule into pieces that no longer look like a rule. A strip that
    runs off the image counts as clean: the box itself is already known to lie on the image.
    """
    x0, y0, x1, y1 = box
    H, W = gray.shape[:2]
    pad = 0.08 * h
    into = 0.3 * h                                      # how far into the box a blob is followed
    total = 0.0
    # A blob counts as the value's own glyph only if it has pixels inside the box itself (1 px
    # for rounding): a digit OCR left out can sit 2 or 3 px past the box edge.
    for lo, hi, inside in ((x0 - STRAY_LEFT * h, x0 + into, lambda xs: xs > x0 - 1.0),
                           (x1 - into, x1 + STRAY_RIGHT * h, lambda xs: xs < x1 + 1.0)):
        a, b = max(0, int(round(lo))), min(W, int(round(hi)))
        c, d = max(0, int(round(ya))), min(H, int(round(yb)))
        if b - a < 2 or d - c < 2:
            continue
        ink = (gray[c:d, a:b] < INK_LEVEL * ref).astype(np.uint8)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        cols_inside = inside(np.arange(a, b))
        strip_w = int((~cols_inside).sum())
        stray = np.zeros(n, bool)
        for i in range(1, n):
            w, hh = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
            cx0 = stats[i, cv2.CC_STAT_LEFT]
            if cols_inside[cx0:cx0 + w].any() and (lab[:, cols_inside] == i).any():
                continue                                 # reaches into the box: the value's own glyph
            if hh >= 0.9 * (d - c) and w <= 0.2 * h:     # a vertical rule across the whole strip
                continue
            if w >= 0.9 * strip_w and hh <= 0.2 * h:     # a horizontal rule
                continue
            stray[i] = True
        left = stray[lab]
        for e in explained:
            if e is None or len(e) != 4 or not all(math.isfinite(v) for v in e):
                continue
            ex0, ey0, ex1, ey1 = (int(round(e[0] - pad)) - a, int(round(e[1] - pad)) - c,
                                  int(round(e[2] + pad)) - a, int(round(e[3] + pad)) - c)
            left[max(0, ey0):max(0, ey1), max(0, ex0):max(0, ex1)] = False
        total += float(left.sum()) / (h * h)
    return total


def side_paper(gray: np.ndarray, box, h: float, units=()) -> Optional[tuple[float, float]]:
    """Test 4: (darkest, brightest) digit-sized square of paper right beside the box, as shares of the
    paper inside the box (its 90th percentile). Looks STRAY_RIGHT text heights right and STRAY_LEFT
    left, over the box's rows, from SIDE_GAP out. `units` are the boxes of units OCR read exactly ("kg/ha"):
    a number printed right against its unit has only the gap between them beside it, so the right side ends
    there, and the unit's own letters are not taken for dark paper. None when no side can be measured or the
    box has no paper."""
    x0, y0, x1, y1 = box
    inner = _box(gray, x0, y0, x1, y1)
    if inner is None:
        return None
    own = float(np.percentile(inner, 90))
    if own < 1.0:
        return None
    k = max(2, int(round(DIGIT_WIDTH * h)))
    dark, bright = [], []
    right = x1 + STRAY_RIGHT * h
    unit = min((u[0] for u in units if u[0] > x1 - SIDE_GAP * h and u[1] < y1 and u[3] > y0), default=right)
    for a, b, least in ((x1 + SIDE_GAP * h, min(right, unit), 2 if unit < right else k),
                        (x0 - STRAY_LEFT * h, x0 - SIDE_GAP * h, k)):
        crop = _box(gray, a, y0, b, y1)
        if crop is None or crop.shape[0] < k or crop.shape[1] < least:
            continue                     # runs off the page or too narrow: nothing printed there to hide
        dark.append(_square_level(crop, k, PAPER_PCT, brightest=False) / own)
        bright.append(_square_level(crop, k, 50, brightest=True) / own)
    return (min(dark), max(bright)) if dark else None


def faint_trace(gray: np.ndarray, box, h: float, explained=()) -> Optional[float]:
    """Test 3: area, in text heights squared, of digit-tall traces beside the box that are fainter
    than print: a digit seen through a layer of correction fluid or a smudge that OCR left out.

    Looks where test 4 looks (SIDE_GAP to STRAY_RIGHT text heights right, STRAY_LEFT left, over the
    box's rows). Local contrast is measured against a closing of the paper (a square 0.3 text
    heights wide), so a lighting gradient or a tinted cell doesn't count. A trace counts when its
    contrast passes FAINT_LEVEL, no pixel of it reaches FAINT_PRINT, it is at least FAINT_TALL text
    heights tall (paper grain and JPEG specks are not), it is not a table rule, and no OCR word
    accounts for it. Under a layer of opacity a, a digit of ink I on paper P keeps a local contrast
    of (1 - a)(P - I) / (a g + (1 - a) P): 0.10 under a white layer at 0.88 on grey paper, 0.04 at
    0.95, which no test can tell from paper. None when neither side is on the page."""
    if not (math.isfinite(h) and h > 0 and len(box) == 4 and all(math.isfinite(v) for v in box)):
        return None
    H, W = gray.shape[:2]
    x0, y0, x1, y1 = box
    pad = 0.4 * h
    X0, X1 = int(max(0, x0 - STRAY_LEFT * h - pad)), int(min(W, x1 + STRAY_RIGHT * h + pad))
    Y0, Y1 = int(max(0, y0 - pad)), int(min(H, y1 + pad))
    if X1 - X0 < 3 or Y1 - Y0 < 3:
        return None
    rel = _local_contrast(gray[Y0:Y1, X0:X1], h)
    total, seen = 0.0, False
    p = 0.08 * h
    for rx0, rx1 in ((x1 + SIDE_GAP * h, x1 + STRAY_RIGHT * h), (x0 - STRAY_LEFT * h, x0 - SIDE_GAP * h)):
        a, b = max(int(round(rx0)) - X0, 0), min(int(round(rx1)) - X0, rel.shape[1])
        c, d = max(int(round(y0)) - Y0, 0), min(int(round(y1)) - Y0, rel.shape[0])
        if b - a < 2 or d - c < 2:
            continue                     # runs off the page: nothing printed there to hide
        seen = True
        r = rel[c:d, a:b]
        n, lab, st, _ = cv2.connectedComponentsWithStats((r > FAINT_LEVEL).astype(np.uint8), connectivity=8)
        if n <= 1:
            continue
        strongest = np.zeros(n)
        np.maximum.at(strongest, lab.ravel(), r.ravel())
        keep = np.zeros(n, bool)
        for i in range(1, n):
            w, hh = st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT]
            if strongest[i] >= FAINT_PRINT or hh < FAINT_TALL * h:
                continue                 # print (the stray-ink test's), or a speck
            if (hh >= 0.9 * (d - c) and w <= 0.12 * h) or (w >= 0.9 * (b - a) and hh <= 0.12 * h):
                continue                 # a rule
            keep[i] = True
        mask = keep[lab]
        for e in explained:              # words OCR read are not hidden digits
            ex0, ey0 = int(round(e[0] - p)) - X0 - a, int(round(e[1] - p)) - Y0 - c
            ex1, ey1 = int(round(e[2] + p)) - X0 - a, int(round(e[3] + p)) - Y0 - c
            mask[max(0, ey0):max(0, ey1), max(0, ex0):max(0, ex1)] = False
        total += float(mask.sum())
    return total / (h * h) if seen else None


def _glyph_height(gray: np.ndarray, box) -> Optional[int]:
    """Rows that hold the value's glyphs (see _ink_rows), or None when the box can't be measured."""
    if box is None or len(box) != 4 or not all(math.isfinite(v) for v in box) or not _whole_box(gray, box):
        return None
    crop = _box(gray, *box)
    if crop is None:
        return None
    rows = _ink_rows(crop)
    return (rows[1] - rows[0]) if rows else None


def _glyph_heights(gray: np.ndarray, parsed: ParseResult) -> Optional[float]:
    """Median glyph height over the card's value boxes, or None with fewer than SHORT_MIN_BOXES."""
    hs = [g for b in parsed.boxes.values() if (g := _glyph_height(gray, b.get("number") or b.get("value")))]
    return float(np.median(hs)) if len(hs) >= SHORT_MIN_BOXES else None


def _box_heights(parsed: ParseResult) -> Optional[float]:
    """Median height of the card's value boxes, or None with fewer than SHORT_MIN_BOXES."""
    hs = [b["value"][3] - b["value"][1] for b in parsed.boxes.values()
          if b.get("value") is not None and len(b["value"]) == 4 and all(math.isfinite(v) for v in b["value"])]
    return float(np.median(hs)) if len(hs) >= SHORT_MIN_BOXES else None


def _square_level(crop: np.ndarray, k: int, pct: float, brightest: bool) -> float:
    """The pct-th percentile grey of the darkest (or brightest) k-by-k square in `crop`.

    A square's level is its q-th darkest pixel, q = pct% of the way up (the lower order statistic,
    not an interpolated percentile). The extreme over all squares is found exactly at full
    resolution: the largest grey t for which every square (darkest) or some square (brightest)
    still holds at least n - q pixels >= t; a summed-area table counts those in O(pixels) per t.
    At pct 88 a square reads as paper unless a patch covers it; at pct 50 ink can't brighten it.
    """
    kh, kw = min(crop.shape[0], k), min(crop.shape[1], k)
    n = kh * kw
    need = n - int(pct / 100 * (n - 1))
    lo, hi = 0, 255
    while lo < hi:
        t = (lo + hi + 1) // 2
        s = np.pad((crop >= t).astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        count = s[kh:, kw:] - s[:-kh, kw:] - s[kh:, :-kw] + s[:-kh, :-kw]
        if (count.max() if brightest else count.min()) >= need:
            lo = t
        else:
            hi = t - 1
    return float(lo)


def ink_contrast(gray: np.ndarray, box) -> Optional[float]:
    """(paper - ink) / paper inside a word box: 90th and 2nd percentile greys. None if unmeasurable.

    2nd, not 5th: an OCR box padded beyond its glyphs can hold under 5% ink.
    """
    if not _whole_box(gray, box):
        return None
    crop = _box(gray, *box)
    if crop is None:
        return None
    ink, paper = np.percentile(crop, (2, 90))
    return float((paper - ink) / paper) if paper >= 1.0 else None


def _ink_rows(crop: np.ndarray) -> Optional[tuple[int, int]]:
    """The rows of a word box that hold its glyphs: the longest unbroken run of rows with ink.

    A pixel is ink when darker than EXTENT_LEVEL of the box's paper (its 90th percentile), and a
    row needs two, so a lone noise pixel doesn't count. A thin band of rows dark across 90% of the
    box, with mostly paper in the rows just above and below it, is a table rule, not a glyph (a
    thick one is a smudge, and counts; on a blurred card the horizontal strokes of bold digits can
    darken 90% of a row too, but ink rows border them), and so is a run apart from the digits:
    every row from a number's top to its foot holds ink of some digit. None when no row has ink."""
    dark = (crop < EXTENT_LEVEL * np.percentile(crop, 90)).sum(axis=1)
    ink = dark >= 2
    w = crop.shape[1]
    for a, b in _runs(dark >= 0.9 * w):
        if b - a > max(2, 0.12 * crop.shape[0]):
            continue                     # thick: a smudge, which counts
        above = dark[a - 1] if a > 0 else 0
        below = dark[b] if b < len(dark) else 0
        if above < 0.5 * w and below < 0.5 * w:
            ink[a:b] = False             # a rule stands clear of the glyphs; a stroke row of blurred bold digits doesn't
    runs = _runs(ink)
    return max(runs, key=lambda r: r[1] - r[0]) if runs else None


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) of each run of True in a 1-D mask."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def local_ink_contrast(gray: np.ndarray, box) -> Optional[float]:
    """The lowest ink contrast over four parts of a word's glyphs: the upper 40% and lower 40% of
    the rows that hold ink, and the left and right halves. Every digit has ink in both bands of its
    height, and either half of a number's width holds a digit (a decimal point sits inside a half,
    never fills one), so a part with faint ink is a part under a layer. The bands come from the
    glyphs, not the box: OCR pads its box above the digits, and the top 40% of the box can hold
    under 2% ink. With no ink rows at all, the parts are taken over the whole box. Thirds of the
    width don't work: the middle third of "5.7" holds only the point. None if a part is unmeasurable."""
    if not _whole_box(gray, box):
        return None
    crop = _box(gray, *box)
    if crop is None:
        return None
    # No row with ink at all: the whole box is the part, and its contrast is as faint as it gets.
    r0, r1 = _ink_rows(crop) or (0, crop.shape[0])
    if r1 - r0 < 3:
        r0, r1 = 0, crop.shape[0]
    band = max(1, int(math.ceil(0.4 * (r1 - r0))))
    half = crop.shape[1] // 2
    parts = [crop[r0:r0 + band], crop[r1 - band:r1], crop[r0:r1, :half], crop[r0:r1, half:]]
    cs = []
    for part in parts:
        if part.size < 4:
            return None
        ink, paper = np.percentile(part, (2, 90))
        if paper < 1.0:
            return None
        cs.append(float((paper - ink) / paper))
    return min(cs)


def _card_contrast(gray: np.ndarray, boxes: dict) -> Optional[float]:
    """Median ink contrast of every label the parser matched on this card."""
    cs = [c for b in boxes.values() for lb in (b.get("label") or [])
          if (c := ink_contrast(gray, lb)) is not None]  # a 0 counts: a blank "label" is evidence too
    return float(np.median(cs)) if cs else None


def _text_height(label_boxes: list) -> Optional[float]:
    hs = sorted(b[3] - b[1] for b in label_boxes or []
                if len(b) == 4 and all(math.isfinite(v) for v in b) and b[3] > b[1])
    return float(hs[len(hs) // 2]) if hs else None


def _finite(x: Optional[float]) -> bool:
    return x is not None and math.isfinite(x)


def _explained(parsed: ParseResult, tokens, value_box) -> list:
    """Boxes of words whose ink is accounted for: every word with a letter in it (labels, units,
    ratings), or, without tokens, every label and value box the parser kept. A bare number beside
    the value is not accounted for: it may be the rest of the value."""
    if tokens is None:
        return [b for bx in parsed.boxes.values() for b in [bx.get("value"), *(bx.get("label") or [])]
                if b is not None and b is not value_box]
    out = []
    for t in tokens:
        b = (t.x0, t.y0, t.x1, t.y1)
        inside = value_box is not None and not (b[2] <= value_box[0] or b[0] >= value_box[2]
                                                or b[3] <= value_box[1] or b[1] >= value_box[3])
        if (any(ch.isalpha() for ch in t.text) or t.text.strip() == "%") and not inside:
            out.append(b)
    return out


def _units(tokens) -> list:
    """Boxes of the words OCR read as exactly a unit. "Skg/ha" is not one: its S may be a digit."""
    return [(t.x0, t.y0, t.x1, t.y1) for t in tokens or ()
            if canonical_unit(t.text) or re.sub(r"\s", "", t.text.lower()) in ("%", "ds/m", "dsm-1", "ms/cm")]


def refuse_occluded(gray: np.ndarray, parsed: ParseResult, threshold: float = OCCLUDED_RATIO,
                    contrast_threshold: float = CONTRAST_RATIO,
                    tokens=None) -> tuple[SoilReportExtraction, dict[str, FieldNote]]:
    """Copy of the parse result with every committed value under a smudge, stain or glare refused.

    A value either test can't measure (no box, box off the image, no paper beside it, no label to
    compare its ink with) is refused too: missing evidence is not evidence of a clean page.
    """
    notes = dict(parsed.notes)
    updates: dict[str, ExtractedValue] = {}
    card = _card_contrast(gray, parsed.boxes)
    median_h = _box_heights(parsed)
    median_g = _glyph_heights(gray, parsed)
    units = _units(tokens)
    for f, note in parsed.notes.items():
        if note.state != "value":
            continue
        boxes = parsed.boxes.get(f, {})
        box = boxes.get("value")
        th = _text_height(boxes.get("label"))
        hb = (box[3] - box[1]) if box is not None else None
        h = th if th and math.isfinite(th) and hb and th <= 1.3 * hb else hb
        beside = lift_rules(gray, box, h) if box is not None and h else gray
        m = measure(beside, box, th, _explained(parsed, tokens, box)) if box is not None else None
        r = m["paper"] if m and _finite(m["paper"]) else None
        bright = m["bright"] if m and _finite(m["bright"]) else None
        stray = m["stray"] if m and _finite(m["stray"]) else None
        # The clean ink of a unit in the same word would vouch for digits under a smudge, so the number is
        # measured alone as well.
        number = boxes.get("number")
        inks = [t(gray, b) for b in ((box, number) if number else (box,)) for t in (ink_contrast, local_ink_contrast)
                ] if box is not None else [None]
        c = min(inks) if all(_finite(i) for i in inks) else None
        c = c / card if _finite(c) and _finite(card) and card > 0 else None
        side = side_paper(beside, box, h, units) if box is not None and h and _whole_box(gray, box) else None
        sd, sb = side if side else (None, None)
        tall = hb / median_h if hb and median_h else None
        g = _glyph_height(gray, number or box)
        glyphs = g / median_g if g and median_g else None
        fa = (faint_trace(beside, box, h, _explained(parsed, tokens, box))
              if box is not None and h and _whole_box(gray, box) else None)
        measured = {"paper_ratio": round(r, 3) if r is not None else None,
                    "ink_contrast": round(c, 3) if c is not None else None,
                    "bright_ratio": round(bright, 3) if bright is not None else None,
                    "stray_ink": round(stray, 3) if stray is not None else None,
                    "side_paper": round(sd, 3) if sd is not None else None,
                    "side_bright": round(sb, 3) if sb is not None else None,
                    "box_height": round(tall, 3) if tall is not None else None,
                    "glyph_height": round(glyphs, 3) if glyphs is not None else None,
                    "faint_trace": round(fa, 3) if fa is not None else None}
        # Test 4. With no side on the page or too few value boxes to compare, it adds nothing:
        # tests 1 to 3 still had to pass, and both cases leave no room for a hidden digit there.
        side_ok = sd is None or (sd >= SIDE_DARK and sb <= SIDE_BRIGHT)
        tall_ok = (tall is None or tall >= SHORT_BOX) and (glyphs is None or glyphs >= SHORT_GLYPHS)
        faint_ok = fa is None or fa < FAINT_AREA
        # Test 5. A light layer leaves the value legible and passes tests 1 to 4, but OCR's confidence
        # is calibrated on clean print: under one it read "7.4" as "8" at 0.89 and "399" as "396" at
        # 0.84 (stress test, 8 Dec), while clean values on the synthetic cards read at 0.996 or more
        # (1st percentile). So a value with any sign of a layer must read at LAYER_CONF.
        layered = (r is not None and r < LAYER_PAPER) or (c is not None and c < LAYER_INK)
        conf_ok = not layered or note.confidence is None or note.confidence >= LAYER_CONF
        if (r is not None and c is not None and bright is not None and stray is not None and r >= threshold
                and c >= contrast_threshold and bright <= BRIGHT_RATIO and stray < STRAY_AREA
                and side_ok and tall_ok and faint_ok and conf_ok):  # unrounded
            notes[f] = FieldNote(**{**note.__dict__, **measured})
            continue
        if r is not None and r < threshold:
            detail = (f"value printed on a darkened patch (paper {r:.2f} of the row's, "
                      f"limit {threshold:.2f}): smudge, stain, stamp or shadow")
        elif stray is not None and stray >= STRAY_AREA:
            detail = (f"ink next to the value that OCR did not read ({stray:.2f} text heights squared): "
                      "part of the value may be under a smudge")
        elif tall is not None and tall < SHORT_BOX:
            detail = (f"value's box is shorter than the card's other values ({tall:.2f} of their height): "
                      "OCR may have read only the top or bottom of the digits")
        elif glyphs is not None and glyphs < SHORT_GLYPHS:
            detail = (f"value's digits are shorter than the card's other values ({glyphs:.2f} of their height): "
                      "the top or foot of the digits may be under correction fluid or a smudge")
        elif sd is not None and sd < SIDE_DARK:
            detail = (f"paper right beside the value is darker than the paper under it ({sd:.2f}): "
                      "a smudge may hide a digit OCR left out")
        elif sb is not None and sb > SIDE_BRIGHT:
            detail = (f"paper right beside the value is brighter than the paper under it ({sb:.2f}): "
                      "correction fluid may hide a digit OCR left out")
        elif not faint_ok:
            detail = (f"faint digit-tall marks next to the value that OCR did not read ({fa:.2f} text heights "
                      "squared): a digit may be under correction fluid or a smudge")
        elif bright is not None and bright > BRIGHT_RATIO:
            detail = (f"a patch brighter than the paper at the value ({bright:.2f} of the row's paper): "
                      "correction fluid or glare may hide part of it")
        elif not conf_ok:
            detail = (f"value under a light layer (paper {r:.2f} of the row's, ink {c:.2f} of the labels') "
                      f"read at OCR confidence {note.confidence:.2f}, under {LAYER_CONF:.2f}: OCR misreads "
                      "values under a smudge at full-looking confidence")
        elif r is not None and c is not None:
            detail = (f"value's ink is faint for this card (contrast {c:.2f} of the labels', "
                      f"limit {contrast_threshold:.2f}): smudge, stain or glare over it")
        else:
            detail = ("the page under this value could not be checked: no paper beside it to compare with, "
                      "or no label on the card to compare its ink with")
        ev = getattr(parsed.extraction, f)
        updates[f] = ExtractedValue(printed_label=ev.printed_label, value=None, unit=ev.unit, legible=False)
        # "low_confidence" (a score below its operating threshold) is the shared reason code
        # for this; the detail says which score.
        notes[f] = FieldNote(state="flagged", reason="low_confidence", detail=detail,
                             candidate=ev.value, confidence=note.confidence, printed_rating=note.printed_rating,
                             source_text=note.source_text, **measured)
    extraction = parsed.extraction.model_copy(update=updates) if updates else parsed.extraction
    return extraction, notes
