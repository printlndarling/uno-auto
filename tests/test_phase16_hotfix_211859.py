"""Phase 16 comprehensive hotfix regression tests (offline only).

Covers the 211859 + earlier 173958/203428 verification items:
1. teammate +2 then self has no +2 but ordinary/Reverse/Skip/wild floated ->
   resolve promptly; real pending +2 and Gold-43 g19 stay strict N;
2. 211859 m002 f418 teammate-1-card kill setup: 万能 + one opponent in
   between -> prefer 黄+2 over 黄3; teammate_count >= 2 still skips wild in
   _teammate_playable_after;
3. same-effective-colour wild does not earn the full block_next reward;
4. final-card wild / wild+4 win without colour wheel -> ok, no false
   popup_timeout:color_select;
5. [己方] single-card (浮) marks match the 浮起可出 legal list.

No game launch, no adb input tap, no external API.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor
from tools.run_uno_agent_waydroid import _turn_block_lines
from track_a_v3.pipeline_v3 import (
    resolve_plus2_by_float_truth,
    resolve_plus2_penalty_window,
)
from uno_engine.cards import parse_card
from uno_engine.engine import _teammate_playable_after, decide
from uno_engine.state import GameState, parse_deck

CFG = json.loads(
    (ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8")
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _slots(
    labels: list[str], floated: set[int], *, unknown_idxs: set[int] = frozenset()
) -> list[dict]:
    return [
        {
            "slot": i,
            "label": "unknown" if i in unknown_idxs else lb,
            "card": lb,
            "visible_box": [580 + i * 82, 700, 80, 220],
            "is_floated": i in floated,
        }
        for i, lb in enumerate(labels)
    ]


def _engine_state(
    labels: list[str],
    floated: set[int],
    *,
    top: str,
    active_color: str,
    plus2_stack_active: bool | None = False,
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


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


def _action_res(kind: str, *, x: int, y: int, color: str | None = None,
                selected: str, hand_count: int) -> dict:
    line = f"{kind} {x} {y}" + (f" {color}" if color else "")
    return {
        "scene": "normal",
        "gate": {"gate_operable": True, "scene": "normal", "flags": {}},
        "effective_color": color or "R",
        "top_card_label": "红8",
        "hand_count": hand_count,
        "hand_cards": [selected],
        "hand_slots": [
            {"slot": 0, "visible_box": [100, 600, 80, 210],
             "clickable_box": [108, 600, 64, 210], "label": selected}
        ],
        "decision": {
            "kind": kind, "x_norm": x, "y_norm": y, "color": color,
            "line": line, "reason": "test", "selected_card": selected,
            "flags": {"target_slot": 0},
        },
        "action_line": line,
        "action_kind": kind,
        "x_norm": x,
        "y_norm": y,
        "color": color,
        "x_crop": 853,
        "y_crop": 782,
        "protocol_ok": True,
        "timings_ms": {},
    }


# ---------------------------------------------------------------------------
# 1) teammate +2 followed by self ordinary/Reverse/Skip/wild float truth
# ---------------------------------------------------------------------------
def test_hotfix_plus2_float_truth_ordinary_reverse_skip_wild_resolve():
    cases = [
        # (labels, floated, top, active_color, expected decision kind, card)
        (["红8", "绿2", "黄4"], {0}, "红+2", "R", "P", "红8"),
        (["红Reverse", "黄4", "蓝2"], {0}, "红+2", "R", "P", "红Reverse"),
        (["绿禁止", "黄4", "蓝2"], {0}, "绿+2", "G", "P", "绿禁止"),
        (["万能", "黄4", "绿禁止", "蓝2"], {0}, "红+2", "R", "PC", "万能"),
    ]
    for labels, floated, top, color, exp_kind, exp_card in cases:
        slots = _slots(labels, floated)
        active, resolved = resolve_plus2_by_float_truth(
            True, top, "draw2", gate_operable=True, gate_scene="normal",
            floated_count=len(floated), slots=slots,
        )
        assert (active, resolved) == (False, True), labels
        dec = decide(_engine_state(
            labels, floated, top=top, active_color=color,
            plus2_stack_active=active, plus2_penalty_window=None,
        ))
        assert dec.kind == exp_kind, (labels, dec)
        assert dec.selected_card == exp_card, (labels, dec)
        assert dec.reason != "plus2_auto_penalty_wait"

        # Two stable self frames flip the penalty window to False immediately.
        streak, last, w1 = resolve_plus2_penalty_window(
            streak=0, last_window=None, top_label=top, top_symbol="draw2",
            scene="normal", gate_operable=True, active_seat="self",
            floated_count=len(floated), badge_visible=False,
            float_truth_resolved=resolved,
        )
        streak, last, w2 = resolve_plus2_penalty_window(
            streak=streak, last_window=last, top_label=top, top_symbol="draw2",
            scene="normal", gate_operable=True, active_seat="self",
            floated_count=len(floated), badge_visible=False,
            float_truth_resolved=resolved,
        )
        assert w1 is None and w2 is False


def test_hotfix_plus2_real_pending_and_gold_g19_stay_strict_n():
    # Real 203428 m001-style pending +2 with visible badge / ordinary floats.
    pending = _slots(["万能+4", "绿Reverse", "蓝0", "蓝3"], {0, 2})
    assert resolve_plus2_by_float_truth(
        True, "绿+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=pending, badge_visible=True,
    ) == (True, False)
    for win in (None, True):
        dec = decide(_engine_state(
            ["万能+4", "绿Reverse", "蓝0", "蓝3"], {0, 2},
            top="绿+2", active_color="G",
            plus2_stack_active=True, plus2_penalty_window=win,
        ))
        assert dec.kind == "N"
        assert dec.reason == "plus2_auto_penalty_wait"
        assert dec.flags.get("auto_penalty_wait") is True

    # Gold-43 g19 3-card wild+红4 geometric float stays strict active +2.
    g19 = _slots(["万能", "红4", "黄1"], {0, 1})
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=g19,
    ) == (True, False)
    g19_dec = decide(_engine_state(
        ["万能", "红4", "黄1"], {0, 1}, top="红+2", active_color="R",
        plus2_stack_active=True, plus2_penalty_window=None,
    ))
    assert g19_dec.kind == "N"
    assert g19_dec.reason == "plus2_auto_penalty_wait"


# ---------------------------------------------------------------------------
# 2) 211859 m002 f418 teammate-1-card kill setup
# ---------------------------------------------------------------------------
def _f418_state(*, teammate_cards=("万能",), teammate_count=1,
                next_opp="right", prev_opp="left") -> GameState:
    hand = [
        {"card": lb, "box": (120 + i * 80, 740, 80, 220),
         "is_floated": lb in ("黄3", "黄+2")}
        for i, lb in enumerate(["红禁止", "黄3", "黄+2", "绿禁止"])
    ]
    colors = ["WILD"] if list(teammate_cards) == ["万能"] else ["WILD", "R"]
    return GameState(
        ui_state="normal", top_card="万能+4", active_color="Y",
        turn_owner="self", hand_cards=hand, hand_cards_complete=True,
        game_mode="duo", table_context_present=True, active_seat="self",
        play_direction="ccw", next_opponent=next_opp, prev_opponent=prev_opp,
        opponent_counts_by_seat={"right": 3, "left": 4},
        teammate_cards=list(teammate_cards),
        teammate_colors=colors,
        countdown_s=118,
        prev_played_card="蓝9",
        table_context={
            "teammate_count": teammate_count,
            "teammate_colors": colors,
            "lacks_beliefs": {},
        },
    )


def test_hotfix_211859_f418_teammate_one_card_wild_kill_setup_prefers_draw2():
    d = decide(_f418_state())
    assert d.kind == "P", d
    assert d.selected_card == "黄+2", d
    assert d.reason == "tactical_teammate_kill_setup"
    assert "队友剩1张可接绝杀" in d.strategy_reason
    assert "跳过唯一对手" in d.strategy_reason
    rows = {r["card"]: r for r in d.flags["candidate_scores"]}
    assert rows["黄+2"]["total"] > rows["黄3"]["total"]
    assert rows["黄+2"]["components"]["strategy_fit"] == 40
    assert rows["黄+2"]["components"]["save_power_card"] == -20
    assert rows["黄3"]["components"]["strategy_fit"] == 0
    assert rows["黄+2"]["selected"] is True and rows["黄3"]["selected"] is False


def test_hotfix_teammate_wild_skip_still_applies_for_two_or_more_cards():
    # Phase 9 rule preserved: _teammate_playable_after never treats wild as
    # a concrete playable card, regardless of teammate hand size.
    assert _teammate_playable_after(
        parse_card("黄3"), "Y", parse_deck(["万能"])
    ) == []
    assert [
        c.label() for c in _teammate_playable_after(
            parse_card("黄3"), "Y", parse_deck(["万能", "黄5"])
        )
    ] == ["黄5"]
    # Same f418 hand, but teammate has 2 known cards (万能 + 红4): the
    # one-card kill setup must not trigger, and wild synergy stays skipped.
    d2 = decide(_f418_state(
        teammate_cards=("万能", "红4"), teammate_count=2
    ))
    assert d2.reason != "tactical_teammate_kill_setup"
    for row in d2.flags["candidate_scores"]:
        assert row["components"]["strategy_fit"] == 0
        assert "队友可接万能" not in row.get("rationale", "")
    # If the teammate is directly next, Skip/+2 must not be called kill setup.
    d_next = decide(_f418_state(next_opp="top", prev_opp="left"))
    assert d_next.reason != "tactical_teammate_kill_setup"


# ---------------------------------------------------------------------------
# 3) same-effective-colour wild gets no full block_next reward
# ---------------------------------------------------------------------------
def _wild_block_state(hand_labels: list[str], *, next_lacks=None) -> GameState:
    hand = [
        {"card": lb, "box": (120 + i * 80, 740, 80, 220),
         "is_floated": True}
        for i, lb in enumerate(hand_labels)
    ]
    return GameState(
        ui_state="normal", top_card="黄5", active_color="Y",
        turn_owner="self", hand_cards=hand, hand_cards_complete=True,
        game_mode="duo", table_context_present=True, active_seat="self",
        play_direction="ccw", next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"right": 2, "left": 4},
        teammate_cards=["蓝7", "绿2", "红1", "黄4"],
        teammate_colors=["B", "G", "R", "Y"],
        countdown_s=100, prev_played_card="黄5",
        opponent_lacks_color={"right": list(next_lacks or [])},
    )


def test_hotfix_same_colour_wild_gets_no_full_block_next():
    # Active/next-missing are both yellow, so wild chooses the same active
    # colour: it must not get the +60 block reward; the same-colour big number
    # (which hits next's missing colour) is preferred instead.
    d = decide(_wild_block_state(["万能", "黄3"], next_lacks=["Y"]))
    rows = {r["card"]: r for r in d.flags["candidate_scores"]}
    assert rows["万能"]["components"]["block_next"] == 0
    assert rows["黄3"]["components"]["block_next"] == 60
    assert rows["黄3"]["total"] > rows["万能"]["total"]
    assert d.selected_card == "黄3"

    # A wild that truly changes away from the active colour still earns +60.
    d_switch = decide(_wild_block_state(["万能", "蓝2"]))
    rows_switch = {r["card"]: r for r in d_switch.flags["candidate_scores"]}
    assert rows_switch["万能"]["components"]["block_next"] == 60
    assert d_switch.kind in ("PC", "UPC")
    assert d_switch.selected_card == "万能"
    assert d_switch.color != "Y"


# ---------------------------------------------------------------------------
# 4) final-card wild / wild+4 win: no false popup_timeout:color_select
# ---------------------------------------------------------------------------
def test_hotfix_final_card_wild_and_wild4_win_no_false_popup_timeout():
    for kind, selected, expected_taps in (
        ("PC", "万能", 2),
        ("UPC", "万能+4", 3),
    ):
        clock, taps = FakeClock(), []

        def _tap(x: int, y: int) -> None:
            taps.append((int(x), int(y)))

        ex = WaydroidExecutor(
            ExecutorConfig(dry_run=False, allow_taps=True,
                           color_select_timeout_ms=300,
                           color_select_poll_interval_ms=60),
            tap_fn=_tap,
            probe_fn=lambda: {"scene": "animation", "flags": {"hand_empty": True}},
            clock_fn=clock, sleep_fn=clock.sleep,
        )
        obs = {"scene": "normal", "operable": True, "hand_count": 1,
               "top_card_label": "红8"}
        res = _action_res(kind, x=500, y=800, color="R",
                          selected=selected, hand_count=1)
        result = ex.execute(res, scene="normal", observation=obs)
        assert result.status == "ok", result
        assert result.blocked_reason == ""
        assert result.color_select_skipped_on_win is True
        assert result.win_skip_reason
        assert len(taps) == expected_taps
        assert clock.now < 1.0


# ---------------------------------------------------------------------------
# 5) [己方] single-card (浮) matches 浮起可出 legal list
# ---------------------------------------------------------------------------
def _display_res(hand_cards, raw_floats, *, legal_cards=None,
                 legal_slots=None) -> dict:
    slots = [
        {"slot": i, "label": lb, "is_floated": bool(raw_floats[i])}
        for i, lb in enumerate(hand_cards)
    ]
    flags: dict = {}
    if legal_cards is not None:
        flags["floated_legal_cards"] = list(legal_cards)
    if legal_slots is not None:
        flags["floated_legal_slots"] = list(legal_slots)
    return {
        "scene": "normal",
        "hand_cards": list(hand_cards),
        "hand_slots": slots,
        "decision": {"flags": flags},
        "table_context": {
            "play_direction": "ccw",
            "next_opponent": "right",
            "prev_opponent": "left",
            "left_opponent_count": 4,
            "right_opponent_count": 3,
            "teammate_count": 3,
            "teammate_cards": [],
            "countdown_s": 100,
        },
        "top_card_label": "黄0",
        "effective_color": "Y",
    }


def _hand_line(res: dict) -> str:
    lines = _turn_block_lines(res, "2026-12-20T21:21:18")
    return next(l for l in lines if l.startswith("[己方]"))


def test_hotfix_hand_float_marks_match_legal_float_list():
    # 211859 m002 f333: all 4 raw boxes geometrically floated, only 黄3/黄7
    # actually legal & raised.
    line = _hand_line(_display_res(
        ["红禁止", "黄3", "黄7", "绿禁止"], [True, True, True, True],
        legal_cards=["黄3", "黄7"],
    ))
    assert line.endswith("浮起可出:[黄3,黄7]")
    assert "红禁止(浮)" not in line and "绿禁止(浮)" not in line
    assert "黄3(浮)" in line and "黄7(浮)" in line

    # 211859 m005 f1149: raw 红9/黄6/绿6 floated, only 红9 legal.
    line2 = _hand_line(_display_res(
        ["红9", "黄5", "黄6", "绿5", "绿6"], [True, False, True, False, True],
        legal_cards=["红9"],
    ))
    assert line2.endswith("浮起可出:[红9]")
    assert "红9(浮)" in line2
    assert "黄6(浮)" not in line2 and "绿6(浮)" not in line2

    # Engine-provided exact slot indices are authoritative.
    line3 = _hand_line(_display_res(
        ["万能", "黄4", "蓝2", "蓝8"], [True, True, True, True],
        legal_cards=["黄4"], legal_slots=[1],
    ))
    assert line3.endswith("浮起可出:[黄4]")
    assert "黄4(浮)" in line3
    assert "万能(浮)" not in line3 and "蓝2(浮)" not in line3 and "蓝8(浮)" not in line3

    # No legal float flags -> fallback to raw slots (legacy callers).
    line4 = _hand_line(_display_res(["红3", "黄2"], [False, True]))
    assert "黄2(浮)" in line4 and "红3(浮)" not in line4


# ---------------------------------------------------------------------------
# 3b) light next_opponent_count == 3 attack/control risk weight
# ---------------------------------------------------------------------------
def _three_card_left_state(left_count: int) -> GameState:
    hand = [
        {"card": lb, "box": (120 + i * 80, 740, 80, 220),
         "is_floated": lb in ("红Reverse", "黄9")}
        for i, lb in enumerate(["红5", "红Reverse", "黄9", "绿8"])
    ]
    return GameState(
        ui_state="normal", top_card="黄Reverse", active_color="Y",
        turn_owner="self", hand_cards=hand, hand_cards_complete=True,
        game_mode="duo", table_context_present=True, active_seat="self",
        play_direction="cw", next_opponent="left", prev_opponent="right",
        opponent_counts_by_seat={"left": left_count, "right": 5},
        teammate_cards=["万能", "绿0", "绿6", "蓝0"],
        teammate_colors=["WILD", "G", "G", "B"],
        countdown_s=120, prev_played_card="黄Reverse",
    )


def test_hotfix_three_card_opponent_block_weight_is_light_and_bounded():
    # No teammate red synergy: without the nc==3 block weight the 黄9 number
    # would be preferred and hand the turn to the 3-card left opponent.
    d3 = decide(_three_card_left_state(3))
    rows3 = {r["card"]: r for r in d3.flags["candidate_scores"]}
    assert d3.selected_card == "红Reverse"
    assert rows3["红Reverse"]["components"]["block_next"] == 16
    assert rows3["红Reverse"]["total"] > rows3["黄9"]["total"]

    # nc==4 keeps the conservative +8 weak tier (no broad behaviour change).
    d4 = decide(_three_card_left_state(4))
    rows4 = {r["card"]: r for r in d4.flags["candidate_scores"]}
    assert rows4["红Reverse"]["components"]["block_next"] == 8
    assert d4.selected_card == "黄9"
