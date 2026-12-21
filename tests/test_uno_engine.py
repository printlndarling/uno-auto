"""Unit tests for the deterministic UNO Duo rule & policy engine.

Covers every rule branch and boundary in uno_engine.engine:
base matching, +2 stacking, +4 caution, UNO compound, opponent blocking,
countdown stop-loss, same-colour all-out, duo teammate colour feeding,
colour choice order, scene/turn gating, clickable-box/fence safety, card
parsing and annotation-to-state conversion.
"""
from __future__ import annotations

import pytest

from legacy.phase1.protocol import parse_action
from uno_engine.cards import Card, format_card, normalize_color, parse_card
from uno_engine.engine import choose_color, decide
from uno_engine.rois_bridge import box_center_norm
from uno_engine.state import GameState, HandCard

BOX_A = (800, 650, 60, 200)
BOX_B = (700, 650, 60, 200)
BOX_C = (900, 650, 60, 200)


def hc(label: str, box=BOX_A) -> dict:
    return {"card": label, "box": box}


def make_state(**overrides) -> dict:
    st = {
        "ui_state": "normal",
        "top_card": "红9",
        "active_color": "R",
        "hand_cards": [hc("红3")],
        "teammate_cards": [],
        "opponent_counts": [],
        "countdown_s": 100,
        "game_mode": "duo",
        "same_color_all_out": False,
        "turn_owner": "self",
        "hand_cards_complete": True,
    }
    st.update(overrides)
    return st


# ---------------------------------------------------------------------------
# Card / colour parser
# ---------------------------------------------------------------------------

def test_parse_card_numbers_actions_and_wilds():
    assert parse_card("红9") == Card("R", "number", 9, "红9")
    assert parse_card("绿色0") == Card("G", "number", 0, "绿色0")
    assert parse_card("蓝Reverse") == Card("B", "reverse", None, "蓝Reverse")
    assert parse_card("黄禁止") == Card("Y", "skip", None, "黄禁止")
    assert parse_card("绿+2") == Card("G", "draw2", None, "绿+2")
    assert parse_card("万能") == Card(None, "wild", None, "万能")
    assert parse_card("万能+4") == Card(None, "wild4", None, "万能+4")
    assert parse_card("万能（变色牌）") == Card(None, "wild", None, "万能（变色牌）")
    assert parse_card("红+4") == Card(None, "wild4", None, "红+4")
    assert parse_card("R3") == Card("R", "number", 3, "R3")
    assert parse_card("skip") is None


def test_parse_card_rejects_unknown_and_invalid():
    for bad in (None, "", "unknown", "unknown（看不清）", "看不清", "红", "红10", "红9/蓝3", "红??"):
        assert parse_card(bad) is None, bad


def test_all_dataset_hand_labels_parse():
    labels = (
        "万能", "红2", "红4", "红5", "红6", "红8", "红9", "红禁止",
        "绿+2", "绿0", "绿1", "绿3", "绿6", "绿7", "绿8", "绿Reverse", "绿禁止",
        "蓝+2", "蓝3", "蓝5", "蓝8", "蓝9", "蓝Reverse", "蓝禁止",
        "黄+2", "黄1", "黄3", "黄4", "黄6", "黄9", "黄禁止",
    )
    for label in labels:
        assert parse_card(label) is not None, label


def test_format_card_and_cost_and_normalize_color():
    assert format_card("R", "number", 9) == "红9"
    assert format_card("G", "draw2") == "绿+2"
    assert format_card(None, "wild") == "万能"
    assert format_card(None, "wild4") == "万能+4"
    assert parse_card("红9").cost == 9
    assert parse_card("绿+2").cost == 20
    assert parse_card("绿禁止").cost == 20
    assert parse_card("万能").cost == 50
    assert parse_card("万能+4").cost == 50
    assert normalize_color("红") == "R"
    assert normalize_color("b") == "B"
    assert normalize_color("GREEN") == "G"
    assert normalize_color("unknown") is None
    assert normalize_color("") is None


def test_box_center_norm_matches_protocol_mapping():
    xn, yn = box_center_norm(BOX_A)
    # Hand box center is in the lower part of the canvas and inside the fence.
    assert 0 <= xn <= 1000 and 550 <= yn <= 1000
    action = parse_action(f"P {xn} {yn}")
    assert action.kind == "P"


# ---------------------------------------------------------------------------
# Base matching rules and draw fallback
# ---------------------------------------------------------------------------

def test_base_same_color_play():
    st = make_state(top_card="红5", active_color="R",
                    hand_cards=[hc("红3", BOX_A), hc("蓝7", BOX_B), hc("绿0", BOX_C)])
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "红3"
    assert d.line.startswith("P ")


