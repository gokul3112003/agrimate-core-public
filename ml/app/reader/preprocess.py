"""Turn a phone photo into an upright, fixed-width page image.

1. Decode. 2. Find the card's outline (largest convex quadrilateral covering at
least a fifth of the photo) and undo the perspective. 3. Scale to a fixed width.
4. Remove any remaining rotation with a projection-profile search, so the rows
of the results table are horizontal before the parser groups words into rows.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

TARGET_WIDTH = 1600
MAX_PIXELS = 40_000_000  # refuse decompression bombs before decoding


class InvalidImage(ValueError):
    pass


@dataclass
class Prepared:
    image: np.ndarray        # BGR, TARGET_WIDTH wide
    warped: bool             # True when a card outline was found and rectified
    source_size: tuple[int, int]
    skew_deg: float = 0.0    # rotation removed after the perspective step


def decode(data: bytes) -> np.ndarray:
    if not data:
        raise InvalidImage("The file is empty.")
    arr = np.frombuffer(data, dtype=np.uint8)
    try:
        header = cv2.imdecode(arr, cv2.IMREAD_REDUCED_GRAYSCALE_8)
    except cv2.error as e:
        raise InvalidImage("The file is not a readable image.") from e
    if header is None:
        raise InvalidImage("The file is not a readable image.")
    if header.shape[0] * header.shape[1] * 64 > MAX_PIXELS:
        raise InvalidImage("The photo is too large. Retake it at a lower resolution.")
    try:
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except cv2.error as e:
        raise InvalidImage("The file is not a readable image.") from e
    if img is None:
        raise InvalidImage("The file is not a readable image.")
    return img


def _order(pts: np.ndarray) -> np.ndarray:
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
                    dtype=np.float32)


def find_card(img: np.ndarray) -> np.ndarray | None:
    """Corner points (tl, tr, br, bl) of the card, or None."""
    h, w = img.shape[:2]
    scale = 800.0 / max(h, w)
    small = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else img
    s = scale if scale < 1 else 1.0
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area_min = 0.2 * small.shape[0] * small.shape[1]
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        if cv2.contourArea(c) < area_min:
            break
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            return _order(approx.reshape(4, 2).astype(np.float32) / s)
    return None


def estimate_skew(img: np.ndarray, max_deg: float = 10.0) -> float:
    """Angle (degrees, counter-clockwise positive) that makes text rows horizontal.

    Rotating by the right angle makes the horizontal ink profile spikiest (rows
    of text alternate with blank gaps), so pick the angle that maximises the
    variance of the row sums: a coarse 1-degree sweep, then 0.1 degrees.
    """
    h, w = img.shape[:2]
    scale = 800.0 / max(h, w)
    small = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    bw = cv2.adaptiveThreshold(gray, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    bw = bw.astype(np.float32)
    sh, sw = bw.shape
    centre = (sw / 2, sh / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(centre, angle, 1.0)
        rot = cv2.warpAffine(bw, m, (sw, sh), flags=cv2.INTER_NEAREST, borderValue=0)
        return float(np.var(rot.sum(axis=1)))

    coarse = max(np.arange(-max_deg, max_deg + 0.01, 1.0), key=score)
    fine = max(np.arange(coarse - 1.0, coarse + 1.01, 0.1), key=score)
    return float(round(fine, 2))


def rotate(img: np.ndarray, angle: float) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def prepare(img: np.ndarray, target_width: int = TARGET_WIDTH) -> Prepared:
    h, w = img.shape[:2]
    quad = find_card(img)
    warped = False
    if quad is not None:
        tl, tr, br, bl = quad
        width = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
        height = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
        # Reject degenerate quads (a table cell, a thin strip): a card is roughly A4/A5-shaped.
        if width > 0 and 0.55 <= height / width <= 2.0:
            dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32)
            m = cv2.getPerspectiveTransform(quad, dst)
            img = cv2.warpPerspective(img, m, (int(width), int(height)), flags=cv2.INTER_CUBIC,
                                      borderMode=cv2.BORDER_REPLICATE)
            warped = True
    skew = estimate_skew(img)
    if abs(skew) >= 0.3:
        img = rotate(img, skew)
    ih, iw = img.shape[:2]
    f = target_width / float(iw)
    img = cv2.resize(img, (target_width, max(1, int(round(ih * f)))),
                     interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)
    return Prepared(image=img, warped=warped, source_size=(w, h), skew_deg=skew)
