"""Phase 16 minimal polish regression tests (offline only).

Covers:
1. Final-card wild win (hand_count == 1) / settlement page does not produce
   a false popup_timeout:color_select and never taps a stale colour wheel.
2. Same-effective-colour wild does not receive the full block_next reward;
   a wild that truly switches away from the active colour still does.

No game launch, no adb input tap, no external API.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from uno_engine.engine import decide
from uno_engine.state import GameState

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


def make_executor(*, clock=None, taps=None, probe_fn=None, **cfg_kw):
    clock = clock or FakeClock()
    taps = taps if taps is not None else []

    def _tap(x: int, y: int) -> None:
        taps.append({"x": int(x), "y": int(y), "t": round(clock.now, 6)})

    cfg = ExecutorConfig(dry_run=cfg_kw.pop("dry_run", False),
                         allow_taps=cfg_kw.pop("allow_taps", True), **cfg_kw)
    return WaydroidExecutor(cfg, tap_fn=_tap, probe_fn=probe_fn,
                            clock_fn=clock, sleep_fn=clock.sleep)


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
        "timings_ms": {"vision_gate": 1.0, "hand_strip_yolo": 2.0, "top_card_yolo": 1.0,
                       "top_card_cls": 2.0, "hand_slot_cls": 3.0, "uno_engine": 0.2},
        "drawn_card": drawn_card,
    }


class FakePredictor:
    def __init__(self, sequence: list[dict]) -> None:
        self.sequence = sequence
        self.i = 0

    def predict_rgb(self, rgb, timings=False):
        res = self.sequence[min(self.i, len(self.sequence) - 1)]
        self.i += 1
        return res


def _hc(label: str, x: int = 100) -> dict:
    return {"card": label, "box": (x, 750, 80, 200), "is_floated": True}


# ---------------------------------------------------------------------------
# Task 1: final-card wild win / settlement must not be popup_timeout
# ---------------------------------------------------------------------------
def test_executor_final_card_wild_win_hand_count_1_is_ok_without_color_tap():
    clock, taps = FakeClock(), []
    ex = make_executor(
        clock=clock, taps=taps,
        probe_fn=lambda: {"scene": "animation", "flags": {"hand_empty": True}},
        color_select_timeout_ms=3200, color_select_poll_interval_ms=40,
    )
    obs = {"scene": "normal", "operable": True, "hand_count": 1,
           "top_card_label": "红8"}
    res = action_res("PC", x=511, y=814, color="R", selected="万能+4", hand_count=1)
    r = ex.execute(res, scene="normal", observation=obs)
    assert r.status == "ok" and r.blocked_reason == ""
    assert r.color_select_skipped_on_win is True
    assert r.win_skip_reason
    assert len(taps) == 2  # only select + confirm card taps, no colour tap
    rx, ry = norm_to_pixel(CFG["buttons"]["color_R"]["x_norm"],
                           CFG["buttons"]["color_R"]["y_norm"])
    assert all((t["x"], t["y"]) != (rx, ry) for t in taps)
    assert clock.now < 1.0  # did not wait out the 3200ms popup timeout


def test_executor_final_card_wild_win_plain_normal_probe_still_ok():
    # hand_count == 1 in the observation is itself a winning-hand signal even
    # if the probe only returns a plain scene during the settlement transition.
    clock, taps = FakeClock(), []
    ex = make_executor(
        clock=clock, taps=taps,
        probe_fn=lambda: {"scene": "normal"},
        color_select_timeout_ms=300, color_select_poll_interval_ms=60,
    )
    obs = {"scene": "normal", "operable": True, "hand_count": 1,
           "top_card_label": "红8"}
    res = action_res("PC", x=500, y=800, color="R", selected="万能", hand_count=1)
    r = ex.execute(res, scene="normal", observation=obs)
    assert r.status == "ok" and r.blocked_reason == ""
    assert len(taps) == 2 and r.color_select_skipped_on_win is True
    assert clock.now < 1.0


def test_executor_settlement_or_round_end_probe_is_ok_without_wheel():
    cases = (
        ({"scene": "round_end"}, 1),
        ({"scene": "settlement"}, 2),
        ({"scene": "normal", "flags": {"hand_empty": True}, "hand_count": 1}, 2),
        ({"scene": "animation", "hand_count": 0}, 2),
    )
    for probe_payload, hand_count in cases:
        clock, taps = FakeClock(), []
        ex = make_executor(clock=clock, taps=taps, probe_fn=lambda p=probe_payload: p,
                           color_select_timeout_ms=300, color_select_poll_interval_ms=60)
        obs = {"scene": "normal", "operable": True, "hand_count": hand_count,
               "top_card_label": "红8"}
        res = action_res("UPC", x=500, y=800, color="R", selected="万能+4",
                         hand_count=hand_count)
        r = ex.execute(res, scene="normal", observation=obs)
        assert r.status == "ok" and r.blocked_reason == ""
        assert r.color_select_skipped_on_win is True
        assert len(taps) == 3  # UNO + select + confirm, no colour tap


def test_executor_nonfinal_missing_wheel_still_times_out():
    clock, taps = FakeClock(), []
    ex = make_executor(clock=clock, taps=taps, probe_fn=lambda: {"scene": "normal"},
                       color_select_timeout_ms=300, color_select_poll_interval_ms=60)
    obs = {"scene": "normal", "operable": True, "hand_count": 2,
           "top_card_label": "绿1"}
    res = action_res("PC", x=500, y=800, color="R", selected="万能", hand_count=2)
    r = ex.execute(res, scene="normal", observation=obs)
    assert r.status == "timeout" and r.blocked_reason == "popup_timeout:color_select"
    assert r.color_select_skipped_on_win is False
    assert len(taps) == 2


def test_runner_final_card_wild_ok_restores_executed_and_no_timeout(tmp_path):
    seq = [action_res("PC", x=500, y=800, color="R", selected="万能+4",
                      hand_count=1, hand_cards=["万能+4"])]
    taps: list[dict] = []
    clock = FakeClock()
    cfg = build_executor_config("auto")
    executor = WaydroidExecutor(
        cfg, tap_fn=lambda x, y: taps.append({"x": x, "y": y, "t": clock.now}),
        probe_fn=lambda: {"scene": "animation", "flags": {"hand_empty": True}},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    inp_iter = iter([""] * 20)
    summary = run_agent(
        predictor=FakePredictor(seq),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=executor,
        mode="auto",
        out_dir=tmp_path,
        print_fn=printed.append,
        input_fn=lambda _p: next(inp_iter),
        time_fn=clock,
        sleep_fn=clock.sleep,
        max_frames=3,
        write_replay=False,
        lifecycle_enabled=False,
    )
    assert summary["executed"] == 1
    assert summary["timeouts"] == 0
    assert len(taps) == 2  # no colour tap on final-card win
    # Execution trace records ok with the win skip diagnostic.
    trace = [json.loads(l) for l in (tmp_path / "decision_trace.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    assert trace and trace[0]["execution"]["status"] == "ok"
    assert trace[0]["execution"]["color_select_skipped_on_win"] is True
    audit = [json.loads(l) for l in (tmp_path / "agent_audit.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    assert any((r.get("execution") or {}).get("status") == "ok" for r in audit)
    assert all((r.get("execution") or {}).get("status") != "timeout" for r in audit)


# ---------------------------------------------------------------------------
# Task 2: same-colour wild gets no block_next; real colour switch still does
# ---------------------------------------------------------------------------
def _f178_state() -> GameState:
    return GameState(
        ui_state="normal", top_card="绿7", active_color="G", turn_owner="self",
        table_context_present=True, active_seat="self", play_direction="cw",
        next_opponent="left", prev_opponent="right",
        opponent_counts_by_seat={"left": 2, "right": 3},
        opponent_counts={"left": 2, "right": 3},
        teammate_cards=["绿禁止", "蓝7"],
        teammate_colors=["G", "G", "G", "B", "B"],
        hand_cards=[_hc("万能"), _hc("黄5"), _hc("绿1"), _hc("绿8"), _hc("蓝禁止")],
        countdown_s=119, prev_played_card="绿7",
    )


def test_engine_same_colour_wild_no_block_next_and_green8_selected():
    d = decide(_f178_state())
    assert d.kind == "P"
    assert d.selected_card == "绿8"
    assert d.color is None
    rows = {r["label"]: r for r in d.flags["candidate_scores"]}
    wild = rows["万能"]
    green8 = rows["绿8"]
    assert wild["components"]["block_next"] == 0
    assert wild["total"] < green8["total"]
    assert green8["selected"] is True and wild["selected"] is False


def test_engine_truly_changing_wild_keeps_block_next_reward():
    st = _f178_state()
    st.opponent_lacks_color = {"left": ["Y"]}
    st.hand_cards = [_hc("万能"), _hc("黄5"), _hc("绿1"), _hc("绿8")]
    d = decide(st)
    assert d.kind == "PC" and d.selected_card == "万能" and d.color == "Y"
    rows = {r["label"]: r for r in d.flags["candidate_scores"]}
    wild = rows["万能"]
    assert wild["components"]["block_next"] == 60
    assert wild["components"]["lack_color_switch"] == 55
    assert wild["selected"] is True


def test_engine_same_colour_wild_no_weak_block_next_either():
    st = _f178_state()
    # next has 4 cards (3-4 weak block tier); same-colour wild must not get +8.
    st.opponent_counts_by_seat = {"left": 4, "right": 3}
    st.opponent_counts = {"left": 4, "right": 3}
    d = decide(st)
    rows = {r["label"]: r for r in d.flags["candidate_scores"]}
    assert rows["万能"]["components"]["block_next"] == 0
    assert d.selected_card == "绿8"
