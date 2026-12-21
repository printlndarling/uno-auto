from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np
import pytest
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.waydroid_capture import CaptureError, parse_png_bytes, parse_raw_screencap
from tools.calibrate_phase2_waydroid import (
    AdbTapBackend,
    TapNotAllowed,
    UserAbortedTap,
    confirm_and_tap,
    decide_uno_interaction_mode,
    draw_preview,
    load_config,
    norm_to_pixel,
    pixel_to_norm,
    run_wizard,
)
from tools.shadow_mode_waydroid import StabilityDebouncer, format_status, run_shadow
from track_a_v3.pipeline_v3 import (
    _square_crop_box_from_abs,
    decode_yolo_output_multiclass,
)
from track_a_v3.top_data_v3 import (
    CARD_H,
    CARD_W,
    PROCEDURAL_SYMBOLS,
    render_procedural_card,
)


def _glyph_stub():
    im = Image.new("RGBA", (36, 48), (0, 0, 0, 0))
    arr = np.zeros((48, 36, 4), dtype=np.uint8)
    arr[6:42, 10:26, :3] = 245
    arr[4:44, 8:28, 3] = 255
    arr[4:8, 8:28, :3] = 15
    arr[40:44, 8:28, :3] = 15
    arr[10:16, 12:24, :3] = 15  # asymmetric bar so a vertical flip differs
    return Image.fromarray(arr, mode="RGBA")


def test_procedural_cards_render_and_696_underline_differs():
    rng = random.Random(1)
    glyphs = {s: _glyph_stub() for s in ("0", "2", "6", "9")}
    for sym in PROCEDURAL_SYMBOLS:
        card = render_procedural_card(sym, "WILD" if sym in ("wild", "wild4") else "G", glyphs, rng)
        assert card.size == (CARD_W, CARD_H)
        assert card.mode == "RGB"
    glyphs69 = dict(glyphs)
    g9 = _glyph_stub().transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    glyphs69["9"] = g9
    r6 = render_procedural_card("6", "R", glyphs69, random.Random(7))
    r9 = render_procedural_card("9", "R", glyphs69, random.Random(7))
    r0 = render_procedural_card("0", "R", glyphs69, random.Random(7))
    assert np.asarray(r6).shape == np.asarray(r9).shape
    # 6/9 glyph differs and both include the underline bar -> cards must differ
    assert not np.array_equal(np.asarray(r6), np.asarray(r9))
    assert not np.array_equal(np.asarray(r6), np.asarray(r0))
    wild = render_procedural_card("wild", "WILD", glyphs, random.Random(3))
    wild4 = render_procedural_card("wild4", "WILD", glyphs, random.Random(3))
    assert not np.array_equal(np.asarray(wild), np.asarray(wild4))


def test_decode_yolo_output_multiclass_two_classes():
    # ultralytics layout [1, 4+nc, N]: 3 candidates
    arr = np.zeros((1, 7, 3), dtype=np.float32)
    # class 0 card_strip at cx,cy=480,480 w=80 h=180 score .9
    arr[0, 0:4, 0] = [480, 480, 80, 180]
    arr[0, 4, 0] = 0.9
    arr[0, 5, 0] = 0.05
    # class 1 top_card at cx,cy=460,200 w=140 h=200 score .85
    arr[0, 0:4, 1] = [460, 200, 140, 200]
    arr[0, 4, 1] = 0.02
    arr[0, 5, 1] = 0.85
    # low-score noise
    arr[0, 0:4, 2] = [100, 100, 50, 50]
    arr[0, 4, 2] = 0.01
    arr[0, 5, 2] = 0.02
    res = decode_yolo_output_multiclass(arr, r=1.0, left=0, top=0, conf=0.25)
    assert len(res) == 2
    by_cls = {d["class_id"]: d for d in res}
    assert by_cls[0]["class_name"] == "card_strip"
    assert by_cls[1]["class_name"] == "top_card"
    assert abs(by_cls[0]["roi_box"][0] - 440.0) < 1e-3
    assert abs(by_cls[1]["roi_box"][1] - 100.0) < 1e-3
    assert by_cls[1]["score"] == pytest.approx(0.85)


