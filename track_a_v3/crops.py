"""Shared deterministic crop geometry for Track A v1 training and inference."""
from __future__ import annotations

# Compact top-card crop inside vision_gate ROIS["top_card"]=(600,280,620,400).
TOP_CROP_BOX = (710, 290, 360, 360)

# Hand slots are overlapped strips for all but the last card; the last card's
# visible_box spans a full card (~205 px) while overlapped slots are ~80 px wide.
# Crop a left-anchored band with a fixed aspect (~0.42*h) for EVERY slot so the
# classifier sees the same geometry for overlapped and fully-exposed cards.
HAND_CROP_WIDTH_RATIO = 0.42
HAND_CROP_MIN_WIDTH = 48


def hand_slot_crop_box(visible_box: list[int] | tuple[int, int, int, int]) -> list[int]:
    x, y, w, h = (int(v) for v in visible_box)
    target_w = max(HAND_CROP_MIN_WIDTH, int(round(h * HAND_CROP_WIDTH_RATIO)))
    use_w = max(1, min(w, target_w))
    return [x, y, use_w, h]


def top_card_crop_box() -> list[int]:
    return list(TOP_CROP_BOX)
