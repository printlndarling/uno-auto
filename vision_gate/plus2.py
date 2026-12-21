"""Visual/temporal resolution of whether a visible +2 top card is an active
stack attack or an already-settled normal turn.

Default is strict: a fresh +2 top card is treated as active (engine rule 3:
only +2 may respond, otherwise D).  Evidence that it is settled:
  * static visual: the big vivid-yellow "+2/禁止" effect badge over another
    player's avatar (``gate.flags['plus2_effect_badge']``);
  * temporal: the same +2 top card was observed for a full normal,
    non-operable (other player's) turn, so the penalty was already consumed.
"""
from __future__ import annotations

from typing import Any, Optional

DRAW2_LABELS = ("红+2", "黄+2", "绿+2", "蓝+2", "+2", "draw2")
UNKNOWN_LABELS = ("", "unknown", "UNKNOWN", "未知", "未知牌")


def is_draw2_label(label: Any, symbol: Any = None) -> bool:
    if str(symbol or "") == "draw2":
        return True
    s = str(label or "").strip()
    return s in DRAW2_LABELS or s.endswith("+2")


def is_unknown_label(label: Any) -> bool:
    s = str(label or "").strip()
    return s in UNKNOWN_LABELS or s.lower().startswith("unknown")


class Plus2StateTracker:
    """Per-stream tracker returning plus2_stack_active (True/False/None)."""

    def __init__(self, other_turn_min_frames: int = 2) -> None:
        self.other_turn_min_frames = max(1, int(other_turn_min_frames))
        self.top_key: Optional[str] = None
        self.other_turn_frames = 0
        self.resolved = False
        self.last_active: Optional[bool] = None

    def reset(self) -> None:
        self.top_key = None
        self.other_turn_frames = 0
        self.resolved = False
        self.last_active = None

    def update(
        self,
        top_label: Any,
        *,
        top_symbol: Any = None,
        scene: str = "normal",
        gate_operable: bool = False,
        badge_visible: bool = False,
    ) -> Optional[bool]:
        """Update with one frame's evidence; return active flag for draw2 tops."""
        label = str(top_label or "").strip()
        if is_unknown_label(label):
            # Unknown/occluded top frame: preserve current episode state.
            return self.last_active
        if not is_draw2_label(label, top_symbol):
            self.reset()
            return None
        if label != self.top_key:
            self.top_key = label
            self.other_turn_frames = 0
            self.resolved = False
        if badge_visible:
            self.resolved = True
        if str(scene) == "normal" and not gate_operable:
            self.other_turn_frames += 1
            if self.other_turn_frames >= self.other_turn_min_frames:
                self.resolved = True
        self.last_active = not self.resolved
        return self.last_active
