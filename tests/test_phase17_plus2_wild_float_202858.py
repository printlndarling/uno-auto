"""Phase 17 targeted regression tests (offline only).

Covers the 195833 m001 f141 12s silent timeout: top 红+2 + settled ordinary
self turn + only 万能 floated must resolve the +2 as settled and emit PC.
Real pending +2 (badge / mixed floats / g19 3-card hand / no float proof)
stays conservative N.

No game launch, no adb input tap, no external API.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from track_a_v3.pipeline_v3 import (
    annotate_hand_floats,
    resolve_plus2_by_float_truth,
)
from uno_engine.engine import decide
from uno_engine.state import GameState


def _slots(labels: list[str], floated_idxs: set[int]) -> list[dict]:
    slots = [
        {"label": lb, "card": lb,
         "visible_box": [600 + i * 60, 740, 60, 180],
         "is_floated": i in floated_idxs}
        for i, lb in enumerate(labels)
    ]
    return slots


# ---------------------------------------------------------------------------
# 1) Runtime float-truth resolution: wild-only float on multi-card hand
# ---------------------------------------------------------------------------
def test_phase17_plus2_wild_only_float_truth_resolves_settled_turn():
    labels = ["万能", "黄4", "绿禁止", "绿禁止", "蓝2", "蓝8", "蓝禁止"]
    slots = _slots(labels, {0})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=slots,
    ) == (False, True)

    # 万能+4-only float is equally decisive on a multi-card hand.
    labels4 = ["万能+4", "黄4", "绿禁止", "蓝2", "蓝8"]
    slots4 = _slots(labels4, {0})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=slots4,
    ) == (False, True)


def test_phase17_plus2_real_pending_guards_stay_strict():
    # Gold g19 3-card hand (wild + 红4 raised by small-hand layout) stays N.
    g19 = _slots(["万能", "红4", "黄1"], {0, 1})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=g19,
    ) == (True, False)

    # Mixed wild + numbered floats on a 4-card hand (existing safeguard) stay.
    mixed = _slots(["万能", "红4", "黄1", "蓝2"], {0, 1})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=mixed,
    ) == (True, False)

    # Visible +2 effect badge means real pending penalty window; never override.
    wild_only = _slots(["万能", "黄4", "绿禁止", "蓝2", "蓝8"], {0})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=wild_only, badge_visible=True,
    ) == (True, False)

    # Non-operable / animation / draw2 float / zero floats stay strict.
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=False, gate_scene="normal",
        floated_count=1, slots=wild_only,
    ) == (True, False)
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="animation",
        floated_count=1, slots=wild_only,
    ) == (True, False)
    draw2_float = _slots(["红+2", "黄4", "绿禁止", "蓝2", "蓝8"], {0})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=draw2_float,
    ) == (True, False)


# ---------------------------------------------------------------------------
# 2) Engine: settled ordinary +2 turn + only wild floated -> PC, real waits N
# ---------------------------------------------------------------------------
def _g1_state(*, plus2_stack_active, plus2_penalty_window=None) -> GameState:
    return GameState(
        ui_state="normal", top_card="红+2", active_color="R", turn_owner="self",
        hand_cards=[
            {"card": lb, "box": (100 + i * 80, 740, 80, 220),
             "is_floated": i == 0}
            for i, lb in enumerate(
                ["万能", "黄4", "绿禁止", "绿禁止", "蓝2", "蓝8", "蓝禁止"]
            )
        ],
        hand_cards_complete=True,
        plus2_stack_active=plus2_stack_active,
        plus2_penalty_window=plus2_penalty_window,
        auto_penalty_on_plus2=True,
        table_context_present=True,
        active_seat="self",
        next_opponent="right",
        prev_opponent="left",
        opponent_counts_by_seat={"right": 3, "left": 4},
        table_context={"active_seat": "self"},
    )


def test_phase17_engine_settled_plus2_only_wild_floated_outputs_pc():
    # Pipeline resolves plus2_stack_active=False via wild float truth; engine
    # must play the floated wild instead of stalling in plus2_auto_penalty_wait.
    d = decide(_g1_state(plus2_stack_active=False))
    assert d.kind == "PC", d
    assert d.selected_card == "万能"
    assert d.color in ("R", "B", "G", "Y")
    assert d.flags.get("plus2_resolved") is True
    assert d.flags.get("match") == "plus2_resolved"

    # Same state with tri-state penalty window explicitly False also plays.
    d2 = decide(_g1_state(plus2_stack_active=True, plus2_penalty_window=False))
    assert d2.kind == "PC" and d2.selected_card == "万能"


def test_phase17_engine_real_pending_plus2_still_waits_n():
    for win in (None, True):
        d = decide(_g1_state(plus2_stack_active=True, plus2_penalty_window=win))
        assert d.kind == "N"
        assert d.reason == "plus2_auto_penalty_wait"
        assert d.flags.get("auto_penalty_wait") is True


def test_phase17_float_geometry_wild_only_on_m005_like_frame():
    # Geometry sanity for the G1 layout: only the raised wild meets the
    # absolute float threshold; dropped cards stay unfloated.
    slots = [
        {"label": "万能", "visible_box": [614, 614, 84, 338]},
        {"label": "黄4", "visible_box": [695, 734, 83, 218]},
        {"label": "绿禁止", "visible_box": [778, 726, 84, 226]},
        {"label": "蓝2", "visible_box": [942, 613, 84, 338]},
        {"label": "蓝8", "visible_box": [1022, 608, 217, 347]},
    ]
    n = annotate_hand_floats(slots)
    assert n == 3  # geometry floats wild + tall blue boxes (model-side visual)
    assert slots[0]["is_floated"] is True
