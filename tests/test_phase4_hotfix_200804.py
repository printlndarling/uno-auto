"""Phase 4 hotfix regression tests for run 200804 (offline only)."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from tools.run_uno_agent_waydroid import build_executor_config, build_observation
from track_a_v3.pipeline_v3 import TrackAV3Predictor
from vision_gate.gate import GateConfig, analyze_rgb, load_rgb

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "runs/agent_auto_20261219_200804"
CAP = ROOT / "data/captures_track_a_v1/frames"
BUTTONS = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
WHEEL_F65 = RUN / "frame_000065_rec.png"
WHEEL_F66 = RUN / "frame_000066_rec.png"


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


def test_relaxed_wheel_shape_accepts_real_wheels_rejects_negatives():
    cfg = GateConfig(legacy_animation_draw_result=False)
    positives = [
        WHEEL_F65, WHEEL_F66,
        ROOT / "runs/agent_auto_20261219_184805/frame_000484_rec.png",
        CAP / "r20261218_05/cap_000457_f01.png",
        CAP / "r20261218_05/cap_000458_f02.png",
        CAP / "r20261218_05/cap_000505_f01.png",
        CAP / "r20261218_05/cap_000506_f02.png",
        CAP / "r20261218_05/cap_000507_f03.png",
    ]
    for p in positives:
        res = analyze_rgb(load_rgb(p), cfg)
        f = res["features"]
        assert res["scene"] == "color_select", p
        assert res["gate_operable"] is True, p
        assert f["wheel_red_shape_ok"] is True, p
        assert 1.20 <= f["wheel_red_aspect"] <= 1.65, (p, f["wheel_red_aspect"])
        assert 0.65 <= f["wheel_red_solidity"] <= 0.93, (p, f["wheel_red_solidity"])
        assert f["wheel_red_cx"] > 0 and f["wheel_red_cy"] > 0

    negatives = [
        ROOT / "data/screenshots/game/uno_duo_g14.png",
        CAP / "r20261218_04/cap_000312_f00.png",
        CAP / "r20261218_04/cap_000313_f01.png",
        CAP / "r20261218_02/cap_000077_f00.png",
        CAP / "r20261218_02/cap_000078_f01.png",
        CAP / "r20261218_02/cap_000137_f00.png",
        CAP / "r20261218_02/cap_000138_f01.png",
        CAP / "r20261218_04/cap_000339_f03.png",  # gold-medal effect, aspect 1.194
    ]
    for p in negatives:
        res = analyze_rgb(load_rgb(p), cfg)
        assert res["scene"] != "color_select", p
        assert res["features"]["wheel_red_shape_ok"] is False, p


def test_color_button_coords_hit_expected_sectors():
    frames = [
        WHEEL_F65, WHEEL_F66,
        ROOT / "runs/agent_auto_20261219_184805/frame_000484_rec.png",
        CAP / "r20261218_05/cap_000457_f01.png",
        CAP / "r20261218_05/cap_000458_f02.png",
        CAP / "r20261218_05/cap_000505_f01.png",
        CAP / "r20261218_05/cap_000506_f02.png",
        CAP / "r20261218_05/cap_000507_f03.png",
    ]
    for p in frames:
        rgb = load_rgb(p)
        for c in ("R", "B", "G", "Y"):
            b = BUTTONS["buttons"][f"color_{c}"]
            x, y = norm_to_pixel(b["x_norm"], b["y_norm"])
            r, g, bl = (float(v) for v in rgb[y - 4:y + 5, x - 4:x + 5].reshape(-1, 3).mean(0))
            if c == "R":
                assert r > 180 and g < 95 and bl < 85, (p, c, r, g, bl)
            elif c == "B":
                assert bl > 140 and r < 105 and g < 175, (p, c, r, g, bl)
            elif c == "G":
                assert g > 150 and r < 105 and bl < 105, (p, c, r, g, bl)
            else:
                assert r > 200 and g > 165 and bl < 90, (p, c, r, g, bl)


def test_delayed_plus4_wheel_inline_poll_catches_within_one_second(pred):
    trig = _pred_frame(pred, RUN / "frame_000206_rec.png")
    assert trig["action_kind"] == "PC"
    assert trig["decision"]["selected_card"] == "万能+4"
    assert trig["color"] == "G"
    obs = build_observation(trig)
    normal_rgb = load_rgb(RUN / "frame_000206_rec.png")
    wheel_rgb = load_rgb(WHEEL_F65)
    gx, gy = norm_to_pixel(BUTTONS["buttons"]["color_G"]["x_norm"],
                           BUTTONS["buttons"]["color_G"]["y_norm"])

    def run(timeout_ms):
        clock = FakeClock()
        taps: list[dict] = []
        onset = {}
        state = {"n": 0}

        def capture():
            clock.sleep(0.130)  # real capture latency model
            state["n"] += 1
            # Selector closes after the colour tap (real device behaviour).
            if any(t["x"] == gx and t["y"] == gy for t in taps):
                return normal_rgb
            if state["n"] <= 15:
                return normal_rgb
            if "t" not in onset:
                onset["t"] = clock.now - 0.130
            return wheel_rgb

        cfg = replace(build_executor_config("auto"), color_select_timeout_ms=timeout_ms)
        ex = WaydroidExecutor(
            cfg,
            tap_fn=lambda x, y: taps.append({"x": x, "y": y, "t": clock.now}),
            capture_fn=capture, clock_fn=clock, sleep_fn=clock.sleep,
        )
        res = ex.execute(trig, scene=trig["scene"], observation=obs, frame_idx=206)
        return res, taps, onset, clock.now

    # Default 3200ms: wheel appears ~2.55s after card play, C->G tapped <1s later.
    res, taps, onset, _ = run(3200.0)
    assert res.status == "ok"
    assert len(taps) == 3  # select + confirm hand taps + one color tap
    assert (taps[-1]["x"], taps[-1]["y"]) == (gx, gy)
    assert taps[-1]["t"] - onset["t"] < 1.0
    color_taps = [t for t in taps if (t["x"], t["y"]) == (gx, gy)]
    assert len(color_taps) == 1

    # Legacy 2400ms timeout reproduces the original popup_timeout.
    res_old, taps_old, _, _ = run(2400.0)
    assert res_old.status == "timeout"
    assert res_old.blocked_reason == "popup_timeout:color_select"
    assert len(taps_old) == 2
    assert all((t["x"], t["y"]) != (gx, gy) for t in taps_old)


def test_standalone_color_cooldown_blocks_second_frame_then_expires(pred):
    f65 = _pred_frame(pred, WHEEL_F65)
    assert f65["action_kind"] == "C" and f65["action_line"] == "C G"
    clock = FakeClock()
    taps: list[tuple] = []
    ex = WaydroidExecutor(
        ExecutorConfig(standalone_color_cooldown_ms=800.0),
        tap_fn=lambda x, y: taps.append((x, y, round(clock.now, 3))),
        probe_fn=lambda: {"scene": "color_select"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    r1 = ex.execute(f65, scene="color_select")
    assert r1.status == "ok" and len(taps) == 1
    clock.sleep(0.46)  # f65 -> f66 spacing in run 200804
    r2 = ex.execute(f65, scene="color_select")
    assert r2.status == "blocked"
    assert r2.blocked_reason == "standalone_color_cooldown"
    assert len(taps) == 1
    clock.sleep(0.34)  # total 0.80s -> a later fresh wheel is allowed
    r3 = ex.execute(f65, scene="color_select")
    assert r3.status == "ok" and len(taps) == 2


def test_drawn_card_popup_topology_fixes_red9_and_red6(pred):
    # f391: real red8, two closed counters -> unchanged.
    r391 = _pred_frame(pred, RUN / "frame_000391_rec.png")
    assert r391["action_kind"] == "DRAW_PLAY"
    assert r391["drawn_card"] == "红8"
    assert r391["drawn_card_info"]["glyph_holes"] == 2
    # f454: real red9, single upper counter -> previously misread red8.
    r454 = _pred_frame(pred, RUN / "frame_000454_rec.png")
    assert r454["action_kind"] == "DRAW_PLAY"
    assert r454["drawn_card"] == "红9"
    assert r454["drawn_card_info"]["glyph_holes"] == 1
    assert r454["drawn_card_info"].get("glyph_topo_corrected") == "8->9"
    # Historical 184805 f577: real red6, single lower counter -> red6.
    r577 = _pred_frame(pred, ROOT / "runs/agent_auto_20261219_184805/frame_000577_rec.png")
    assert r577["drawn_card"] == "红6"
    assert r577["drawn_card_info"].get("glyph_topo_corrected") == "8->6"
    # Historical red7 (no holes) and yellow8 (two holes) unchanged.
    r58 = _pred_frame(pred, ROOT / "runs/agent_auto_20261219_170642/frame_000058_rec.png")
    assert r58["drawn_card"] == "红7"
    r436 = _pred_frame(pred, ROOT / "runs/agent_auto_20261219_170848/frame_000436_rec.png")
    assert r436["drawn_card"] == "黄8"


@pytest.mark.parametrize("sym,holes,expected", [
    ("8", [{"cy": 0.30}], "9"),
    ("8", [{"cy": 0.65}], "6"),
    ("8", [{"cy": 0.25}, {"cy": 0.68}], "8"),
    ("8", [], "8"),
    ("6", [{"cy": 0.3}, {"cy": 0.6}], "8"),
    ("9", [{"cy": 0.3}, {"cy": 0.6}], "8"),
    ("7", [], "7"),
])
def test_correct_drawn_symbol_topology_unit(sym, holes, expected):
    info = {"glyph_hole_centroids": holes}
    assert TrackAV3Predictor._correct_drawn_symbol_topology(sym, info) == expected