def test_base_same_number_cross_color_play():
    st = make_state(top_card="红5", active_color="R",
                    hand_cards=[hc("蓝5", BOX_B), hc("绿1", BOX_A), hc("黄0", BOX_C)])
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "蓝5"


def test_base_same_action_type_cross_color_play():
    st = make_state(top_card="红禁止", active_color="R",
                    hand_cards=[hc("蓝禁止", BOX_A), hc("绿1", BOX_B), hc("黄0", BOX_C)])
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "蓝禁止"


def test_number_card_does_not_match_action_type():
    st = make_state(top_card="红禁止", active_color="R",
                    hand_cards=[hc("蓝9", BOX_A)])
    d = decide(st)
    assert d.kind == "D" and d.reason == "no_legal_play_draw"


def test_wild_and_wild4_are_always_legal_and_emit_pc():
    for label, kind in (("万能", "PC"), ("万能+4", "PC")):
        st = make_state(top_card="红9", active_color="R",
                        hand_cards=[hc(label, BOX_A), hc("蓝1", BOX_B), hc("绿0", BOX_C)],
                        teammate_cards=["绿3"])
        d = decide(st)
        assert d.kind == kind
        assert d.color == "G"  # teammate feed wins over remaining 蓝1
        assert d.line == f"PC {d.x_norm} {d.y_norm} G"
        assert parse_action(d.line).kind == "PC"


def test_no_legal_card_draws():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("绿1", BOX_A), hc("蓝2", BOX_B)])
    d = decide(st)
    assert d.kind == "D" and d.line == "D"
    assert d.reason == "no_legal_play_draw"


# ---------------------------------------------------------------------------
# +2 stacking override
# ---------------------------------------------------------------------------

def test_plus2_stack_allows_any_color_draw2_only():
    st = make_state(top_card="红+2", active_color="R",
                    hand_cards=[hc("绿+2", BOX_A), hc("红9", BOX_B), hc("万能+4", BOX_C)])
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "绿+2"
    assert d.flags["match"] == "z+2_stack"
    assert d.legal_cards == ["绿+2"]


def test_plus2_stack_without_draw2_waits_for_auto_penalty_by_default():
    st = make_state(top_card="红+2", active_color="R",
                    hand_cards=[hc("红9", BOX_A), hc("万能+4", BOX_B), hc("红禁止", BOX_C)])
    d = decide(st)
    assert d.kind == "N" and d.reason == "plus2_auto_penalty_wait"
    assert d.flags["auto_penalty_wait"] is True
    assert d.legal_cards == []
    # offline legacy mode restores D for frozen benchmark compatibility
    d_legacy = decide(st, auto_penalty_on_plus2=False)
    assert d_legacy.kind == "D" and d_legacy.reason == "plus2_stack_no_draw2"


def test_plus2_stack_does_not_allow_same_color_non_draw2():
    st = make_state(top_card="绿+2", active_color="G",
                    hand_cards=[hc("绿禁止", BOX_A)])
    d = decide(st)
    assert d.kind == "N" and d.reason == "plus2_auto_penalty_wait"
    d_legacy = decide(st, auto_penalty_on_plus2=False)
    assert d_legacy.kind == "D" and d_legacy.reason == "plus2_stack_no_draw2"


# ---------------------------------------------------------------------------
# +4 caution
# ---------------------------------------------------------------------------

def test_wild4_deprioritised_when_holding_active_color():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("万能+4", BOX_A), hc("红3", BOX_B), hc("万能", BOX_C)])
    d = decide(st)
    assert d.kind == "PC" or d.kind == "P"
    assert d.selected_card == "红3"
    assert d.flags["avoid_wild4"] is True


def test_wild4_allowed_when_no_active_color_card_held():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("万能+4", BOX_A), hc("绿3", BOX_B), hc("蓝0", BOX_C)],
                    teammate_cards=["黄1"])
    d = decide(st)
    assert d.kind == "PC" and d.selected_card == "万能+4"
    assert d.flags["avoid_wild4"] is False
    assert d.color == "Y"


# ---------------------------------------------------------------------------
# UNO compound prefix
# ---------------------------------------------------------------------------

def test_up_prefix_when_two_cards_left():
    st = make_state(top_card="绿0", active_color="G",
                    hand_cards=[hc("绿1", BOX_A), hc("红3", BOX_B)])
    d = decide(st)
    assert d.kind == "UP" and d.selected_card == "绿1"
    assert d.flags["uno_prefix"] is True
    assert parse_action(d.line).kind == "UP"


