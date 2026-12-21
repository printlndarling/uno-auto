"""Phase 8 live hotfix regression tests (offline only).

No game launch, no adb input tap, no external API.  Fixtures are read-only
reads of existing repo screenshots/runs; new outputs go to tmp_path.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from runtime.match_tracker import MatchTracker
from runtime.waydroid_executor import (
    ExecutorConfig,
    WaydroidExecutor,
    load_button_config,
    norm_to_pixel,
)
from tools.run_uno_agent_waydroid import (
    _tracker_event_line,
    _turn_block_lines,
    build_executor_config,
    run_agent,
)
from uno_engine.engine import decide
from uno_engine.state import GameState

ROOT = Path(__file__).resolve().parents[1]
CUBE_TIMEOUT = ROOT / "runs/agent_auto_20261219_213018/frame_000144_timeout.png"
REPLAY_KF_0319 = ROOT / "runs/phase8_hotfix_114618/keyframes/kf_0319.png"
LIVE = ROOT / "runs/agent_auto_20261220_114618"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


def _rgb(path: Path) -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"))


def hc(label: str, *, x: int = 100, y: int = 750, w: int = 80,
       h: int = 200, floated: bool | None = True) -> dict:
    d = {"card": label, "box": (x, y, w, h)}
    if floated is not None:
        d["is_floated"] = floated
    return d


def _obs(seat="self", top="蓝6", eff="B", self_c=7, right=4, left=6, topc=7,
         scene="normal", lc="IN_MATCH", fi=0, **extra):
    d = {
        "lifecycle_state": lc, "scene": scene, "active_seat": seat,
        "top_card_label": top, "effective_color": eff,
        "hand_count": self_c, "right_opponent_count": right,
        "left_opponent_count": left, "teammate_count": topc,
        "frame_idx": fi,
    }
    d.update(extra)
    return d


def _events(snap, etype):
    return [e for e in snap.get("events", []) if e.get("type") == etype]


def _action_res(kind: str, *, color=None, selected=None, scene="normal",
                x=None, y=None, hand_count=4, top="绿1", eff="G",
                top_coord=None, flags=None) -> dict:
    if kind == "C":
        line = f"C {color}"
    elif kind in ("PC", "UPC"):
        line = f"{kind} {x} {y} {color}"
    elif kind == "DRAW_PLAY":
        line = "DRAW_PLAY"
    else:
        line = f"{kind} {x} {y}" if x is not None else kind
    dec = {
        "kind": kind, "color": color, "selected_card": selected,
        "x_norm": x, "y_norm": y, "line": line,
        "reason": "phase8_test", "strategy_reason": "test",
        "flags": dict(flags or {}),
    }
    return {
        "scene": scene, "action_kind": kind, "action_line": line,
        "color": color, "x_norm": x, "y_norm": y,
        "hand_count": hand_count, "hand_cards": ["红3", "蓝2", "绿1"],
        "top_card_label": top, "effective_color": eff,
        "gate": {"scene": scene, "gate_operable": scene == "normal"},
        "decision": dec, "strategy_reason": "test",
        "table_context": {},
    }


# ---------------------------------------------------------------------------
# P0: 3D cube color-select centered coords + settle wait + verify/retry
# ---------------------------------------------------------------------------
def test_p0_cube_coords_centered_and_flat_wheel_unchanged():
    cfg = load_button_config()
    btns = cfg["buttons"]
    # Verified flat-wheel points remain exactly as calibrated in Phase 2.
    assert (btns["color_R"]["x_norm"], btns["color_R"]["y_norm"]) == (500, 628)
    assert (btns["color_B"]["x_norm"], btns["color_B"]["y_norm"]) == (442, 526)
    assert (btns["color_G"]["x_norm"], btns["color_G"]["y_norm"]) == (500, 438)
    assert (btns["color_Y"]["x_norm"], btns["color_Y"]["y_norm"]) == (558, 527)

    # Centered 3D cube face coordinates (verified on 213018 timeout frame and
    # the 114618 replay frame at 03:19).
    expected_px = {
        "R": norm_to_pixel(500, 600),
        "B": norm_to_pixel(431, 474),
        "G": norm_to_pixel(494, 370),
        "Y": norm_to_pixel(572, 450),
    }
    assert expected_px["G"] == (842, 355)
    assert expected_px["G"][1] < norm_to_pixel(500, 438)[1]  # higher than old y420
    for col, (px, py) in expected_px.items():
        b = btns[f"color_cube_{col}"]
        assert b["verified"] is True
        assert norm_to_pixel(b["x_norm"], b["y_norm"]) == (px, py)

    for path in (CUBE_TIMEOUT, REPLAY_KF_0319):
        if not path.exists():
            continue
        rgb = _rgb(path)
        h, w = rgb.shape[:2]
        for col, (px, py) in expected_px.items():
            # replay keyframe is 1722x958; map normalized coord to its size
            if (w, h) != (1706, 960):
                b = btns[f"color_cube_{col}"]
                px = int(round(b["x_norm"] / 1000.0 * (w - 1)))
                py = int(round(b["y_norm"] / 1000.0 * (h - 1)))
            r, g, bl = (int(v) for v in rgb[py, px])
            if col == "R":
                assert r > 150 and g < 110 and bl < 100, (path, col, r, g, bl)
            elif col == "B":
                assert bl > 130 and r < 110, (path, col, r, g, bl)
            elif col == "G":
                assert g > 150 and r < 130 and bl < 130, (path, col, r, g, bl)
            else:
                assert r > 160 and g > 160 and bl < 120, (path, col, r, g, bl)


def test_p0_color_select_settle_wait_cube_coords_and_one_retry():
    clock, taps = FakeClock(), []
    state = {"open": True, "color_taps": 0}
    cube_g = norm_to_pixel(494, 370)
    flat_g = norm_to_pixel(500, 438)

    def _tap(x, y):
        taps.append({"x": int(x), "y": int(y), "t": round(clock.now, 4)})
        if (x, y) == cube_g:
            state["color_taps"] += 1
            # First click lands during/too early in animation: selector stays
            # visible for verification; second click closes it.
            if state["color_taps"] >= 2:
                state["open"] = False

    def _probe():
        if state["open"]:
            return {"scene": "color_select", "cube": True}
        return {"scene": "normal"}

    ex = WaydroidExecutor(
        ExecutorConfig(color_select_timeout_ms=300,
                       color_select_poll_interval_ms=20),
        tap_fn=_tap, probe_fn=_probe,
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    res = _action_res("PC", x=500, y=800, color="G", selected="万能")
    r = ex.execute(res, scene="normal",
                   observation={"scene": "normal", "operable": True,
                                "hand_count": 4, "top_card_label": "绿1"})
    assert r.status == "ok"
    assert r.color_select_retry_count == 1
    assert [t["role"] for t in r.taps] == [
        "hand_card", "hand_card", "color_G", "color_G",
    ]
    color_taps = [t for t in taps if (t["x"], t["y"]) in (cube_g, flat_g)]
    assert len(color_taps) == 2
    assert all((t["x"], t["y"]) == cube_g for t in color_taps)

    # Animation settle wait between popup detection and first colour click:
    # hand confirm at 0.18s, poll detects immediately, settle 160ms.
    assert color_taps[0]["t"] - 0.18 == pytest.approx(0.16, abs=1e-4)
    # Closed-loop verification wait before supplemental tap: 550ms.
    assert color_taps[1]["t"] - color_taps[0]["t"] == pytest.approx(0.55, abs=1e-4)
    assert any(e.get("event") == "color_select_settle" for e in ex.guard_events)
    assert any(e.get("event") == "color_select_verify" and e.get("still_open")
               for e in ex.guard_events)
    assert any(e.get("event") == "color_select_retry" for e in ex.guard_events)


def test_p0_color_select_verifies_closed_without_retry_and_respects_stop():
    clock, taps = FakeClock(), []
    state = {"open": True}
    cube_b = norm_to_pixel(431, 474)

    def _tap(x, y):
        taps.append({"x": int(x), "y": int(y), "t": round(clock.now, 4)})
        if (x, y) == cube_b:
            state["open"] = False

    ex = WaydroidExecutor(
        ExecutorConfig(color_select_timeout_ms=300,
                       color_select_poll_interval_ms=20),
        tap_fn=_tap,
        probe_fn=lambda: ({"scene": "color_select", "cube": True}
                          if state["open"] else {"scene": "normal"}),
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    res = _action_res("UPC", x=500, y=800, color="B", selected="万能")
    r = ex.execute(res, scene="normal",
                   observation={"scene": "normal", "operable": True,
                                "hand_count": 4, "top_card_label": "绿1"})
    # UPC has no UNO tap in planner? It prepends uno_btn: 4 taps total.
    assert r.status == "ok" and r.color_select_retry_count == 0
    assert len(taps) == 4
    assert taps[-1]["x"] == cube_b[0] and taps[-1]["y"] == cube_b[1]
    assert any(e.get("event") == "color_select_verify" and not e.get("still_open")
               for e in ex.guard_events)

    # Stop signal requested after the first colour tap prevents the retry tap.
    clock2, taps2 = FakeClock(), []
    stop = {"v": False}

    def _tap2(x, y):
        taps2.append((int(x), int(y)))
        if (int(x), int(y)) == cube_b:
            stop["v"] = True

    ex2 = WaydroidExecutor(
        ExecutorConfig(color_select_timeout_ms=300,
                       color_select_poll_interval_ms=20),
        tap_fn=_tap2, probe_fn=lambda: {"scene": "color_select", "cube": True},
        clock_fn=clock2, sleep_fn=clock2.sleep,
        stop_fn=lambda: stop["v"],
    )
    # PC: two hand taps, then one colour tap; stop before verify retry.
    pc_res = _action_res("PC", x=500, y=800, color="B", selected="万能")
    r2 = ex2.execute(pc_res, scene="normal")
    assert r2.status == "stopped"
    assert len(taps2) == 3
    assert taps2[-1] == cube_b
    color_taps = [t for t in r2.taps if t["role"] == "color_B"]
    assert len(color_taps) == 1


# ---------------------------------------------------------------------------
# P1: false COLOR_SELECTED -> G suppression without stable wild context
# ---------------------------------------------------------------------------
def test_p1_false_green_color_selected_suppressed_until_stable_wild():
    tr = MatchTracker()
    fi = 0

    def feed(n: int, **kw):
        nonlocal fi
        out = {}
        for _ in range(n):
            fi += 1
            out = tr.update(_obs(fi=fi, **kw))
        return out

    # Opening + normal green/blue table (live 114618 f155/f826 pattern): scene
    # is misclassified color_select for a few frames with top unknown/green
    # background and effective G.
    feed(8, seat="right", top="绿8", eff="G", right=4, left=5, topc=6)
    feed(2, seat="right", top="绿8", eff="G", right=4, left=5, topc=6)
    snap = feed(4, seat="right", top="unknown", eff="G", scene="color_select",
                right=4, left=5, topc=6)
    assert not _events(snap, "COLOR_SELECTED")

    # Same on a blue card -> misread background green still no false event.
    feed(2, seat="left", top="蓝禁止", eff="B", right=4, left=6, topc=6)
    snap = feed(4, seat="left", top="unknown", eff="G", scene="color_select",
                right=4, left=6, topc=6)
    assert not _events(snap, "COLOR_SELECTED")

    # Stable wild desktop context (top 万能 / 万能+4) then real color_select
    # settlement is allowed and debounced to one event.
    feed(2, seat="right", top="万能", eff="G", right=4, left=5, topc=6)
    snap = feed(2, seat="right", top="万能", eff="B", scene="color_select",
                right=4, left=5, topc=6)
    cols = _events(snap, "COLOR_SELECTED")
    assert len(cols) == 1
    assert cols[0]["color"] == "B" and cols[0]["seat"] == "right"

    # No duplicate while streak continues.
    snap = feed(2, seat="right", top="万能+4", eff="B", scene="color_select",
                right=4, left=5, topc=6)
    assert len(_events(snap, "COLOR_SELECTED")) == 1


# ---------------------------------------------------------------------------
# P1: opening initial-card event + self-first turn not blocked by pending
# ---------------------------------------------------------------------------
def test_p1_opening_initial_card_event_and_self_first_engine_decision():
    tr = MatchTracker()
    fi = 0

    def feed(n: int, **kw):
        nonlocal fi
        out = {}
        for _ in range(n):
            fi += 1
            out = tr.update(_obs(fi=fi, **kw))
        return out

    # Pre-match lobby/deal noise ignored.
    for i in range(3):
        tr.update(_obs(lc="WAITING_FOR_MATCH", seat="right", top="蓝7",
                       eff="B", fi=i))
    assert tr.snapshot()["last_event_id"] == 0

    # First IN_MATCH frame records the system-flipped opening card once.
    snap = feed(1, seat="self", top="蓝6", eff="B", self_c=7,
                right=4, left=6, topc=7)
    op = _events(snap, "OPENING_CARD")
    assert len(op) == 1 and op[0]["card"] == "蓝6"
    assert snap["opening"] is True
    assert snap["direction_pending"] is True
    assert snap["play_direction"] == "unknown"
    assert snap["lacks_beliefs"] == {}
    # Terminal formatting exact wording.
    line = _tracker_event_line(op[0], {"top_card_label": "蓝6",
                                       "effective_color": "B"}, "2026-12-20T11:50:27")
    assert "[事件] 开局 初始牌 蓝6" in line

    # Opening noise must not create fake lacks or attribute 蓝6 to a seat.
    for _ in range(7):
        snap = feed(1, seat="self", top="蓝6", eff="B", self_c=7,
                    right=4, left=6, topc=7)
        assert snap["opening"] is (len(_events(snap, "OPENING_CARD")) == 1 and fi < 8)
        assert snap["lacks_beliefs"] == {}
        assert not _events(snap, "PLAYER_DREW")
        assert not _events(snap, "CARD_PLAYED")
    assert len(_events(snap, "OPENING_CARD")) == 1
    assert tr.snapshot()["last_event_id"] == 1

    # Self-first opening turn: pending direction defaults safely in engine and
    # the floated legal card is still playable (no pending/opening block).
    tc = {
        "active_seat": "self", "play_direction": "unknown",
        "next_opponent": "right", "prev_opponent": "left",
        "opponent_counts": {"right": 4, "left": 6},
        "teammate_count": 7, "teammate_colors": ["Y"],
    }
    st = GameState(
        ui_state="normal", top_card="蓝6", active_color="B",
        hand_cards=[hc("蓝7", floated=True), hc("红3", x=180, floated=False)],
        turn_owner="self", hand_cards_complete=True,
        table_context_present=True, table_context=tc,
        active_seat="self", play_direction="unknown",
        next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"right": 4, "left": 6},
        teammate_colors=["Y"], game_mode="duo",
    )
    d = decide(st)
    assert d.kind in ("P", "UP")
    assert d.selected_card == "蓝7"
    assert "self" not in (d.reason or "")


def test_p1_g2_style_initial_card_correction_not_attributed_to_teammate():
    tr = MatchTracker()
    fi = 0
    # Opening card misread as 蓝8 while active seat flickers on teammate top.
    for _ in range(8):
        fi += 1
        snap = tr.update(_obs(fi=fi, seat="top", top="蓝8", eff="B",
                              self_c=7, right=4, left=6, topc=7))
    # Actual initial 蓝6 becomes readable on self-first turn (top -> self is
    # never a legal successor of top in either direction).
    for _ in range(2):
        fi += 1
        snap = tr.update(_obs(fi=fi, seat="self", top="蓝6", eff="B",
                              self_c=7, right=4, left=6, topc=7))
    played = _events(snap, "CARD_PLAYED")
    assert not any(e.get("seat") == "top" and e.get("card") == "蓝6"
                   for e in played)
    assert not _events(snap, "PLAYER_DREW")
    assert not _events(snap, "COLOR_SELECTED")
    assert snap["played_counts"]["total"] == 0


def test_p1_opening_self_first_auto_loop_executes_without_timeout(tmp_path):
    class SelfFirstPredictor:
        def set_lifecycle_state(self, state):
            pass

        def set_frame_idx(self, idx):
            pass

        def predict_rgb(self, rgb, timings=False):
            res = _action_res("P", x=500, y=800, selected="蓝7",
                              hand_count=7, top="蓝6", eff="B")
            res["hand_slots"] = [
                {"card": "蓝7", "is_floated": True, "visible_box": [100, 750, 80, 200]},
                {"card": "红3", "is_floated": False, "visible_box": [180, 750, 80, 200]},
            ]
            res["hand_cards"] = ["蓝7", "红3"]
            res["table_context"] = {
                "active_seat": "self", "play_direction": "ccw",
                "opening": True, "direction_pending": True,
                "play_direction_raw": "unknown",
                "opponent_counts": {"right": 4, "left": 6},
                "teammate_count": 7,
            }
            return res

    clock = FakeClock()
    ex = WaydroidExecutor(
        build_executor_config("auto"),
        tap_fn=lambda x, y: None,
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    summary = run_agent(
        predictor=SelfFirstPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="auto", out_dir=tmp_path, max_frames=8,
        print_fn=printed.append, time_fn=clock, sleep_fn=clock.sleep,
        write_replay=False,
    )
    assert summary["timeouts"] == 0
    assert summary["executed"] >= 1
    assert summary["actual_taps"] >= 2


# ---------------------------------------------------------------------------
# P2: draw_result popup snapshot preserves last known desktop top card
# ---------------------------------------------------------------------------
def test_p2_popup_snapshot_preserves_desktop_top(tmp_path):
    desktop = _action_res("N", top="红3", eff="R", hand_count=5)
    desktop["decision"]["kind"] = "N"
    desktop["action_kind"] = "N"

    popup = _action_res(
        "DRAW_PLAY", selected="蓝2", scene="draw_result",
        hand_count=5, top="蓝2", eff="B",
        flags={"button": "draw_result_play_btn",
               "drawn_card": "蓝2",
               "selected_color": "B"},
    )
    popup["gate"] = {"scene": "draw_result", "gate_operable": False}

    # Direct helper override.
    lines = _turn_block_lines(popup, "2026-12-20T11:47:24",
                              desktop_top="红3", desktop_eff="R")
    assert "顶:红3(色:R)" in lines[0]
    assert "顶:蓝2" not in lines[0]

    class SeqPredictor:
        def __init__(self, seq):
            self.seq = seq
            self.i = 0

        def predict_rgb(self, rgb, timings=False):
            idx = min(self.i, len(self.seq) - 1)
            self.i += 1
            return copy.deepcopy(self.seq[idx])

    clock = FakeClock()
    ex = WaydroidExecutor(
        build_executor_config("dry-run"),
        probe_fn=lambda: {"scene": "color_select"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    # Frame 1 normal desktop top red3; frames 2-3 popup drawn blue2.
    summary = run_agent(
        predictor=SeqPredictor([desktop, popup, copy.deepcopy(popup)]),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=3,
        print_fn=printed.append, time_fn=clock, sleep_fn=clock.sleep,
        write_replay=False, lifecycle_enabled=False,
    )
    bf_lines = [p for p in printed if p.startswith("[战局]")]
    assert bf_lines
    assert any("顶:红3(色:R)" in p for p in bf_lines)
    assert all("顶:蓝2" not in p for p in bf_lines)
    assert summary["dry_run_plans"] >= 1
