"""Canvas ROI geometry shared by Track A v3 inference and dataset builders."""
from __future__ import annotations

import math

import cv2
import numpy as np

# Hand strip ROI used by Track A v2/v3 YOLO (absolute 1706x960 canvas pixels).
HAND_ROI_X, HAND_ROI_Y, HAND_ROI_W, HAND_ROI_H = 430, 575, 980, 385

# Track A v3 YOLO ROI covering both the top card and the hand strip.
V3_ROI_X, V3_ROI_Y, V3_ROI_W, V3_ROI_H = 430, 270, 980, 690

# Search window (absolute x0, y0, x1, y1) for top-card segmentation.
SEARCH_REGION = (560, 250, 1260, 720)


def segment_top_card_box(rgb: np.ndarray, color: str, symbol: str):
    """Programmatic colour/wild mask top-card box in full-frame abs coords."""
    x0, y0, x1, y1 = SEARCH_REGION
    roi = rgb[y0:min(y1, rgb.shape[0]), x0:min(x1, rgb.shape[1])]
    if roi.size == 0:
        return None
    hsv = cv2.cvtColor(roi, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0].astype(np.int16), hsv[..., 1], hsv[..., 2]
    if symbol in ("wild", "wild4"):
        white = ((v > 185) & (s < 55)).astype(np.uint8)
        black = ((v < 90) & (s < 150)).astype(np.uint8)
        mask = np.maximum(white, black)
    else:
        target = {"R": 178, "Y": 26, "G": 64, "B": 103}.get(color)
        if target is None:
            return None
        dh = np.abs(h - target)
        dh = np.minimum(dh, 180 - dh)
        mask = ((dh <= 12) & (s > 90) & (v > 50)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
    n, _lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    rh, rw = roi.shape[:2]
    best = None
    for k in range(1, n):
        x, y, w, hh, area = (int(val) for val in stats[k])
        if area < 2500:
            continue
        if w < 40 or hh < 50 or w > 480 or hh > 480:
            continue
        aspect = w / max(1, hh)
        if aspect < 0.30 or aspect > 2.2:
            continue
        cx, cy = cent[k]
        dist = math.hypot((cx - rw / 2.0) / rw, (cy - rh / 2.0) / rh)
        score = area / (1.0 + 0.5 * dist)
        if best is None or score > best[0]:
            best = (score, x, y, w, hh)
    if best is None:
        return None
    _sc, x, y, w, hh = best
    exp = 0.14
    ex, ey = int(round(w * exp)), int(round(hh * exp))
    ax0, ay0 = max(0, x - ex), max(0, y - ey)
    ax1, ay1 = min(rw, x + w + ex), min(rh, y + hh + ey)
    return [ax0 + x0, ay0 + y0, ax1 - ax0, ay1 - ay0]