def test_upc_prefix_when_two_cards_left_with_wild():
    st = make_state(top_card="绿0", active_color="G",
                    hand_cards=[hc("万能", BOX_A), hc("红3", BOX_B)],
                    teammate_cards=["蓝5"])
    d = decide(st)
    assert d.kind == "UPC" and d.selected_card == "万能"
    assert d.color == "B"  # duo teammate feed
    assert d.line.startswith("UPC ") and d.line.endswith(" B")


def test_single_card_win_has_no_uno_prefix_and_prefers_win():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红3", BOX_A)])
    d = decide(st)
    assert d.kind == "P" and d.flags["win"] is True and d.reason == "win"
    assert d.flags["uno_prefix"] is False


def test_win_priority_beats_other_considerations():
    # With one card left there is only one legal choice, even under threat/timer.
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红3", BOX_A)],
                    opponent_counts=[1], countdown_s=5, same_color_all_out=True)
    d = decide(st)
    assert d.kind == "P" and d.reason == "win"


# ---------------------------------------------------------------------------
# Opponent 1-2 card blocking priority
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("count,expected", [(1, "红禁止"), (2, "红禁止"), (0, "红3"), (3, "红3")])
def test_opponent_threat_blocking_priority(count, expected):
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红3", BOX_A), hc("红禁止", BOX_B), hc("绿0", BOX_C)],
                    opponent_counts=[count])
    d = decide(st)
    assert d.kind == "P"
    assert d.selected_card == expected
    if count in (1, 2):
        assert d.flags["opponent_threat"] is True
        assert d.reason == "opponent_block"
    else:
        assert d.flags["opponent_threat"] is False


def test_cross_color_blocker_also_counts_as_blocking():
    # Top 红禁止: 红3 matches the active colour (non-blocking); 黄禁止 matches
    # the action type across colours and is blocking. Threat prefers 黄禁止.
    st = make_state(top_card="红禁止", active_color="R",
                    hand_cards=[hc("红3", BOX_A), hc("黄禁止", BOX_B), hc("绿0", BOX_C)],
                    opponent_counts=[2])
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "黄禁止" and d.reason == "opponent_block"


# ---------------------------------------------------------------------------
# Stop-loss high-card shedding when countdown <= 30s
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("countdown,expected", [(30, "红9"), (29.9, "红9"), (31, "蓝5"), (None, "蓝5")])
def test_stop_loss_boundary(countdown, expected):
    st = make_state(top_card="红5", active_color="R",
                    hand_cards=[hc("蓝5", BOX_A), hc("红9", BOX_B), hc("绿0", BOX_C)],
                    countdown_s=countdown)
    d = decide(st)
    assert d.kind == "P" and d.selected_card == expected
    if countdown is not None and countdown <= 30:
        assert d.flags["stop_loss"] is True and d.reason == "stop_loss_high_card"
    else:
        assert d.flags["stop_loss"] is False


def test_stop_loss_prefers_high_cost_action_card():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红3", BOX_A), hc("红禁止", BOX_B)],
                    countdown_s=10)
    d = decide(st)
    assert d.selected_card == "红禁止"  # cost 20 > 3


def test_stop_loss_still_respects_wild4_caution():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("万能+4", BOX_A), hc("红3", BOX_B), hc("绿0", BOX_C)],
                    countdown_s=10)
    d = decide(st)
    assert d.selected_card == "红3"
    assert d.kind == "P"


# ---------------------------------------------------------------------------
# Same-colour all-out custom rule
# ---------------------------------------------------------------------------

def test_same_color_all_out_prefers_active_color_group():
    # Top 黄3, active Y: 红3 is legal by number; 黄禁止/黄Reverse by colour.
    st = make_state(top_card="黄3", active_color="Y",
                    hand_cards=[hc("红3", BOX_A), hc("黄禁止", BOX_B), hc("黄Reverse", BOX_C)],
                    same_color_all_out=True)
    d = decide(st)
    assert d.selected_card in ("黄禁止", "黄Reverse")
    assert d.flags["same_color_all_out"] is True
    assert d.reason == "same_color_all_out"


def test_same_color_all_out_disabled_prefers_default_cheap_card():
    st = make_state(top_card="黄3", active_color="Y",
                    hand_cards=[hc("红3", BOX_A), hc("黄禁止", BOX_B), hc("黄Reverse", BOX_C)],
                    same_color_all_out=False)
    d = decide(st)
    assert d.selected_card == "红3"
    assert d.flags["same_color_all_out"] is False


