"""Protocol coordinate conversion for engine click boxes (no phase1 import)."""
from __future__ import annotations

CANVAS_W = 1706
CANVAS_H = 960


def box_center_norm(box: tuple[int, int, int, int]) -> tuple[int, int]:
    """Center of a (x, y, w, h) pixel box -> phase1 0..1000 protocol coords."""
    x, y, w, h = (int(v) for v in box)
    cx = x + (w - 1) / 2.0
    cy = y + (h - 1) / 2.0
    xn = int(round(cx / (CANVAS_W - 1) * 1000.0))
    yn = int(round(cy / (CANVAS_H - 1) * 1000.0))
    return max(0, min(1000, xn)), max(0, min(1000, yn))