def test_square_crop_box_from_abs_clamps_to_frame():
    box = _square_crop_box_from_abs([730, 310, 250, 250], 1706, 960)
    x, y, s, h = box
    assert s == h
    assert 280 <= s <= 460
    assert 0 <= x <= 1706 - s and 0 <= y <= 960 - s


def test_waydroid_raw_parser_12_and_16_byte_headers_and_png():
    w, h = 32, 16
    rng = np.random.default_rng(0)
    px = rng.integers(0, 256, size=(h, w, 4), dtype=np.uint8)
    import struct

    for header in (12, 16):
        hdr = struct.pack("<III", w, h, 1) + (b"\x00" * (header - 12))
        arr = parse_raw_screencap(hdr + px.tobytes())
        assert arr.shape == (h, w, 3)
        assert np.array_equal(arr, px[..., :3])
    # RGB_888 format 3
    rgb = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    hdr = struct.pack("<III", w, h, 3)
    arr3 = parse_raw_screencap(hdr + rgb.tobytes())
    assert np.array_equal(arr3, rgb)
    with pytest.raises(CaptureError):
        parse_raw_screencap(b"\x00" * 5)
    with pytest.raises(CaptureError):
        parse_raw_screencap(struct.pack("<III", w, h, 1) + b"\x00" * 10)
    im = Image.fromarray(rgb)
    import io

    buf = io.BytesIO()
    im.save(buf, format="PNG")
    assert np.array_equal(parse_png_bytes(buf.getvalue()), rgb)


def test_phase2_config_and_norm_mapping():
    cfg = load_config(ROOT / "config/waydroid_buttons_1706x960.json")
    assert cfg["CHALLENGE_POLICY"] == "DO_NOT_CHALLENGE"
    required = {
        "draw_pile", "uno_btn", "color_R", "color_B", "color_G", "color_Y",
        "plus4_challenge_btn", "plus4_decline_btn", "draw_result_keep_btn",
        "draw_result_play_btn", "plus2_penalty_pos",
    }
    assert required.issubset(cfg["buttons"].keys())
    for k, v in cfg["buttons"].items():
        if k == "plus2_penalty_pos":
            assert v["verified"] is False and v.get("deprecated") is True
            assert v.get("used_by_executor") is False
        else:
            assert v["verified"] is True, k
            assert not v.get("deprecated"), k
        assert 0 <= v["x_norm"] <= 1000 and 0 <= v["y_norm"] <= 1000
        px, py = norm_to_pixel(v["x_norm"], v["y_norm"])
        assert 0 <= px < 1706 and 0 <= py < 960
        xn, yn = pixel_to_norm(px, py)
        assert abs(xn - v["x_norm"]) <= 1 and abs(yn - v["y_norm"]) <= 1
    # preview draws markers and returns canvas size
    rgb = np.zeros((960, 1706, 3), dtype=np.uint8)
    pv = draw_preview(rgb, cfg)
    assert pv.size == (1706, 960)


def test_adb_backend_locked_without_allow_tap_and_confirmation_gate():
    calls = []

    def runner(cmd, **kwargs):
        calls.append(cmd)
        return None

    backend = AdbTapBackend("serial-x", allow_tap=False, runner=runner)
    with pytest.raises(TapNotAllowed):
        backend.tap(10, 20)
    assert calls == []
    backend_allowed = AdbTapBackend("serial-x", allow_tap=True, runner=runner)
    printed = []
    with pytest.raises(UserAbortedTap):
        confirm_and_tap(backend_allowed, 123, 456, confirm_fn=lambda _: "n", out=printed.append)
    assert calls == []
    assert any("(123, 456)" in line for line in printed)
    confirm_and_tap(backend_allowed, 123, 456, confirm_fn=lambda _: "y", out=printed.append, label="draw_pile")
    assert calls == [[backend_allowed.adb_bin, "-s", "serial-x", "shell", "input", "tap", "123", "456"]]


