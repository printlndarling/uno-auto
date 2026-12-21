"""Fixed canvas geometry and reusable ROI definitions for 1706x960 captures.

All boxes are (x, y, w, h) in the original 1706x960 screenshot coordinate
space.  The two deliverable crops for the dual-track vision pipeline are
`top_card` (central discard pile) and `hand` (bottom self-hand strip).
"""
from __future__ import annotations

CANVAS_W = 1706
CANVAS_H = 960
FENCE_Y_NORM = 550  # phase1 v1.50 hard fence y >= 0.55

ROIS: dict[str, tuple[int, int, int, int]] = {
    # Stable crops reused by downstream vision modules.  The deliverable boxes
    # are widened to cover multi-card same-colour reveals (top) and up to 15
    # overlapping hand cards (bottom) observed in the 1706x960 layout.
    "top_card": (600, 280, 620, 400),
    "hand": (430, 575, 980, 385),
    # Internal gate/feature geometry (derived from the fixed 1706x960 layout).
    # hand_gate_white keeps the tighter white-border probe used by gate.py so
    # widening the downstream crop does not shift the calibrated threshold.
    "hand_gate_white": (560, 580, 790, 380),
    "ring_arena": (560, 270, 600, 162),      # upper arc of the central colour ring + shout banner
    "ring_top_strip": (240, 668, 141, 31),   # top edge of the bottom-left self-avatar timer ring
    "center_card": (680, 350, 361, 291),     # top-card stack white-border area
    "wide_center": (500, 300, 751, 421),     # wider central area (multi-card / flight checks)
    "popup": (380, 440, 951, 361),           # blue dialog panel (+4 challenge / keep-play)
    "timer": (55, 15, 106, 81),              # top-left match timer clock
    "color_wheel": (450, 340, 800, 380),     # colour-select dialog candidate area
}

# Ellipse of the central effective-colour arrow ring (fitted on clear frames).
RING_CENTER = (855, 470)
RING_AXES = (288, 172)        # rx, ry
RING_R_INNER = 0.93
RING_R_OUTER = 1.07
RING_UPPER_Y_MAX = 430        # discard lower half: popups/cards contaminate there
BANNER_BOX = (700, 270, 1010, 350)      # colour-ring cue box for effective colour
SHOUT_BOX = (740, 285, 960, 385)      # dense shout/flying-card hue zone for animation


def roi_box(name: str) -> tuple[int, int, int, int]:
    return ROIS[name]


def norm_from_pixel(x: float, y: float, w: int = CANVAS_W, h: int = CANVAS_H) -> tuple[int, int]:
    """Map original-canvas pixel coords to phase1 0..1000 protocol coords."""
    x_norm = int(round(x / max(1, w - 1) * 1000.0))
    y_norm = int(round(y / max(1, h - 1) * 1000.0))
    return max(0, min(1000, x_norm)), max(0, min(1000, y_norm))


def pixel_from_norm(x_norm: int, y_norm: int, w: int = CANVAS_W, h: int = CANVAS_H) -> tuple[int, int]:
    """Inverse of norm_from_pixel matching phase1.protocol.map_to_crop."""
    return (int(round(x_norm / 1000.0 * (w - 1))), int(round(y_norm / 1000.0 * (h - 1))))
