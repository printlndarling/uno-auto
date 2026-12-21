#!/usr/bin/env python3
"""Offline zero-leakage evaluation for Track A v3 (Gold-43 + r02 + r03 val).

Selection of top crop scheme (scheme 1 YOLO box vs scheme 2 compact colour
segmentation) is made ONLY on r03 real validation rows (train r01/r04/r05,
never r02/Gold-43).  Final strict evaluation compares v3 vs frozen v2 Route B
on Gold-43 and r02 with identical metric code.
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
from PIL import Image

from legacy.phase1.report import latency_stats
from tools.eval_track_a_v1 import (
    CAPTURES_ROOT,
    GOLD_SHA_EXPECTED,
    TOP_TYPO_EXCLUDE,
    _format_silver_top,
    audit_gold,
    load_gold,
    make_contact_sheet,
    pct,
    rate,
    resolve_gold_image,
    sha256_file,
)
from tools.eval_track_a_v2 import (
    _load_r02_sources,
    _save_jsonl,
    evaluate_gold_route,
    evaluate_r02_route,
)

V3_EVAL_DIR = Path(os.environ["TRACK_A_V3_EVAL_DIR"]) if os.environ.get("TRACK_A_V3_EVAL_DIR") else (ROOT / "runs/eval_track_a_v3")
V2_EVAL_DIR = Path(os.environ["TRACK_A_V2_EVAL_DIR"]) if os.environ.get("TRACK_A_V2_EVAL_DIR") else None
V2_TRAIN_DIR = ROOT / "runs/track_a_v2_train_20261218"
V3_TRAIN_DIR = ROOT / "runs/track_a_v3_train_20261218"
DEFAULT_CKPTS = {
    "hand_color_ckpt": V2_TRAIN_DIR / "hand_v2/checkpoints/hand_color_best.pt",
    "hand_symbol_ckpt": V2_TRAIN_DIR / "hand_v2/checkpoints/hand_symbol_best.pt",
    "top_color_ckpt": V3_TRAIN_DIR / "top_v3/checkpoints/top_color_best.pt",
    "top_symbol_ckpt": V3_TRAIN_DIR / "top_v3/checkpoints/top_symbol_best.pt",
    "yolo_onnx": V3_TRAIN_DIR / "yolo/card_top_yolo.onnx",
}
FENCE_Y_MIN = 550


def benchmark_route_v3(predictor, sources: list[dict], route: str, out_path: Path, n_runs: int = 100, warmup: int = 20) -> dict:
    import torch
    from track_a_v3.pipeline_v3 import ROI_H, ROI_W, ROI_X, ROI_Y, letterbox_yolo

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
    if getattr(predictor, "_yolo_session", None) is not None:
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
    vram_ok = bool(
        vram.get("allocated_mb", 0.0) < 200.0
        and vram.get("max_allocated_mb", 0.0) < 200.0
        and vram.get("reserved_mb", 0.0) < 200.0
    ) if vram.get("device") != "cpu" else True
    out = {
        "route": route,
        "top_crop_mode": getattr(predictor, "top_crop_mode", None),
        "n_runs": n_runs,
        "warmup_runs": warmup,
        "image_source": "r02 holdout real 1706x960 PNG frames (sorted by filename, first n_runs)",
        "images_count": len(set(r["image"] for r in rows)),
        "hand_count_distribution": {str(k): v for k, v in sorted(hc_dist.items())},
        "stages": stages,
        "vram": vram,
        "yolo_pure_onnx_inference_ms": yolo_pure,
        "yolo_gpu_target_under_10ms": bool(yolo_pure is not None and yolo_pure["p50_ms"] < 10.0),
        "budget": {"compute_p95_target_ms": 100.0, "total_with_decode_p95_target_ms": 150.0, "vram_target_mb": 200.0},
        "compute_p95_under_100ms": bool(stages["compute_total"]["p95_ms"] < 100.0),
        "total_with_decode_p95_under_150ms": bool(stages["total_with_decode"]["p95_ms"] < 150.0),
        "vram_under_200mb": vram_ok,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def evaluate_r03_validation(predictor, mode: str) -> dict:
    """Select top crop scheme on r03 real validation rows only (no r02/Gold)."""
    predictor.top_crop_mode = mode
    manifest = V3_TRAIN_DIR / "top_v3/dataset/top_val_real.jsonl"
    rows = [json.loads(l) for l in manifest.read_text(encoding="utf-8").splitlines() if l.strip()]
    pos_ok = {"joint": [], "symbol": [], "color": []}
    unk_ok = []
    det_found = 0
    det_scores = []
    walls = []
    errors = []
    for r in rows:
        img_path = CAPTURES_ROOT / r["image_path"]
        t0 = time.perf_counter()
        res = predictor.predict_path(img_path, route="B", timings=False)
        walls.append((time.perf_counter() - t0) * 1000.0)
        pred = res["top_card"]
        gt_c, gt_s = r["color"], r["symbol"]
        det = res.get("top_det") or {}
        if det.get("found"):
            det_found += 1
            if det.get("score") is not None:
                det_scores.append(float(det["score"]))
        if gt_c == "UNKNOWN" or gt_s == "UNKNOWN":
            ok = pred["color"] == "UNKNOWN" and pred["symbol"] == "UNKNOWN"
            unk_ok.append(ok)
            if not ok:
                errors.append({"image_id": r["image_id"], "gt": f"{gt_c}/{gt_s}", "pred": f"{pred['color']}/{pred['symbol']}", "scene": r.get("scene")})
        else:
            c_ok = pred["color"] == gt_c
            s_ok = pred["symbol"] == gt_s
            j_ok = c_ok and s_ok
            pos_ok["joint"].append(j_ok)
            pos_ok["symbol"].append(s_ok)
            pos_ok["color"].append(c_ok)
            if not j_ok:
                errors.append({"image_id": r["image_id"], "gt": f"{gt_c}/{gt_s}", "pred": f"{pred['color']}/{pred['symbol']}", "raw": f"{pred.get('raw_color')}/{pred.get('raw_symbol')}", "scene": r.get("scene"), "det": det})
    n_pos = len(pos_ok["joint"])
    return {
        "mode": mode,
        "n_rows": len(rows),
        "n_pos": n_pos,
        "n_unknown": len(unk_ok),
        "top_joint_accuracy": round(float(np.mean(pos_ok["joint"])), 4) if n_pos else 0.0,
        "top_symbol_accuracy": round(float(np.mean(pos_ok["symbol"])), 4) if n_pos else 0.0,
        "top_color_accuracy": round(float(np.mean(pos_ok["color"])), 4) if n_pos else 0.0,
        "unknown_recall": round(float(np.mean(unk_ok)), 4) if unk_ok else 0.0,
        "joint_correct": int(sum(pos_ok["joint"])),
        "det_found_rate": round(det_found / max(1, len(rows)), 4),
        "det_mean_score": round(float(np.mean(det_scores)), 4) if det_scores else None,
        "wall_ms_p50": round(float(np.median(walls)), 2),
        "wall_ms_p95": round(float(np.percentile(walls, 95)), 2),
        "errors": errors,
    }


def _draw_overlays(add):
    pass


def build_v3_sheets(out_dir: Path, gts, gold_preds, gold_score, r02_rows, r03_val: dict) -> list[dict]:
    sheets_dir = out_dir / "error_sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    gt_by_id = {g["image_id"]: g for g in gts}
    paths = []

    # 1) Gold top errors (v3)
    cards = []
    for err in sorted(gold_score["errors"]["top_card"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = gold_preds[iid]
        det = pred.get("top_det") or {}
        overlays = []
        if det.get("box_abs"):
            overlays.append({"box": [int(round(v)) for v in det["box_abs"]], "color": (230, 30, 30), "width": 3, "tag": "top_det"})
        if det.get("crop_box"):
            overlays.append({"box": [int(v) for v in det["crop_box"]], "color": (255, 210, 0), "width": 2, "tag": "crop"})
        overlays += [{"box": s["visible_box"], "color": (0, 170, 90), "width": 2} for s in pred.get("hand_slots") or [] if s.get("visible_box")]
        cards.append({
            "image_path": gt.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
            "overlays": overlays,
            "caption": [
                (f"{iid}  GT: {err['gt_top_card']}", 13, (0, 0, 0)),
                (f"Pred: {err['pred_top_card']} conf={err['confidence']:.2f} unk={err['unknown_conf']:.2f}", 13, (190, 0, 0)),
                (f"v3 top_crop={pred.get('top_crop_mode')} det_found={det.get('found')} scene {err['scene']}->{err['pred_scene']}", 12, (70, 70, 70)),
            ],
        })
    p = sheets_dir / "v3_gold_top_errors.png"
    make_contact_sheet(cards, p, f"Track A v3 [B] Gold-43 top errors (n={len(cards)})", cols=3, cell_w=360)
    paths.append({"name": "v3_gold_top_errors", "path": str(p.resolve().relative_to(ROOT.resolve())), "n_cards": len(cards)})

    # 2) Gold hand errors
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
        cards.append({
            "image_path": err.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
            "overlays": overlays,
            "caption": [
                (f"{iid} GT_n={err['gt_hand_count']} Pred_n={err['pred_hand_count']} {','.join(err['reasons'])}", 13, (0, 0, 0)),
                (f"GT: {' '.join(map(str, err.get('gt_hand_cards') or [])) or '-'}", 12, (0, 100, 0)),
                (f"Pred: {' '.join(map(str, err.get('pred_hand_cards') or [])) or '-'}", 12, (190, 0, 0)),
            ],
        })
    p = sheets_dir / "v3_gold_hand_errors.png"
    make_contact_sheet(cards, p, f"Track A v3 [B] Gold-43 hand errors (n={len(cards)})", cols=3, cell_w=360)
    paths.append({"name": "v3_gold_hand_errors", "path": str(p.resolve().relative_to(ROOT.resolve())), "n_cards": len(cards)})

    # 3) Gold action/coord errors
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
        cards.append({
            "image_path": err.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
            "overlays": overlays,
            "caption": [
                (f"{iid} GT={err['gt_action_kind']} Pred={err['pred_action_kind']} {','.join(err['reasons'])}", 13, (0, 0, 0)),
                (f"line: {err.get('pred_action_line')} coord=({err.get('x_crop')},{err.get('y_crop')})", 12, (190, 0, 0)),
                (f"v3 top={pred.get('top_card_label')} det={pred.get('top_det', {}).get('found')}", 12, (70, 70, 70)),
            ],
        })
    p = sheets_dir / "v3_gold_action_errors.png"
    make_contact_sheet(cards, p, f"Track A v3 [B] Gold-43 action/coord/protocol errors (n={len(cards)})", cols=3, cell_w=360)
    paths.append({"name": "v3_gold_action_errors", "path": str(p.resolve().relative_to(ROOT.resolve())), "n_cards": len(cards)})

    # 4) r02 top errors vs fused silver (v3)
    top_err = []
    for r in r02_rows:
        pred = r["prediction"]
        gt_top = str(r["silver"].get("fused_top_card") or "未知")
        if pred.get("top_card_label") != gt_top:
            top_err.append((r, gt_top))
    top_err.sort(key=lambda t: t[0].get("image_id") or "")
    cards = []
    for r, gt_top in top_err:
        pred = r["prediction"]
        det = pred.get("top_det") or {}
        overlays = []
        if det.get("box_abs"):
            overlays.append({"box": [int(round(v)) for v in det["box_abs"]], "color": (230, 30, 30), "width": 3, "tag": "top_det"})
        if det.get("crop_box"):
            overlays.append({"box": [int(v) for v in det["crop_box"]], "color": (255, 210, 0), "width": 2})
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 200, 255), "width": 2})
        cards.append({
            "image_path": str((CAPTURES_ROOT / r["image_path"]).relative_to(ROOT)),
            "overlays": overlays,
            "caption": [
                (f"{r.get('image_id')} GT_fused: {gt_top}", 13, (0, 0, 0)),
                (f"Pred: {pred.get('top_card_label')} raw={pred.get('top_card', {}).get('raw_color')}/{pred.get('top_card', {}).get('raw_symbol')} conf={pred.get('top_card', {}).get('confidence'):.2f}", 13, (190, 0, 0)),
                (f"eff={pred.get('effective_color')} scene={pred.get('scene')} det_found={det.get('found')}", 12, (70, 70, 70)),
            ],
        })
    p = sheets_dir / "v3_r02_top_errors.png"
    make_contact_sheet(cards, p, f"Track A v3 [B] r02 top errors vs fused silver (n={len(cards)})", cols=4, cell_w=340)
    paths.append({"name": "v3_r02_top_errors", "path": str(p.resolve().relative_to(ROOT.resolve())), "n_cards": len(cards)})

    # 5) r03 validation top errors for selected scheme
    cards = []
    r03_by_id = {}
    sel_errors = sorted(r03_val.get("errors", []), key=lambda e: e["image_id"])
    for err in sel_errors[:24]:
        # locate original frame
        p_img = None
        for cand in (CAPTURES_ROOT / "frames").glob(f"*/{err['image_id']}_f*.png"):
            p_img = cand
            break
        if p_img is None:
            continue
        det = err.get("det") or {}
        overlays = []
        if det.get("box_abs"):
            overlays.append({"box": [int(round(v)) for v in det["box_abs"]], "color": (230, 30, 30), "width": 3})
        if det.get("crop_box"):
            overlays.append({"box": [int(v) for v in det["crop_box"]], "color": (255, 210, 0), "width": 2})
        cards.append({
            "image_path": str(p_img.relative_to(ROOT)),
            "overlays": overlays,
            "caption": [
                (f"{err['image_id']} GT: {err['gt']}", 13, (0, 0, 0)),
                (f"Pred: {err['pred']} raw={err.get('raw')} scene={err.get('scene')}", 13, (190, 0, 0)),
            ],
        })
    p = sheets_dir / "v3_r03_val_top_errors.png"
    make_contact_sheet(cards, p, f"Track A v3 [{r03_val.get('mode')}] r03 validation top errors (n={len(cards)} shown/{len(sel_errors)})", cols=3, cell_w=360)
    paths.append({"name": "v3_r03_val_top_errors", "path": str(p.resolve().relative_to(ROOT.resolve())), "n_cards": len(cards)})
    return paths


def _fmt_rate(d: dict | None, with_n: bool = True) -> str:
    if not d:
        return "-"
    acc = d.get("accuracy")
    if with_n and "correct" in d and "n" in d:
        return f"{pct(acc)} ({d['correct']}/{d['n']})"
    return pct(acc)


def _ms_val(v: dict | None) -> str:
    if not v:
        return "-"
    return f"{v['p50_ms']:.1f}/{v['p95_ms']:.1f}/{v['p99_ms']:.1f}"


def _render_report_no_baseline(summary: dict) -> str:
    g = summary["gold"]["routeB"]
    r = summary["r02"]["routeB"]
    b = summary["benchmark"]["chosen"]
    lines = [
        "# Track A v3 评测报告（离线零泄漏，Gold-43 + r02）",
        "",
        f"- 生成时间：{summary['metadata']['timestamp']}",
        f"- 顶牌裁剪方案：`{summary['metadata']['chosen_top_crop_mode']}`（{summary['metadata']['selection_reason']}）",
        f"- Gold SHA256 前后一致：`{summary['metadata']['gold_unchanged']}` (`{summary['metadata']['gold_sha_after']}`)",
        "- v2 基线目录未提供（可设置 `TRACK_A_V2_EVAL_DIR` 后重跑以生成对比报告）。",
        "",
        "## 1. Gold-43（v3 Route B）",
        "",
        f"- Top strict: {pct(g['top_card']['accuracy'])} ({g['top_card']['correct']}/{g['top_card']['n']})",
        f"- Key hand exact: {pct(g['key_hand_cards_exact']['accuracy'])} ({g['key_hand_cards_exact']['correct']}/{g['key_hand_cards_exact']['n']})",
        f"- Action: {pct(g['action_type']['accuracy'])} ({g['action_type']['correct']}/{g['action_type']['n']})",
        f"- Effective color: {pct(g['effective_color']['accuracy'])} ({g['effective_color']['correct']}/{g['effective_color']['n']})",
        "",
        "## 2. r02（v3 Route B vs fused/DS silver）",
        "",
        f"- Hand count all: {_fmt_rate(r['hand_count_vs_ds_silver'])}",
        f"- Hand count DS>=7 wide: {_fmt_rate(r['hand_count_vs_ds_silver']['ds_ge7_wide'])}",
        f"- Top card vs fused silver: {_fmt_rate(r['top_card_vs_fused_silver'])}",
        f"- compute P50/P95/P99 ms: {_ms_val(b.get('stages', {}).get('compute_total'))}",
        f"- budget pass compute<100ms / VRAM<200MB: {b.get('compute_p95_under_100ms')} / {b.get('vram_under_200mb')}",
    ]
    return "\n".join(lines) + "\n"


def render_report(summary: dict) -> str:
    if not summary.get("v2_baseline"):
        return _render_report_no_baseline(summary)
    v2g = summary["v2_baseline"]["gold"]
    v2r = summary["v2_baseline"]["r02"]
    v3g = summary["gold"]["routeB"]
    v3r = summary["r02"]["routeB"]
    b2 = summary["v2_baseline"]["benchmark"]
    b3 = summary["benchmark"]["chosen"]
    s2 = b2.get("stages", {})
    s3 = b3.get("stages", {})
    v2_r02_b = v2r
    rows_g = [
        ("Top card strict (all 36)", v2g["top_card"]["accuracy"], v3g["top_card"]["accuracy"]),
        ("Top card excl typo g07/g09", v2g["top_card"]["excluding_g07_g09"]["accuracy"], v3g["top_card"]["excluding_g07_g09"]["accuracy"]),
        ("Action type", v2g["action_type"]["accuracy"], v3g["action_type"]["accuracy"]),
        ("Coord hit", v2g["coord_hit_rate"]["accuracy"], v3g["coord_hit_rate"]["accuracy"]),
        ("Key hand cards exact", v2g["key_hand_cards_exact"]["accuracy"], v3g["key_hand_cards_exact"]["accuracy"]),
        ("Hand count", v2g["hand_count"]["accuracy"], v3g["hand_count"]["accuracy"]),
        ("Effective color", v2g["effective_color"]["accuracy"], v3g["effective_color"]["accuracy"]),
        ("UI state", v2g["ui_state"]["accuracy"], v3g["ui_state"]["accuracy"]),
        ("Fence compliance", v2g["fence_compliance"]["accuracy"], v3g["fence_compliance"]["accuracy"]),
        ("Protocol compliance", v2g["protocol_compliance"]["accuracy"], v3g["protocol_compliance"]["accuracy"]),
    ]
    lines = [
        "# Track A v3 评测报告（离线零泄漏，Gold-43 + r02）",
        "",
        f"- 生成时间：{summary['metadata']['timestamp']}",
        f"- 顶牌裁剪方案：r03 验证选定 `{summary['metadata']['chosen_top_crop_mode']}`（方案1=YOLO 2类顶牌框裁剪; 方案2=颜色/白底紧凑分割裁剪）",
        f"- Gold SHA256 前后一致：`{summary['metadata']['gold_unchanged']}` (`{summary['metadata']['gold_sha_after']}`)",
        f"- 训练/验证边界：r01/r04/r05 train，r03 val，仅评估 r02 + Gold-43；r02/Gold-43 未进入训练/模板/阈值调优。",
        "",
        "## 1. Gold-43 同口径对比（v2 Route B vs v3 Route B）",
        "",
        "| 指标 | v2 Route B | v3 Route B |",
        "|---|---:|---:|",
    ]
    for name, a, b in rows_g:
        lines.append(f"| {name} | {pct(a)} | {pct(b)} |")
    gtop2 = v2g["top_card"]
    gtop3 = v3g["top_card"]
    lines += [
        "",
        f"- Gold top strict 正确数: v2 {gtop2['correct']}/{gtop2['n']} -> v3 {gtop3['correct']}/{gtop3['n']}；"
        f"excl g07/g09: v2 {gtop2['excluding_g07_g09']['correct']}/{gtop2['excluding_g07_g09']['n']} -> v3 {gtop3['excluding_g07_g09']['correct']}/{gtop3['excluding_g07_g09']['n']}。",
        f"- Gold key hand: v2 {v2g['key_hand_cards_exact']['correct']}/{v2g['key_hand_cards_exact']['n']} -> v3 {v3g['key_hand_cards_exact']['correct']}/{v3g['key_hand_cards_exact']['n']}。",
        f"- Gold action: v2 {v2g['action_type']['correct']}/{v2g['action_type']['n']} -> v3 {v3g['action_type']['correct']}/{v3g['action_type']['n']}；coord hit {v3g['coord_hit_rate']['correct']}/{v3g['coord_hit_rate']['n']}。",
        "",
        "## 2. r02 107 帧同口径对比（vs fused/DS silver）",
        "",
        "| 指标 | v2 Route B | v3 Route B |",
        "|---|---:|---:|",
    ]
    r2 = v2_r02_b
    r3 = v3r
    def rline(label, a, b):
        lines.append(f"| {label} | {a} | {b} |")
    rline("Hand count all", _fmt_rate(r2["hand_count_vs_ds_silver"]), _fmt_rate(r3["hand_count_vs_ds_silver"]))
    rline("Hand count DS>=7 wide", _fmt_rate(r2["hand_count_vs_ds_silver"]["ds_ge7_wide"]), _fmt_rate(r3["hand_count_vs_ds_silver"]["ds_ge7_wide"]))
    rline("Aligned key hand", _fmt_rate(r2["aligned_key_hand_vs_ds_silver"]["aligned_with_cards"]), _fmt_rate(r3["aligned_key_hand_vs_ds_silver"]["aligned_with_cards"]))
    rline("Aligned key DS>=7", _fmt_rate(r2["aligned_key_hand_vs_ds_silver"]["aligned_ge7_wide"]), _fmt_rate(r3["aligned_key_hand_vs_ds_silver"]["aligned_ge7_wide"]))
    rline("Top card vs fused silver", _fmt_rate(r2["top_card_vs_fused_silver"]), _fmt_rate(r3["top_card_vs_fused_silver"]))
    rline("Top card vs DS raw silver", _fmt_rate(r2.get("top_card_vs_ds_raw_silver")), _fmt_rate(r3.get("top_card_vs_ds_raw_silver")))
    for key, label in (("color", "Positionwise color"), ("symbol", "Positionwise symbol"), ("joint", "Positionwise joint")):
        a = r2.get("aligned_card_positionwise", {}).get(key, {})
        b = r3.get("aligned_card_positionwise", {}).get(key, {})
        rline(label, _fmt_rate(a), _fmt_rate(b))
    rline("Fence compliance", _fmt_rate(r2["fence"], False), _fmt_rate(r3["fence"], False))
    rline("Coord hit", _fmt_rate(r2["coord_hit"], False), _fmt_rate(r3["coord_hit"], False))
    rline("r02 wall P50/P95 ms", f"{r2['latency_wall_ms']['all']['p50']:.1f}/{r2['latency_wall_ms']['all']['p95']:.1f}", f"{r3['latency_wall_ms']['all']['p50']:.1f}/{r3['latency_wall_ms']['all']['p95']:.1f}")
    lines += [
        "",
        "## 3. r03 验证集裁剪方案选择（仅 r03 real val，83 行）",
        "",
        "| 方案 | Top joint | Symbol | Color | Unknown recall | det found | wall P50/P95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, m in summary["r03_validation"].items():
        lines.append(
            f"| {mode} | {pct(m['top_joint_accuracy'])} ({m['joint_correct']}/{m['n_pos']}) | {pct(m['top_symbol_accuracy'])} | {pct(m['top_color_accuracy'])} | {pct(m['unknown_recall'])} ({m['n_unknown']}) | {pct(m['det_found_rate'])} | {m['wall_ms_p50']:.1f}/{m['wall_ms_p95']:.1f} |"
        )
    lines += [
        f"\n选定方案：`{summary['metadata']['chosen_top_crop_mode']}`（选择键：{summary['metadata']['selection_reason']}）。",
        "",
        "## 4. top_card_v3 改进与训练摘要",
        "",
    ]
    tr = summary["training"]["top_v3"]
    yl = summary["training"]["yolo_v3"]
    lines += [
        f"- 模板策略：真实全露角模板 {tr['n_real_templates']} 张（符号 {', '.join(tr['template_symbols'])}）；缺失模板符号 `{', '.join(tr['missing_template_symbols'])}` 全部用程序化标准牌面补齐（真实角标字形来源于 r01/r04/r05 手牌露出条，6/9 带防混淆下划线；万能/万能+4 用四色轮盘与四小牌+4 图案）。",
        f"- 16 类符号 train 覆盖：{tr['train_symbol_coverage']}；空类：{tr['empty_train_symbol_classes']}。",
        f"- 训练素材：real {tr['train_real']} + synth {tr['train_synth']}；val real {tr['val_real']} + synth {tr['val_synth']}。",
        f"- wild/wild4 训练集老师标签噪声审计：剔除 {tr['wild_dropped_train']} 行（仅 train），r03 val 保持原样；记录于 dataset_summary.json。",
        f"- top color head best ep{tr['color_best_epoch']} pos_acc={tr['color_val_acc']}；symbol head best ep{tr['symbol_best_epoch']} pos_acc={tr['symbol_val_acc']} macro={tr['symbol_macro']} unknown={tr['symbol_unknown_acc']}。",
        f"- r03 joint real (fixed crop for checkpoint eval): joint={tr['joint_real_accuracy']} symbol={tr['symbol_real_acc']} color={tr['color_real_acc']} unknown={tr['unknown_recall']}。",
        f"- YOLO11n 2 类（card_strip + top_card）：real train imgs={yl['real_images']} top boxes={yl['real_top_boxes']} hard={yl['hard_real_images']} synth={yl['synthetic_images']}；r03 val mAP50={yl['map50']} mAP50-95={yl['map50_95']}；ONNX {yl['onnx_mb']} MB；train {yl['train_time_s']}s。",
        "",
        "## 5. 100 次预热压测（r02 真实帧；compute P95<100ms，VRAM<200MB）",
        "",
        "| 项 | v2 Route B | v3 Route B |",
        "|---|---:|---:|",
        f"| compute P50/P95/P99 ms | {_ms_val(s2.get('compute_total'))} | {_ms_val(s3.get('compute_total'))} |",
        f"| with decode P50/P95/P99 ms | {_ms_val(s2.get('total_with_decode'))} | {_ms_val(s3.get('total_with_decode'))} |",
        f"| hand_strip_yolo P50/P95 ms | {_ms_val(s2.get('hand_strip_yolo'))} | {_ms_val(s3.get('hand_strip_yolo'))} |",
        f"| top_card_cls P50/P95 ms | {_ms_val(s2.get('top_card_cls'))} | {_ms_val(s3.get('top_card_cls'))} |",
        f"| pure ONNX inference P50/P95/P99 ms | {_ms_val(b2.get('yolo_pure_onnx_inference_ms'))} | {_ms_val(b3.get('yolo_pure_onnx_inference_ms'))} |",
        f"| VRAM alloc/max/alloc/reserved MB | {b2.get('vram', {}).get('allocated_mb')} / {b2.get('vram', {}).get('max_allocated_mb')} / {b2.get('vram', {}).get('reserved_mb')} | {b3.get('vram', {}).get('allocated_mb')} / {b3.get('vram', {}).get('max_allocated_mb')} / {b3.get('vram', {}).get('reserved_mb')} |",
        f"| budget pass (compute<100ms, vram<200MB) | {b2.get('compute_p95_under_100ms')} | {b3.get('compute_p95_under_100ms')} / {b3.get('vram_under_200mb')} |",
        "",
        "## 6. 顶牌错误图集与新输出",
        "",
    ]
    for s in summary["sheets"]:
        lines.append(f"- `{s['path']}` ({s['n_cards']} cards)")
    if summary.get("r02_top_diff_vs_v2"):
        d = summary["r02_top_diff_vs_v2"]
        lines += [
            "",
            f"- r02 top vs fused silver 相对 v2：修复 {d['fixed']} / 回退 {d['regressed']} / 仍错 {d['still_wrong']}。",
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(V3_EVAL_DIR))
    ap.add_argument("--ckpts", default=None)
    ap.add_argument("--n-runs", type=int, default=100)
    ap.add_argument("--skip-benchmark", action="store_true")
    ap.add_argument("--force-crop-mode", choices=["yolo", "seg", "fixed"], default=None)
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

    from track_a_v3.pipeline_v3 import TrackAV3Predictor

    pred = TrackAV3Predictor(
        hand_color_ckpt=ckpts["hand_color_ckpt"],
        hand_symbol_ckpt=ckpts["hand_symbol_ckpt"],
        top_color_ckpt=ckpts["top_color_ckpt"],
        top_symbol_ckpt=ckpts["top_symbol_ckpt"],
        yolo_onnx=ckpts["yolo_onnx"] if Path(ckpts["yolo_onnx"]).exists() else None,
        route="B",
        top_crop_mode="yolo",
        auto_penalty_on_plus2=False,  # frozen Gold-43/r02 offline benchmark compatibility
        enable_float_constraint=False,  # frozen offline benchmark (new runtime auto-float gate)
    )

    # r03 validation selection
    r03 = {}
    for mode in ("yolo", "seg", "fixed"):
        r03[mode] = evaluate_r03_validation(pred, mode)
        print(f"[r03-val] mode={mode} joint={r03[mode]['top_joint_accuracy']} ({r03[mode]['joint_correct']}/{r03[mode]['n_pos']}) sym={r03[mode]['top_symbol_accuracy']} unk={r03[mode]['unknown_recall']} det={r03[mode]['det_found_rate']}", flush=True)
    (out_dir / "r03_validation_selection.json").write_text(json.dumps(r03, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.force_crop_mode:
        chosen = args.force_crop_mode
        reason = "forced by CLI --force-crop-mode"
    else:
        def _key(m: str):
            x = r03[m]
            return (x["top_joint_accuracy"], x["top_symbol_accuracy"], x["unknown_recall"], -x["wall_ms_p95"])
        chosen = max(("yolo", "seg"), key=_key)
        reason = f"max (top_joint_accuracy, top_symbol_accuracy, unknown_recall, -wall_p95) on r03 real val; scores yolo={_key('yolo')} seg={_key('seg')}"
    pred.top_crop_mode = chosen
    print(f"[select] chosen top_crop_mode={chosen} reason={reason}", flush=True)

    # Gold evaluation
    gold_rows, gold_score = evaluate_gold_route(pred, gts, "B")
    _save_jsonl(out_dir / "predictions_gold43_routeB.jsonl", gold_rows)
    gold_preds = {r["image_id"]: r["prediction"] for r in gold_rows}
    print(f"[gold] v3 top={gold_score['top_card']['accuracy']} excl={gold_score['top_card']['excluding_g07_g09']['accuracy']} action={gold_score['action_type']['accuracy']} key={gold_score['key_hand_cards_exact']['accuracy']}", flush=True)

    # r02 evaluation
    r02_rows, r02_summ = evaluate_r02_route(pred, sources, "B")
    _save_jsonl(out_dir / "predictions_r02_routeB.jsonl", r02_rows)
    print(f"[r02] v3 count={r02_summ['hand_count_vs_ds_silver']['accuracy']} ge7={r02_summ['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy']} top={r02_summ['top_card_vs_fused_silver']['accuracy']}", flush=True)

    if args.skip_benchmark:
        bench = {"route": "B", "top_crop_mode": chosen, "stages": {}, "vram": {}}
        (out_dir / "latency_vram_benchmark_routeB.json").write_text(json.dumps(bench, indent=2), encoding="utf-8")
    else:
        bench = benchmark_route_v3(pred, sources, "B", out_dir / "latency_vram_benchmark_routeB.json", n_runs=args.n_runs)
    (out_dir / "latency_vram_benchmark.json").write_text(json.dumps(bench, ensure_ascii=False, indent=2), encoding="utf-8")

    # r02 top diff vs v2 (optional baseline directory)
    v2_r02_path = (V2_EVAL_DIR / "predictions_r02_routeB.jsonl") if V2_EVAL_DIR is not None else None
    diff = None
    if v2_r02_path is not None and v2_r02_path.exists():
        v2_rows = {json.loads(l)["image_id"]: json.loads(l) for l in v2_r02_path.read_text(encoding="utf-8").splitlines() if l.strip()}
        fixed = regressed = still_wrong = both_right = 0
        for r in r02_rows:
            iid = r["image_id"]
            gt = str(r["silver"].get("fused_top_card") or "未知")
            v3_ok = r["prediction"].get("top_card_label") == gt
            v2_ok = v2_rows.get(iid, {}).get("prediction", {}).get("top_card_label") == gt
            if v3_ok and v2_ok:
                both_right += 1
            elif v3_ok and not v2_ok:
                fixed += 1
            elif not v3_ok and v2_ok:
                regressed += 1
            else:
                still_wrong += 1
        diff = {"fixed": fixed, "regressed": regressed, "still_wrong": still_wrong, "both_right": both_right}
    print(f"[diff] v3 top vs v2 on r02: {diff}", flush=True)

    # v2 baseline summary (optional; set TRACK_A_V2_EVAL_DIR to include it)
    v2_baseline = None
    if V2_EVAL_DIR is not None and (V2_EVAL_DIR / "summary.json").exists():
        v2_sum = json.loads((V2_EVAL_DIR / "summary.json").read_text(encoding="utf-8"))
        v2_baseline = {
            "gold": v2_sum["gold"]["routeB"],
            "r02": v2_sum["r02"]["routeB"],
            "benchmark": v2_sum["benchmark"]["chosen"],
        }
    else:
        print("[baseline] v2 baseline not available (set TRACK_A_V2_EVAL_DIR to include comparison)", flush=True)

    # Training summaries
    top_s = json.loads((V3_TRAIN_DIR / "top_v3/top_v3_summary.json").read_text(encoding="utf-8"))
    top_ds = json.loads((V3_TRAIN_DIR / "top_v3/dataset/dataset_summary.json").read_text(encoding="utf-8"))
    yolo_s = json.loads((V3_TRAIN_DIR / "yolo/training_summary.json").read_text(encoding="utf-8"))
    yolo_ds = json.loads((V3_TRAIN_DIR / "yolo_dataset/dataset_summary.json").read_text(encoding="utf-8"))
    rv = top_s["joint_val"]["real_r03"]
    top_train = {
        "n_real_templates": top_ds["template_policy"]["n_real_templates"],
        "template_symbols": top_ds["template_policy"]["real_template_symbols"],
        "missing_template_symbols": top_ds["template_policy"]["missing_template_symbols"],
        "procedural_supplement_symbols": top_ds["template_policy"]["procedural_supplement_symbols"],
        "train_symbol_coverage": top_ds["all_16_symbol_coverage"]["train_counts"],
        "empty_train_symbol_classes": top_ds["all_16_symbol_coverage"]["empty_train"],
        "train_real": top_ds["train_real"]["n"],
        "train_synth": top_ds["train_synth"]["n"],
        "val_real": top_ds["val_real"]["n"],
        "val_synth": top_ds["val_synth"]["n"],
        "wild_dropped_train": len(top_ds["wild_train_audit"]["dropped_train_rows"]),
        "wild_dropped_ids": top_ds["wild_train_audit"]["dropped_train_rows"],
        "color_best_epoch": top_s["color_head"]["best"]["epoch"],
        "color_val_acc": top_s["color_head"]["best"]["metrics"]["val_color_acc_pos"],
        "color_time_s": top_s["color_head"]["train_time_s"],
        "color_vram_mb": top_s["color_head"]["peak_vram_alloc_mb"],
        "symbol_best_epoch": top_s["symbol_head"]["best"]["epoch"],
        "symbol_val_acc": top_s["symbol_head"]["best"]["metrics"]["val_symbol_acc_pos"],
        "symbol_macro": top_s["symbol_head"]["best"]["metrics"]["val_macro_recall_present"],
        "symbol_unknown_acc": top_s["symbol_head"]["best"]["metrics"]["val_unknown_acc"],
        "symbol_time_s": top_s["symbol_head"]["train_time_s"],
        "symbol_vram_mb": top_s["symbol_head"]["peak_vram_alloc_mb"],
        "joint_real_accuracy": rv["joint_accuracy"],
        "symbol_real_acc": rv["symbol_accuracy"],
        "color_real_acc": rv["color_accuracy"],
        "unknown_recall": rv["unknown_recall"],
    }
    yolo_train = {
        "real_images": yolo_ds["train"]["real_images"],
        "real_hand_boxes": yolo_ds["train"]["real_hand_boxes"],
        "real_top_boxes": yolo_ds["train"]["real_top_boxes"],
        "hard_real_images": yolo_ds["train"]["hard_real_images"],
        "synthetic_images": yolo_ds["train"]["synthetic_images"],
        "top_seg_ok": yolo_ds["top_box_segmentation"]["train_real_segment_ok"],
        "top_seg_fallback": yolo_ds["top_box_segmentation"]["train_real_fallback"],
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
        "per_class": yolo_s["val_r03_real"].get("per_class"),
        "onnx": yolo_s["onnx"],
        "onnx_mb": yolo_s["onnx_mb"],
    }

    selected_r03 = r03[chosen]
    sheets = build_v3_sheets(out_dir, gts, gold_preds, gold_score, r02_rows, selected_r03)
    sha_after = audit_gold()
    if sha_before != sha_after or sha_after != GOLD_SHA_EXPECTED:
        raise RuntimeError(f"frozen gold changed! before={sha_before} after={sha_after}")
    summary = {
        "metadata": {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gold_sha_before": sha_before,
            "gold_sha_after": sha_after,
            "gold_unchanged": sha_before == sha_after == GOLD_SHA_EXPECTED,
            "chosen_top_crop_mode": chosen,
            "selection_reason": reason,
            "checkpoints": {k: str(v) for k, v in ckpts.items()},
            "leakage_guard": "r02/Gold-43 excluded from train/templates/threshold tuning; crop scheme selected only on r03 val",
        },
        "training": {"top_v3": top_train, "yolo_v3": yolo_train},
        "r03_validation": r03,
        "gold": {"routeB": gold_score},
        "r02": {"routeB": r02_summ},
        "r02_top_diff_vs_v2": diff,
        "benchmark": {"chosen": bench},
        "v2_baseline": v2_baseline,
        "sheets": sheets,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_report(summary)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    print(f"[done] report -> {out_dir / 'report.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
