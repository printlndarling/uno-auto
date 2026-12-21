"""Compatibility shim for shared crop geometry now owned by Track A v3."""
from __future__ import annotations

from track_a_v3.crops import (  # noqa: F401
    HAND_CROP_MIN_WIDTH,
    HAND_CROP_WIDTH_RATIO,
    TOP_CROP_BOX,
    hand_slot_crop_box,
    top_card_crop_box,
)

__all__ = [
    "HAND_CROP_MIN_WIDTH",
    "HAND_CROP_WIDTH_RATIO",
    "TOP_CROP_BOX",
    "hand_slot_crop_box",
    "top_card_crop_box",
]
