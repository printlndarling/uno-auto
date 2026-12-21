"""Tests for real-device Shadow fixes: auto-float, draw_result, +2 auto-penalty,
explicit colour logs, guarded Waydroid executor, and the three-mode agent.

All ADB interactions are mocked/in-memory; no device commands are executed.
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.waydroid_executor import (
    ExecutorConfig,
    ExecutorSafetyError,
    WaydroidExecutor,
    norm_to_pixel,
)
from tools.run_uno_agent_waydroid import (
    build_executor_config,
    build_observation,
    run_agent,
)
from tools.shadow_mode_waydroid import StabilityDebouncer, _format_recommendation
from track_a_v3.pipeline_v3 import (
    annotate_hand_floats,
    filter_duplicate_hand_boxes,
)
from uno_engine.engine import choose_color_with_reason, decide
from uno_engine.state import GameState, parse_hand

CFG = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


def make_executor(*, clock: FakeClock | None = None, taps: list | None = None,
                  probe_fn=None, capture_fn=None, stop_fn=None,
                  tap_fn_override=None, **cfg_kw) -> WaydroidExecutor:
    clock = clock or FakeClock()
    taps = taps if taps is not None else []
    cfg = ExecutorConfig(
        dry_run=cfg_kw.pop("dry_run", False),
        allow_taps=cfg_kw.pop("allow_taps", True),
        **cfg_kw,
    )
    def _tap(x: int, y: int) -> None:
        taps.append({"x": int(x), "y": int(y), "t": round(clock.now, 6)})
    return WaydroidExecutor(
        cfg, tap_fn=tap_fn_override or _tap, probe_fn=probe_fn, capture_fn=capture_fn,
        clock_fn=clock, sleep_fn=clock.sleep, stop_fn=stop_fn,
    )


def action_res(kind: str, *, x=None, y=None, color=None, selected="红3",
               scene="normal", button=None, selected_slot=0, line=None,
               operable=True, hand_count=5, top="绿1", hand_cards=None,
               drawn_card=None, reason="test") -> dict:
    flags = {"target_slot": selected_slot}
    if button:
        flags["button"] = button
    if line is None:
        if kind in ("P", "UP"):
            line = f"{kind} {x} {y}"
        elif kind in ("PC", "UPC"):
            line = f"{kind} {x} {y} {color}"
        elif kind == "C":
            line = f"C {color}"
        else:
            line = kind
    return {
        "scene": scene,
        "gate": {"gate_operable": operable, "scene": scene, "flags": {}},
        "effective_color": color or "G",
        "top_card_label": top,
        "hand_count": hand_count,
        "hand_cards": list(hand_cards or ["红3", "蓝2", "绿1"]),
        "hand_slots": [
            {"slot": i, "visible_box": [100 + i * 80, 600, 80, 210],
             "clickable_box": [108 + i * 80, 600, 64, 210], "label": c}
            for i, c in enumerate(hand_cards or ["红3", "蓝2", "绿1"])
        ],
        "decision": {
            "kind": kind, "x_norm": x, "y_norm": y, "color": color,
            "line": line, "reason": reason, "selected_card": selected,
            "flags": flags,
        },
        "action_line": line,
        "action_kind": kind,
        "x_norm": x,
        "y_norm": y,
        "color": color,
        "x_crop": int(round(x / 1000.0 * 1705)) if x is not None else None,
        "y_crop": int(round(y / 1000.0 * 959)) if y is not None else None,
        "protocol_ok": True,
        "timings_ms": {
            "vision_gate": 1.0, "hand_strip_yolo": 2.0, "top_card_yolo": 1.0,
            "top_card_cls": 2.0, "hand_slot_cls": 3.0, "uno_engine": 0.2,
        },
        "drawn_card": drawn_card,
    }


def hc(label: str, x: int = 100, y: int = 750, w: int = 80, h: int = 200,
       floated: bool | None = None) -> dict:
    d = {"card": label, "box": (x, y, w, h)}
    if floated is not None:
        d["is_floated"] = floated
    return d


# ---------------------------------------------------------------------------
# Task 1: auto-float geometry / hand dedupe / debouncer no-spam
# ---------------------------------------------------------------------------

def test_float_annotation_mixed_and_selected_layouts():
    # Selected/raised card is clearly floated; other dropped cards are not.
    slots = [
        {"visible_box": [578, 646, 76, 303], "clickable_box": [586, 646, 60, 303]},
        {"visible_box": [667, 743, 71, 201], "clickable_box": [675, 743, 55, 201]},
        {"visible_box": [740, 738, 81, 206], "clickable_box": [748, 738, 65, 206]},
    ]
    n = annotate_hand_floats(slots)
    assert n == 1
    assert [s["is_floated"] for s in slots] == [True, False, False]
    # All cards raised together on a 1-2 card hand -> all floated (absolute rule)
    two = [
        {"visible_box": [600, 610, 90, 330], "clickable_box": [610, 610, 70, 330]},
        {"visible_box": [720, 615, 90, 325], "clickable_box": [730, 615, 70, 325]},
    ]
    assert annotate_hand_floats(two) == 2
    assert all(s["is_floated"] for s in two)


def test_float_annotate_unfloated_baseline():
    slots = [
        {"visible_box": [578, 720, 76, 220], "clickable_box": [586, 720, 60, 220]},
        {"visible_box": [667, 725, 71, 215], "clickable_box": [675, 725, 55, 215]},
    ]
    assert annotate_hand_floats(slots) == 0
    assert all(not s["is_floated"] for s in slots)


def test_hand_box_filter_drops_reflection_and_narrow_sliver():
    # f278 anomaly: 5 real cards + 22px edge sliver -> 5 slots
    boxes = [
        {"box": [662, 746, 79, 138]},
        {"box": [750, 742, 63, 139]},
        {"box": [821, 739, 75, 143]},
        {"box": [903, 738, 74, 145]},
        {"box": [982, 739, 22, 145]},
        {"box": [1002, 739, 168, 144]},
    ]
    out = filter_duplicate_hand_boxes(boxes)
    assert len(out) == 5
    assert all(b["box"][2] != 22 for b in out)
    # reflection duplicates below hand strip (short boxes) are removed
    upper = [{"box": [600 + i * 90, 730, 85, 220]} for i in range(5)]
    lower_reflection = [{"box": [600 + i * 90, 880, 85, 62]} for i in range(4)]
    out2 = filter_duplicate_hand_boxes(upper + lower_reflection)
    assert len(out2) == 5
    # wide + nested duplicate detection from Gold g39 style boxes is preserved
    g39 = [
        {"box": [658, 740, 87, 214]}, {"box": [739, 731, 236, 222]},
        {"box": [739, 736, 71, 218]}, {"box": [971, 729, 217, 225]},
    ]
    assert len(filter_duplicate_hand_boxes(g39)) == 4


def test_engine_float_constraint_never_clicks_unfloated_card():
    # Top 绿1 active G, legal: 绿1? hand 绿1? use 绿2 legal color G unfloated; 红3 illegal
    st = GameState(
        ui_state="normal", top_card="绿1", active_color="G", turn_owner="self",
        hand_cards=[hc("绿2", floated=False), hc("红3", floated=False)],
    )
    d = decide(st)
    # Phase 3 Bug A: zero floated cards on a confirmed self turn = official UI
    # says no playable card -> immediately draw (D), never click unfloated.
    assert d.kind == "D" and d.reason == "no_legal_floated_draw"
    assert d.flags.get("float_truth_zero_floated") is True
    assert d.strategy_reason

    # One legal card floated, another unfloated: action constrained to floated one
    st2 = GameState(
        ui_state="normal", top_card="绿1", active_color="G", turn_owner="self",
        hand_cards=[hc("绿2", x=100, floated=False), hc("绿3", x=300, floated=True)],
    )
    d2 = decide(st2)
    assert d2.kind == "UP" and d2.selected_card == "绿3"
    assert d2.flags["target_slot"] == 1 and d2.flags["floated_only"] is True

    # No legal playable card at all -> drawing is still allowed without floats
    st3 = GameState(
        ui_state="normal", top_card="绿1", active_color="G", turn_owner="self",
        hand_cards=[hc("红3", floated=False), hc("蓝5", floated=False)],
    )
    d3 = decide(st3)
    assert d3.kind == "D" and d3.reason == "no_legal_play_draw"


def test_debouncer_dedupes_coordinate_jitter_same_turn():
    deb = StabilityDebouncer(needed=2)
    base = action_res("PC", x=455, y=815, color="B", selected="蓝3", hand_count=5)
    a = dict(base, action_line="PC 455 815 B")
    b = dict(base, action_line="PC 456 816 B", x_norm=456, y_norm=816)
    c = dict(base, action_line="PC 457 814 B", x_norm=457, y_norm=814)
    emits = []
    for r in (a, a, b, c, b, c, b):
        emits.append(deb.update(r)[1])
    # Only the very first stable frame emits; 1-2px jitter never re-emits.
    assert emits.count(True) == 1
    # A different target slot / action kind in the same turn is distinct
    other = action_res("P", x=500, y=800, selected="红3", selected_slot=1, hand_count=5)
    other["effective_color"] = base["effective_color"]
    other["top_card_label"] = base["top_card_label"]
    other["hand_cards"] = base["hand_cards"]
    deb2 = StabilityDebouncer(needed=2)
    assert deb2.update(base)[1] is False
    assert deb2.update(base)[1] is True
    # stability_key is unchanged, but a different action kind/target slot in
    # the same turn is a distinct recommendation and emits once.
    assert deb2.update(other)[1] is True
    assert deb2.update(other)[1] is False


# ---------------------------------------------------------------------------
# Task 2: +2 auto-penalty, draw_result policy, explicit colour
# ---------------------------------------------------------------------------

def test_plus2_auto_penalty_default_n_and_legacy_d():
    st = GameState(ui_state="normal", top_card="红+2", active_color="R", turn_owner="self",
                   hand_cards=[hc("红3")], plus2_stack_active=True)
    d = decide(st)
    assert d.kind == "N" and d.reason == "plus2_auto_penalty_wait"
    assert d.flags["auto_penalty_wait"] is True
    assert decide(st, auto_penalty_on_plus2=False).kind == "D"


def test_plus2_no_floated_stackable_waits_and_never_taps_draw():
    st = GameState(ui_state="normal", top_card="红+2", active_color="R", turn_owner="self",
                   hand_cards=[hc("绿+2", x=100, floated=False), hc("红9", x=300, floated=False)],
                   plus2_stack_active=True)
    d = decide(st)
    assert d.kind == "N" and d.reason == "plus2_stack_no_floated_draw2"
    taps: list = []
    ex = make_executor(taps=taps)
    obs = {"scene": "normal", "operable": True, "hand_count": 2, "top_card_label": "红+2"}
    res = ex.execute(d.as_dict(), scene="normal", observation=obs)
    assert res.status == "noop"
    assert taps == []  # no draw-pile tap on auto penalty


def test_draw_result_policy_play_keep_and_protective_unknown():
    # unknown drawn card -> conservative keep
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("红3")], drawn_card="unknown")
    d = decide(st)
    assert d.kind == "DRAW_KEEP" and d.reason == "draw_result_drawn_card_unknown_safe_keep"
    assert d.flags["button"] == "draw_result_keep_btn"
    assert (d.x_norm, d.y_norm) == (435, 651)

    # legal number card -> play
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("红3")], drawn_card="红5")
    d = decide(st)
    assert d.kind == "DRAW_PLAY" and d.reason == "draw_result_number_card_play"
    assert d.flags["button"] == "draw_result_play_btn"
    assert (d.x_norm, d.y_norm) == (570, 650)

    # illegal number card -> keep
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("红3")], drawn_card="蓝5")
    d = decide(st)
    assert d.kind == "DRAW_KEEP" and d.reason == "draw_result_drawn_card_not_legal"

    # legal action card -> play
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("红3")], drawn_card="红禁止")
    d = decide(st)
    assert d.kind == "DRAW_PLAY" and d.reason == "draw_result_action_card_play"

    # wild +4 with abundant hand, no stop-loss, no teammate threat -> keep
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc(x) for x in ["红3", "蓝2", "绿1", "黄4", "蓝7"]],
                   drawn_card="万能+4", countdown_s=120)
    d = decide(st)
    assert d.kind == "DRAW_KEEP" and d.reason == "draw_result_wild_hand_abundant_keep"

    # wild +4 with countdown <=30s -> play with explicit colour + reason
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("红3"), hc("蓝2"), hc("蓝5"), hc("绿1"), hc("黄4")],
                   drawn_card="万能+4", countdown_s=30)
    d = decide(st)
    assert d.kind == "DRAW_PLAY" and d.reason == "draw_result_wild_stop_loss_play"
    assert d.color == "B" and d.flags["color_reason"] == "hand_majority"
    assert d.flags["color_counts"] == {"R": 1, "B": 2, "G": 1, "Y": 1}

    # wild with duo teammate on 1-2 cards -> play feeding teammate colour
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("蓝2"), hc("蓝5"), hc("绿1")],
                   teammate_cards=["红1", "红2"], drawn_card="万能", countdown_s=100)
    d = decide(st)
    assert d.kind == "DRAW_PLAY" and d.reason == "draw_result_wild_teammate_low_play"
    assert d.color == "R" and d.flags["color_reason"] == "duo_teammate_feed"

    # sparse hand wild -> play
    st = GameState(ui_state="draw_result", top_card="红9", active_color="R",
                   turn_owner="self", hand_cards=[hc("蓝2"), hc("蓝5")],
                   drawn_card="万能", countdown_s=100)
    d = decide(st)
    assert d.kind == "DRAW_PLAY" and d.reason == "draw_result_wild_sparse_hand_play"
    assert d.color == "B"


def test_explicit_color_output_for_pc_upc_c_and_log_format():
    st = GameState(ui_state="normal", top_card="红9", active_color="R", turn_owner="self",
                   hand_cards=[hc("万能", x=100), hc("蓝2", x=200), hc("蓝4", x=300), hc("绿1", x=400)])
    d = decide(st)
    assert d.kind == "PC" and d.color == "B"
    assert d.flags["color_reason"] == "hand_majority"
    assert d.flags["color_counts"] == {"R": 0, "B": 2, "G": 1, "Y": 0}
    assert d.line == f"PC {d.x_norm} {d.y_norm} B"
    res = action_res(d.kind, x=d.x_norm, y=d.y_norm, color=d.color, selected=d.selected_card,
                     line=d.line)
    res["decision"] = d.as_dict()
    res["decision"]["x_norm"] = d.x_norm
    res["decision"]["y_norm"] = d.y_norm
    # shadow compact recommendation explicitly shows target -> colour
    assert _format_recommendation(res) == f"PC {d.selected_card} -> B ({d.x_norm},{d.y_norm})"

    # C standalone uses same deterministic color chooser
    st_c = GameState(ui_state="color_select", turn_owner="self",
                     hand_cards=[hc("红1"), hc("红3"), hc("蓝2")])
    dc = decide(st_c)
    assert dc.kind == "C" and dc.color == "R" and dc.line == "C R"
    assert dc.flags["color_reason"] == "hand_majority"

    # teammate feed beats own majority in duo
    st_t = GameState(ui_state="normal", top_card="红9", active_color="R", turn_owner="self",
                     hand_cards=[hc("万能", x=100), hc("蓝2", x=200), hc("蓝4", x=300)],
                     teammate_cards=["绿1", "绿3"])
    assert choose_color_with_reason(st_t, parse_hand(st_t.hand_cards)[0])[:2] == (
        "G", "duo_teammate_feed")


# ---------------------------------------------------------------------------
# Task 3: executor precision, timing, guards
# ---------------------------------------------------------------------------

def test_executor_two_step_play_timing_and_second_tap_offset():
    clock = FakeClock()
    taps = []
    ex = make_executor(clock=clock, taps=taps)
    res = action_res("P", x=500, y=800)
    r = ex.execute(res, scene="normal", observation={"scene": "normal", "operable": True,
                                                    "hand_count": 5, "top_card_label": "绿1"})
    assert r.status == "ok" and len(r.taps) == 2
    px, py = norm_to_pixel(500, 800)
    assert [(t["x"], t["y"]) for t in taps] == [(px, py), (px, py)]
    assert taps[1]["t"] - taps[0]["t"] == pytest.approx(0.18, abs=1e-6)
    assert [s["role"] for s in r.taps] == ["hand_card", "hand_card"]

    # custom second_tap_dy_norm shifts only the confirm tap
    clock2, taps2 = FakeClock(), []
    ex2 = make_executor(clock=clock2, taps=taps2, second_tap_dy_norm=10)
    r2 = ex2.execute(res, scene="normal", observation={"scene": "normal", "operable": True,
                                                      "hand_count": 5, "top_card_label": "绿1"})
    assert r2.status == "ok"
    _, py2 = norm_to_pixel(500, 810)
    assert taps2[0]["y"] == py and taps2[1]["y"] == py2


def test_executor_up_pc_upc_sequences_and_color_popup():
    obs = {"scene": "normal", "operable": True, "hand_count": 2, "top_card_label": "绿1"}

    # UP: one UNO tap, 180ms, select card, 180ms, confirm card
    clock, taps = FakeClock(), []
    ex = make_executor(clock=clock, taps=taps)
    r = ex.execute(action_res("UP", x=500, y=800), scene="uno_two_cards", observation=obs)
    assert r.status == "ok" and len(taps) == 3
    ux, uy = norm_to_pixel(*[CFG["buttons"]["uno_btn"]["x_norm"], CFG["buttons"]["uno_btn"]["y_norm"]])
    cx, cy = norm_to_pixel(500, 800)
    assert (taps[0]["x"], taps[0]["y"]) == (ux, uy)
    assert [(t["x"], t["y"]) for t in taps[1:]] == [(cx, cy), (cx, cy)]
    assert taps[1]["t"] - taps[0]["t"] == pytest.approx(0.18, abs=1e-6)
    assert taps[2]["t"] - taps[1]["t"] == pytest.approx(0.18, abs=1e-6)

    # PC: two-step P -> poll popup -> tap color (popup closes after color tap)
    clock, taps = FakeClock(), []
    rx, ry = norm_to_pixel(CFG["buttons"]["color_R"]["x_norm"], CFG["buttons"]["color_R"]["y_norm"])
    pc_open = {"v": True}
    def _pc_tap(x, y):
        taps.append({"x": int(x), "y": int(y), "t": round(clock.now, 6)})
        if (x, y) == (rx, ry):
            pc_open["v"] = False
    ex = make_executor(clock=clock, tap_fn_override=_pc_tap,
                       probe_fn=lambda: {"scene": "color_select" if pc_open["v"] else "normal"})
    r = ex.execute(action_res("PC", x=500, y=800, color="R", selected="万能"),
                   scene="normal", observation=obs)
    assert r.status == "ok" and len(taps) == 3
    assert (taps[-1]["x"], taps[-1]["y"]) == (rx, ry)
    assert r.taps[-1]["role"] == "color_R" and r.taps[-1]["actual"] is True
    assert r.color_select_retry_count == 0

    # UPC: UNO + two-step P + popup color (popup closes after color tap)
    clock, taps = FakeClock(), []
    bx, by = norm_to_pixel(CFG["buttons"]["color_B"]["x_norm"], CFG["buttons"]["color_B"]["y_norm"])
    upc_open = {"v": True}
    def _upc_tap(x, y):
        taps.append({"x": int(x), "y": int(y), "t": round(clock.now, 6)})
        if (x, y) == (bx, by):
            upc_open["v"] = False
    ex = make_executor(clock=clock, tap_fn_override=_upc_tap,
                       probe_fn=lambda: {"scene": "color_select" if upc_open["v"] else "normal"})
    r = ex.execute(action_res("UPC", x=500, y=800, color="B", selected="万能"),
                   scene="uno_two_cards", observation=obs)
    assert r.status == "ok" and len(taps) == 4
    assert (taps[-1]["x"], taps[-1]["y"]) == (bx, by)
    assert (taps[0]["x"], taps[0]["y"]) == (ux, uy)
    assert r.color_select_retry_count == 0


def test_executor_pc_popup_timeout_no_deadlock_and_no_color_tap():
    clock, taps = FakeClock(), []
    ex = make_executor(clock=clock, taps=taps, probe_fn=lambda: {"scene": "normal"},
                       color_select_timeout_ms=300, color_select_poll_interval_ms=60)
    r = ex.execute(action_res("PC", x=500, y=800, color="R", selected="万能"),
                   scene="normal", observation={"scene": "normal", "operable": True,
                                                "hand_count": 2, "top_card_label": "绿1"})
    assert r.status == "timeout" and r.blocked_reason == "popup_timeout:color_select"
    assert len(taps) == 2  # only card taps; color tap skipped safely
    assert clock.now < 1.5


def test_executor_standalone_c_d_draw_play_keep():
    # C standalone single color tap
    taps = []
    ex = make_executor(taps=taps)
    r = ex.execute(action_res("C", color="G", scene="color_select", operable=False,
                              selected=None, selected_slot=None),
                   scene="color_select")
    assert r.status == "ok" and len(taps) == 1
    gx, gy = norm_to_pixel(CFG["buttons"]["color_G"]["x_norm"], CFG["buttons"]["color_G"]["y_norm"])
    assert (taps[0]["x"], taps[0]["y"]) == (gx, gy)

    # D single draw pile tap
    taps = []
    ex = make_executor(taps=taps)
    r = ex.execute(action_res("D", scene="normal"), scene="normal",
                   observation={"scene": "normal", "operable": True, "hand_count": 5, "top_card_label": "绿1"})
    assert r.status == "ok" and len(taps) == 1
    dx, dy = norm_to_pixel(CFG["buttons"]["draw_pile"]["x_norm"], CFG["buttons"]["draw_pile"]["y_norm"])
    assert (taps[0]["x"], taps[0]["y"]) == (dx, dy)

    # DRAW_PLAY / DRAW_KEEP single taps on their verified buttons
    for kind, btn in (("DRAW_PLAY", "draw_result_play_btn"), ("DRAW_KEEP", "draw_result_keep_btn")):
        taps = []
        ex = make_executor(taps=taps)
        res = action_res(kind, scene="draw_result", operable=False, selected="蓝7",
                         button=btn, selected_slot=None)
        r = ex.execute(res, scene="draw_result")
        assert r.status == "ok" and len(taps) == 1
        ex_btn = norm_to_pixel(CFG["buttons"][btn]["x_norm"], CFG["buttons"][btn]["y_norm"])
        assert (taps[0]["x"], taps[0]["y"]) == ex_btn


def test_executor_challenge_decline_only_never_challenge_button():
    taps = []
    ex = make_executor(taps=taps)
    # pipeline legacy shape: P + plus4_decline_btn flag in challenge_prompt
    res = action_res("P", x=CFG["buttons"]["plus4_decline_btn"]["x_norm"],
                     y=CFG["buttons"]["plus4_decline_btn"]["y_norm"],
                     selected="接受加牌", scene="challenge_prompt", operable=False,
                     button="plus4_decline_btn")
    r = ex.execute(res, scene="challenge_prompt")
    assert r.status == "ok" and len(taps) == 1
    dx, dy = norm_to_pixel(CFG["buttons"]["plus4_decline_btn"]["x_norm"],
                           CFG["buttons"]["plus4_decline_btn"]["y_norm"])
    cx, cy = norm_to_pixel(CFG["buttons"]["plus4_challenge_btn"]["x_norm"],
                           CFG["buttons"]["plus4_challenge_btn"]["y_norm"])
    assert (taps[0]["x"], taps[0]["y"]) == (dx, dy)
    assert (taps[0]["x"], taps[0]["y"]) != (cx, cy)

    # Any attempt to target plus4_challenge_btn is hard-blocked with zero taps
    with pytest.raises(ExecutorSafetyError):
        ex._button_norm("plus4_challenge_btn")
    bad = action_res("P", x=625, y=719, scene="challenge_prompt", operable=False,
                     button="plus4_challenge_btn", selected="质疑")
    r2 = ex.execute(bad, scene="challenge_prompt")
    assert r2.status == "blocked" and len(taps) == 1  # no extra tap added


def test_executor_hand_fence_bounds_and_scene_silence():
    taps = []
    ex = make_executor(taps=taps)
    # Below bottom hand fence -> blocked
    r = ex.execute(action_res("P", x=500, y=540), scene="normal",
                   observation={"scene": "normal", "operable": True, "hand_count": 5, "top_card_label": "绿1"})
    assert r.status == "blocked" and "fence" in r.blocked_reason and taps == []
    # Out of bounds
    r = ex.execute(action_res("P", x=1200, y=800), scene="normal")
    assert r.status == "blocked" and taps == []
    # Lobby / round_end absolute silence (action dict or observation scene)
    for scene in ("lobby", "round_end"):
        r = ex.execute(action_res("P", x=500, y=800, scene=scene), scene=scene)
        assert r.status == "blocked" and r.blocked_reason == f"silent_scene:{scene}"
        r2 = ex.execute(action_res("P", x=500, y=800), scene="normal",
                        observation={"scene": scene, "operable": True, "hand_count": 5})
        assert r2.status == "blocked" and r2.blocked_reason == f"silent_scene:{scene}"
    assert taps == []


def test_executor_turn_lock_cooldown_retry_suspend_and_visible_unlock():
    clock, taps = FakeClock(), []
    ex = make_executor(clock=clock, taps=taps, post_action_cooldown_ms=650,
                       stuck_retry_after_ms=2000, max_safe_retries=1)
    obs = {"scene": "normal", "operable": True, "hand_count": 5, "top_card_label": "绿1"}
    res = action_res("P", x=500, y=800)
    r1 = ex.execute(res, scene="normal", observation=obs)
    assert r1.status == "ok" and len(taps) == 2

    # cooldown blocks immediate repeat
    clock.now = 0.3
    r2 = ex.execute(res, scene="normal", observation=obs)
    assert r2.status == "blocked" and r2.blocked_reason == "post_action_cooldown"
    assert len(taps) == 2

    # after cooldown, same turn with no visible change is locked
    clock.now = 0.9
    r3 = ex.execute(res, scene="normal", observation=obs)
    assert r3.status == "blocked" and r3.blocked_reason == "awaiting_visible_state_change"
    assert len(taps) == 2

    # stuck >2s: exactly one safe retry
    clock.now = 2.3
    r4 = ex.execute(res, scene="normal", observation=obs)
    assert r4.status == "ok" and r4.retry is True and r4.retry_count == 1
    assert len(taps) == 4

    # stuck again after retry -> suspend, zero more taps
    clock.now = 4.6
    r5 = ex.execute(res, scene="normal", observation=obs)
    assert r5.status == "blocked" and r5.blocked_reason == "turn_suspended_after_retry"
    assert len(taps) == 4

    # visible hand_count change unlocks and clears suspension
    clock.now = 5.4
    obs_changed = dict(obs, hand_count=4)
    assert ex.observe(obs_changed) is True
    r6 = ex.execute(action_res("P", x=520, y=810), scene="normal", observation=obs_changed)
    assert r6.status == "ok" and len(taps) == 6

    # popup disappearance (scene change) unlocks too
    clock.now = 6.4
    p_res = action_res("DRAW_KEEP", scene="draw_result", operable=False,
                       button="draw_result_keep_btn", selected="蓝7", selected_slot=None)
    p_obs = {"scene": "draw_result", "operable": False, "hand_count": 4, "top_card_label": "绿1"}
    assert ex.execute(p_res, scene="draw_result", observation=p_obs).status == "ok"
    clock.now = 6.8
    assert ex.observe({"scene": "normal", "operable": True, "hand_count": 4,
                       "top_card_label": "绿1"}) is True


def test_executor_fuse_at_more_than_35_taps_in_60s():
    clock, taps = FakeClock(), []
    ex = make_executor(clock=clock, taps=taps, post_action_cooldown_ms=0,
                       rate_limit_window_s=60.0, rate_limit_max_taps=35)
    res = action_res("D", scene="normal")
    for i in range(35):
        clock.now = float(i)
        obs = {"scene": "normal", "operable": True, "hand_count": 10 + (i % 2),
               "top_card_label": f"绿{i}"}
        r = ex.execute(res, scene="normal", observation=obs)
        assert r.status == "ok", (i, r)
    assert len(taps) == 35
    clock.now = 40.0
    r36 = ex.execute(res, scene="normal", observation={
        "scene": "normal", "operable": True, "hand_count": 99, "top_card_label": "绿99"})
    assert r36.status == "fused" and r36.blocked_reason == "rate_limit_fused"
    assert len(taps) == 35
    assert ex._fused is True
    # even long after the window, fuse is permanent
    clock.now = 200.0
    r37 = ex.execute(res, scene="normal", observation={
        "scene": "normal", "operable": True, "hand_count": 100, "top_card_label": "绿100"})
    assert r37.status == "fused" and len(taps) == 35


def test_executor_stop_flag_interrupts_between_two_step_taps():
    clock, taps = FakeClock(), []
    stop = [False]
    def _tap(x, y):
        taps.append((x, y))
        stop[0] = True  # simulate SIGINT arriving immediately after tap #1
    cfg = ExecutorConfig(dry_run=False, allow_taps=True)
    ex = WaydroidExecutor(cfg, tap_fn=_tap, clock_fn=clock, sleep_fn=clock.sleep,
                          stop_fn=lambda: stop[0])
    r = ex.execute(action_res("P", x=500, y=800), scene="normal",
                   observation={"scene": "normal", "operable": True,
                                "hand_count": 5, "top_card_label": "绿1"})
    assert r.status == "stopped" and len(taps) == 1


def test_executor_dry_run_zero_taps_and_taps_disabled():
    calls = []
    cfg = ExecutorConfig(dry_run=True, allow_taps=False)
    ex = WaydroidExecutor(cfg, tap_fn=lambda x, y: calls.append((x, y)))
    r = ex.execute(action_res("PC", x=500, y=800, color="R", selected="万能"),
                   scene="normal", observation={"scene": "normal", "operable": True,
                                                "hand_count": 2, "top_card_label": "绿1"})
    assert r.status == "dry_run" and calls == [] and r.taps == []
    assert len(r.planned_steps) == 3  # card select, card confirm, color tap
    assert "wait(color_select" in ex.format_plan_text(ex.plan_action(
        action_res("PC", x=500, y=800, color="R"), scene="normal"))

    cfg2 = ExecutorConfig(dry_run=False, allow_taps=False)
    ex2 = WaydroidExecutor(cfg2, tap_fn=lambda x, y: calls.append((x, y)))
    r2 = ex2.execute(action_res("P", x=500, y=800), scene="normal")
    assert r2.status == "blocked" and r2.blocked_reason == "taps_disabled" and calls == []


# ---------------------------------------------------------------------------
# Task 4/5: agent three modes + Mock ADB closed loop
# ---------------------------------------------------------------------------

class FakePredictor:
    def __init__(self, sequence: list[dict]) -> None:
        self.sequence = sequence
        self.i = 0

    def predict_rgb(self, rgb, timings=False):
        res = self.sequence[min(self.i, len(self.sequence) - 1)]
        self.i += 1
        return res


def _run_mock(out_dir: Path, seq: list[dict], mode: str, **kw):
    taps = []
    clock = FakeClock()
    probe_fn = kw.pop("probe_fn", lambda: {"scene": "color_select"})
    cfg = build_executor_config(mode)
    executor = WaydroidExecutor(
        cfg, tap_fn=lambda x, y: taps.append({"x": x, "y": y, "t": clock.now}),
        probe_fn=probe_fn, clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed = []
    inputs = kw.pop("inputs", [""] * 20)
    inp_iter = iter(inputs)
    summary = run_agent(
        predictor=FakePredictor(seq),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=executor,
        mode=mode,
        out_dir=out_dir,
        print_fn=printed.append,
        input_fn=lambda _p: next(inp_iter),
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=kw.pop("write_replay", True),
        lifecycle_enabled=kw.pop("lifecycle_enabled", False),
        **kw,
    )
    return summary, taps, printed, executor


def test_agent_dry_run_default_zero_taps_audit_and_replay(tmp_path):
    seq = [action_res("PC", x=500, y=800, color="R", selected="万能", hand_count=2)]
    summary, taps, printed, ex = _run_mock(tmp_path, seq, "dry-run", max_frames=3)
    assert taps == [] and summary["actual_taps"] == 0
    assert summary["dry_run_plans"] == 1
    assert any("计划:" in p and "180ms" in p and "wait(color_select" in p for p in printed)
    assert (tmp_path / "shadow_events.jsonl").exists()
    assert (tmp_path / "agent_audit.jsonl").exists()
    assert (tmp_path / "agent_summary.json").exists()
    assert (tmp_path / "frame_000001_rec.png").exists()
    assert (tmp_path / "replay/summary_turns.png").exists()
    ev = json.loads((tmp_path / "shadow_events.jsonl").read_text().splitlines()[0])
    assert ev["mode"] == "dry-run" and ev["read_only"] is True
    assert ev["execution"]["status"] == "dry_run"
    # no tap logs file entries in dry-run
    assert not (tmp_path / "taps.jsonl").exists() or (tmp_path / "taps.jsonl").read_text().strip() == ""


def test_agent_supervised_accept_decline_and_quit(tmp_path):
    seq = [action_res("P", x=500, y=800, hand_count=5)]
    # Enter accepts -> two-step tap executed
    s1, taps1, printed1, _ = _run_mock(tmp_path / "accept", seq, "supervised",
                                      max_frames=3, inputs=[""])
    assert s1["executed"] == 1 and len(taps1) == 2
    assert any("[supervised]" in p and "180ms" in p for p in printed1)
    taps_log = [json.loads(l) for l in (tmp_path / "accept" / "taps.jsonl").read_text().splitlines()]
    assert len(taps_log) == 2
    assert all("ts" in t and "x_px" in t and "y_px" in t for t in taps_log)

    # n declines -> zero taps
    s2, taps2, printed2, _ = _run_mock(tmp_path / "decline", seq, "supervised",
                                      max_frames=3, inputs=["n"])
    assert s2["declined"] == 1 and taps2 == []
    assert any("已跳过" in p for p in printed2)

    # q quits immediately -> zero taps, loop stops before max_frames
    s3, taps3, printed3, _ = _run_mock(tmp_path / "quit", seq, "supervised",
                                      max_frames=10, inputs=["q"])
    assert s3["stopped"] is True and taps3 == []
    assert s3["frames"] == 2


def test_agent_auto_executes_up_pc_upc_draw_result_challenge_and_audits(tmp_path):
    # auto mode PC closed loop
    seq = [action_res("PC", x=500, y=800, color="B", selected="万能", hand_count=2,
                      selected_slot=0)]
    calls = {"n": 0}
    def _close_after_color():
        calls["n"] += 1
        # First probe sees the popup; post-tap verification sees it closed.
        return {"scene": "color_select" if calls["n"] == 1 else "normal"}
    summary, taps, printed, _ = _run_mock(tmp_path / "pc", seq, "auto", max_frames=3,
                                          probe_fn=_close_after_color)
    assert summary["executed"] == 1 and len(taps) == 3
    assert taps[-1]["x"] == norm_to_pixel(CFG["buttons"]["color_B"]["x_norm"],
                                          CFG["buttons"]["color_B"]["y_norm"])[0]
    assert (tmp_path / "pc" / "replay/summary_turns.png").exists()
    assert any("[auto]" in p for p in printed)

    # draw_result PLAY single tap via auto mode
    res_play = action_res("DRAW_PLAY", scene="draw_result", operable=False, selected="蓝7",
                          button="draw_result_play_btn", selected_slot=None, hand_count=5)
    s2, taps2, _, _ = _run_mock(tmp_path / "draw", [res_play], "auto", max_frames=3)
    assert s2["executed"] == 1 and len(taps2) == 1
    exp_play = norm_to_pixel(CFG["buttons"]["draw_result_play_btn"]["x_norm"],
                             CFG["buttons"]["draw_result_play_btn"]["y_norm"])
    assert (taps2[0]["x"], taps2[0]["y"]) == exp_play

    # challenge prompt auto-decline (never challenge button)
    res_ch = action_res("P", x=CFG["buttons"]["plus4_decline_btn"]["x_norm"],
                        y=CFG["buttons"]["plus4_decline_btn"]["y_norm"],
                        scene="challenge_prompt", operable=False, selected="接受加牌",
                        button="plus4_decline_btn", selected_slot=None, hand_count=5)
    s3, taps3, _, _ = _run_mock(tmp_path / "challenge", [res_ch], "auto", max_frames=3)
    assert s3["executed"] == 1 and len(taps3) == 1
    challenge_px = norm_to_pixel(CFG["buttons"]["plus4_challenge_btn"]["x_norm"],
                                 CFG["buttons"]["plus4_challenge_btn"]["y_norm"])
    assert (taps3[0]["x"], taps3[0]["y"]) != challenge_px


def test_agent_mock_closed_loop_unlocks_after_hand_change(tmp_path):
    """Mock ADB closed loop: tap -> device hand count changes -> unlock -> next turn."""
    seq = [
        action_res("P", x=500, y=800, hand_count=5, top="绿1"),
        action_res("P", x=500, y=800, hand_count=5, top="绿1"),
        # after taps device shows a changed hand count / not operable
        action_res("N", scene="normal", operable=False, hand_count=4, top="绿1"),
        action_res("N", scene="normal", operable=False, hand_count=4, top="绿1"),
        # next turn with new hand count and new target
        action_res("P", x=640, y=810, hand_count=4, top="蓝2", selected="蓝3", selected_slot=1),
        action_res("P", x=640, y=810, hand_count=4, top="蓝2", selected="蓝3", selected_slot=1),
    ]
    summary, taps, printed, _ = _run_mock(tmp_path, seq, "auto", max_frames=6,
                                          probe_fn=lambda: {"scene": "normal"},
                                          interval_s=0.7)
    assert summary["executed"] == 2 and len(taps) == 4
    evs = [json.loads(l) for l in (tmp_path / "shadow_events.jsonl").read_text().splitlines()]
    assert [e["action_kind"] for e in evs] == ["P", "P"]
    assert [e["target_card"] for e in evs] == ["红3", "蓝3"]
    # lock/cooldown/retry deny path left no extra taps
    assert summary["actual_taps"] == 4


def test_agent_lobby_round_end_silence_in_mock_loop(tmp_path):
    seq = [action_res("P", x=500, y=800, scene="round_end", operable=False, selected_slot=0)]
    summary, taps, printed, _ = _run_mock(tmp_path, seq, "auto", max_frames=4)
    assert taps == [] and summary["actual_taps"] == 0
    assert summary["executed"] == 0
    seq2 = [action_res("P", x=500, y=800, scene="lobby", operable=True)]
    s2, taps2, _, _ = _run_mock(tmp_path / "lobby", seq2, "auto", max_frames=4)
    assert taps2 == [] and s2["executed"] == 0


def test_agent_keyboard_interrupt_sets_stop_and_no_residual_taps(tmp_path):
    stop = threading.Event()
    taps = []
    cfg = build_executor_config("auto")
    clock = FakeClock()
    executor = WaydroidExecutor(
        cfg, tap_fn=lambda x, y: taps.append((x, y)),
        probe_fn=lambda: {"scene": "color_select"}, clock_fn=clock, sleep_fn=clock.sleep,
    )
    class InterruptPredictor:
        def __init__(self):
            self.n = 0
        def predict_rgb(self, rgb, timings=False):
            self.n += 1
            if self.n >= 2:
                raise KeyboardInterrupt
            return action_res("P", x=500, y=800, hand_count=5)
    summary = run_agent(
        predictor=InterruptPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=executor, mode="auto", out_dir=tmp_path,
        max_frames=10, stop_event=stop, print_fn=lambda _s: None,
        time_fn=clock, sleep_fn=clock.sleep, write_replay=False,
    )
    assert summary["stopped"] is True and stop.is_set() is True
    assert taps == []  # interrupted before first stable recommendation/tap


# ---------------------------------------------------------------------------
# Real model offline checks (read-only; no device interaction)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def predictor():
    from tools.shadow_mode_waydroid import build_predictor
    return build_predictor()


def test_draw_result_image_recognition_play_and_keep(predictor):
    from vision_gate.gate import load_rgb
    game = ROOT / "data/screenshots/game"
    # g10: real 「保留/打出」 popup showing drawn 万能+4 (sparse hand -> PLAY)
    predictor.reset_stream_state()
    r10 = predictor.predict_rgb(load_rgb(game / "uno_duo_g10.png"))
    assert r10["scene"] == "draw_result"
    assert r10["drawn_card"] == "万能+4"
    assert r10["action_kind"] == "DRAW_PLAY"
    assert r10["decision"]["reason"] == "draw_result_wild_sparse_hand_play"
    assert r10["decision"]["flags"]["button"] == "draw_result_play_btn"

    # g29: drawn 蓝7 legal on 蓝8 -> PLAY
    predictor.reset_stream_state()
    r29 = predictor.predict_rgb(load_rgb(game / "uno_duo_g29.png"))
    assert r29["scene"] == "draw_result"
    assert r29["drawn_card"] == "蓝7"
    assert r29["action_kind"] == "DRAW_PLAY"
    assert r29["decision"]["reason"] == "draw_result_number_card_play"

    # g35: special same-colour all-out card, classifier low confidence -> safe KEEP
    predictor.reset_stream_state()
    r35 = predictor.predict_rgb(load_rgb(game / "uno_duo_g35.png"))
    assert r35["scene"] == "draw_result"
    assert r35["drawn_card"] == "unknown"
    assert r35["action_kind"] == "DRAW_KEEP"
    assert r35["decision"]["reason"] == "draw_result_drawn_card_unknown_safe_keep"


def test_latest_shadow_frames_audit_fixes_read_only(predictor):
    import cv2
    run = ROOT / "runs/shadow_20261219_160018"
    if not run.exists():
        pytest.skip("latest shadow run not present")

    def _frame(idx: int):
        for suf in ("chg", "rec"):
            p = run / f"frame_{idx:06d}_{suf}.png"
            if p.exists():
                return p
        raise AssertionError(f"missing frame {idx}")

    predictor.reset_stream_state()
    r22 = predictor.predict_rgb(cv2.cvtColor(cv2.imread(str(_frame(22))), cv2.COLOR_BGR2RGB))
    assert r22["scene"] == "normal" and r22["action_kind"] == "PC"
    assert r22["decision"]["selected_card"] == "万能"  # only floated legal card
    assert r22["floated_count"] == 1
    assert r22["decision"]["flags"]["floated_only"] is True
    assert r22["decision"]["color"] == "R"
    assert r22["decision"]["flags"]["color_reason"] == "hand_majority"
    assert r22["decision"]["display"] == "PC 万能 -> R"
    assert r22["recommendation_display"] == "PC 万能 -> R"

    r38 = predictor.predict_rgb(cv2.cvtColor(cv2.imread(str(_frame(38))), cv2.COLOR_BGR2RGB))
    assert r38["scene"] == "draw_result" and r38["action_kind"] in ("DRAW_PLAY", "DRAW_KEEP")

    # blue cube animation frame must NOT be misclassified as draw_result
    r54 = predictor.predict_rgb(cv2.cvtColor(cv2.imread(str(_frame(54))), cv2.COLOR_BGR2RGB))
    assert r54["scene"] == "animation"

    # f278 had a spurious extra sliver/reflection (Hand(9) transient) -> 5 cards
    # and no floated legal card -> gate WAIT, never click unfloated card.
    r278 = predictor.predict_rgb(cv2.cvtColor(cv2.imread(str(_frame(278))), cv2.COLOR_BGR2RGB))
    assert r278["hand_count"] == 5
    # Phase 3 Bug A float-truth: zero floated cards => tap D, never unfloated.
    assert r278["action_kind"] == "D"
    assert r278["decision"]["reason"] in ("no_legal_play_draw", "no_legal_floated_draw")
    assert r278["gate"]["gate_operable"] is True
    assert r278["float_gate_blocked"] is False


def test_vision_gate_strict_draw_result_vs_animation_and_legacy_history():
    import cv2
    from vision_gate.gate import GateConfig, analyze_rgb, load_rgb

    # Real popup buttons on Gold popup frames (strict template)
    for g in ("uno_duo_g10", "uno_duo_g29", "uno_duo_g35"):
        path = ROOT / "data/screenshots/game" / f"{g}.png"
        if not path.exists():
            pytest.skip("Gold screenshot missing")
        r = analyze_rgb(load_rgb(path))
        assert r["scene"] == "draw_result"
        assert r["flags"]["draw_popup_strict"] is True

    # Saved latest-run diagnostic frames: real popups pass, blue animations reject
    run = ROOT / "runs/shadow_20261219_160018"
    if run.exists():
        for idx, expect in ((38, "draw_result"), (39, "draw_result"), (44, "draw_result"),
                            (54, "animation"), (79, "animation"), (143, "animation")):
            matches = sorted(run.glob(f"frame_{idx:06d}_*.png"))
            if not matches:
                continue
            rgb = cv2.cvtColor(cv2.imread(str(matches[0])), cv2.COLOR_BGR2RGB)
            assert analyze_rgb(rgb)["scene"] == expect, idx
            assert analyze_rgb(rgb, GateConfig(legacy_animation_draw_result=False))["scene"] == expect, idx

    # Historical 9 raw capture frames labelled draw_result remain 100% detected
    # under the default legacy-compat config (and strict button template rejects them)
    hist_numbers = (79, 85, 113, 133, 134, 135, 136, 137, 200)
    found = 0
    for n in hist_numbers:
        matches = sorted((ROOT / "data/captures_track_a_v1/frames").glob(f"*/cap_{n:06d}_*.png"))
        if not matches:
            continue
        found += 1
        rgb = load_rgb(matches[0])
        assert analyze_rgb(rgb)["scene"] == "draw_result", n
        assert analyze_rgb(rgb, GateConfig(legacy_animation_draw_result=False))["scene"] != "draw_result", n
    if found:
        assert found == len(hist_numbers)


def test_agent_auto_stuck_retry_once_then_suspend(tmp_path):
    seq = [action_res("P", x=500, y=800, hand_count=5)]
    summary, taps, printed, ex = _run_mock(
        tmp_path, seq, "auto", max_frames=8,
        probe_fn=lambda: {"scene": "normal"}, interval_s=0.7,
    )
    # initial two-step play + exactly one safe retry after 2s, then suspended
    assert len(taps) == 4
    assert summary["executed"] == 2
    assert ex._suspended is True
    assert any("安全重试" in p for p in printed)
    assert any("turn_suspended" in p for p in printed)