def test_same_color_all_out_requires_two_active_color_cards():
    st = make_state(top_card="黄3", active_color="Y",
                    hand_cards=[hc("红3", BOX_A), hc("黄禁止", BOX_B)],
                    same_color_all_out=True)
    d = decide(st)
    assert d.selected_card == "红3"
    assert d.flags["same_color_all_out"] is False


def test_same_color_all_out_disabled_on_draw2_stack():
    st = make_state(top_card="黄+2", active_color="Y",
                    hand_cards=[hc("绿+2", BOX_A), hc("黄禁止", BOX_B), hc("红3", BOX_C)],
                    same_color_all_out=True)
    d = decide(st)
    assert d.selected_card == "绿+2"
    assert d.flags["same_color_all_out"] is False


# ---------------------------------------------------------------------------
# Duo teammate colour feeding and choose_color precedence
# ---------------------------------------------------------------------------

def test_teammate_feed_one_or_two_cards_in_duo():
    st1 = GameState.from_dict(make_state(teammate_cards=["绿1"]))
    assert choose_color(st1, []) == "G"
    st2 = GameState.from_dict(make_state(teammate_cards=["蓝3", "蓝5"]))
    assert choose_color(st2, []) == "B"


def test_teammate_feed_disabled_for_three_cards_or_solo():
    st3 = GameState.from_dict(make_state(teammate_cards=["蓝3", "蓝5", "蓝8"]))
    remaining = [HandCard(parse_card("红1"))]
    assert choose_color(st3, remaining) == "R"  # falls back to own majority
    solo = GameState.from_dict(make_state(game_mode="solo", teammate_cards=["蓝3"]))
    assert choose_color(solo, remaining) == "R"


def test_teammate_feed_tie_uses_color_order():
    st = GameState.from_dict(make_state(teammate_cards=["绿1", "蓝3"]))
    assert choose_color(st, []) == "B"  # COLORS order R,B,G,Y -> B before G


def test_choose_color_precedence():
    remaining = [HandCard(parse_card("红1")), HandCard(parse_card("红2"))]
    st = GameState.from_dict(make_state(
        active_color="Y", teammate_cards=["绿3"], color_choice="Y", prefer_color="G"))
    assert choose_color(st, remaining) == "Y"  # explicit color_choice first
    st = GameState.from_dict(make_state(
        active_color="Y", teammate_cards=["绿3"], prefer_color="G"))
    assert choose_color(st, remaining) == "G"  # prefer_color next
    st = GameState.from_dict(make_state(active_color="Y", teammate_cards=["绿3"]))
    assert choose_color(st, remaining) == "G"  # teammate feed next
    st = GameState.from_dict(make_state(active_color="Y"))
    assert choose_color(st, remaining) == "R"  # own majority
    st = GameState.from_dict(make_state(active_color="Y"))
    assert choose_color(st, []) == "Y"  # active color fallback
    assert choose_color(GameState(), []) == "R"  # final fallback


# ---------------------------------------------------------------------------
# UI scene / turn gating
# ---------------------------------------------------------------------------

def test_color_select_emits_c_without_boxes():
    st = make_state(ui_state="color_select", hand_cards=["红3", "蓝5"],
                    color_choice="B", hand_cards_complete=False)
    d = decide(st)
    assert d.kind == "C" and d.line == "C B" and d.color == "B"
    assert d.flags["color_select"] is True


def test_actionable_scenes_are_accepted():
    for scene in ("normal", "uno_two_cards", "plus2_stack"):
        st = make_state(ui_state=scene, top_card="红9", active_color="R",
                        hand_cards=[hc("红3", BOX_A)])
        assert decide(st).kind == "P", scene


@pytest.mark.parametrize("scene", [
    "animation", "challenge_prompt", "round_end", "other",
    "partial", "unknown", "draw_penalty",
])
def test_unsupported_scenes_degrade_to_n(scene):
    st = make_state(ui_state=scene, hand_cards=[hc("红3", BOX_A)])
    d = decide(st)
    assert d.kind == "N" and d.line == "N"
    assert d.reason == f"unsupported_scene:{scene}"


def test_draw_result_scene_returns_draw_play_or_keep():
    st = make_state(ui_state="draw_result", hand_cards=[hc("红3", BOX_A)], drawn_card=None)
    d = decide(st)
    assert d.kind == "DRAW_KEEP"
    assert d.reason == "draw_result_drawn_card_unknown_safe_keep"