def test_decide_uno_mode_fast_vs_protected():
    b = {"hand_count": 5, "center_px": [100.0, 200.0]}
    fast = decide_uno_interaction_mode(b, {"hand_count": 5, "center_px": [103.0, 202.0]})
    assert fast["mode_decision"] == "fast"
    assert fast["shift_px"] == pytest.approx(3.61, abs=0.1)
    prot = decide_uno_interaction_mode(b, {"hand_count": 5, "center_px": [140.0, 200.0]})
    assert prot["mode_decision"] == "protected"
    prot2 = decide_uno_interaction_mode(b, {"hand_count": 4, "center_px": [100.0, 200.0]})
    assert prot2["mode_decision"] == "protected"
    missing = decide_uno_interaction_mode(b, {"hand_count": 0, "center_px": None})
    assert missing["mode_decision"] == "protected"


def test_calibration_wizard_mock_adb_and_every_tap_confirmed(tmp_path):
    cfg = load_config(ROOT / "config/waydroid_buttons_1706x960.json")
    calls = []
    printed = []

    def runner(cmd, **kwargs):
        calls.append(cmd)
        return None

    backend = AdbTapBackend("mock-serial", allow_tap=True, runner=runner)
    frames = []
    for i in range(20):
        frame = np.zeros((960, 1706, 3), dtype=np.uint8)
        frame[..., i % 3] = (i * 17) % 256
        frames.append(frame)
    it = iter(frames)
    counter = {"hand": 0}

    def hand_detector(rgb):
        # before -> center 100,100 ; after UNO tap -> 102,101 (shift ~2.24 => fast)
        if rgb[0, 0, 0] == 0 and counter["hand"] == 0:
            counter["hand"] += 1
            return {"hand_count": 6, "center_px": [100.0, 100.0], "boxes": [], "union_box": None, "inference_ms": 1.0}
        return {"hand_count": 6, "center_px": [102.0, 101.0], "boxes": [], "union_box": None, "inference_ms": 1.0}

    prompt_count = {"n": 0}

    def confirm_fn(prompt: str) -> str:
        prompt_count["n"] += 1
        printed.append(prompt)
        assert "(X, Y)" not in prompt  # actual exact pixel is printed in separate line
        return "y"

    summary = run_wizard(
        cfg,
        backend=backend,
        capture_fn=lambda: next(it),
        out_dir=tmp_path,
        confirm_fn=confirm_fn,
        ask_fn=lambda prompt: "y" if "complete" in prompt else "500 800",
        out=printed.append,
        sleep_fn=lambda s: None,
        hand_detector=hand_detector,
    )
    # 1 play (maybe 1 tap if completed) + 1 uno + 1 draw + 4 colors + 1 plus2 = 8 taps
    assert len(calls) == 8
    assert prompt_count["n"] == 8
    for cmd in calls:
        assert cmd[1:3] == ["-s", "mock-serial"]
        assert cmd[3:6] == ["shell", "input", "tap"]
        assert 0 <= int(cmd[6]) < 1706 and 0 <= int(cmd[7]) < 960
    # challenge button (789,640) must never be tapped
    assert not any(cmd[6:] == ["789", "640"] for cmd in calls)
    results = {r["experiment"]: r for r in summary["results"]}
    assert set(results) == {"play_single_vs_confirm", "uno_button_hand_shift", "draw_pile", "color_wheel_4", "plus2_penalty"}
    assert results["play_single_vs_confirm"]["interaction_mode"] == "single_tap"
    assert results["uno_button_hand_shift"]["mode_decision"] == "fast"
    assert len(results["color_wheel_4"]["probes"]) == 4
    assert (tmp_path / "results.json").exists()
    # every tap printed exact (X, Y)
    assert any("(783, 767)" in l or "exact pixel target (" in l for l in printed)


