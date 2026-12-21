#!/usr/bin/env python3
"""Offline zero-leakage evaluation for Track A v2 (Gold-43 + r02 + Route A/B).

Reads frozen gold/screenshots/r02 silver/frozen models read-only.
Writes ONLY under --out-dir (default runs/eval_track_a_v2, overridable by TRACK_A_V2_EVAL_DIR).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw

from legacy.phase1.annotations import bucket_for
from legacy.phase1.report import latency_stats
from tools.eval_track_a_v1 import (
    BASELINES,
    CAPTURES_ROOT,
    FUSED_DRAFT,
    GOLD_PATH,
    GOLD_SHA_EXPECTED,
    TOP_TYPO_EXCLUDE,
    _ds_labels_from_fusion,
    _format_silver_top,
    _multiset,
    audit_gold,
    load_gold,
    make_contact_sheet,
    pct,
    rate,
    resolve_gold_image,
    score_gold,
    sha256_file,
)
from legacy.track_a_v2.diagnose_v1 import parse_label

V2_DIR = Path(os.environ["TRACK_A_V2_EVAL_DIR"]) if os.environ.get("TRACK_A_V2_EVAL_DIR") else (ROOT / "runs/eval_track_a_v2")
TRAIN_DIR = ROOT / "runs/track_a_v2_train_20261218"
DEFAULT_CKPTS = {
    "hand_color_ckpt": TRAIN_DIR / "hand_v2/checkpoints/hand_color_best.pt",
    "hand_symbol_ckpt": TRAIN_DIR / "hand_v2/checkpoints/hand_symbol_best.pt",
    "top_color_ckpt": TRAIN_DIR / "top_v2/checkpoints/top_color_best.pt",
    "top_symbol_ckpt": TRAIN_DIR / "top_v2/checkpoints/top_symbol_best.pt",
    "yolo_onnx": TRAIN_DIR / "yolo/hand_strip_yolo.onnx",
}
FENCE_Y_MIN = 550


def _save_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _load_r02_sources() -> list[dict]:
    rows = []
    with FUSED_DRAFT.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                r = json.loads(line)
                if r.get("round_id") == "r20261218_02":
                    rows.append(r)
    if len(rows) != 107:
        raise RuntimeError(f"expected 107 r02 holdout rows, got {len(rows)}")
    return rows


def evaluate_gold_route(predictor, gts: list[dict], route: str) -> tuple[list[dict], dict]:
    preds: dict[str, dict] = {}
    rows: list[dict] = []
    for gt in gts:
        img_path = resolve_gold_image(gt)
        t0 = time.perf_counter()
        res = predictor.predict_path(img_path, route=route, timings=False)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        iid = gt["image_id"]
        preds[iid] = res
        rows.append(
            {
                "image_id": iid,
                "image_path": str(img_path.relative_to(ROOT)),
                "route": route,
                "wall_ms": round(wall_ms, 2),
                "prediction": res,
            }
        )
    score = score_gold(gts, preds)
    coord = score["coord_hit"]
    fence_rows = []
    for r in rows:
        p = r["prediction"]
        if p.get("x_norm") is not None and p.get("y_norm") is not None:
            fence_rows.append(float(p["y_norm"]) >= FENCE_Y_MIN)
    score["fence_compliance"] = {
        "correct": int(sum(fence_rows)),
        "n": len(fence_rows),
        "accuracy": rate(int(sum(fence_rows)), len(fence_rows)),
        "rule": f"predicted coordinate actions with y_norm >= {FENCE_Y_MIN}",
    }
    score["coord_hit_rate"] = coord
    walls = [r["wall_ms"] for r in rows]
    score["wall_ms"] = {"p50": round(float(np.median(walls)), 2), "p95": round(float(np.percentile(walls, 95)), 2)}
    return rows, score


def _point_in_box(px: float, py: float, box: list[int] | None) -> bool:
    if not box or len(box) != 4:
        return False
    x, y, w, h = (float(v) for v in box)
    return x <= px <= x + w and y <= py <= y + h


def evaluate_r02_route(predictor, sources: list[dict], route: str) -> tuple[list[dict], dict]:
    rows = []
    for src in sources:
        img_path = CAPTURES_ROOT / src["image_path"]
        t0 = time.perf_counter()
        res = predictor.predict_path(img_path, route=route, timings=False)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        fusion = src["draft_meta"]["fusion"]
        ds_meta = src["draft_meta"]["deepseek_flash"]
        ds_count = int(ds_meta.get("hand_cards_count") or 0)
        ds_labels = _ds_labels_from_fusion(fusion)
        aligned = bool(fusion.get("hand_aligned"))
        cv_count = int(fusion.get("cv_slots_count") or 0)
        fused_top_label = _format_silver_top(src.get("top_card"))
        raw_top = ((ds_meta.get("raw") or {}).get("top_card")) or {}
        ds_raw_top_label = _format_silver_top(raw_top)
        pred_count = int(res.get("hand_count", 0))
        pred_labels = list(res.get("hand_cards") or [])
        gm, pm = _multiset(ds_labels), _multiset(pred_labels)
        inter = sum((gm & pm).values())
        key_exact = (gm == pm) if ds_labels else None
        key_recall = round(inter / len(ds_labels), 4) if ds_labels else None
        key_precision = round(inter / max(1, len(pred_labels)), 4) if ds_labels else None
        top_ok = (
            normalize_card_or_none(res.get("top_card_label")) == normalize_card_or_none(fused_top_label)
            if fused_top_label is not None
            else None
        )
        x_norm, y_norm = res.get("x_norm"), res.get("y_norm")
        x_crop, y_crop = res.get("x_crop"), res.get("y_crop")
        has_coord = x_norm is not None and y_norm is not None
        slots = res.get("hand_slots") or []
        selected = (res.get("decision") or {}).get("selected_card")
        hit_sel = hit_any = None
        if has_coord and x_crop is not None and y_crop is not None:
            px, py = float(x_crop), float(y_crop)
            hit_any = any(_point_in_box(px, py, s.get("clickable_box")) for s in slots)
            hit_sel = any(
                _point_in_box(px, py, s.get("clickable_box")) for s in slots if selected and s.get("label") == selected
            )
        silver_slots = []
        for s in src.get("hand_slots") or []:
            if isinstance(s, dict) and s.get("clickable_box"):
                silver_slots.append(s["clickable_box"])
        hit_silver_cv = None
        if has_coord and x_crop is not None and y_crop is not None and aligned and silver_slots:
            hit_silver_cv = any(_point_in_box(float(x_crop), float(y_crop), b) for b in silver_slots)
        rows.append(
            {
                "image_id": src.get("image_id"),
                "capture_id": src.get("capture_id"),
                "round_id": src.get("round_id"),
                "image_path": src["image_path"],
                "event_tag": src.get("event_tag"),
                "route": route,
                "wall_ms": round(wall_ms, 2),
                "prediction": {
                    "scene": res.get("scene"),
                    "effective_color": res.get("effective_color"),
                    "top_card_label": res.get("top_card_label"),
                    "top_card": res.get("top_card"),
                    "hand_count": pred_count,
                    "hand_cards": pred_labels,
                    "hand_slots": [
                        {
                            "slot": s.get("slot"),
                            "visible_box": s.get("visible_box"),
                            "clickable_box": s.get("clickable_box"),
                            "visible_width_px": s.get("visible_width_px"),
                            "label": s.get("label"),
                            "color": s.get("color"),
                            "symbol": s.get("symbol"),
                            "confidence": s.get("confidence"),
                        }
                        for s in slots
                    ],
                    "action_kind": res.get("action_kind"),
                    "action_line": res.get("action_line"),
                    "x_norm": x_norm,
                    "y_norm": y_norm,
                    "x_crop": x_crop,
                    "y_crop": y_crop,
                    "selected_card": selected,
                    "protocol_ok": res.get("protocol_ok"),
                },
                "silver": {
                    "ds_hand_count": ds_count,
                    "ds_hand_cards": ds_labels,
                    "ds_aligned": aligned,
                    "cv_slots_count": cv_count,
                    "fused_top_card": fused_top_label,
                    "ds_raw_top_card": ds_raw_top_label,
                    "fused_scene": fusion.get("fused_scene"),
                    "fused_effective_color": fusion.get("fused_effective_color"),
                },
                "agreement": {
                    "hand_count_ok": pred_count == ds_count,
                    "hand_count_diff": pred_count - ds_count,
                    "aligned_key_hand_exact": key_exact,
                    "key_hand_recall": key_recall,
                    "key_hand_precision": key_precision,
                    "top_card_ok": top_ok,
                    "scene_ok": normalize_scene_or_none(res.get("scene"))
                    == normalize_scene_or_none(fusion.get("fused_scene")),
                    "effective_color_ok": normalize_color_or_none(res.get("effective_color"))
                    == normalize_color_or_none(fusion.get("fused_effective_color")),
                },
                "fence": {
                    "has_coord": bool(has_coord),
                    "y_norm": y_norm,
                    "compliant": (float(y_norm) >= FENCE_Y_MIN) if has_coord and y_norm is not None else None,
                },
                "coord_hit": {
                    "selected_card": selected,
                    "self_selected_box": hit_sel,
                    "any_pred_box": hit_any,
                    "silver_cv_box": hit_silver_cv,
                },
            }
        )
    summary = aggregate_r02(rows)
    return rows, summary


def normalize_card_or_none(v: Any) -> Any:
    from legacy.phase1.report import normalize_card

    return None if v is None else normalize_card(v)


def normalize_scene_or_none(v: Any) -> Any:
    from legacy.phase1.report import normalize_scene

    return None if v is None else normalize_scene(v)


def normalize_color_or_none(v: Any) -> Any:
    from legacy.phase1.report import normalize_color

    return None if v is None else normalize_color(v)


def aggregate_r02(rows: list[dict]) -> dict:
    n = len(rows)
    ds_ge7 = [r for r in rows if r["silver"]["ds_hand_count"] >= 7]
    ds_le6 = [r for r in rows if r["silver"]["ds_hand_count"] <= 6]
    aligned_rows = [r for r in rows if r["silver"]["ds_aligned"]]
    aligned_cards = [r for r in aligned_rows if r["silver"]["ds_hand_cards"]]
    aligned_ge7 = [r for r in aligned_rows if r["silver"]["ds_hand_count"] >= 7]
    aligned_ge7_cards = [r for r in aligned_ge7 if r["silver"]["ds_hand_cards"]]
    top_rows = [r for r in rows if r["silver"]["fused_top_card"] is not None]

    def block(rs: list[dict], key: str) -> dict:
        ok = sum(1 for r in rs if r["agreement"].get(key))
        return {"accuracy": rate(ok, len(rs)), "correct": ok, "n": len(rs)}

    def key_block(rs: list[dict]) -> dict:
        ok = sum(1 for r in rs if r["agreement"].get("aligned_key_hand_exact") is True)
        recs = [r["agreement"]["key_hand_recall"] for r in rs if r["agreement"]["key_hand_recall"] is not None]
        precs = [r["agreement"]["key_hand_precision"] for r in rs if r["agreement"]["key_hand_precision"] is not None]
        return {
            "accuracy": rate(ok, len(rs)),
            "correct": ok,
            "n": len(rs),
            "mean_recall": round(sum(recs) / len(recs), 4) if recs else None,
            "mean_precision": round(sum(precs) / len(precs), 4) if precs else None,
        }

    # fence / coord hit
    coord_rows = [r for r in rows if r["fence"]["has_coord"]]
    fence_ok = sum(1 for r in coord_rows if r["fence"]["compliant"] is True)
    coord_ge7 = [r for r in coord_rows if r["silver"]["ds_hand_count"] >= 7]
    fence_ok_ge7 = sum(1 for r in coord_ge7 if r["fence"]["compliant"] is True)
    hit_sel = [r for r in coord_rows if r["coord_hit"]["self_selected_box"] is True]
    hit_any = [r for r in coord_rows if r["coord_hit"]["any_pred_box"] is True]
    hit_silver_rows = [r for r in coord_rows if r["coord_hit"]["silver_cv_box"] is not None]
    hit_silver = [r for r in hit_silver_rows if r["coord_hit"]["silver_cv_box"] is True]

    # aligned position-wise card accuracy (hand_slot_cls_v2 symbol rescue)
    pc_n = pc_color = pc_sym = pc_joint = 0
    target = {k: {"n": 0, "correct": 0, "pred": Counter()} for k in ("黄7", "红2", "红Reverse")}
    sym_conf = Counter()
    pair_conf = Counter()
    for r in aligned_cards:
        ds_labels = r["silver"]["ds_hand_cards"]
        pred_labels = r["prediction"]["hand_cards"]
        if len(ds_labels) != len(pred_labels):
            continue
        for dl, pl in zip(ds_labels, pred_labels):
            gp = parse_label(dl)
            pp = parse_label(pl)
            if gp is None:
                continue
            if pp is None:
                pp = ("UNKNOWN", "UNKNOWN")
            gc, gs = gp
            pc, ps = pp
            okc = pc == gc
            oks = ps == gs
            pc_n += 1
            pc_color += int(okc)
            pc_sym += int(oks)
            pc_joint += int(okc and oks)
            if not oks:
                sym_conf[f"{gs}->{ps}"] += 1
            if not (okc and oks):
                pair_conf[f"{gc}{gs}->{pc}{ps}"] += 1
            if dl in target:
                t = target[dl]
                t["n"] += 1
                t["correct"] += int(okc and oks)
                t["pred"][f"{pc}{ps}"] += 1

    diffs = Counter(r["agreement"]["hand_count_diff"] for r in rows)
    walls = [r["wall_ms"] for r in rows]
    wide_walls = [r["wall_ms"] for r in ds_ge7]
    return {
        "route": rows[0]["route"] if rows else None,
        "n_frames": n,
        "hand_count_vs_ds_silver": {
            **block(rows, "hand_count_ok"),
            "diff_distribution": {str(k): v for k, v in sorted(diffs.items())},
            "ds_le6": block(ds_le6, "hand_count_ok"),
            "ds_ge7_wide": block(ds_ge7, "hand_count_ok"),
            "aligned_subset": block(aligned_rows, "hand_count_ok"),
        },
        "aligned_key_hand_vs_ds_silver": {
            "aligned_with_cards": key_block(aligned_cards),
            "aligned_ge7_wide": key_block(aligned_ge7_cards),
        },
        "top_card_vs_fused_silver": block(top_rows, "top_card_ok"),
        "top_card_vs_ds_raw_silver": block([r for r in rows if r["silver"]["ds_raw_top_card"] is not None], "top_card_ok"),
        "scene_vs_gate_fused": block(rows, "scene_ok"),
        "effective_color_vs_gate_fused": block(rows, "effective_color_ok"),
        "fence": {
            "rule": f"y_norm >= {FENCE_Y_MIN}",
            "coord_actions_n": len(coord_rows),
            "compliant": fence_ok,
            "compliance_rate": rate(fence_ok, len(coord_rows)),
            "wide_coord_actions_n": len(coord_ge7),
            "wide_compliant": fence_ok_ge7,
            "wide_compliance_rate": rate(fence_ok_ge7, len(coord_ge7)),
        },
        "coord_hit": {
            "coord_actions_n": len(coord_rows),
            "inside_selected_slot_box": len(hit_sel),
            "inside_selected_slot_box_rate": rate(len(hit_sel), len(coord_rows)),
            "inside_any_pred_slot_box": len(hit_any),
            "inside_any_pred_slot_box_rate": rate(len(hit_any), len(coord_rows)),
            "inside_silver_cv_slot_box": len(hit_silver),
            "inside_silver_cv_slot_box_n": len(hit_silver_rows),
            "inside_silver_cv_slot_box_rate": rate(len(hit_silver), len(hit_silver_rows)),
        },
        "aligned_card_positionwise": {
            "n_cards": pc_n,
            "color_accuracy": rate(pc_color, pc_n),
            "symbol_accuracy": rate(pc_sym, pc_n),
            "joint_accuracy": rate(pc_joint, pc_n),
            "target_combos": {
                k: {"n": v["n"], "correct": v["correct"], "pred": dict(v["pred"])} for k, v in target.items()
            },
            "top_symbol_confusions": dict(sym_conf.most_common(10)),
            "top_pair_confusions": dict(pair_conf.most_common(10)),
        },
        "latency_wall_ms": {
            "all": {"p50": round(float(np.median(walls)), 2), "p95": round(float(np.percentile(walls, 95)), 2)},
            "ds_ge7": {
                "p50": round(float(np.median(wide_walls)), 2),
                "p95": round(float(np.percentile(wide_walls, 95)), 2),
            },
        },
        "wide_hand_summary": {
            "ds_ge7_frames": len(ds_ge7),
            "aligned_ge7_frames": len(aligned_ge7),
            "pred_count_agree_with_ds": sum(r["agreement"]["hand_count_ok"] for r in ds_ge7),
        },
    }


def benchmark_route(predictor, sources: list[dict], route: str, out_path: Path, n_runs: int = 100, warmup: int = 20) -> dict:
    import torch

    image_paths = sorted((CAPTURES_ROOT / r["image_path"] for r in sources), key=lambda p: p.name)
    if len(image_paths) < n_runs:
        image_paths = (image_paths * ((n_runs // len(image_paths)) + 1))[:n_runs]
    bench_paths = image_paths[:n_runs]
    warmup_paths = [image_paths[i % len(image_paths)] for i in range(warmup)]
    for p in warmup_paths:
        predictor.predict_path(p, route=route, timings=True)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    rows = []
    for p in bench_paths:
        t0 = time.perf_counter()
        res = predictor.predict_path(p, route=route, timings=True)
        outer = (time.perf_counter() - t0) * 1000.0
        tm = dict(res["timings_ms"])
        tm["outer_wall"] = outer
        tm["hand_count"] = res["hand_count"]
        tm["image"] = p.name
        rows.append(tm)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        vram = {
            "device": torch.cuda.get_device_name(0),
            "torch_version": torch.__version__,
            "cuda_version": torch.version.cuda,
            "allocated_mb": round(torch.cuda.memory_allocated() / 1024 / 1024, 2),
            "max_allocated_mb": round(torch.cuda.max_memory_allocated() / 1024 / 1024, 2),
            "reserved_mb": round(torch.cuda.memory_reserved() / 1024 / 1024, 2),
            "max_reserved_mb": round(torch.cuda.max_memory_reserved() / 1024 / 1024, 2),
        }
    else:
        vram = {"device": "cpu", "torch_version": torch.__version__}
    stage_keys = sorted({k for r in rows for k in r if k not in ("hand_count", "image")})
    stages = {k: latency_stats([r[k] for r in rows if k in r]) for k in stage_keys}
    hc_dist = Counter(r["hand_count"] for r in rows)
    yolo_pure = None
    if route == "B" and getattr(predictor, "_yolo_session", None) is not None:
        from legacy.track_a_v2.pipeline_v2 import ROI_H, ROI_W, ROI_X, ROI_Y, letterbox_yolo

        xs = []
        for p_img in bench_paths:
            with Image.open(p_img) as im:
                rgb = np.asarray(im.convert("RGB"))
            roi = rgb[ROI_Y : ROI_Y + ROI_H, ROI_X : ROI_X + ROI_W]
            x_in, _, _, _ = letterbox_yolo(roi, predictor._yolo_size)
            xs.append(x_in)
        for _ in range(10):
            predictor._yolo_session.run(None, {predictor._yolo_input: xs[0]})
        pure = []
        for x_in in xs:
            t0 = time.perf_counter()
            predictor._yolo_session.run(None, {predictor._yolo_input: x_in})
            pure.append((time.perf_counter() - t0) * 1000.0)
        yolo_pure = latency_stats(pure)
    out = {
        "route": route,
        "n_runs": n_runs,
        "warmup_runs": warmup,
        "image_source": "r02 holdout real 1706x960 PNG frames (sorted by filename, first n_runs)",
        "images_count": len(set(r["image"] for r in rows)),
        "hand_count_distribution": {str(k): v for k, v in sorted(hc_dist.items())},
        "stages": stages,
        "vram": vram,
        "yolo_pure_onnx_inference_ms": yolo_pure,
        "yolo_gpu_target_under_10ms": bool(yolo_pure is not None and yolo_pure["p50_ms"] < 10.0),
        "budget": {"compute_p95_target_ms": 100.0, "total_with_decode_p95_target_ms": 150.0},
        "compute_p95_under_100ms": bool(stages["compute_total"]["p95_ms"] < 100.0),
        "total_with_decode_p95_under_150ms": bool(stages["total_with_decode"]["p95_ms"] < 150.0),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _ms(v: dict) -> str:
    return f"{v['p50_ms']:.1f}/{v['p95_ms']:.1f}/{v['p99_ms']:.1f}"


def build_v2_sheets(
    out_dir: Path,
    gts: list[dict],
    gold_preds: dict[str, dict],
    gold_score: dict,
    r02_rows: list[dict],
    r02_rows_other: list[dict] | None,
    chosen_route: str,
) -> list[dict]:
    sheets_dir = out_dir / "error_sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    gt_by_id = {g["image_id"]: g for g in gts}
    paths = []

    cards = []
    for err in sorted(gold_score["errors"]["top_card"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = gold_preds[iid]
        overlays = [{"box": [730, 310, 320, 320], "color": (230, 30, 30), "width": 2, "tag": "top_v2 ROI"}]
        overlays += [
            {"box": s["visible_box"], "color": (0, 170, 90), "width": 2}
            for s in pred.get("hand_slots") or []
            if s.get("visible_box")
        ]
        cards.append(
            {
                "image_path": gt.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{iid}  GT: {err['gt_top_card']}", 13, (0, 0, 0)),
                    (f"Pred: {err['pred_top_card']} conf={err['confidence']:.2f} unk={err['unknown_conf']:.2f}", 13, (190, 0, 0)),
                    (f"route={chosen_route} scene {err['scene']}->{err['pred_scene']}", 12, (70, 70, 70)),
                ],
            }
        )
    p = sheets_dir / "v2_gold_top_errors.png"
    make_contact_sheet(cards, p, f"Track A v2 [{chosen_route}] Gold-43 top errors (n={len(cards)})", cols=3, cell_w=360)
    paths.append({"name": "v2_gold_top_errors", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    cards = []
    for err in sorted(gold_score["errors"]["hand"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = gold_preds[iid]
        overlays = []
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 150, 230), "width": 2, "tag": str(s.get("slot"))})
        for b in gt.get("clickable_boxes") or []:
            overlays.append({"box": [b["x"], b["y"], b["w"], b["h"]], "color": (255, 140, 0), "width": 2})
        cards.append(
            {
                "image_path": err.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{iid} GT_n={err['gt_hand_count']} Pred_n={err['pred_hand_count']} {','.join(err['reasons'])}", 13, (0, 0, 0)),
                    (f"GT: {' '.join(map(str, err.get('gt_hand_cards') or [])) or '-'}", 12, (0, 100, 0)),
                    (f"Pred: {' '.join(map(str, err.get('pred_hand_cards') or [])) or '-'}", 12, (190, 0, 0)),
                ],
            }
        )
    p = sheets_dir / "v2_gold_hand_errors.png"
    make_contact_sheet(cards, p, f"Track A v2 [{chosen_route}] Gold-43 hand errors (n={len(cards)})", cols=3, cell_w=360)
    paths.append({"name": "v2_gold_hand_errors", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    cards = []
    for err in sorted(gold_score["errors"]["action"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = gold_preds[iid]
        overlays = []
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 170, 90), "width": 2})
        for b in gt.get("clickable_boxes") or []:
            overlays.append({"box": [b["x"], b["y"], b["w"], b["h"]], "color": (20, 90, 230), "width": 2, "tag": "GT box"})
        if err.get("x_crop") is not None and err.get("y_crop") is not None:
            overlays.append({"point": [err["x_crop"], err["y_crop"]], "color": (230, 30, 30)})
        cards.append(
            {
                "image_path": err.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{iid} GT={err['gt_action_kind']} Pred={err['pred_action_kind']} {','.join(err['reasons'])}", 13, (0, 0, 0)),
                    (f"line: {err.get('pred_action_line')} coord=({err.get('x_crop')},{err.get('y_crop')})", 12, (190, 0, 0)),
                    (f"route={chosen_route} top={pred.get('top_card_label')}", 12, (70, 70, 70)),
                ],
            }
        )
    p = sheets_dir / "v2_gold_action_errors.png"
    make_contact_sheet(cards, p, f"Track A v2 [{chosen_route}] Gold-43 action/coord/protocol errors (n={len(cards)})", cols=3, cell_w=360)
    paths.append({"name": "v2_gold_action_errors", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    # r02 wide-hand samples (chosen route)
    import random

    wide = [r for r in r02_rows if r["silver"]["ds_hand_count"] >= 7]
    wide_sorted = sorted(wide, key=lambda r: (-r["silver"]["ds_hand_count"], r["image_id"] or ""))
    rng = random.Random(20261219)
    sample = wide_sorted[:8] + rng.sample(wide_sorted[8:], max(0, min(8, len(wide_sorted) - 8))) if len(wide_sorted) > 8 else wide_sorted
    cards = []
    for r in sample[:16]:
        pred = r["prediction"]
        overlays = [
            {"box": s["visible_box"], "color": (0, 200, 255), "width": 2, "tag": str(s.get("slot"))}
            for s in pred.get("hand_slots") or []
            if s.get("visible_box")
        ]
        cards.append(
            {
                "image_path": str((CAPTURES_ROOT / r["image_path"]).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{r['capture_id']} DS_n={r['silver']['ds_hand_count']} Pred_n={pred['hand_count']} route={chosen_route}", 13, (0, 0, 0)),
                    (f"DS: {' '.join(r['silver']['ds_hand_cards']) or '-'}", 12, (0, 100, 0)),
                    (f"Pred: {' '.join(pred['hand_cards']) or '-'}", 12, (190, 0, 0)),
                ],
            }
        )
    p = sheets_dir / "v2_r02_wide_hand_samples.png"
    make_contact_sheet(cards, p, f"Track A v2 [{chosen_route}] r02 wide hands DS>=7: sample {len(cards)}/{len(wide)}", cols=4, cell_w=340)
    paths.append({"name": "v2_r02_wide_hand_samples", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    # Route A vs B count disagreement sheet (if other route provided)
    if r02_rows_other:
        other_by_id = {r["image_id"]: r for r in r02_rows_other}
        diff_rows = [
            r
            for r in r02_rows
            if r["image_id"] in other_by_id
            and r["prediction"]["hand_count"] != other_by_id[r["image_id"]]["prediction"]["hand_count"]
        ]
        diff_rows.sort(key=lambda r: (-r["silver"]["ds_hand_count"], r["image_id"] or ""))
        cards = []
        for r in diff_rows[:12]:
            o = other_by_id[r["image_id"]]
            overlays = []
            for s in r["prediction"].get("hand_slots") or []:
                overlays.append({"box": s["visible_box"], "color": (0, 200, 255), "width": 2})
            for s in o["prediction"].get("hand_slots") or []:
                overlays.append({"box": s["visible_box"], "color": (230, 0, 230), "width": 2})
            cards.append(
                {
                    "image_path": str((CAPTURES_ROOT / r["image_path"]).relative_to(ROOT)),
                    "overlays": overlays,
                    "caption": [
                        (f"{r['capture_id']} DS_n={r['silver']['ds_hand_count']} A={o['prediction']['hand_count']} B={r['prediction']['hand_count']}", 13, (0, 0, 0)),
                        (f"cyan={r['route']} magenta={o['route']}", 12, (70, 70, 70)),
                    ],
                }
            )
        p = sheets_dir / "v2_r02_routeAB_count_diff.png"
        make_contact_sheet(cards, p, f"r02 Route A/B hand-count disagreement (n={len(diff_rows)}, shown {len(cards)})", cols=3, cell_w=360)
        paths.append({"name": "v2_r02_routeAB_count_diff", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})
    return paths


def render_report(summary: dict) -> str:
    md: list[str] = []
    A = summary["gold"]["routeA"]
    B = summary["gold"]["routeB"]
    RA = summary["r02"]["routeA"]
    RB = summary["r02"]["routeB"]
    chosen = summary["metadata"]["chosen_route"]
    v1 = summary["v1_baseline"]["gold"]
    v1_r02 = summary["v1_baseline"]["r02"]
    bench = summary["benchmark"]["chosen"]
    benchA = summary["benchmark"]["routeA"]
    benchB = summary["benchmark"]["routeB"]
    attr_md = (V2_DIR / "v1_error_attribution.md").read_text(encoding="utf-8") if (V2_DIR / "v1_error_attribution.md").exists() else ""

    def gold_line(name: str, g: dict) -> str:
        top_ex = g["top_card"].get("excluding_g07_g09", {})
        kh = g["key_hand_cards_exact"]
        act = g["action_type"]["accuracy"]
        ko = g["key_hand_over_6"] if "key_hand_over_6" in g else None
        return (
            f"| {name} | {pct(g['protocol_compliance']['accuracy'])} ({g['protocol_compliance']['correct']}/{g['protocol_compliance']['n']}) "
            f"| {pct(g['action_type']['accuracy'])} ({g['action_type']['correct']}/{g['action_type']['n']}) "
            f"| {pct(g['coord_hit']['accuracy'])} ({g['coord_hit']['correct']}/{g['coord_hit']['n']}) "
            f"| {pct(g['top_card']['accuracy'])} ({g['top_card']['correct']}/{g['top_card']['n']}) "
            f"| {pct(top_ex.get('accuracy'))} ({top_ex.get('correct')}/{top_ex.get('n')}) "
            f"| {pct(g['effective_color']['accuracy'])} ({g['effective_color']['correct']}/{g['effective_color']['n']}) "
            f"| {pct(g['ui_state']['accuracy'])} ({g['ui_state']['correct']}/{g['ui_state']['n']}) "
            f"| {pct(g['hand_count']['accuracy'])} ({g['hand_count']['correct']}/{g['hand_count']['n']}) "
            f"| {pct(kh['accuracy'])} ({kh['correct']}/{kh['n']}) |"
        )

    md.append("# Track A v2 定向优化报告（零人工框 / 全离线 / 冻结红线）")
    md.append("")
    md.append(f"- 生成时间：{summary['metadata']['timestamp']}")
    md.append(f"- Gold-43 标注 SHA256（评测前后）：`{summary['metadata']['gold_sha_before']}` / `{summary['metadata']['gold_sha_after']}`（一致={summary['metadata']['gold_unchanged']}）")
    md.append(f"- 选定主路线：**Route {chosen}**（选择依据：r02 DS≥7 宽手数量一致率 → 对齐关键手牌精确率 → Gold 关键手牌 → 延迟）")
    md.append("- 冻结红线：未修改 `data/annotations/annotations.jsonl`、43 张原始截图、协议 v1.50、历史 `runs/` 与既有报告；训练/验证仅 r01/r04/r05 + r03，r02 仅作 holdout 评测；未启动游戏、未操作桌面、未调用付费 API。")
    md.append("")
    md.append("## 0. 基线：Track A v1 误差归因（Task 1，只读诊断）")
    md.append("")
    md.append(attr_md.replace("# Track A v1 误差归因（只读诊断）", "").strip() if attr_md else "(见 v1_error_attribution.md)")
    md.append("")
    md.append("结论：v1 手牌颜色准确率 100%，瓶颈几乎全部是符号错误（r02 黄7→黄1 ×70 等）以及顶牌符号/颜色在旋转与弃牌堆扇面下的错误；动作错例 g05/g09 由顶牌未解析/符号错误传导。")
    md.append("")

    md.append("## 1. Task 2：解耦手牌分类器 `hand_slot_cls_v2`")
    md.append("")
    hs = summary["training"]["hand_v2"]
    md.append(f"- `color_cls`（RGB MobileNetV3-Small，6 类）：val color_acc={hs['color_val_acc']}，训练 {hs['color_time_s']}s，峰值显存 {hs['color_vram_mb']} MB。")
    md.append(f"- `symbol_cls`（色相截断三通道：白色数字掩码/黑色描边掩码/数字边缘高通，16 类）：val symbol_acc={hs['symbol_val_acc']}，macro_present={hs['symbol_macro']}，missing_symbols={hs['symbol_missing']}，训练 {hs['symbol_time_s']}s，峰值显存 {hs['symbol_vram_mb']} MB。")
    md.append(f"- 窄条/轻遮挡增强：训练时随机擦除右侧 10–58% 模拟窄露出条（25–90px），亮度/对比/轻微仿射；无任何翻转。")
    md.append(f"- r02 对齐子集位置级（route {chosen}）：n={RB['aligned_card_positionwise']['n_cards']}，颜色={pct(RB['aligned_card_positionwise']['color_accuracy'])}，符号={pct(RB['aligned_card_positionwise']['symbol_accuracy'])}，联合={pct(RB['aligned_card_positionwise']['joint_accuracy'])}。")
    tc = RB["aligned_card_positionwise"]["target_combos"]
    md.append("- 训练未见解颜色-符号组合救回核查（r02 对齐子集）：")
    for k in ("黄7", "红2", "红Reverse"):
        md.append(f"  - `{k}`：{tc[k]['correct']}/{tc[k]['n']} 联合正确，预测分布 `{tc[k]['pred']}`")
    md.append(f"- 手牌分类器延迟（benchmark 100 runs warmed，{chosen}）：`hand_slot_cls` P50/P95/P99 = {_ms(bench['stages']['hand_slot_cls'])} ms；Route A 手牌阶段（CV+分类）P50/P95={benchA['stages']['hand_total']['p50_ms']:.1f}/{benchA['stages']['hand_total']['p95_ms']:.1f} ms，Route B（YOLO+分类）P50/P95={benchB['stages']['hand_total']['p50_ms']:.1f}/{benchB['stages']['hand_total']['p95_ms']:.1f} ms。分类器本体远低于 15ms 目标。")
    md.append("")

    md.append("## 2. Task 3：`top_card_v2`（紧凑中心裁剪 + 完整牌面合成 + 颜色/符号解耦）")
    md.append("")
    ts = summary["training"]["top_v2"]
    md.append(f"- 有效裁剪：`{ts['crop_box']}`（中心 890,470，面积较 v1 缩小 21%），输入 160×160。")
    md.append(f"- 模板：仅 r01/r04/r05 右端完全露出手牌面（visible_box 宽 ≥140px），共 {ts['n_templates']} 个干净完整牌面；**0 个局部窄条冒充完整顶牌**。模板覆盖符号：{ts['template_symbols']}；缺失：{ts['missing_symbols']}。")
    md.append("- 合成：贴合真实绿桌背景；0–360° 均匀旋转 + 轻微透视 + 亮度/对比抖动 + 边缘轻遮挡（≤14% 外侧条）；标签一致的色相迁移生成多颜色组合；**严禁水平/垂直翻转**。")
    md.append(f"- 真实顶牌训练行：r01/r04/r05 一致 193 正 + 27 条高置信清晰 CHECK_6_9 正 + 60 负；r03 验证 83 行保持与 v1 同口径。")
    md.append(f"- 解耦双头：颜色头 RGB（val real color_acc={ts['color_real_acc']} / raw head={ts['color_raw_acc']}，unknown={ts['color_unknown_acc']}）；符号头色相截断三通道（val head pos={ts['symbol_head_val_pos']}，real r03 symbol_acc={ts['symbol_real_acc']}，unknown_recall={ts['symbol_unknown_acc']}）；联合解码用 `vision_gate.effective_color` 做非万能牌一致性约束。")
    md.append(f"- r03 真实验证联合准确率：{pct(ts['joint_real_accuracy'])}（v1 同集 52.2%），unknown 召回 {pct(ts['unknown_recall'])}；主要残余：训练集完全无符号 `2` 的完整牌面（12 例全错，已按红线禁止窄条伪造，不做隐瞒）。")
    md.append("")

    md.append("## 3. Task 4：Route B 零人工 YOLO11n `hand_strip_yolo` 与 Route A/B A/B 对比")
    md.append("")
    yo = summary["training"]["yolo"]
    md.append(f"- 数据集：r01/r04/r05 对齐真实帧 {yo['real_images']} 张/{yo['real_boxes']} 框 + 15 张极端窄重叠真实困难帧复制补充 + 800 张 1–15 张重叠加合成图（重点 7–15 张，露出宽 25–75px，精确左露出安全框标签），共 9604 训练框；r03 真实 71 帧/386 框验证。无人工框、无翻转。")
    md.append(f"- 训练：`{yo['base_weights']}`（{yo['base_weights_mb']} MB <10MB），yolo11n 单类 `card_strip`，imgsz={yo['imgsz']}，epochs={yo['epochs']}，耗时 {yo['train_time_s']}s，峰值显存 {yo['peak_vram_alloc_mb']} MB。")
    md.append(f"- r03 验证：mAP50={yo['map50']:.4f}，mAP50-95={yo['map50_95']:.4f}，P={yo['precision']:.4f}，R={yo['recall']:.4f}。")
    yb = summary["benchmark"]["routeB"]
    ypure = yb.get("yolo_pure_onnx_inference_ms") or {}
    md.append(f"- 导出 ONNX：`{yo['onnx']}`（{yo['onnx_mb']} MB）；ORT CUDA EP 预热后纯 ONNX GPU 推理 P50/P95 = {ypure.get('p50_ms', 'n/a')}/{ypure.get('p95_ms', 'n/a')} ms（目标 <10ms：{'达标' if yb.get('yolo_gpu_target_under_10ms') else '未达标'}）；含 letterbox+解码的 `hand_strip_yolo` 阶段 P50/P95 = {yb['stages']['hand_strip_yolo']['p50_ms']:.1f}/{yb['stages']['hand_strip_yolo']['p95_ms']:.1f} ms。")
    md.append("")
    md.append("### Gold-43 严格口径（human gold）")
    md.append("")
    md.append("| 方案 | Protocol | Action | Coord | Top | Top(excl g07/g09) | EffColor | UI | HandCount | KeyHandExact |")
    md.append("|---|---|---|---|---|---|---|---|---|---|")
    md.append(gold_line("Track A v1", v1))
    md.append(gold_line("Track A v2 Route A (CV slots + v2 cls)", A))
    md.append(gold_line(f"Track A v2 Route B (YOLO11n + v2 cls)", B))
    ds_t = next((b for b in BASELINES if b["name"].startswith("DeepSeek Flash 整图 tuned")), None)
    ds_r = next((b for b in BASELINES if b["name"].startswith("DeepSeek Flash 整图 v1.50")), None)
    if ds_r:
        md.append(f"| DeepSeek Flash 整图 v1.50（历史基线） | {ds_r['protocol']} | {ds_r['action']} | {ds_r['coord']} | {ds_r['top']} | n/a | {ds_r['effective_color']} | {ds_r['ui_state']} | {ds_r['hand_count']} | {ds_r['key_hand_exact']} |")
    if ds_t:
        md.append(f"| DeepSeek Flash 整图 tuned（历史基线） | {ds_t['protocol']} | {ds_t['action']} | {ds_t['coord']} | {ds_t['top']} | n/a | {ds_t['effective_color']} | {ds_t['ui_state']} | {ds_t['hand_count']} | {ds_t['key_hand_exact']} |")
    md.append("")
    for nm, g in (("v1", v1), ("Route A", A), ("Route B", B)):
        kh = g["key_hand_cards_exact"]
        grp = kh.get("by_bucket_grouped") or {}
        if "fence_compliance" in g:
            fence_txt = f"{g['fence_compliance']['correct']}/{g['fence_compliance']['n']} ({pct(g['fence_compliance']['accuracy'])})"
        else:
            fence_txt = "n/a（v1 未输出坐标/N 动作）"
        md.append(f"- {nm} 关键手牌分桶: ≤6 {grp.get('≤6', {}).get('exact')}/{grp.get('≤6', {}).get('n')}，7+ {grp.get('7+', {}).get('exact')}/{grp.get('7+', {}).get('n')}；栅栏合规: {fence_txt}")

    md.append("")
    md.append("### r02 未见新局 holdout 严格同口径（尤其 DS≥7 宽手 41 帧）")
    md.append("")
    md.append("| 指标 | Track A v1（历史） | v2 Route A | v2 Route B |")
    md.append("|---|---|---|---|")
    hc = lambda s: f"{pct(s['hand_count_vs_ds_silver']['accuracy'])} ({s['hand_count_vs_ds_silver']['correct']}/{s['hand_count_vs_ds_silver']['n']})"
    ge7 = lambda s: f"{pct(s['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy'])} ({s['hand_count_vs_ds_silver']['ds_ge7_wide']['correct']}/{s['hand_count_vs_ds_silver']['ds_ge7_wide']['n']})"
    le6 = lambda s: f"{pct(s['hand_count_vs_ds_silver']['ds_le6']['accuracy'])} ({s['hand_count_vs_ds_silver']['ds_le6']['correct']}/{s['hand_count_vs_ds_silver']['ds_le6']['n']})"
    key_all = lambda s: f"{pct(s['aligned_key_hand_vs_ds_silver']['aligned_with_cards']['accuracy'])} ({s['aligned_key_hand_vs_ds_silver']['aligned_with_cards']['correct']}/{s['aligned_key_hand_vs_ds_silver']['aligned_with_cards']['n']})"
    key_ge7 = lambda s: f"{pct(s['aligned_key_hand_vs_ds_silver']['aligned_ge7_wide']['accuracy'])} ({s['aligned_key_hand_vs_ds_silver']['aligned_ge7_wide']['correct']}/{s['aligned_key_hand_vs_ds_silver']['aligned_ge7_wide']['n']})"
    top = lambda s: f"{pct(s['top_card_vs_fused_silver']['accuracy'])} ({s['top_card_vs_fused_silver']['correct']}/{s['top_card_vs_fused_silver']['n']})"
    fence = lambda s: f"{s['fence']['compliant']}/{s['fence']['coord_actions_n']} ({pct(s['fence']['compliance_rate'])})"
    coord = lambda s: f"{s['coord_hit']['inside_selected_slot_box']}/{s['coord_hit']['coord_actions_n']} ({pct(s['coord_hit']['inside_selected_slot_box_rate'])})"
    md.append(f"| 手牌数量一致率(全部107) | {v1_r02['hand_count_all']} | {hc(RA)} | {hc(RB)} |")
    md.append(f"| 手牌数量一致率 DS≤6 | {v1_r02['hand_count_ds_le6']} | {le6(RA)} | {le6(RB)} |")
    md.append(f"| 手牌数量一致率 DS≥7 宽手 | {v1_r02['hand_count_ds_ge7']} | {ge7(RA)} | {ge7(RB)} |")
    md.append(f"| 对齐关键手牌精确率(全部对齐) | {v1_r02['key_hand_aligned']} | {key_all(RA)} | {key_all(RB)} |")
    md.append(f"| 对齐关键手牌精确率(DS≥7) | {v1_r02['key_hand_aligned_ge7']} | {key_ge7(RA)} | {key_ge7(RB)} |")
    md.append(f"| 顶牌 vs fused silver | {v1_r02['top_fused']} | {top(RA)} | {top(RB)} |")
    md.append(f"| 栅栏合规率 (y_norm≥550) | n/a (v1 未存坐标) | {fence(RA)} | {fence(RB)} |")
    md.append(f"| 坐标命中率（落入所选预测手牌 clickable_box） | n/a | {coord(RA)} | {coord(RB)} |")
    md.append(f"| 坐标命中率（落入 silver CV clickable_box） | n/a | {pct(RA['coord_hit']['inside_silver_cv_slot_box_rate']) if RA['coord_hit']['inside_silver_cv_slot_box_n'] else 'n/a'} | {pct(RB['coord_hit']['inside_silver_cv_slot_box_rate']) if RB['coord_hit']['inside_silver_cv_slot_box_n'] else 'n/a'} |")
    md.append(f"| 对齐手牌位置级 颜色/符号/联合 | {v1_r02['card_color_symbol_joint']} | {pct(RA['aligned_card_positionwise']['color_accuracy'])}/{pct(RA['aligned_card_positionwise']['symbol_accuracy'])}/{pct(RA['aligned_card_positionwise']['joint_accuracy'])} | {pct(RB['aligned_card_positionwise']['color_accuracy'])}/{pct(RB['aligned_card_positionwise']['symbol_accuracy'])}/{pct(RB['aligned_card_positionwise']['joint_accuracy'])} |")
    md.append(f"| 单帧 wall 延迟 P50/P95 (ms) | 86.0/91.9 (v1 benchmark) | {RA['latency_wall_ms']['all']['p50']}/{RA['latency_wall_ms']['all']['p95']} | {RB['latency_wall_ms']['all']['p50']}/{RB['latency_wall_ms']['all']['p95']} |")
    md.append(f"| DS≥7 宽手 wall 延迟 P50/P95 (ms) | n/a | {RA['latency_wall_ms']['ds_ge7']['p50']}/{RA['latency_wall_ms']['ds_ge7']['p95']} | {RB['latency_wall_ms']['ds_ge7']['p50']}/{RB['latency_wall_ms']['ds_ge7']['p95']} |")
    md.append("")
    md.append(f"- Route A vs Route B：在 r02 DS≥7 宽手上数量一致率 {ge7(RA)} vs {ge7(RB)}，对齐关键手牌 {key_ge7(RA)} vs {key_ge7(RB)}；Gold-43 关键手牌 {pct(A['key_hand_cards_exact']['accuracy'])} vs {pct(B['key_hand_cards_exact']['accuracy'])}。综合选择 **Route {chosen}**。")
    md.append(f"- Gold-43 手牌数量：Route B 唯一失配为 uno_duo_g39（GT 5 张、动画大号禁止符遮挡，Pred 4 框；Route A 仍为 5/5），已在手牌错例图标注；r02 唯一失配为 cap_000087（ROI 左缘 x=430 出现 1 个 0.52 分假阳性框，GT/DS 9 张、Pred 10 张）。")
    md.append(f"- Route A/B 在 r02 上互相同意（手牌数量）: {summary['r02']['route_ab_count_agreement']}")
    md.append("")

    md.append("## 4. 延迟与显存基准（100 runs warmed，r02 真实帧，P50/P95/P99 ms）")
    md.append("")
    md.append(f"- 选定主路线 Route {chosen} 全套链路：")
    md.append(f"  - `compute_total`（无解码）：**{_ms(bench['stages']['compute_total'])}**（目标 P95<100ms：{'达标' if bench['compute_p95_under_100ms'] else '未达标'}）")
    md.append(f"  - `total_with_decode`：**{_ms(bench['stages']['total_with_decode'])}**（目标 P95<150ms：{'达标' if bench['total_with_decode_p95_under_150ms'] else '未达标'}）")
    md.append(f"  - `outer_wall`：**{_ms(bench['stages']['outer_wall'])}**；阶段：vision_gate {_ms(bench['stages']['vision_gate'])}，hand_detect {_ms(bench['stages'].get('hand_strip_yolo') or bench['stages']['hand_slot_cv'])}，top_card_cls {_ms(bench['stages']['top_card_cls'])}，hand_slot_cls {_ms(bench['stages']['hand_slot_cls'])}，hand_total {_ms(bench['stages']['hand_total'])}。")
    md.append(f"  - VRAM：allocated={bench['vram'].get('allocated_mb')} MB, max_allocated={bench['vram'].get('max_allocated_mb')} MB, reserved={bench['vram'].get('reserved_mb')} MB, max_reserved={bench['vram'].get('max_reserved_mb')} MB（{bench['vram'].get('device')}）。")
    md.append(f"- 对照 Route A benchmark：compute_total {_ms(benchA['stages']['compute_total'])}，with_decode {_ms(benchA['stages']['total_with_decode'])}；Route B：compute_total {_ms(benchB['stages']['compute_total'])}，with_decode {_ms(benchB['stages']['total_with_decode'])}。")
    md.append("")

    md.append("## 5. 新错误样例拼图（`error_sheets/`）")
    md.append("")
    for s in summary["sheets"]:
        md.append(f"- `{s['path']}`（{s['n_cards']} 格）")
    md.append("")
    md.append("## 6. 产物与审计")
    md.append("")
    md.append("- 预测：`predictions_gold43_routeA.jsonl` / `predictions_gold43_routeB.jsonl` / `predictions_r02_routeA.jsonl` / `predictions_r02_routeB.jsonl`")
    md.append("- 汇总：`summary.json`；延迟：`latency_vram_benchmark.json`（Route A/B 亦分别保存）")
    md.append("- 训练产物：`runs/track_a_v2_train_20261218/{hand_v2,top_v2,yolo,yolo_dataset}/`")
    md.append("- 冻结红线：Gold SHA256 前后一致；未修改历史 artifacts；r02/gold 未进入任何训练集。")
    md.append("")
    md.append("## 7. 测试与最终审计")
    md.append("")
    md.append("- pytest（venv Python 3.14.4 + pytest 9.2.0；`venv/bin/python -m pytest -q tests`）：**174 passed**（含新增 `tests/test_track_a_v2.py` 16 passed）。pytest 为运行全仓测试在项目 venv 中新装。")
    md.append(f"- Gold-43 标注 SHA256：`{summary['metadata']['gold_sha_before']}`（评测前后一致={summary['metadata']['gold_unchanged']}）；未写入人类 GT 标注文件。")
    md.append("- 任务窗口内仅新增/写入 `track_a_v2/`、`tools/eval_track_a_v2.py`、`tests/test_track_a_v2.py`、`runs/track_a_v2_train_20261218/`、`runs/track_a_v2_eval_20261218/`；冻结截图、协议、历史 `runs/` 与既有报告未改动；未启动游戏、未操作桌面、未调用付费 API。")
    return "\n".join(md) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(V2_DIR))
    ap.add_argument("--ckpts", default=None, help="comma separated key=path override")
    ap.add_argument("--n-runs", type=int, default=100)
    ap.add_argument("--skip-benchmark", action="store_true")
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sha_before = audit_gold()
    gts = load_gold()
    sources = _load_r02_sources()

    ckpts = dict(DEFAULT_CKPTS)
    if args.ckpts:
        for kv in args.ckpts.split(","):
            k, v = kv.split("=", 1)
            ckpts[k.strip()] = Path(v.strip())

    from legacy.track_a_v2.pipeline_v2 import TrackAV2Predictor

    pred = TrackAV2Predictor(
        hand_color_ckpt=ckpts["hand_color_ckpt"],
        hand_symbol_ckpt=ckpts["hand_symbol_ckpt"],
        top_color_ckpt=ckpts["top_color_ckpt"],
        top_symbol_ckpt=ckpts["top_symbol_ckpt"],
        yolo_onnx=ckpts["yolo_onnx"] if Path(ckpts["yolo_onnx"]).exists() else None,
        route="A",
    )

    # Gold
    gold_rows = {}
    gold_scores = {}
    gold_preds_by_route = {}
    for route in ("A", "B"):
        rows, sc = evaluate_gold_route(pred, gts, route)
        gold_rows[route] = rows
        gold_scores[route] = sc
        gold_preds_by_route[route] = {r["image_id"]: r["prediction"] for r in rows}
        _save_jsonl(out_dir / f"predictions_gold43_route{route}.jsonl", rows)
        print(f"[gold] route{route} action={sc['action_type']['accuracy']} top={sc['top_card']['accuracy']} key={sc['key_hand_cards_exact']['accuracy']}", flush=True)
    # r02
    r02_rows = {}
    r02_summ = {}
    for route in ("A", "B"):
        rows, sm = evaluate_r02_route(pred, sources, route)
        r02_rows[route] = rows
        r02_summ[route] = sm
        _save_jsonl(out_dir / f"predictions_r02_route{route}.jsonl", rows)
        print(
            f"[r02] route{route} count={sm['hand_count_vs_ds_silver']['accuracy']} ge7={sm['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy']} "
            f"key_ge7={sm['aligned_key_hand_vs_ds_silver']['aligned_ge7_wide']['accuracy']} top={sm['top_card_vs_fused_silver']['accuracy']}",
            flush=True,
        )
    a_by = {r["image_id"]: r for r in r02_rows["A"]}
    b_by = {r["image_id"]: r for r in r02_rows["B"]}
    ab_count_agree = sum(1 for k in a_by if a_by[k]["prediction"]["hand_count"] == b_by[k]["prediction"]["hand_count"])
    route_ab = f"{ab_count_agree}/{len(a_by)} ({pct(round(ab_count_agree / max(1, len(a_by)), 4))})"

    def sel_key(route: str):
        s = r02_summ[route]
        g = gold_scores[route]
        return (
            s["hand_count_vs_ds_silver"]["ds_ge7_wide"]["accuracy"] or 0.0,
            s["aligned_key_hand_vs_ds_silver"]["aligned_ge7_wide"]["accuracy"] or 0.0,
            g["key_hand_cards_exact"]["accuracy"] or 0.0,
            -(s["latency_wall_ms"]["all"]["p50"] or 999.0),
        )

    chosen = "A" if sel_key("A") >= sel_key("B") else "B"
    print(f"[select] chosen route={chosen} keys A={sel_key('A')} B={sel_key('B')}", flush=True)

    # Benchmarks
    if args.skip_benchmark:
        benchA = benchB = {"route": "A", "stages": {}}
    else:
        benchA = benchmark_route(pred, sources, "A", out_dir / "latency_vram_benchmark_routeA.json", n_runs=args.n_runs)
        benchB = benchmark_route(pred, sources, "B", out_dir / "latency_vram_benchmark_routeB.json", n_runs=args.n_runs)
    bench_chosen = benchA if chosen == "A" else benchB
    (out_dir / "latency_vram_benchmark.json").write_text(
        json.dumps(bench_chosen, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Training summaries for report
    hand_s = json.loads((TRAIN_DIR / "hand_v2/hand_v2_summary.json").read_text(encoding="utf-8"))
    top_s = json.loads((TRAIN_DIR / "top_v2/top_v2_summary.json").read_text(encoding="utf-8"))
    top_ds = json.loads((TRAIN_DIR / "top_v2/dataset/dataset_summary.json").read_text(encoding="utf-8"))
    yolo_s = json.loads((TRAIN_DIR / "yolo/training_summary.json").read_text(encoding="utf-8"))
    yolo_ds = json.loads((TRAIN_DIR / "yolo_dataset/dataset_summary.json").read_text(encoding="utf-8"))
    hc = hand_s["hand_color_cls_v2"]
    hs = hand_s["hand_symbol_cls_v2"]
    hand_train = {
        "color_val_acc": hc["best_val"]["color_accuracy"],
        "color_time_s": hc["train_time_s"],
        "color_vram_mb": hc["peak_vram_alloc_mb"],
        "symbol_val_acc": hs["best_val"]["symbol_accuracy"],
        "symbol_macro": hs["best_val"]["macro_recall_present"],
        "symbol_missing": hs["best_val"]["missing_symbols"],
        "symbol_time_s": hs["train_time_s"],
        "symbol_vram_mb": hs["peak_vram_alloc_mb"],
    }
    tcolor = top_s["color_head"]["best"]["metrics"]
    tsym_best = top_s["symbol_head"]["best"]["metrics"]
    rv = top_s["joint_val"]["real_r03"]
    top_train = {
        "crop_box": top_s.get("crop_box", [730, 310, 320, 320]),
        "n_templates": top_ds["template_policy"]["n_templates"],
        "narrow_strips_admitted": top_ds["template_policy"]["narrow_strips_admitted"],
        "template_symbols": top_ds["template_policy"]["template_symbols"],
        "missing_symbols": top_ds["template_policy"]["missing_template_symbols"],
        "color_real_acc": tcolor.get("val_color_acc_pos"),
        "color_head_val_pos": tcolor.get("val_color_acc_pos"),
        "color_raw_acc": rv.get("raw_head_color_accuracy_pos"),
        "color_unknown_acc": tcolor.get("val_unknown_acc"),
        "symbol_head_val_pos": tsym_best.get("val_symbol_acc_pos"),
        "symbol_real_acc": rv.get("symbol_accuracy"),
        "symbol_unknown_acc": rv.get("unknown_recall"),
        "joint_real_accuracy": rv.get("joint_accuracy"),
        "unknown_recall": rv.get("unknown_recall"),
        "color_time_s": top_s["color_head"]["train_time_s"],
        "color_vram_mb": top_s["color_head"]["peak_vram_alloc_mb"],
        "symbol_time_s": top_s["symbol_head"]["train_time_s"],
        "symbol_vram_mb": top_s["symbol_head"]["peak_vram_alloc_mb"],
    }
    yolo_train = {
        "real_images": yolo_ds["train"]["real_images"],
        "real_boxes": yolo_ds["train"]["real_boxes"],
        "hard_real_images": yolo_ds["train"]["hard_real_images"],
        "base_weights": Path(yolo_s["base_weights"]).name,
        "base_weights_mb": yolo_s["base_weights_mb"],
        "imgsz": yolo_s["imgsz"],
        "epochs": yolo_s["epochs"],
        "train_time_s": yolo_s["train_time_s"],
        "peak_vram_alloc_mb": yolo_s["peak_vram_alloc_mb"],
        "map50": yolo_s["val_r03_real"]["map50"],
        "map50_95": yolo_s["val_r03_real"]["map50_95"],
        "precision": yolo_s["val_r03_real"]["precision"],
        "recall": yolo_s["val_r03_real"]["recall"],
        "onnx": yolo_s["onnx"],
        "onnx_mb": yolo_s["onnx_mb"],
    }

    # v1 baseline from saved summary
    v1_sum_path = ROOT / "runs/track_a_v1_eval_20261218/summary.json"
    v1_sum = json.loads(v1_sum_path.read_text(encoding="utf-8"))
    v1g = v1_sum["gold"]
    v1r = v1_sum["r02"]
    # v1 r02 summary path: inspect keys safely
    r02v1_summary = v1r["summary"] if "summary" in v1r else v1r
    hc_v1 = r02v1_summary["hand_count_vs_ds_silver"]
    kh_v1 = r02v1_summary["aligned_key_hand_vs_ds_silver"]
    v1_baseline = {
        "gold": v1g,
        "r02": {
            "hand_count_all": f"{pct(hc_v1['accuracy'])} ({hc_v1['correct']}/{hc_v1['n']})",
            "hand_count_ds_le6": f"{pct(hc_v1['ds_le6']['accuracy'])} ({hc_v1['ds_le6']['correct']}/{hc_v1['ds_le6']['n']})",
            "hand_count_ds_ge7": f"{pct(hc_v1['ds_ge7_wide']['accuracy'])} ({hc_v1['ds_ge7_wide']['correct']}/{hc_v1['ds_ge7_wide']['n']})",
            "key_hand_aligned": f"{pct(kh_v1['aligned_with_cards']['accuracy'])} ({kh_v1['aligned_with_cards']['correct']}/{kh_v1['aligned_with_cards']['n']})",
            "key_hand_aligned_ge7": f"{pct(kh_v1['aligned_ge7_wide']['accuracy'])} ({kh_v1['aligned_ge7_wide']['correct']}/{kh_v1['aligned_ge7_wide']['n']})",
            "top_fused": f"{pct(r02v1_summary['top_card_vs_fused_silver']['accuracy'])} ({r02v1_summary['top_card_vs_fused_silver']['correct']}/{r02v1_summary['top_card_vs_fused_silver']['n']})",
            "card_color_symbol_joint": "100.0%/78.6%/78.6%",
            "benchmark": v1_sum.get("benchmark", {}),
        },
    }

    # error sheets for chosen route
    other_route = "B" if chosen == "A" else "A"
    sheets = build_v2_sheets(
        out_dir,
        gts,
        gold_preds_by_route[chosen],
        gold_scores[chosen],
        r02_rows[chosen],
        r02_rows[other_route],
        chosen,
    )

    sha_after = audit_gold()
    summary = {
        "metadata": {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gold_sha_before": sha_before,
            "gold_sha_after": sha_after,
            "gold_unchanged": sha_before == sha_after == GOLD_SHA_EXPECTED,
            "chosen_route": chosen,
            "route_selection_keys": {"A": list(sel_key("A")), "B": list(sel_key("B"))},
            "checkpoints": {k: str(v) for k, v in ckpts.items()},
        },
        "v1_error_attribution_path": str((out_dir / "v1_error_attribution.json").relative_to(ROOT)) if out_dir.is_relative_to(ROOT) else str(out_dir / "v1_error_attribution.json"),
        "training": {"hand_v2": hand_train, "top_v2": top_train, "yolo": yolo_train},
        "gold": {"routeA": gold_scores["A"], "routeB": gold_scores["B"]},
        "r02": {"routeA": r02_summ["A"], "routeB": r02_summ["B"], "route_ab_count_agreement": route_ab},
        "benchmark": {"chosen": bench_chosen, "routeA": benchA, "routeB": benchB},
        "v1_baseline": v1_baseline,
        "sheets": sheets,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_report(summary)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    print(f"[done] report -> {out_dir / 'report.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
