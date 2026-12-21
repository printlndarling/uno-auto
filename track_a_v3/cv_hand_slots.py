"""Pure-CV hand-slot segmentation helpers for the Track A Route A baseline.

Tightly scoped extraction of the white border-stripe detector and slot builder
used by ``track_a_v3.pipeline_v2`` so active inference does not import legacy
spike scripts.
"""
from __future__ import annotations

import numpy as np

from vision_gate.rois import CANVAS_H, ROIS

HAND_ROI = ROIS["hand"]  # (430, 575, 980, 385)
WHITE_MIN = 185
MIN_VERTICAL_RUN = 140
STRIPE_COLUMN_GAP = 3
CLICKABLE_INSET_FRAC = 0.10
CLICKABLE_INSET_MIN_PX = 5
CLICKABLE_BOTTOM_Y = 952


def detect_border_stripes(
    rgb: np.ndarray,
    roi: tuple[int, int, int, int] = HAND_ROI,
    white_min: int = WHITE_MIN,
    min_run: int = MIN_VERTICAL_RUN,
    gap: int = STRIPE_COLUMN_GAP,
) -> list[dict]:
    """Detect long near-vertical white border stripes inside the hand ROI.

    Returns stripe dicts in *absolute* 1706x960 canvas coordinates:
      x0, x1 (inclusive outer columns), cx (rounded centre), run (longest
      vertical white run in px), top / bottom (absolute y of that run).
    """
    rx, ry, rw, rh = roi
    crop = rgb[ry:ry + rh, rx:rx + rw]
    white = crop.min(axis=2) >= white_min
    h, w = white.shape
    best = np.zeros(w, dtype=np.int32)
    cur = np.zeros(w, dtype=np.int32)
    best_end = np.zeros(w, dtype=np.int32)
    for y in range(h):
        cur = np.where(white[y], cur + 1, 0)
        upd = cur > best
        best[upd] = cur[upd]
        best_end[upd] = y
    cols = np.where(best >= min_run)[0]
    groups: list[tuple[int, int]] = []
    if cols.size:
        start = prev = int(cols[0])
        for c in cols[1:]:
            c = int(c)
            if c - prev <= gap:
                prev = c
            else:
                groups.append((start, prev))
                start = prev = c
        groups.append((start, prev))
    stripes = []
    for a, b in groups:
        cx_rel = (a + b) // 2
        run = int(best[cx_rel])
        end_rel = int(best_end[cx_rel])
        stripes.append({
            "x0": rx + a,
            "x1": rx + b,
            "cx": rx + int(round((a + b) / 2.0)),
            "run": run,
            "top": ry + end_rel - run + 1,
            "bottom": ry + end_rel,
        })
    return stripes


def build_slots(
    stripes: list[dict],
    roi: tuple[int, int, int, int] = HAND_ROI,
) -> list[dict]:
    """Turn border stripes into hand slots (the last stripe is the right border)."""
    rx, ry, rw, rh = roi
    if len(stripes) < 2:
        return []
    slots = []
    n_slots = len(stripes) - 1
    for i in range(n_slots):
        left = stripes[i]
        right = stripes[i + 1]
        is_last = i == n_slots - 1
        x0 = int(left["x0"])
        x1 = int(right["x1"] + 1) if is_last else int(right["x0"])
        y0 = int(left["top"])
        y1 = min(CANVAS_H, CLICKABLE_BOTTOM_Y)
        width = x1 - x0
        inset = max(CLICKABLE_INSET_MIN_PX, int(round(width * CLICKABLE_INSET_FRAC)))
        cb_x0 = x0 + inset
        cb_x1 = x1 - inset
        cb_y0 = y0
        cb_y1 = y1
        slots.append({
            "slot": i,
            "visible_box": [x0, y0, max(0, width), max(0, y1 - y0)],
            "clickable_box": [cb_x0, cb_y0, max(0, cb_x1 - cb_x0), max(0, cb_y1 - cb_y0)],
            "visible_width_px": int(width),
            "left_border": left,
            "right_border": right,
        })
    return slots
