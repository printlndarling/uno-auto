"""Unit and dataset-baseline tests for vision_gate (pure numpy HSV gate)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from vision_gate import gate as gate_mod
from vision_gate.gate import (
    GateConfig, analyze_path, analyze_rgb, classify_effective_color,
    classify_scene, extract_features, load_rgb,
)
from vision_gate.hsv import crop_rgb, rgb_to_hsv
from vision_gate.rois import (
    CANVAS_H, CANVAS_W, FENCE_Y_NORM, ROIS, norm_from_pixel, pixel_from_norm,
)

ROOT = Path(__file__).resolve().parent.parent
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"


# ---------------------------------------------------------------------------
# HSV helpers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("rgb,expected", [
    ((255, 0, 0), (0, 255, 255)),      # red
    ((255, 255, 0), (30, 255, 255)),   # yellow
    ((0, 255, 0), (60, 255, 255)),     # green
    ((0, 255, 255), (90, 255, 255)),   # cyan
    ((0, 0, 255), (120, 255, 255)),    # blue
    ((128, 128, 128), (0, 0, 128)),    # grey: S=0
    ((0, 0, 0), (0, 0, 0)),            # black: V=0
])
def test_rgb_to_hsv_primary_colors(rgb, expected):
    arr = np.array([[rgb]], dtype=np.uint8)
    h, s, v = rgb_to_hsv(arr)
    assert (int(h[0, 0]), int(s[0, 0]), int(v[0, 0])) == expected


def test_rgb_to_hsv_shape_validation_and_crop():
    with pytest.raises(ValueError):
        rgb_to_hsv(np.zeros((4, 4), dtype=np.uint8))
    arr = np.zeros((10, 20, 3), dtype=np.uint8)
    assert crop_rgb(arr, (2, 3, 4, 5)).shape == (5, 4, 3)


# ---------------------------------------------------------------------------
# ROI geometry
# ---------------------------------------------------------------------------

def test_rois_fit_canvas_and_are_stable():
    assert (CANVAS_W, CANVAS_H) == (1706, 960)
    assert FENCE_Y_NORM == 550
    for name, (x, y, w, h) in ROIS.items():
        assert x >= 0 and y >= 0 and w > 0 and h > 0, name
        assert x + w <= CANVAS_W and y + h <= CANVAS_H, name
    # Deliverable crops must lie in the bottom-hand fence / central area.
    tx, ty, tw, th = ROIS["top_card"]
    hx, hy, hw, hh = ROIS["hand"]
    assert 600 <= tx and tx + tw <= 1250 and 250 <= ty and ty + th <= 700
    assert hy >= 550 and hx <= 450 and hx + hw >= 1400


def test_hand_roi_covers_every_human_clickable_card_box():
    if not ANN_PATH.exists():
        pytest.skip("annotations missing")
    x, y, w, h = ROIS["hand"]
    checked = 0
    for line in ANN_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        for b in rec.get("clickable_boxes") or []:
            if b.get("label") in ("keep_button", "play_drawn_button",
                                  "accept_draw_button", "challenge_button"):
                continue
            checked += 1
            assert b["x"] >= x and b["y"] >= y, (rec["image_id"], b)
            assert b["x"] + b["w"] <= x + w and b["y"] + b["h"] <= y + h, (rec["image_id"], b)
    assert checked == 10  # 6 actionable P records' hand boxes


def test_norm_pixel_roundtrip_and_corners():
    assert norm_from_pixel(0, 0) == (0, 0)
    assert norm_from_pixel(CANVAS_W - 1, CANVAS_H - 1) == (1000, 1000)
    for xn, yn in ((0, 0), (250, 600), (550, 800), (1000, 1000)):
        px, py = pixel_from_norm(xn, yn)
        assert norm_from_pixel(px, py) == (xn, yn)


# ---------------------------------------------------------------------------
# Effective colour classifier (synthetic feature branches)
# ---------------------------------------------------------------------------

def _feat(ring=None, banner=None):
    zeros = {"R": 0, "Y": 0, "G": 0, "C": 0, "B": 0}
    return {"ring_bands": {**zeros, **(ring or {})},
            "banner_bands": {**zeros, **(banner or {})}}


@pytest.mark.parametrize("ring,expected", [
    ({"R": 1000}, "R"),
    ({"Y": 1000}, "Y"),
    ({"G": 1000}, "G"),
    ({"B": 400}, "B"),
    ({"C": 4000, "G": 1000}, "B"),   # cyan-heavy blue ring promoted to B
    ({"C": 2000, "G": 2000}, "G"),   # cyan alone below threshold is not blue
])
def test_effective_color_band_rules(ring, expected):
    res = classify_effective_color(_feat(ring=ring))
    assert res["color"] == expected
    assert res["margin_ratio"] >= 1.0


def test_effective_color_banner_weight_and_tie_order():
    # Tie-break order R,Y,G,B -> R wins an all-zero frame.
    assert classify_effective_color(_feat())["color"] == "R"
    # Small banner contribution can flip a near tie.
    res = classify_effective_color(_feat(ring={"R": 1000, "Y": 1010}, banner={"R": 200}))
    assert res["color"] == "R"
    res_b = classify_effective_color(_feat(ring={"R": 1000, "Y": 1010}, banner={"Y": 200}))
    assert res_b["color"] == "Y"


# ---------------------------------------------------------------------------
# Scene / gate classifier (synthetic feature boundary tests)
# ---------------------------------------------------------------------------

def _scene_feat(**overrides):
    f = {
        "ring_strip_count": 200,
        "panel_count": 0,
        "timer_bright": 1000,
        "hand_white": 10000,
        "center_white": 10000,
        "wide_white": 10000,
        "shout_bands": {"R": 0, "Y": 0, "G": 0, "C": 0, "B": 0},
        "wheel_color_pixels": {"R": 0, "Y": 0, "G": 0, "B": 0},
        "ring_bands": {"R": 0, "Y": 0, "G": 0, "C": 0, "B": 0},
        "banner_bands": {"R": 0, "Y": 0, "G": 0, "C": 0, "B": 0},
    }
    f.update(overrides)
    return f


def test_normal_operable_scene():
    res = classify_scene(_scene_feat())
    assert res["scene"] == "normal" and res["operable"] is True
    assert res["flags"]["ring_self"] is True


@pytest.mark.parametrize("count,operable", [(199, False), (200, True)])
def test_self_ring_strip_threshold(count, operable):
    res = classify_scene(_scene_feat(ring_strip_count=count))
    assert res["operable"] is operable
    assert res["flags"]["ring_self"] is (count >= 200)


@pytest.mark.parametrize("hand_white,scene,operable", [
    (7999, "animation", False),
    (8000, "normal", True),
])
def test_hand_empty_threshold(hand_white, scene, operable):
    res = classify_scene(_scene_feat(hand_white=hand_white))
    assert res["scene"] == scene and res["operable"] is operable
    assert res["flags"]["hand_empty"] is (hand_white < 8000)


@pytest.mark.parametrize("center_white,scene", [(7999, "animation"), (8000, "normal")])
def test_center_occluded_threshold(center_white, scene):
    res = classify_scene(_scene_feat(center_white=center_white))
    assert res["scene"] == scene


@pytest.mark.parametrize("green,scene", [(5500, "normal"), (5501, "animation")])
def test_banner_green_animation_threshold(green, scene):
    shout = {"R": 0, "Y": 0, "G": green, "C": 0, "B": 0}
    res = classify_scene(_scene_feat(shout_bands=shout))
    assert res["scene"] == scene
    assert res["flags"]["banner_animation"] is (green > 5500)


@pytest.mark.parametrize("red,scene", [(9000, "normal"), (9001, "animation")])
def test_banner_red_animation_threshold(red, scene):
    shout = {"R": red, "Y": 0, "G": 0, "C": 0, "B": 0}
    res = classify_scene(_scene_feat(shout_bands=shout))
    assert res["scene"] == scene


@pytest.mark.parametrize("panel,scene", [
    (20000, "normal"),
    (20001, "draw_result"),
    (100000, "draw_result"),
])
def test_popup_panel_thresholds(panel, scene):
    res = classify_scene(_scene_feat(panel_count=panel))
    assert res["scene"] == scene
    assert res["operable"] is (scene == "normal")


def test_challenge_prompt_requires_buttons_and_table_context():
    ctx = dict(panel_count=100001, challenge_buttons_ok=True)
    res = classify_scene(_scene_feat(**ctx))
    assert res["scene"] == "challenge_prompt" and res["operable"] is False
    # Missing green buttons (settlement/lobby panel) must never be challenge.
    assert classify_scene(_scene_feat(panel_count=100001))["scene"] == "draw_result"
    assert classify_scene(_scene_feat(panel_count=100001, challenge_buttons_ok=True,
                                      ring_strip_count=0))["scene"] != "challenge_prompt"
    assert classify_scene(_scene_feat(panel_count=100001, challenge_buttons_ok=True,
                                      hand_white=0))["scene"] != "challenge_prompt"


def test_popup_beats_animation_and_ring():
    res = classify_scene(_scene_feat(panel_count=30000, hand_white=0))
    assert res["scene"] == "draw_result" and res["operable"] is False


@pytest.mark.parametrize("timer,scene", [(499, "round_end"), (500, "normal")])
def test_round_end_timer_threshold(timer, scene):
    res = classify_scene(_scene_feat(timer_bright=timer))
    assert res["scene"] == scene
    assert res["flags"]["round_end"] is (timer < 500)
    if timer < 500:
        assert res["operable"] is False


def test_round_end_has_highest_scene_priority():
    res = classify_scene(_scene_feat(timer_bright=0, panel_count=200000, hand_white=0))
    assert res["scene"] == "round_end" and res["operable"] is False


def test_other_multi_card_scene_requires_no_ring_and_wide_white():
    base = dict(ring_strip_count=0, center_white=27001, wide_white=40001)
    res = classify_scene(_scene_feat(**base))
    assert res["scene"] == "other" and res["operable"] is False
    # Boundary: both must be strictly greater.
    assert classify_scene(_scene_feat(ring_strip_count=0, center_white=27000,
                                      wide_white=40001))["scene"] == "normal"
    assert classify_scene(_scene_feat(ring_strip_count=0, center_white=27001,
                                      wide_white=40000))["scene"] == "normal"
    # Self ring suppresses the "other player's turn" classification.
    res_ring = classify_scene(_scene_feat(**{**base, "ring_strip_count": 200}))
    assert res_ring["scene"] == "normal" and res_ring["operable"] is True


def test_color_select_wheel_heuristic_and_guards():
    wheel = {"R": 6001, "Y": 6001, "G": 6001, "B": 6001}
    shape = {"wheel_red_shape_ok": True}
    res = classify_scene(_scene_feat(wheel_color_pixels=wheel, ring_strip_count=0, **shape))
    assert res["scene"] == "color_select" and res["operable"] is True
    # Boundary: each >= 6000 and the flat-fan silhouette must be present.
    low = dict(wheel, R=6000)
    assert classify_scene(_scene_feat(wheel_color_pixels=low, ring_strip_count=0, **shape))["scene"] == "color_select"
    assert classify_scene(_scene_feat(wheel_color_pixels=dict(wheel, R=5999), ring_strip_count=0, **shape))["scene"] == "normal"
    assert classify_scene(_scene_feat(wheel_color_pixels=wheel, ring_strip_count=0))["scene"] == "normal"
    # Guard 1: popup present disqualifies colour select.
    res_popup = classify_scene(_scene_feat(wheel_color_pixels=wheel, panel_count=30000, **shape))
    assert res_popup["scene"] == "draw_result"
    # Guard 2: cube-like silhouette (shape_ok False) is never color_select.
    res_cube = classify_scene(_scene_feat(wheel_color_pixels=wheel, ring_strip_count=0,
                                          center_white=999))
    assert res_cube["scene"] == "animation"


def test_analyze_rgb_shape_guard_and_output_schema():
    with pytest.raises(ValueError):
        analyze_rgb(np.zeros((10, 10, 3), dtype=np.uint8))
    # A solid grey synthetic canvas must not crash and must expose stable keys.
    rgb = np.full((CANVAS_H, CANVAS_W, 3), 128, dtype=np.uint8)
    res = analyze_rgb(rgb)
    for key in ("effective_color", "effective_color_scores", "scene",
                "gate_operable", "flags", "features", "rois"):
        assert key in res
    assert res["effective_color"] in ("R", "Y", "G", "B")
    assert {"top_card", "hand"} <= set(res["rois"])


# ---------------------------------------------------------------------------
# Full 43-image integration baseline (same dataset as strict metrics)
# ---------------------------------------------------------------------------

def _annotations():
    return [json.loads(l) for l in ANN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_dataset_baseline_color_gate_and_scene_confusion():
    if not ANN_PATH.exists():
        pytest.skip("annotations missing")
    recs = _annotations()
    assert len(recs) == 43
    color_scored = color_ok = gate_ok = scene_ok = 0
    scene_diffs = []
    for rec in recs:
        res = analyze_path(ROOT / rec["image_path"])
        assert res["compute_ms"] >= 0 and res["decode_ms"] >= 0
        gt_color = rec.get("effective_color")
        if gt_color in ("R", "B", "G", "Y"):
            color_scored += 1
            color_ok += int(res["effective_color"] == gt_color)
        expected_gate = rec.get("gt_action_kind") in ("P", "UP", "PC", "UPC", "C", "D")
        gate_ok += int(res["gate_operable"] == expected_gate)
        if res["scene"] == rec["scene"]:
            scene_ok += 1
        else:
            scene_diffs.append((rec["image_id"], rec["scene"], res["scene"]))

    # Effective colour: 41 scored samples (2 round_end unknown), all correct.
    assert (color_ok, color_scored) == (41, 41)
    # Binary operable gate agrees on all 43 frames (9 actionable + 34 N).
    assert gate_ok == 43
    # Strict annotated scene exact is 34/43; the 9 residual confusions are
    # documented single-frame limitations (transition frames / semantic labels).
    assert scene_ok == 34
    assert set(scene_diffs) == {
        ("uno_duo_g02", "animation", "normal"),
        ("uno_duo_g03", "uno_two_cards", "normal"),
        ("uno_duo_g05", "uno_two_cards", "normal"),
        ("uno_duo_g15", "animation", "normal"),
        ("uno_duo_g18", "animation", "normal"),
        ("uno_duo_g19", "plus2_stack", "normal"),
        ("uno_duo_g26", "animation", "normal"),
        ("uno_duo_g32", "animation", "normal"),
        ("uno_duo_g39", "animation", "normal"),
    }


def test_gate_config_is_frozen_and_overridable():
    cfg = GateConfig()
    assert cfg.ring_strip_min_pixels == 200
    assert cfg.panel_draw_result_min == 20000
    # Custom config is honoured by classify_scene.
    strict = GateConfig(ring_strip_min_pixels=500)
    res = classify_scene(_scene_feat(ring_strip_count=200), strict)
    assert res["flags"]["ring_self"] is False and res["operable"] is False
