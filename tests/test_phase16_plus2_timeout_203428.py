"""Phase 16 targeted regression tests for 203428 teammates'+2 timeouts.

Covers the shared root cause of the 5/5 stalled teammates'+2 turns:
  * 2/3-card hands floating ordinary/action cards (m004 红8, m005 绿禁止,
    m001 G2 蓝0/蓝3/蓝3) were rejected by the old >=4-slot guard;
  * m001 G1 5-card mixed float (万能+4 + 绿Reverse) was rejected by the old
    mixed-wild guard;
  * plus2_penalty_window stayed None whenever floated_count > 0, so the
    stack tracker only cleared after the countdown expired (~4s / 12s).

Real pending +2 (visible badge, floated +2), Gold g19 3-card wild+红4 and
the 4-card mixed safeguard must remain strictly N.

Offline only: no game launch, no adb input tap, no external API.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from track_a_v3.pipeline_v3 import (
    resolve_plus2_by_float_truth,
    resolve_plus2_penalty_window,
)
from uno_engine.engine import decide
from uno_engine.state import GameState


def _slots(labels: list[str], floated: set[int], *, unknown_idxs: set[int] = frozenset()) -> list[dict]:
    out = []
    for i, lb in enumerate(labels):
        out.append({
            "slot": i,
            "label": "unknown" if i in unknown_idxs else lb,
            "card": lb,
            "visible_box": [580 + i * 82, 700, 80, 220],
            "is_floated": i in floated,
        })
    return out


def _engine_state(
    labels: list[str],
    floated: set[int],
    *,
    top: str,
    active_color: str,
    plus2_stack_active: bool | None,
    plus2_penalty_window: bool | None = None,
) -> GameState:
    hand = [
        {
            "card": lb,
            "box": (120 + i * 80, 740, 80, 220),
            "is_floated": i in floated,
        }
        for i, lb in enumerate(labels)
    ]
    return GameState(
        ui_state="normal",
        top_card=top,
        active_color=active_color,
        turn_owner="self",
        hand_cards=hand,
        hand_cards_complete=True,
        plus2_stack_active=plus2_stack_active,
        plus2_penalty_window=plus2_penalty_window,
        auto_penalty_on_plus2=True,
        table_context_present=True,
        active_seat="self",
        table_context={"active_seat": "self"},
        next_opponent="right",
        prev_opponent="left",
        opponent_counts_by_seat={"right": 4, "left": 5},
    )


CASES = {
    # 203428 match_001 f154-175: 5 cards, 万能+4 + 绿Reverse floated.
    "m001_g1": (
        ["万能+4", "红Reverse", "绿Reverse", "蓝0", "蓝3"], {0, 2}, "绿+2", "G",
    ),
    # 203428 match_001 f360-371: 3 cards, all three blue cards floated.
    "m001_g2": (
        ["蓝0", "蓝3", "蓝3"], {0, 1, 2}, "蓝+2", "B",
    ),
    # 203428 match_004 f1215-1235: 2 cards, 红8 floated.
    "m004": (
        ["红8", "绿2"], {0}, "红+2", "R",
    ),
    # 203428 match_005 f1542-1562: 3 cards, only 绿禁止 floated.
    "m005": (
        ["黄8", "黄Reverse", "绿禁止"], {2}, "绿+2", "G",
    ),
    # 195833 match_001 f141: Phase 17 wild-only float must stay fixed.
    "m195833": (
        ["万能", "黄4", "绿禁止", "绿禁止", "蓝2", "蓝8", "蓝禁止"], {0}, "红+2", "R",
    ),
}


# ---------------------------------------------------------------------------
# 1) Float-truth resolution for all 5 observed teammates'+2 stalls
# ---------------------------------------------------------------------------
def test_phase16_float_truth_resolves_all_five_observed_cases():
    for name, (labels, floated, top, _color) in CASES.items():
        slots = _slots(labels, floated)
        active, resolved = resolve_plus2_by_float_truth(
            True, top, "draw2", gate_operable=True, gate_scene="normal",
            floated_count=len(floated), slots=slots,
        )
        assert (active, resolved) == (False, True), name


def test_phase16_float_truth_real_pending_and_g19_stay_strict():
    # Gold g19: 3-card wild+红4 raised by small-hand layout -> strict wait.
    g19 = _slots(["万能", "红4", "黄1"], {0, 1})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=g19,
    ) == (True, False)

    # Existing 4-card mixed safeguard stays conservative.
    mixed4 = _slots(["万能", "红4", "黄1", "蓝2"], {0, 1})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=mixed4,
    ) == (True, False)

    # Visible +2 effect badge (203428 m001 f205 左家 绿+2 -> 己方) keeps strict
    # even when ordinary cards would otherwise look floated.
    m001_penalty = _slots(
        ["万能+4", "红Reverse", "绿Reverse", "蓝0", "蓝3"], {0, 2}
    )
    assert resolve_plus2_by_float_truth(
        True, "绿+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=m001_penalty, badge_visible=True,
    ) == (True, False)

    # A floated +2 itself is a real stack option; never override.
    draw2_float = _slots(["红+2", "黄4", "绿禁止", "蓝2", "蓝8"], {0})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=draw2_float,
    ) == (True, False)

    # Unknown floated label cannot prove a non-+2 card.
    unknown_float = _slots(
        ["蓝0", "蓝3", "蓝9"], {0}, unknown_idxs={0}
    )
    assert resolve_plus2_by_float_truth(
        True, "蓝+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=unknown_float,
    ) == (True, False)

    # Non-operable / animation / zero-float / inactive inputs stay strict.
    normal_slots = _slots(["红8", "绿2"], {0})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=False, gate_scene="normal",
        floated_count=1, slots=normal_slots,
    ) == (True, False)
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="animation",
        floated_count=1, slots=normal_slots,
    ) == (True, False)
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=0, slots=_slots(["红8", "绿2"], set()),
    ) == (True, False)
    assert resolve_plus2_by_float_truth(
        False, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=1, slots=normal_slots,
    ) == (False, False)


# ---------------------------------------------------------------------------
# 2) plus2_penalty_window switches False quickly with float truth
# ---------------------------------------------------------------------------
def test_phase16_penalty_window_flips_false_within_two_stable_self_frames():
    streak, last, win1 = resolve_plus2_penalty_window(
        streak=0, last_window=None, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=3, badge_visible=False, float_truth_resolved=True,
    )
    assert (streak, last, win1) == (1, None, None)
    streak, last, win2 = resolve_plus2_penalty_window(
        streak=streak, last_window=last, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=3, badge_visible=False, float_truth_resolved=True,
    )
    assert (streak, last, win2) == (2, False, False)

    # Badge always wins over float truth.
    _s, _l, win_badge = resolve_plus2_penalty_window(
        streak=streak, last_window=last, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=3, badge_visible=True, float_truth_resolved=True,
    )
    assert win_badge is True

    # Without float truth, floated>0 legacy behavior remains conservative.
    streak3, last3, win3 = resolve_plus2_penalty_window(
        streak=0, last_window=None, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=3, badge_visible=False,
    )
    assert (streak3, last3, win3) == (0, None, None)


def test_phase16_first_resolved_frame_acts_without_four_second_stall():
    # Simulate 203428 m001 G2: frame 1 float truth resolves +2 false and the
    # engine already emits P 蓝3; frame 2 the penalty window is also False.
    labels, floated, top, color = CASES["m001_g2"]
    slots = _slots(labels, floated)
    active, resolved = resolve_plus2_by_float_truth(
        True, top, "draw2", gate_operable=True, gate_scene="normal",
        floated_count=3, slots=slots,
    )
    assert resolved is True and active is False
    dec = decide(_engine_state(
        labels, floated, top=top, active_color=color,
        plus2_stack_active=active, plus2_penalty_window=None,
    ))
    assert dec.kind == "P", dec
    assert dec.selected_card in ("蓝0", "蓝3")
    assert dec.reason != "plus2_auto_penalty_wait"
    assert dec.flags.get("plus2_resolved") is True

    streak, last, win1 = resolve_plus2_penalty_window(
        streak=0, last_window=None, top_label=top, top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=3, badge_visible=False,
        float_truth_resolved=resolved,
    )
    streak, last, win2 = resolve_plus2_penalty_window(
        streak=streak, last_window=last, top_label=top, top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=3, badge_visible=False,
        float_truth_resolved=resolved,
    )
    assert win1 is None and win2 is False


# ---------------------------------------------------------------------------
# 3) Engine outputs for the four 203428 stalled turns
# ---------------------------------------------------------------------------
def test_phase16_engine_plays_resolved_203428_turns():
    expected = {
        "m001_g1": {"P"},          # 绿Reverse or 万能+4 (PC)
        "m001_g2": {"P"},
        "m004": {"UP", "UPC"},     # 2-card hand playing 红8 leaves UNO
        "m005": {"P"},
    }
    for name, kinds in expected.items():
        labels, floated, top, color = CASES[name]
        slots = _slots(labels, floated)
        active, resolved = resolve_plus2_by_float_truth(
            True, top, "draw2", gate_operable=True, gate_scene="normal",
            floated_count=len(floated), slots=slots,
        )
        assert resolved is True and active is False
        dec = decide(_engine_state(
            labels, floated, top=top, active_color=color,
            plus2_stack_active=active, plus2_penalty_window=None,
        ))
        assert dec.kind in kinds, (name, dec)
        assert dec.reason != "plus2_auto_penalty_wait"
        if name == "m001_g1":
            assert dec.selected_card in ("绿Reverse", "万能+4")
        elif name == "m001_g2":
            assert dec.selected_card in ("蓝0", "蓝3")
        elif name == "m004":
            assert dec.selected_card == "红8"
        elif name == "m005":
            assert dec.selected_card == "绿禁止"


def test_phase16_engine_real_pending_and_gold_g19_remain_wait_n():
    # 203428 match_001 20:35:51 real self +2 penalty (badge visible).
    labels, floated, top, color = CASES["m001_g1"]
    for win in (None, True):
        dec = decide(_engine_state(
            labels, floated, top=top, active_color=color,
            plus2_stack_active=True, plus2_penalty_window=win,
        ))
        assert dec.kind == "N", dec
        assert dec.reason == "plus2_auto_penalty_wait"
        assert dec.flags.get("auto_penalty_wait") is True

    # Gold g19 3-card wild+红4 strict N in engine.
    g19_labels = ["万能", "红4", "黄1"]
    g19 = decide(_engine_state(
        g19_labels, {0, 1}, top="红+2", active_color="R",
        plus2_stack_active=True, plus2_penalty_window=None,
    ))
    assert g19.kind == "N"
    assert g19.reason == "plus2_auto_penalty_wait"
    assert g19.flags.get("auto_penalty_wait") is True