def _fake_res(scene="in_game", operable=True, eff="G", hand_count=3, hand_cards=None, action="P 500 800", top="绿1"):
    if hand_cards is None:
        hand_cards = ["绿1", "蓝2", "红3"][:hand_count]
    return {
        "scene": scene,
        "gate": {"gate_operable": operable, "effective_color": eff, "scene": scene, "flags": {}},
        "effective_color": eff,
        "top_card": {"label": top, "color": "G", "symbol": "1", "confidence": 0.99, "unknown_conf": 0.01},
        "top_card_label": top,
        "hand_count": hand_count,
        "hand_cards": hand_cards,
        "hand_slots": [{"slot": i, "visible_box": [100 + i * 50, 600, 80, 200], "clickable_box": [108 + i * 50, 600, 64, 200]} for i in range(hand_count)],
        "decision": {"selected_card": hand_cards[0] if hand_cards else None},
        "action_line": action,
        "action_kind": action.split()[0],
        "x_norm": 500 if action.startswith("P") else None,
        "y_norm": 800 if action.startswith("P") else None,
        "x_crop": 852 if action.startswith("P") else None,
        "y_crop": 767 if action.startswith("P") else None,
        "protocol_ok": True,
        "turn_owner": "self" if operable else "unknown",
        "timings_ms": {
            "vision_gate": 1.0, "hand_strip_yolo": 2.0, "top_card_cls": 3.0,
            "hand_slot_cls": 4.0, "uno_engine": 0.5, "compute_total": 10.5,
        },
        "top_det": {"found": True, "box_abs": [730, 310, 250, 250], "crop_box": [700, 290, 320, 320]},
    }


class _FakePredictor:
    def __init__(self, seq):
        self.seq = list(seq)
        self.i = 0

    def predict_rgb(self, rgb, timings=False):
        res = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return res


def test_shadow_debounce_two_frames_and_turn_lock(tmp_path):
    r1 = _fake_res(hand_count=3)
    r2 = _fake_res(hand_count=3)
    r3 = _fake_res(hand_count=3)
    r4 = _fake_res(hand_count=2, hand_cards=["绿1", "蓝2"])
    r5 = _fake_res(hand_count=2, hand_cards=["绿1", "蓝2"])
    pred = _FakePredictor([r1, r2, r3, r4, r5])
    printed = []
    events = run_shadow(
        predictor=pred,
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        max_frames=5,
        save_log_dir=tmp_path,
        print_fn=printed.append,
        time_fn=lambda: 0.0,
        verbose=True,
    )
    # frame0 streak1 no emit; frame1 stable recommendation; frame2 same turn locked;
    # frame3 state change (not stable yet) -> state_change emit; frame4 stable new turn -> recommendation
    recs = [e for e in events if e["event"] == "recommendation"]
    state_changes = [e for e in events if e["event"] == "state_change"]
    assert len(recs) == 2
    assert len(state_changes) == 1
    assert recs[0]["frame_idx"] == 1
    assert recs[1]["frame_idx"] == 4
    assert state_changes[0]["frame_idx"] == 3
    assert "capture_ms=" in printed[0] and "gate_ms=" in printed[0] and "vision_ms=" in printed[0] and "engine_ms=" in printed[0] and "total_ms=" in printed[0]
    assert "READ-ONLY" in printed[0]
    assert (tmp_path / "shadow_events.jsonl").exists()
    assert list(tmp_path.glob("frame_*.png"))


def test_shadow_mode_source_has_no_tap_or_input_calls():
    src = (ROOT / "tools/shadow_mode_waydroid.py").read_text(encoding="utf-8")
    assert "input tap" not in src
    assert "shell input" not in src
    assert "subprocess" not in src
    assert "keyevent" not in src
    assert "swipe" not in src.lower() or "touches, key events, swipes" in src
    # runtime backend only uses read-only screencap commands
    rt = (ROOT / "runtime/waydroid_capture.py").read_text(encoding="utf-8")
    assert '"shell"' not in rt
    assert "input tap" not in rt


def test_frozen_gold_sha_and_no_new_leakage_paths_in_v3_data():
    from tools.eval_track_a_v1 import GOLD_SHA_EXPECTED, GOLD_PATH, sha256_file

    assert sha256_file(GOLD_PATH) == GOLD_SHA_EXPECTED
    ds = ROOT / "runs/track_a_v3_train_20261218/top_v3/dataset/dataset_summary.json"
    if ds.exists():
        s = json.loads(ds.read_text(encoding="utf-8"))
        assert s["all_16_symbol_coverage"]["empty_train"] == []
        assert s["all_16_symbol_coverage"]["empty_val"] == []
        assert s["leakage_guards"]["r02_used"] is False
        assert s["leakage_guards"]["gold43_used"] is False
        assert len(s["all_16_symbol_coverage"]["train_counts"]) == 16
