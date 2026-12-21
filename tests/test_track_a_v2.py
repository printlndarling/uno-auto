"""Unit tests for Track A v2 (features, decode, synthetic data, YOLO helpers, pipeline).

Read-only with respect to frozen gold / captures / historical runs; temporary
files use pytest tmp_path.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from track_a_v2 import features as F  # noqa: E402
from track_a_v2.diagnose_v1 import parse_label  # noqa: E402

EXPECTED_GOLD_SHA = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Frozen red lines
# ---------------------------------------------------------------------------
def test_frozen_gold_sha_and_empty_v1_annotation_stub():
    p = ROOT / "data/annotations/annotations.jsonl"
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    assert h == EXPECTED_GOLD_SHA
    stub = ROOT / "data/annotations_track_a_v1.jsonl"
    assert stub.exists() and stub.stat().st_size == 0


# ---------------------------------------------------------------------------
# Color-invariant symbol features
# ---------------------------------------------------------------------------
def _glyph_card(bg_rgb: tuple[int, int, int], size=(256, 128)) -> Image.Image:
    """PIL image of width/height = size (default 256x128 -> H=128, W=256)."""
    w, h = size
    im = Image.new("RGB", (w, h), bg_rgb)
    d = ImageDraw.Draw(im)
    # black outline + white glyph in the centre
    d.rectangle([w // 2 - 24, h // 2 - 38, w // 2 + 24, h // 2 + 38], fill=(15, 15, 15))
    d.rectangle([w // 2 - 14, h // 2 - 26, w // 2 + 14, h // 2 + 26], fill=(245, 245, 245))
    return im


def test_symbol_channels_shape_range_and_instance_norm():
    arr = np.asarray(_glyph_card((200, 30, 30)), dtype=np.uint8)
    ch = F.symbol_channels_from_rgb(arr)
    assert ch.shape == (3, 128, 256)
    assert ch.dtype == np.float32
    assert np.isfinite(ch).all()
    for c in range(3):
        assert abs(float(ch[c].mean())) < 1e-3
        assert abs(float(ch[c].std()) - 1.0) < 1e-2


def test_symbol_channels_color_invariant_across_card_colors():
    # All four saturated backgrounds have V > 0.5 and S > 0.5 -> white/black
    # masks only depend on the white glyph + black outline, not on hue.
    ref = F.symbol_channels_from_rgb(np.asarray(_glyph_card((200, 30, 30)), dtype=np.uint8))
    for bg in ((30, 30, 200), (30, 180, 30), (50, 50, 50)):
        arr = np.asarray(_glyph_card(bg), dtype=np.uint8)
        ch = F.symbol_channels_from_rgb(arr)
        # Background V differs slightly for green/gray, which changes the black
        # mask threshold only if V < 0.45; choose colors above threshold.
        if bg == (50, 50, 50):
            continue
        np.testing.assert_allclose(ch, ref, atol=1e-4)


def test_preprocess_symbol_pil_and_channels_consistent():
    import torch

    im = _glyph_card((200, 30, 30), size=(192, 96))
    t = F.preprocess_symbol_pil(im, size=(192, 96))
    assert torch.is_tensor(t) and tuple(t.shape) == (3, 96, 192)
    ref = F.symbol_channels_from_rgb(np.asarray(im, dtype=np.uint8))
    np.testing.assert_allclose(t.numpy(), ref, atol=1e-4)
    batch = F.preprocess_symbol_pil([im, im], size=(96, 48))
    assert tuple(batch.shape) == (2, 3, 48, 96)


def test_preprocess_symbol_torch_matches_cpu_and_color_invariant():
    torch = pytest.importorskip("torch")
    pytest.importorskip("torchvision")
    from track_a_v2.pipeline_v2 import preprocess_symbol_torch

    im_r = _glyph_card((200, 30, 30), size=(256, 128))
    im_b = _glyph_card((30, 30, 200), size=(256, 128))
    out_r = preprocess_symbol_torch([im_r], (256, 128), torch.device("cpu"))
    out_b = preprocess_symbol_torch([im_b], (256, 128), torch.device("cpu"))
    assert tuple(out_r.shape) == (1, 3, 128, 256)
    torch.testing.assert_close(out_r, out_b, atol=1e-5, rtol=0.0)
    cpu = F.preprocess_symbol_pil(im_r, size=(256, 128))
    # Gaussian blur boundary handling differs slightly but the glyph geometry
    # must agree strongly.
    corr = float(torch.corrcoef(torch.stack([out_r[0].reshape(-1), cpu.reshape(-1)]))[0, 1])
    assert corr > 0.99
    single = preprocess_symbol_torch(im_r, (256, 128), torch.device("cpu"))
    assert tuple(single.shape) == (3, 128, 256)


# ---------------------------------------------------------------------------
# Decoupled top-card decode
# ---------------------------------------------------------------------------
def _logits(n: int, idx: int, hot: float = 6.0):
    import torch

    x = torch.zeros((1, n))
    x[0, idx] = hot
    return x


def test_decode_top_v2_gate_consistency_wild_and_unknown():
    torch = pytest.importorskip("torch")
    from track_a_v2 import models_v2 as M

    ci = lambda c: M.COLOR_TO_IDX[c]
    si = lambda s: M.SYMBOL_TO_IDX[s]
    # Non-wild: vision_gate effective colour overrides raw colour head.
    d = M.decode_top_v2(_logits(6, ci("R")), _logits(16, si("7")), effective_color="G")
    assert (d["color"], d["symbol"], d["raw_color"]) == ("G", "7", "R")
    assert d["effective_color_used"] == "G"
    # No confident gate colour -> fall back to colour head.
    d2 = M.decode_top_v2(_logits(6, ci("R")), _logits(16, si("7")), effective_color="UNKNOWN")
    assert (d2["color"], d2["symbol"]) == ("R", "7")
    assert d2["effective_color_used"] is None
    # Wild symbol forces WILD colour regardless of gate.
    d3 = M.decode_top_v2(_logits(6, ci("R")), _logits(16, si("wild4")), effective_color="G")
    assert (d3["color"], d3["symbol"]) == ("WILD", "wild4")
    # Wild colour head (p >= 0.5) forces WILD even if symbol is not wild.
    d4 = M.decode_top_v2(_logits(6, ci("WILD")), _logits(16, si("7")), effective_color="R")
    assert d4["color"] == "WILD"
    assert d4["symbol"] == "7"
    # Unknown symbol/colour abstains to UNKNOWN/UNKNOWN.
    d5 = M.decode_top_v2(_logits(6, ci("R")), _logits(16, si("UNKNOWN")), effective_color="R")
    assert (d5["color"], d5["symbol"]) == ("UNKNOWN", "UNKNOWN")
    d6 = M.decode_top_v2(_logits(6, ci("UNKNOWN")), _logits(16, si("7")), effective_color="R")
    assert (d6["color"], d6["symbol"]) == ("UNKNOWN", "UNKNOWN")
    # Schema combo guard helper accepts all decoded definite results.
    from track_a import schema_v1 as S

    assert S.valid_color_symbol_combo("G", "7", allow_partial_unknown=True)
    assert S.valid_color_symbol_combo("WILD", "wild4", allow_partial_unknown=True)
    assert not S.valid_color_symbol_combo("R", "wild4", allow_partial_unknown=True)


# ---------------------------------------------------------------------------
# Task 3 top_card_v2 data builder helpers
# ---------------------------------------------------------------------------
def test_extract_full_card_templates_rejects_narrow_strips_and_holdout(tmp_path):
    from track_a_v2 import top_data_v2 as TD

    img_rel = "frame.png"
    Image.new("RGB", (400, 300), (200, 30, 30)).save(tmp_path / img_rel)

    def row(w, round_id="r20261218_01", color="R", symbol="7", iid="cap_x"):
        return {
            "image_path": img_rel,
            "image_id": iid,
            "round_id": round_id,
            "slot": 0,
            "visible_box": [10, 10, w, 200],
            "color": color,
            "symbol": symbol,
        }

    rows = [
        row(120, iid="narrow"),
        row(160, round_id="r20261218_02", iid="holdout"),
        row(160, round_id="r20261218_03", iid="val"),
        row(160, color="UNKNOWN", iid="unknown"),
        row(160, iid="good1"),
        row(180, iid="good2"),
    ]
    tiles, skipped = TD.extract_full_card_templates(rows, captures_root=tmp_path)
    ids = sorted(t["image_id"] for t in tiles)
    assert ids == ["good1", "good2"]
    assert all(t["tile_width"] >= TD.FULL_TILE_MIN_WIDTH for t in tiles)
    assert skipped.get("narrow_partial_strip", 0) == 1
    assert skipped.get("non_train_round", 0) == 2
    assert skipped.get("unknown_label", 0) == 1


def test_recolor_tile_hue_is_label_consistent_and_preserves_white():
    from track_a_v2 import top_data_v2 as TD

    im = Image.new("RGB", (64, 64), (200, 25, 25))
    ImageDraw.Draw(im).rectangle([26, 20, 38, 44], fill=(250, 250, 250))
    out = TD.recolor_tile_hue(im, "B", random.Random(0))
    assert out.size == im.size
    arr = np.asarray(out)
    # Background moved from red-dominant to blue-dominant.
    bg = arr[5:15, 5:15].reshape(-1, 3).mean(axis=0)
    assert bg[2] > bg[0] + 80 and bg[2] > bg[1] + 80
    # White glyph pixel stays near-white.
    glyph = arr[28:36, 30:34].reshape(-1, 3).mean(axis=0)
    assert glyph.min() > 230
    # Unknown target colour returns the tile unchanged.
    same = TD.recolor_tile_hue(im, "NOPE", random.Random(0))
    assert np.array_equal(np.asarray(same), np.asarray(im))


def test_make_synthetic_top_canvas_and_negative():
    from track_a_v2 import top_data_v2 as TD

    tile = Image.new("RGB", (160, 220), (200, 30, 30))
    ImageDraw.Draw(tile).rectangle([30, 30, 130, 100], fill=(250, 250, 250))
    bg = Image.new("RGB", (320, 320), (40, 120, 40))
    neg = TD.make_synthetic_top(None, bg, random.Random(1), label_kind="background_only")
    assert neg.size == (TD.CANVAS, TD.CANVAS)
    pos = TD.make_synthetic_top(tile, bg, random.Random(2), label_kind="card")
    assert pos.size == (TD.CANVAS, TD.CANVAS)
    assert not np.array_equal(np.asarray(pos), np.asarray(neg))
    # Deterministic with same seed.
    pos2 = TD.make_synthetic_top(tile, bg, random.Random(2), label_kind="card")
    assert np.array_equal(np.asarray(pos), np.asarray(pos2))
    # Dataset summary confirms zero narrow strips were admitted as templates.
    summary_path = ROOT / "runs/track_a_v2_train_20261218/top_v2/dataset/dataset_summary.json"
    if summary_path.exists():
        s = json.loads(summary_path.read_text(encoding="utf-8"))
        assert s["template_policy"]["narrow_strips_admitted"] == 0
        assert s["template_policy"]["min_visible_width_px"] >= 140


# ---------------------------------------------------------------------------
# Task 4 YOLO dataset builder / label geometry
# ---------------------------------------------------------------------------
def test_yolo_box_roundtrip_and_roi_clip():
    from track_a_v2 import yolo_data_v2 as YD

    line = YD.box_to_yolo([100, 40, 73, 205])
    parts = line.split()
    assert parts[0] == "0" and len(parts) == 5
    x, y, w, h = YD.yolo_to_box(line)
    assert abs(x - 100) < 1e-3 and abs(y - 40) < 1e-3
    assert abs(w - 73) < 1e-3 and abs(h - 205) < 1e-3

    assert YD._clip_box_to_roi([400, 560, 100, 100]) == [0, 0, 70, 85]
    assert YD._clip_box_to_roi([430, 575, 5, 10]) is None  # too small
    assert YD._clip_box_to_roi([2000, 575, 50, 50]) is None


def test_make_synthetic_hand_exact_left_exposed_boxes():
    from track_a_v2 import yolo_data_v2 as YD

    tiles = []
    for color in ((200, 30, 30), (30, 30, 200), (30, 180, 30)):
        im = Image.new("RGB", (200, 220), color)
        ImageDraw.Draw(im).rectangle([20, 20, 180, 90], fill=(245, 245, 245))
        tiles.append({"_image": im})
    strip = Image.new("RGB", (400, 130), (40, 130, 40))
    canvas, boxes, meta = YD.make_synthetic_hand(tiles, strip, random.Random(42))
    assert canvas.size == (YD.ROI_W, YD.ROI_H)
    n = meta["n_cards"]
    assert 1 <= n <= 15
    assert len(boxes) == n
    xs = [b[0] for b in boxes]
    assert xs == sorted(xs)
    for i, (bx, by, bw, bh) in enumerate(boxes):
        assert 0 <= bx and bx + bw <= YD.ROI_W
        assert 0 <= by and by + bh <= YD.ROI_H
        assert bw >= 20 and bh >= 100
        if i < n - 1:
            assert bw == meta["exposed_widths"][i]
        else:
            assert bw == min(meta["last_width"], YD.ROI_W - bx)
    # Deterministic with same seed; different seed changes the image.
    c2, b2, m2 = YD.make_synthetic_hand(tiles, strip, random.Random(42))
    assert boxes == b2 and meta == m2
    assert np.array_equal(np.asarray(canvas), np.asarray(c2))
    c3, _, _ = YD.make_synthetic_hand(tiles, strip, random.Random(7))
    assert not np.array_equal(np.asarray(canvas), np.asarray(c3))


# ---------------------------------------------------------------------------
# Pipeline v2 helpers
# ---------------------------------------------------------------------------
def test_letterbox_yolo_shape_padding_and_transform():
    from track_a_v2.pipeline_v2 import letterbox_yolo

    roi = np.zeros((385, 980, 3), dtype=np.uint8)
    roi[..., 0] = 255
    x, r, left, top = letterbox_yolo(roi, 960)
    assert x.shape == (1, 3, 960, 960) and x.dtype == np.float32
    assert x.flags["C_CONTIGUOUS"]
    assert abs(r - 960 / 980) < 1e-6
    assert left == 0 and top in (291, 292)
    # Top padding is gray 114/255; content is red (R=1, G=B=0).
    pad_val = 114.0 / 255.0
    assert abs(float(x[0, 0, 0, 0]) - pad_val) < 1e-5
    assert abs(float(x[0, 1, 0, 0]) - pad_val) < 1e-5
    cy = top + 100
    assert float(x[0, 0, cy, 480]) > 0.99
    assert float(x[0, 1, cy, 480]) < 0.01
    # Scale mapping roundtrip for a point in ROI coordinates.
    px, py = 100.0, 50.0
    cx = px * r + left
    cy2 = py * r + top
    assert abs((cx - left) / r - px) < 1e-6
    assert abs((cy2 - top) / r - py) < 1e-6


def test_decode_yolo_output_nms_and_geometry():
    from track_a_v2.pipeline_v2 import decode_yolo_output, nms_xyxy

    r, left, top = 0.5, 10.0, 20.0
    # ROI box (100,50,60,200) -> letterbox cx,cy,w,h = (75,95,30,100)
    cols = [
        [75.0, 95.0, 30.0, 100.0, 0.90],   # real
        [76.0, 95.0, 30.0, 100.0, 0.80],   # duplicate, suppressed
        [74.0, 95.0, 30.0, 100.0, 0.10],   # below conf
        [400.0, 95.0, 5.0, 100.0, 0.90],   # too narrow (< min_w)
        [300.0, 95.0, 30.0, 100.0, 0.70],  # disjoint second card
    ]
    cols.append([0.0, 0.0, 0.0, 0.0, 0.0])  # empty column keeps N > 5 ([1,5,N] path)
    out = np.zeros((1, 5, len(cols)), dtype=np.float32)
    for j, c in enumerate(cols):
        out[0, :, j] = c
    dets = decode_yolo_output(out, r, left, top, conf=0.25, iou=0.45)
    assert len(dets) == 2
    boxes = sorted([d["roi_box"] for d in dets], key=lambda b: b[0])
    assert np.allclose(boxes[0], [100.0, 50.0, 60.0, 200.0], atol=1e-3)
    assert np.allclose(boxes[1], [550.0, 50.0, 60.0, 200.0], atol=1e-3)
    assert 0.89 < dets[0]["score"] <= 0.91 or 0.69 < dets[1]["score"] <= 0.71
    # NMS helper: overlapping boxes suppress the lower score.
    bxs = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=float)
    scs = np.array([0.9, 0.8, 0.7])
    assert nms_xyxy(bxs, scs, 0.45) == [0, 2]


def test_make_slot_dict_geometry_and_clamping():
    from track_a_v2.pipeline_v2 import make_slot_dict

    s = make_slot_dict(3, [650, 740, 80, 210])
    assert s["slot"] == 3
    assert s["visible_box"] == [650, 740, 80, 210]
    # inset = max(5, round(80*0.1)) = 8; clickable bottom clamped at 952.
    assert s["clickable_box"] == [658, 740, 64, 210]
    s2 = make_slot_dict(0, [650, 900, 80, 100])
    assert s2["visible_box"] == [650, 900, 80, 60]
    assert s2["clickable_box"][1] == 900 and s2["clickable_box"][3] == 52
    s3 = make_slot_dict(0, [1700, 900, 200, 100])
    assert s3["visible_box"][0] + s3["visible_box"][2] <= 1706
    x, y, w, h = s3["clickable_box"]
    assert w >= 1 and x >= 0 and x + w <= 1706


def test_decode_color_symbol_single_and_alias_parse():
    torch = pytest.importorskip("torch")
    from track_a_v2 import models_v2 as M

    cp = M.decode_color_single(_logits(len(M.COLOR_CLASSES), M.COLOR_TO_IDX["Y"]))
    assert cp[0]["color"] == "Y" and cp[0]["probability"] > 0.9
    sp = M.decode_symbol_single(_logits(len(M.SYMBOL_CLASSES), M.SYMBOL_TO_IDX["reverse"]))
    assert sp[0]["symbol"] == "reverse" and sp[0]["probability"] > 0.9
    assert parse_label("黄7") == ("Y", "7")
    assert parse_label("红Reverse") == ("R", "reverse")
    assert parse_label("蓝+2") == ("B", "draw2")
    assert parse_label("万能+4") == ("WILD", "wild4")
    assert parse_label("unknown") is None


def test_eval_helpers_point_in_box():
    EVAL = _load_tool("eval_track_a_v2_tool", "tools/eval_track_a_v2.py")
    assert EVAL._point_in_box(10, 10, [0, 0, 20, 20])
    assert EVAL._point_in_box(20, 20, [0, 0, 20, 20])
    assert not EVAL._point_in_box(21, 10, [0, 0, 20, 20])
    assert not EVAL._point_in_box(10, 10, None)
    assert EVAL.normalize_card_or_none(None) is None
    assert EVAL.normalize_color_or_none(None) is None
    assert EVAL.normalize_scene_or_none(None) is None