@pytest.mark.parametrize("owner", ["teammate", "opponent", "unknown"])
def test_not_self_turn_degrades_to_n(owner):
    st = make_state(turn_owner=owner, hand_cards=[hc("红3", BOX_A)])
    d = decide(st)
    assert d.kind == "N" and d.reason == f"not_self_turn:{owner}"


def test_turn_owner_none_or_self_is_allowed():
    for owner in (None, "self"):
        st = make_state(turn_owner=owner, hand_cards=[hc("红3", BOX_A)])
        assert decide(st).kind == "P"


# ---------------------------------------------------------------------------
# Incomplete / malformed states and click safety
# ---------------------------------------------------------------------------

def test_incomplete_hand_cards_degrade_to_n():
    st = make_state(hand_cards_complete=False, hand_cards=[hc("红3", BOX_A)])
    d = decide(st)
    assert d.kind == "N" and d.reason == "hand_cards_incomplete"


def test_unparsed_top_card_degrades_to_n():
    for top in ("unknown", "看不清", None, ""):
        st = make_state(top_card=top, active_color="R", hand_cards=[hc("红3", BOX_A)])
        d = decide(st)
        assert d.kind == "N" and d.reason == "top_card_unparsed"


def test_unparsed_hand_card_degrades_to_n():
    st = make_state(hand_cards=[hc("红3", BOX_A), hc("红??", BOX_B)])
    d = decide(st)
    assert d.kind == "N" and d.reason.startswith("hand_card_unparsed")


def test_empty_hand_degrades_to_n():
    st = make_state(hand_cards=[])
    d = decide(st)
    assert d.kind == "N" and d.reason == "empty_hand"


def test_effective_color_fallback_and_unknown():
    # Coloured top card supplies the active colour when active_color is absent.
    st = make_state(top_card="蓝5", active_color=None, hand_cards=[hc("蓝3", BOX_A)])
    assert decide(st).kind == "P"
    # Wild top with no active colour is unknown -> N rather than guessing.
    st = make_state(top_card="万能", active_color=None, hand_cards=[hc("蓝3", BOX_A)])
    d = decide(st)
    assert d.kind == "N" and d.reason == "effective_color_unknown"


def test_missing_clickable_box_degrades_to_n():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红3", None)])
    d = decide(st)
    assert d.kind == "N" and d.reason == "missing_clickable_box"
    assert d.legal_cards == ["红3"]


def test_selection_skips_legal_cards_without_clickable_box():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红1", None), hc("红3", BOX_A), hc("绿0", BOX_C)])
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "红3"
    assert set(d.legal_cards) == {"红1", "红3"}


def test_target_outside_bottom_fence_degrades_to_n():
    st = make_state(top_card="红9", active_color="R",
                    hand_cards=[hc("红3", (800, 80, 60, 60))])
    d = decide(st)
    assert d.kind == "N" and d.reason == "target_outside_bottom_fence"


def test_flexible_input_formats_and_state_aliases():
    # effective_color alias, opponent dicts, string teammate cards, x/y/w/h boxes.
    st = {
        "scene": "normal",
        "top_card": "红9",
        "effective_color": "红",
        "hand_cards": [{"label": "红3", "x": 800, "y": 650, "w": 60, "h": 200}],
        "teammate_cards": "绿1, 蓝3",
        "opponents": [{"count": 7}],
        "countdown_s": "30",
    }
    gs = GameState.from_dict(st)
    assert gs.active_color == "R"
    assert gs.teammate_cards == ["绿1", "蓝3"]
    assert gs.opponent_counts == [7]
    assert gs.countdown_s == 30.0
    assert decide(st).kind == "P"


def test_decision_line_always_strict_protocol_parseable():
    cases = [
        make_state(hand_cards=[hc("红3", BOX_A)]),
        make_state(hand_cards=[hc("红3", BOX_A), hc("红4", BOX_B)]),
        make_state(hand_cards=[hc("万能", BOX_A)]),
        make_state(hand_cards=[hc("万能+4", BOX_A), hc("红4", BOX_B)]),
        make_state(ui_state="color_select", color_choice="G"),
        make_state(hand_cards=[hc("绿1", BOX_A)]),
        make_state(ui_state="animation", hand_cards=[hc("红3", BOX_A)]),
    ]
    for st in cases:
        d = decide(st)
        parsed = parse_action(d.line)
        assert parsed.kind == d.kind
        if d.kind in ("P", "UP", "PC", "UPC"):
            assert parsed.x_norm == d.x_norm and parsed.y_norm == d.y_norm
            assert parsed.color == d.color
        elif d.kind == "C":
            assert parsed.color == d.color
        elif d.kind == "N":
            assert parsed.note == ""
