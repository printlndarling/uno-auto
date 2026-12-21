"""Unit tests for Track A v1 (crops, dataset audit, models, pipeline, eval helpers).

All tests are read-only with respect to frozen gold annotations, raw captures
and historical runs. Temporary outputs go under pytest's tmp_path.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import dataset_builder as DB  # noqa: E402
from legacy.track_a import schema_v1 as S  # noqa: E402
from legacy.track_a.crops import (  # noqa: E402
    HAND_CROP_MIN_WIDTH,
    HAND_CROP_WIDTH_RATIO,
    TOP_CROP_BOX,
    hand_slot_crop_box,
    top_card_crop_box,
)


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


EVAL_TOOL = _load_tool("eval_track_a_v1_tool", "tools/eval_track_a_v1.py")


# ---------------------------------------------------------------------------
# Crop geometry
# ---------------------------------------------------------------------------
def test_crop_geometry_standardises_overlapped_and_full_cards():
    assert TOP_CROP_BOX == (710, 290, 360, 360)
    assert top_card_crop_box() == [710, 290, 360, 360]
    # Full last card (~205 px) is cropped to the same left-anchored band as strips.
    full = hand_slot_crop_box([900, 730, 205, 300])
    assert full == [900, 730, round(300 * HAND_CROP_WIDTH_RATIO), 300]
    assert full[2] < 205
    # Overlapped narrow strip narrower than target is used as-is.
    strip = hand_slot_crop_box([738, 743, 79, 209])
    assert strip == [738, 743, 79, 209]
    # Very narrow boxes clamp to their own width, never exceed the source card.
    narrow = hand_slot_crop_box([100, 200, 20, 300])
    assert narrow == [100, 200, 20, 300]
    assert HAND_CROP_MIN_WIDTH == 48


# ---------------------------------------------------------------------------
# Dataset builder: split / audit / filters (no writes)
# ---------------------------------------------------------------------------
def test_split_policy_and_gold_audit():
    assert DB.split_for_round("r20261218_01") == "train"
    assert DB.split_for_round("r20261218_04") == "train"
    assert DB.split_for_round("r20261218_05") == "train"
    assert DB.split_for_round("r20261218_03") == "val"
    assert DB.split_for_round("r20261218_02") == "holdout"
    assert DB.split_for_round("r20261218_99") is None
    assert DB.audit_gold() == DB.EXPECTED_GOLD_SHA256
    assert DB.EXPECTED_GOLD_SHA256 == "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"


def test_aligned_hand_filter_rejects_conflicts():
    ok_rec = {
        "draft_meta": {
            "fusion": {
                "hand_aligned": True,
                "hand_mismatch": None,
                "cv_slots_count": 2,
                "ds_hand_cards_count": 2,
            }
        },
        "hand_slots": [{"slot": 0}, {"slot": 1}],
        "notes": "",
    }
    assert DB._aligned_hand_info(ok_rec) == (True, "ok")

    rec = json.loads(json.dumps(ok_rec))
    rec["notes"] = "hand_count_conflict"
    ok, reason = DB._aligned_hand_info(rec)
    assert not ok and reason == "hand_count_conflict_note"

    rec = json.loads(json.dumps(ok_rec))
    rec["draft_meta"]["fusion"]["hand_aligned"] = False
    ok, reason = DB._aligned_hand_info(rec)
    assert not ok and reason == "not_aligned"

    rec = json.loads(json.dumps(ok_rec))
    rec["draft_meta"]["fusion"]["ds_hand_cards_count"] = 3
    ok, reason = DB._aligned_hand_info(rec)
    assert not ok and reason.startswith("count_mismatch")


def test_slot_geometry_and_top_consistency_filters():
    good = {"visible_box": [500, 600, 80, 200], "clickable_box": [510, 610, 60, 180], "visible_width_px": 80}
    assert DB._slot_geometry_ok(good) == (True, "ok")

    narrow = dict(good, visible_box=[500, 600, 20, 200], visible_width_px=20)
    assert DB._slot_geometry_ok(narrow)[0] is False
    short = dict(good, visible_box=[500, 600, 80, 50], visible_width_px=80)
    assert DB._slot_geometry_ok(short)[0] is False
    outside = dict(good, visible_box=[1700, 600, 80, 200], visible_width_px=80)
    assert DB._slot_geometry_ok(outside) == (False, "box_outside_canvas")
    mismatch = dict(good, visible_width_px=50)
    assert DB._slot_geometry_ok(mismatch) == (False, "visible_width_mismatch")

    rec = {"draft_meta": {"fusion": {"vision_gate_effective_color": "G"}}}
    assert DB._top_consistency(rec, "G", "9") == (True, "color_matches_gate")
    assert DB._top_consistency(rec, "R", "9")[0] is False
    assert DB._top_consistency(rec, "WILD", "wild4") == (True, "wild")
    assert DB._top_consistency(rec, "R", "wild4")[0] is False  # invalid combo


def test_synthetic_top_outputs_canvas_without_touching_frozen_files():
    tile = Image.new("RGB", (120, 220), (200, 40, 40))
    bg = Image.new("RGB", (240, 260), (40, 150, 60))
    import random

    out = DB._make_synthetic_top(tile, bg, random.Random(7), label_kind="card", distractors=[tile])
    assert out.size == (DB.SYNTH_CANVAS, DB.SYNTH_CANVAS)
    assert out.mode == "RGB"
    bg_only = DB._make_synthetic_top(tile, bg, random.Random(7), label_kind="background_only")
    assert bg_only.size == (DB.SYNTH_CANVAS, DB.SYNTH_CANVAS)


def test_built_dataset_manifests_have_strict_round_split_and_no_gold_leakage():
    ds_dir = ROOT / "runs/track_a_v1_train_20261218/dataset"
    if not (ds_dir / "dataset_summary.json").exists():
        pytest.skip("built dataset artifacts not present in this checkout")

    def load(name: str) -> list[dict]:
        p = ds_dir / name
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]

    hand_train = load("hand_train.jsonl")
    hand_val = load("hand_val.jsonl")
    top_train_real = load("top_train_real.jsonl")
    top_val_real = load("top_val_real.jsonl")
    top_train_synth = load("top_train_synth.jsonl")
    top_val_synth = load("top_val_synth.jsonl")
    assert len(hand_train) == 860 and len(hand_val) == 386
    assert len(top_train_real) == 253 and len(top_val_real) == 83
    assert len(top_train_synth) == 2600 and len(top_val_synth) == 326

    gold_ids = {f"uno_duo_g{i:02d}" for i in range(1, 44)}
    for rows, rounds in (
        (hand_train, set(DB.TRAIN_ROUNDS)),
        (top_train_real, set(DB.TRAIN_ROUNDS)),
    ):
        assert rows
        assert all(r["round_id"] in rounds for r in rows)
        assert all(r["round_id"] != "r20261218_02" for r in rows)
        assert all("screenshots/game" not in str(r.get("image_path", "")) for r in rows)
        assert all(str(r.get("image_id", "")) not in gold_ids for r in rows)
    for rows, expected_round in (
        (top_train_synth, "synthetic_train"),
        (hand_val, "r20261218_03"),
        (top_val_real, "r20261218_03"),
        (top_val_synth, "synthetic_val"),
    ):
        assert rows
        assert all(r["round_id"] == expected_round for r in rows)
        assert all("screenshots/game" not in str(r.get("image_path", "")) for r in rows)
        assert all(str(r.get("image_id", "")) not in gold_ids for r in rows)

    summary = json.loads((ds_dir / "dataset_summary.json").read_text(encoding="utf-8"))
    assert summary["gold_audit"]["unchanged"] is True
    assert summary["split_policy"]["gold_43_used_for_train_or_val"] is False
    assert summary["schema_version"] == "track_a_v1"
    # No real top-card silver row may come from CHECK_6_9-flagged labels.
    for r in top_train_real + top_val_real:
        assert "CHECK_6_9" not in json.dumps(r, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Model helpers (require torch; skipped in bare stdlib pytest env)
# ---------------------------------------------------------------------------
def test_model_classes_aliases_and_decode():
    torch = pytest.importorskip("torch")
    from legacy.track_a import models as M

    assert M.COLOR_CLASSES == tuple(S.COLOR_VALUES)
    assert M.SYMBOL_CLASSES == tuple(S.SYMBOL_VALUES)
    assert M.canonical_symbol("plus2") == "draw2"
    assert M.canonical_symbol("plus4") == "wild4"
    assert M.canonical_symbol("9") == "9"
    expected_combos = len(S.STANDARD_COLORS) * len(S.STANDARD_SYMBOLS) + len(S.WILD_SYMBOLS)
    assert expected_combos == 54
    assert len(M.DEFINITE_COMBOS) == expected_combos
    assert len(set(M.DEFINITE_COMBOS)) == expected_combos
    assert all(S.valid_color_symbol_combo(c, s, allow_partial_unknown=True) for c, s in M.DEFINITE_COMBOS)

    c = torch.full((1, len(M.COLOR_CLASSES)), -20.0)
    s = torch.full((1, len(M.SYMBOL_CLASSES)), -20.0)
    c[0, M.COLOR_TO_IDX["R"]] = 10.0
    s[0, M.SYMBOL_TO_IDX["9"]] = 10.0
    dec = M.decode_top_logits(c, s, unknown_threshold=0.5)[0]
    assert (dec["color"], dec["symbol"]) == ("R", "9")
    assert dec["unknown_conf"] < 0.05 and dec["confidence"] > 0.9

    # Invalid raw combo (WILD + 9) has zero valid combo mass -> degrades to UNKNOWN.
    c2 = torch.full((1, len(M.COLOR_CLASSES)), -20.0)
    s2 = torch.full((1, len(M.SYMBOL_CLASSES)), -20.0)
    c2[0, M.COLOR_TO_IDX["WILD"]] = 10.0
    s2[0, M.SYMBOL_TO_IDX["9"]] = 10.0
    dec2 = M.decode_top_logits(c2, s2, unknown_threshold=0.5)[0]
    assert (dec2["color"], dec2["symbol"]) == ("UNKNOWN", "UNKNOWN")
    assert dec2["unknown_conf"] > 0.9

    hc = torch.full((3, len(M.COLOR_CLASSES)), -20.0)
    hs = torch.full((3, len(M.SYMBOL_CLASSES)), -20.0)
    hc[0, M.COLOR_TO_IDX["G"]] = 9.0
    hs[0, M.SYMBOL_TO_IDX["7"]] = 8.0
    hc[1, M.COLOR_TO_IDX["UNKNOWN"]] = 9.0
    hs[1, M.SYMBOL_TO_IDX["skip"]] = 8.0
    hc[2, M.COLOR_TO_IDX["B"]] = 9.0
    hs[2, M.SYMBOL_TO_IDX["draw2"]] = 8.0
    hpreds = M.decode_hand_logits(hc, hs)
    assert len(hpreds) == 3
    assert (hpreds[0]["color"], hpreds[0]["symbol"]) == ("G", "7")
    assert hpreds[0]["confidence"] > 0.9
    assert hpreds[1]["color"] == "UNKNOWN" and hpreds[1]["confidence"] == 0.0
    assert (hpreds[2]["color"], hpreds[2]["symbol"]) == ("B", "draw2")


def test_model_forward_signature_and_param_budget():
    torch = pytest.importorskip("torch")
    from legacy.track_a import models as M

    model = M.DualHeadNet(pretrained=False)
    model.eval()
    n_params = sum(p.numel() for p in model.parameters())
    assert 1_500_000 < n_params < 3_000_000
    x = torch.randn(2, 3, M.HAND_INPUT_H, M.HAND_INPUT_W)
    with torch.inference_mode():
        c_logits, s_logits = model(x)
    assert c_logits.shape == (2, len(M.COLOR_CLASSES))
    assert s_logits.shape == (2, len(M.SYMBOL_CLASSES))
    assert torch.isfinite(c_logits).all() and torch.isfinite(s_logits).all()


def test_pipeline_end_to_end_smoke_on_frozen_screenshot_cpu():
    pytest.importorskip("torch")
    from legacy.track_a.pipeline import TrackAPredictor

    hand_ckpt = ROOT / "runs/track_a_v1_train_20261218/checkpoints/hand_slot_cls_best.pt"
    top_ckpt = ROOT / "runs/track_a_v1_train_20261218/checkpoints/top_card_cls_best.pt"
    if not (hand_ckpt.exists() and top_ckpt.exists()):
        pytest.skip("trained checkpoints not present")
    img = ROOT / "data/screenshots/game/uno_duo_g28.png"
    if not img.exists():
        pytest.skip("frozen screenshot not present")

    predictor = TrackAPredictor(hand_ckpt, top_ckpt, device="cpu")
    res = predictor.predict_path(img, timings=True)
    assert res["scene"] == "normal"
    assert res["protocol_ok"] is True
    assert res["action_kind"] in {"P", "UP", "PC", "UPC", "C", "D", "N"}
    assert res["hand_count"] == len(res["hand_slots"]) == len(res["hand_cards"])
    assert res["decision"]["line"] == res["action_line"]
    assert res["top_card"]["color"] in S.COLOR_VALUES
    assert res["top_card"]["symbol"] in S.SYMBOL_VALUES
    tm = res["timings_ms"]
    for k in ("vision_gate", "hand_slot_cv", "top_card_cls", "hand_slot_cls_batch", "uno_engine",
              "compute_total", "decode", "total_with_decode"):
        assert k in tm and tm[k] >= 0.0
    assert tm["total_with_decode"] >= tm["compute_total"]


# ---------------------------------------------------------------------------
# Eval helper: strict denominators, typo exclusion, contact sheet rendering
# ---------------------------------------------------------------------------
def _mini_gt(iid: str, **overrides) -> dict:
    rec = {
        "image_id": iid,
        "image_path": f"data/screenshots/game/{iid}.png",
        "annotated_by": "human",
        "scene": "normal",
        "hand_count": 2,
        "hand_cards": ["红1", "黄9"],
        "hand_cards_complete": True,
        "top_card": "绿2",
        "effective_color": "G",
        "gt_action_kind": "P",
        "gt_color": None,
        "clickable_boxes": [{"label": "红1", "x": 700, "y": 600, "w": 80, "h": 200}],
        "notes": "",
    }
    rec.update(overrides)
    return rec


def _mini_pred(top: str = "绿2", scene: str = "normal", eff: str = "G", cards=None, kind: str = "P",
               x_crop: int | None = 710, y_crop: int | None = 700) -> dict:
    cards = ["红1", "黄9"] if cards is None else cards
    return {
        "scene": scene,
        "top_card_label": top,
        "top_card": {"color": "UNKNOWN", "symbol": "UNKNOWN", "confidence": 0.1, "unknown_conf": 0.9},
        "effective_color": eff,
        "hand_count": len(cards),
        "hand_cards": cards,
        "hand_slots": [],
        "action_kind": kind,
        "action_line": kind if kind == "N" else f"{kind} 500 800",
        "color": None,
        "x_crop": x_crop,
        "y_crop": y_crop,
        "protocol_ok": True,
        "parse_note": "",
    }


def test_score_gold_strict_denominators_and_typo_exclusion():
    gts = [
        _mini_gt("uno_duo_g07", top_card="红9", hand_count=2, hand_cards=["红1", "黄9"], scene="normal",
                 effective_color="R", gt_action_kind="P", clickable_boxes=[{"label": "红1", "x": 700, "y": 600, "w": 80, "h": 200}]),
        _mini_gt("uno_duo_g08", top_card="绿2", hand_count=2, hand_cards=["红1", "黄9"], scene="animation",
                 effective_color="G", gt_action_kind="N", clickable_boxes=[]),
        _mini_gt("uno_duo_g09", top_card="红9", hand_count=2, hand_cards=["红1", "黄9"], scene="normal",
                 effective_color="R", gt_action_kind="D", clickable_boxes=[]),
    ]
    preds = {
        "uno_duo_g07": _mini_pred(top="红8", eff="R", scene="normal", kind="N", x_crop=710, y_crop=700),
        "uno_duo_g08": _mini_pred(top="绿2", eff="G", scene="normal", kind="N", x_crop=None, y_crop=None),
        "uno_duo_g09": _mini_pred(top="红9", eff="R", scene="normal", kind="N", x_crop=None, y_crop=None),
    }
    sc = EVAL_TOOL.score_gold(gts, preds)
    assert sc["protocol_compliance"]["n"] == 3 and sc["protocol_compliance"]["correct"] == 3
    assert sc["top_card"]["n"] == 3
    assert sc["top_card"]["correct"] == 2  # g08 and g09 text match; g07 wrong
    assert sc["top_card"]["accuracy"] == round(2 / 3, 4)
    # g07/g09 are excluded from the typo-corrected subset.
    assert sc["top_card"]["excluding_g07_g09"]["n"] == 1
    assert sc["top_card"]["excluding_g07_g09"]["correct"] == 1
    assert sc["effective_color"]["n"] == 3 and sc["effective_color"]["correct"] == 3
    assert sc["ui_state"]["n"] == 3 and sc["ui_state"]["correct"] == 2
    assert sc["hand_count"]["n"] == 3 and sc["hand_count"]["correct"] == 3
    assert sc["key_hand_cards_exact"]["n"] == 3 and sc["key_hand_cards_exact"]["correct"] == 3
    # Action scored only for complete kinds (all 3 here), coord only where boxes nonempty (g07 only).
    assert sc["action_type"]["n"] == 3 and sc["action_type"]["correct"] == 1
    assert sc["coord_hit"]["n"] == 1 and sc["coord_hit"]["correct"] == 1
    assert [e["image_id"] for e in sc["errors"]["top_card"]] == ["uno_duo_g07"]
    assert {e["image_id"] for e in sc["errors"]["action"]} == {"uno_duo_g07", "uno_duo_g09"}
    # grouped hand buckets: all <= 6
    assert sc["key_hand_cards_exact"]["by_bucket_grouped"]["≤6"]["n"] == 3
    assert sc["key_hand_cards_exact"]["by_bucket_grouped"]["7+"]["n"] == 0


def test_contact_sheet_writer_creates_png(tmp_path: Path):
    img_path = tmp_path / "frame.png"
    Image.new("RGB", (1706, 960), (30, 120, 70)).save(img_path)
    out = tmp_path / "sheet.png"
    EVAL_TOOL.make_contact_sheet(
        [
            {
                "image_path": str(img_path),
                "overlays": [{"box": [710, 290, 360, 360], "color": (255, 0, 0)}],
                "caption": [("unit test caption", 13, (0, 0, 0))],
            }
        ],
        out,
        "test sheet",
        cols=2,
        cell_w=200,
    )
    assert out.exists() and out.stat().st_size > 0
    with Image.open(out) as im:
        assert im.width > 200 and im.height > 100
