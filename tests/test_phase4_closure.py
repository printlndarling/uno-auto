"""Phase 4 closure regression tests (offline, zero device interaction)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from runtime.match_lifecycle import (
    IN_MATCH,
    MATCH_ENDED,
    WAITING_FOR_MATCH,
    MatchLifecycle,
)
from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from vision_gate.gate import GateConfig, analyze_rgb, load_rgb

ROOT = Path(__file__).resolve().parent.parent
RUN_182914 = ROOT / "runs/agent_auto_20261219_182914"
RUN_183730 = ROOT / "runs/agent_auto_20261219_183730"
RUN_184158 = ROOT / "runs/agent_auto_20261219_184158"
RUN_184805 = ROOT / "runs/agent_auto_20261219_184805"
BUTTONS = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
CAP = ROOT / "data/captures_track_a_v1/frames"


@pytest.fixture(scope="module")
def pred():
    from tools.shadow_mode_waydroid import build_predictor
    p = build_predictor("yolo", enable_table_context=True)
    p.reset_stream_state()
    return p


def _pred_frame(pred, path: Path) -> dict:
    pred.reset_stream_state()
    return pred.predict_rgb(load_rgb(path), timings=True)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))


class ListPredictor:
    def __init__(self, seq: list[dict]) -> None:
        self.seq = seq
        self.i = 0

    def predict_rgb(self, rgb, timings=False):
        res = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return res


def _action_res(kind="P", *, x=500, y=800, color=None, selected="红3",
                selected_slot=0, scene="normal", operable=True, hand_count=5,
                top="绿1", button=None):
    flags = {"target_slot": selected_slot}
    if button:
        flags["button"] = button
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
        "hand_cards": ["红3", "蓝2", "绿1"],
        "hand_slots": [
            {"slot": i, "visible_box": [100 + i * 80, 600, 80, 210],
             "clickable_box": [108 + i * 80, 600, 64, 210], "label": c}
            for i, c in enumerate(["红3", "蓝2", "绿1"])
        ],
        "decision": {
            "kind": kind, "x_norm": x, "y_norm": y, "color": color,
            "line": line, "reason": "test", "selected_card": selected,
            "flags": flags,
        },
        "action_line": line,
        "action_kind": kind,
        "x_norm": x,
        "y_norm": y,
        "color": color,
        "drawn_card": None,
    }


def _run_mock(out_dir: Path, seq: list[dict], mode="auto", *, probe_fn=None,
              max_frames=0, lifecycle_enabled=None, continuous=False,
              write_replay=False, inputs=None):
    taps: list[dict] = []
    clock = FakeClock()
    cfg = build_executor_config(mode)
    ex = WaydroidExecutor(
        cfg,
        tap_fn=lambda x, y: taps.append({"x": x, "y": y, "t": clock.now}),
        probe_fn=probe_fn or (lambda: {"scene": "normal"}),
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    it = iter(inputs or [""] * 20)
    summary = run_agent(
        predictor=ListPredictor(seq),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode=mode, out_dir=out_dir,
        print_fn=printed.append, input_fn=lambda _p: next(it),
        time_fn=clock, sleep_fn=clock.sleep,
        write_replay=write_replay, max_frames=max_frames,
        lifecycle_enabled=lifecycle_enabled, continuous=continuous,
    )
    return summary, taps, printed, ex


# ---------------------------------------------------------------------------
# Task 1 — color_select wheel detection (normal 万能 and 万能+4)
# ---------------------------------------------------------------------------
def test_color_select_real_wheels_and_animation_negatives(pred):
    cfg = GateConfig(legacy_animation_draw_result=False)
    wheels = [
        CAP / "r20261218_05/cap_000457_f01.png",
        CAP / "r20261218_05/cap_000458_f02.png",
        CAP / "r20261218_05/cap_000505_f01.png",
        CAP / "r20261218_05/cap_000506_f02.png",
        CAP / "r20261218_05/cap_000507_f03.png",
        RUN_184805 / "frame_000484_rec.png",
    ]
    for w in wheels:
        g = analyze_rgb(load_rgb(w), cfg)
        assert g["scene"] == "color_select", w.name
        assert g["gate_operable"] is True and g["flags"]["wheel_red_shape_ok"] is True
        r = _pred_frame(pred, w)
        assert r["scene"] == "color_select" and r["action_kind"] == "C"
        assert r.get("color") in ("R", "Y", "G", "B")
        assert r["decision"]["reason"] == "color_select_dialog"
        assert r["action_line"].startswith("C ")

    negatives = [
        ROOT / "data/screenshots/game/uno_duo_g14.png",
        CAP / "r20261218_04/cap_000312_f00.png",
        CAP / "r20261218_04/cap_000313_f01.png",
        CAP / "r20261218_02/cap_000077_f00.png",
        CAP / "r20261218_02/cap_000078_f01.png",
        CAP / "r20261218_02/cap_000137_f00.png",
        CAP / "r20261218_02/cap_000138_f01.png",
        CAP / "r20261218_02/cap_000075_f02.png",
    ]
    for n in negatives:
        r = _pred_frame(pred, n)
        assert r["scene"] != "color_select", n.name
        assert r["action_kind"] != "C", n.name


def test_plus4_color_select_inline_and_standalone_takeover(pred):
    cfg = build_executor_config("auto")
    cases = [
        (RUN_182914 / "frame_000142_rec.png", CAP / "r20261218_05/cap_000457_f01.png"),
        (RUN_182914 / "frame_000220_rec.png", CAP / "r20261218_05/cap_000458_f02.png"),
        (RUN_184805 / "frame_000062_rec.png", CAP / "r20261218_05/cap_000505_f01.png"),
        (RUN_184805 / "frame_000372_rec.png", CAP / "r20261218_05/cap_000506_f02.png"),
    ]
    for trigger_path, wheel_path in cases:
        trig = _pred_frame(pred, trigger_path)
        assert trig["action_kind"] in ("PC", "UPC")
        assert trig["decision"]["selected_card"] in ("万能+4", "万能")
        # Inline poll sees the real wheel -> executor taps the colour button.
        clock, taps = FakeClock(), []
        exp_btn = BUTTONS["buttons"][f"color_{trig['color']}"]
        exp_probe_px = norm_to_pixel(exp_btn["x_norm"], exp_btn["y_norm"])
        wheel_open = {"v": True}
        def _tap(x, y):
            taps.append({"x": x, "y": y})
            if (x, y) == exp_probe_px:
                wheel_open["v"] = False
        ex = WaydroidExecutor(
            cfg,
            tap_fn=_tap,
            probe_fn=lambda: {"scene": "color_select" if wheel_open["v"] else "normal"},
            clock_fn=clock, sleep_fn=clock.sleep,
        )
        res = ex.execute(
            trig, scene=trig["scene"],
            observation={"scene": "normal", "operable": True,
                         "hand_count": trig["hand_count"],
                         "top_card_label": trig["top_card_label"],
                         "hand_cards": trig.get("hand_cards", [])},
        )
        assert res.status == "ok" and len(taps) == 3
        btn = BUTTONS["buttons"][f"color_{trig['color']}"]
        exp = norm_to_pixel(btn["x_norm"], btn["y_norm"])
        assert (taps[-1]["x"], taps[-1]["y"]) == exp

        # Independent main-loop C takeover after a prior inline timeout/lock.
        wheel = _pred_frame(pred, wheel_path)
        assert wheel["scene"] == "color_select" and wheel["action_kind"] == "C"
        taps2 = []
        ex2 = WaydroidExecutor(
            cfg,
            tap_fn=lambda x, y: taps2.append({"x": x, "y": y}),
            probe_fn=lambda: {"scene": "color_select"},
            clock_fn=clock, sleep_fn=clock.sleep,
        )
        ex2._locked_action_sig = ("PC", "prev")
        ex2._awaiting_change = True
        c = ex2.execute(
            wheel, scene="color_select",
            observation={"scene": "color_select", "operable": True,
                         "hand_count": wheel.get("hand_count", 4),
                         "top_card_label": wheel.get("top_card_label")},
        )
        assert c.status == "ok" and len(taps2) == 1
        cbtn = BUTTONS["buttons"][f"color_{wheel['color']}"]
        cexp = norm_to_pixel(cbtn["x_norm"], cbtn["y_norm"])
        assert (taps2[0]["x"], taps2[0]["y"]) == cexp

    # Normal 万能 (non-+4) success path remains unaffected.
    f61 = _pred_frame(pred, RUN_182914 / "frame_000061_rec.png")
    assert f61["scene"] == "normal" and f61["action_kind"] == "PC"
    assert f61["decision"]["selected_card"] == "万能" and f61["color"] in ("R", "Y", "G", "B")
    f484 = _pred_frame(pred, RUN_184805 / "frame_000484_rec.png")
    assert f484["scene"] == "color_select" and f484["action_line"] in ("C R", "C Y", "C G", "C B")


# ---------------------------------------------------------------------------
# Task 2 — occasional miss / plus4 wait fixes
# ---------------------------------------------------------------------------
def test_wild_color_animation_and_plus4_effect_false_operable_fixes(pred):
    # f70: 万能 color-call animation mislabel -> animation, never D.
    f70 = _pred_frame(pred, RUN_182914 / "frame_000070_rec.png")
    assert f70["scene"] == "animation" and f70["action_kind"] == "N"
    assert f70["gate"]["gate_operable"] is False
    # f229 / f257: red +4 badge animation -> animation, never actionable.
    for p in (RUN_184158 / "frame_000229_rec.png", RUN_184805 / "frame_000257_rec.png"):
        r = _pred_frame(pred, p)
        assert r["scene"] == "animation" and r["action_kind"] == "N"
        assert r["gate"]["gate_operable"] is False
        assert r["gate"]["flags"]["self_plus4_effect"] is True
    # r02 +2 badge (cap75) must NOT be flagged as +4 self effect.
    cap75 = _pred_frame(pred, CAP / "r20261218_02/cap_000075_f02.png")
    assert cap75["scene"] == "normal"
    assert not cap75["gate"]["flags"].get("self_plus4_effect", False)
    # Phase 9 P0: f102 is a confirmed stable ordinary self turn (active_seat
    # self, no +4 badge/challenge/animation) with a settled 万能+4 top and zero
    # floated cards -> immediate D draw, not a false penalty wait.
    r102 = _pred_frame(pred, RUN_184805 / "frame_000102_rec.png")
    assert r102["action_kind"] == "D"
    assert r102["decision"]["flags"]["plus4_penalty_window"] is False
    assert r102["decision"]["reason"] != "plus4_effect_zero_floated_wait"
    # f418 is NOT a confirmed self turn (table context active_seat=left):
    # keep the conservative wild4 + zero-floated wait N.
    r418 = _pred_frame(pred, RUN_184805 / "frame_000418_rec.png")
    assert r418["action_kind"] == "N"
    assert r418["decision"]["reason"] == "plus4_effect_zero_floated_wait"
    assert r418["decision"]["flags"]["plus4_effect_wait"] is True

    # Engine guard only applies when float truth info is present (runtime).
    from uno_engine.engine import decide
    from uno_engine.state import GameState
    base = dict(ui_state="normal", top_card="万能+4", active_color="R",
                turn_owner="self", hand_cards_complete=True,
                plus2_stack_active=False, auto_penalty_on_plus2=True, game_mode="duo")
    with_info = decide(GameState(**{**base, "hand_cards": [
        {"card": "红3", "box": (100, 700, 80, 200), "is_floated": False}]}))
    assert with_info.kind == "N" and with_info.reason == "plus4_effect_zero_floated_wait"
    without_info = decide(GameState(**{**base, "hand_cards": [
        {"card": "红3", "box": (100, 700, 80, 200)}]}))
    assert without_info.reason != "plus4_effect_zero_floated_wait"


# ---------------------------------------------------------------------------
# Task 3 — settlement challenge false positive + lifecycle
# ---------------------------------------------------------------------------
def test_lobby_frames_zero_challenge_clicks_and_real_challenge_kept(pred, tmp_path):
    lobbies = [
        RUN_182914 / "frame_000450_rec.png",
        RUN_182914 / "frame_000458_rec.png",
        RUN_183730 / "frame_000584_rec.png",
        RUN_183730 / "frame_000592_rec.png",
    ]
    lobby_preds = []
    for p in lobbies:
        r = _pred_frame(pred, p)
        assert r["scene"] != "challenge_prompt"
        assert r["action_kind"] == "N"
        assert r["gate"]["gate_operable"] is False
        assert r["gate"]["flags"]["challenge_buttons_ok"] is False
        lobby_preds.append(r)
    # Replay through agent loop with lifecycle disabled to isolate gate fix.
    summary, taps, _, _ = _run_mock(
        tmp_path / "lobby", lobby_preds, "auto", max_frames=len(lobby_preds),
        lifecycle_enabled=False, probe_fn=lambda: {"scene": "animation"},
    )
    assert taps == [] and summary["executed"] == 0 and summary["actual_taps"] == 0

    challenges = [
        ROOT / "data/screenshots/game/uno_duo_g30.png",
        ROOT / "data/screenshots/game/uno_duo_g42.png",
        RUN_184158 / "frame_000221_rec.png",
        RUN_184805 / "frame_000249_rec.png",
        CAP / "r20261218_03/cap_000244_f00.png",
        CAP / "r20261218_04/cap_000365_f01.png",
    ]
    for p in challenges:
        r = _pred_frame(pred, p)
        assert r["scene"] == "challenge_prompt", p.name
        assert r["gate"]["gate_operable"] is False
        assert r["action_kind"] == "P"
        assert r["decision"]["selected_card"] == "接受加牌"
        assert r["decision"]["reason"] == "challenge_prompt_auto_decline"


def test_match_lifecycle_waiting_zero_click_and_auto_exit(tmp_path):
    # Direct state machine: WAITING -> 3 normal frames -> IN_MATCH -> 10 end.
    lc = MatchLifecycle(exit_on_round_end=True)
    assert lc.state == WAITING_FOR_MATCH
    for i in range(4):
        info = lc.update({"scene": "round_end", "hand_count": 0,
                          "top_card_label": "unknown", "gate": {"flags": {}},
                          "frame_idx": i, "ts": "2026-12-19T00:00:00"})
        assert info["state"] == WAITING_FOR_MATCH and not info["entered_match"]
    for i in range(2):
        info = lc.update({"scene": "normal", "hand_count": 5, "top_card_label": "绿1",
                          "gate": {"flags": {}}, "frame_idx": 10 + i,
                          "ts": "2026-12-19T00:00:01"})
        assert info["state"] == WAITING_FOR_MATCH
    info = lc.update({"scene": "normal", "hand_count": 5, "top_card_label": "绿1",
                      "gate": {"flags": {}}, "frame_idx": 12,
                      "ts": "2026-12-19T00:00:02"})
    assert info["entered_match"] and info["state"] == IN_MATCH
    for i in range(9):
        info = lc.update({"scene": "round_end", "hand_count": 0,
                          "top_card_label": "unknown", "gate": {"flags": {}},
                          "frame_idx": 100 + i, "ts": "2026-12-19T00:00:03"})
        assert info["state"] == IN_MATCH and not info["auto_exit"]
    info = lc.update({"scene": "round_end", "hand_count": 0,
                      "top_card_label": "unknown", "gate": {"flags": {}},
                      "frame_idx": 109, "ts": "2026-12-19T00:00:04"})
    assert info["state"] == MATCH_ENDED and info["auto_exit"] is True

    # Continuous mode: same end threshold resets to WAITING, no auto-exit.
    lc_cont = MatchLifecycle(exit_on_round_end=True, continuous=True)
    for i in range(3):
        lc_cont.update({"scene": "normal", "hand_count": 5, "top_card_label": "绿1",
                        "gate": {"flags": {}}, "frame_idx": i, "ts": "t"})
    assert lc_cont.state == IN_MATCH
    for i in range(9):
        info = lc_cont.update({"scene": "round_end", "hand_count": 0,
                               "top_card_label": "unknown", "gate": {"flags": {}},
                               "frame_idx": 10 + i, "ts": "t"})
        assert not info["auto_exit"] and not info["round_ended_continue"]
    info = lc_cont.update({"scene": "round_end", "hand_count": 0,
                           "top_card_label": "unknown", "gate": {"flags": {}},
                           "frame_idx": 20, "ts": "t"})
    assert info["state"] == WAITING_FOR_MATCH and info["round_ended_continue"] is True

    # Agent loop in auto mode: zero-click while waiting, plays after entry,
    # auto-stops at 10 end frames, writes summary + replay.
    waiting = [  # actionable pretender frames in lobby must never tap
        _action_res("P", x=500, y=800, scene="round_end", operable=False,
                    hand_count=0, top="unknown") for _ in range(4)
    ]
    play = [
        _action_res("P", x=500, y=800, hand_count=5, top="绿1"),
        _action_res("P", x=500, y=800, hand_count=5, top="绿1"),
        _action_res("P", x=500, y=800, hand_count=5, top="绿1"),
        _action_res("P", x=640, y=810, hand_count=4, top="蓝2",
                    selected="蓝3", selected_slot=1),
        _action_res("P", x=640, y=810, hand_count=4, top="蓝2",
                    selected="蓝3", selected_slot=1),
    ]
    end = [_action_res("N", scene="round_end", operable=False, hand_count=0, top="unknown")
           for _ in range(11)]
    summary, taps, printed, _ = _run_mock(
        tmp_path, waiting + play + end, "auto",
        probe_fn=lambda: {"scene": "normal"}, write_replay=True,
    )
    assert summary["round_end_auto_exit"] is True
    assert summary["lifecycle_state"] == MATCH_ENDED
    assert summary["lifecycle"]["state"] == MATCH_ENDED
    assert summary["lifecycle"]["waiting_frames"] == 7  # 4 lobby + 3 entry frames
    assert summary["lifecycle"]["match_entered_frame"] == 6
    assert summary["executed"] == 1 and summary["actual_taps"] == 2
    assert any("[auto] 检测到本局已结束，自动退出并生成复盘报告" in p for p in printed)
    assert (tmp_path / "agent_summary.json").exists()
    assert (tmp_path / "replay/summary_turns.png").exists()
    audit = [json.loads(l) for l in (tmp_path / "agent_audit.jsonl").read_text().splitlines()
             if l.strip()]
    assert audit[-1]["lifecycle_state"] == MATCH_ENDED
    assert len(audit) == 4 + 5 + 10  # breaks on the 10th consecutive end frame
    # Waiting frames produced no tap logs.
    assert summary["frames"] == len(audit)
