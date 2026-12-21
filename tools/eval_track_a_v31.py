#!/usr/bin/env python3
"""Offline zero-leakage evaluation for Track A v3.1 Hybrid.

v3.1 Hybrid = v2 dedicated hand_strip_yolo (wide-hand boxes) + v3 two-class
YOLO top_card localisation + v3 top color/symbol heads + v2 hand heads.
Evaluates only frozen Gold-43 and r02 holdout (no training / threshold tuning).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.eval_track_a_v1 import audit_gold, load_gold, pct
from tools.eval_track_a_v2 import _load_r02_sources, _save_jsonl, evaluate_gold_route, evaluate_r02_route
from tools.eval_track_a_v3 import (
    DEFAULT_CKPTS as V3_CKPTS,
    _fmt_rate,
    _ms_val,
    benchmark_route_v3,
)

V2_EVAL_DIR = Path(os.environ["TRACK_A_V2_EVAL_DIR"]) if os.environ.get("TRACK_A_V2_EVAL_DIR") else None
V3_EVAL_DIR = Path(os.environ["TRACK_A_V3_EVAL_DIR"]) if os.environ.get("TRACK_A_V3_EVAL_DIR") else None
V31_EVAL_DIR = Path(os.environ["TRACK_A_V31_EVAL_DIR"]) if os.environ.get("TRACK_A_V31_EVAL_DIR") else (ROOT / "runs/eval_track_a_v31")
V2_TRAIN_DIR = ROOT / "runs/track_a_v2_train_20261218"


def _render_report_no_baselines(summary: dict) -> str:
    g = summary["gold"]
    r = summary["r02"]
    b = summary["benchmark"]
    return "\n".join([
        "# Track A v3.1 Hybrid 评测报告（离线零泄漏，Gold-43 + r02）",
        "",
        f"- 生成时间：{summary['metadata']['timestamp']}",
        f"- Gold SHA256 前后一致：`{summary['metadata']['gold_unchanged']}` (`{summary['metadata']['gold_sha_after']}`)",
        "- v2/v3 基线目录未提供（可设置 `TRACK_A_V2_EVAL_DIR` / `TRACK_A_V3_EVAL_DIR` 后重跑以生成对比报告）。",
        "",
        "## Gold-43（v3.1 Hybrid）",
        "",
        f"- Top strict: {pct(g['top_card']['accuracy'])} ({g['top_card']['correct']}/{g['top_card']['n']})",
        f"- Action type: {pct(g['action_type']['accuracy'])} ({g['action_type']['correct']}/{g['action_type']['n']})",
        f"- Key hand exact: {pct(g['key_hand_cards_exact']['accuracy'])} ({g['key_hand_cards_exact']['correct']}/{g['key_hand_cards_exact']['n']})",
        f"- Effective color: {pct(g['effective_color']['accuracy'])} ({g['effective_color']['correct']}/{g['effective_color']['n']})",
        "",
        "## r02（v3.1 Hybrid）",
        "",
        f"- Hand count all: {_fmt_rate(r['hand_count_vs_ds_silver'])}",
        f"- Hand count DS>=7 wide: {_fmt_rate(r['hand_count_vs_ds_silver']['ds_ge7_wide'])}",
        f"- Aligned key hand: {_fmt_rate(r['aligned_key_hand_vs_ds_silver']['aligned_with_cards'])}",
        f"- Top card vs fused silver: {_fmt_rate(r['top_card_vs_fused_silver'])}",
        f"- compute P50/P95/P99 ms: {_ms_val(b.get('stages', {}).get('compute_total'))}",
        f"- budget pass compute<100ms / VRAM<200MB: {b.get('compute_p95_under_100ms')} / {b.get('vram_under_200mb')}",
    ]) + "\n"


def _render_report(summary: dict) -> str:
    if not summary.get("baselines"):
        return _render_report_no_baselines(summary)
    v2g = summary["baselines"]["v2"]["gold"]
    v3g = summary["baselines"]["v3"]["gold"]
    hg = summary["gold"]
    v2r = summary["baselines"]["v2"]["r02"]
    v3r = summary["baselines"]["v3"]["r02"]
    hr = summary["r02"]
    b2 = summary["baselines"]["v2"]["benchmark"]
    b3 = summary["baselines"]["v3"]["benchmark"]
    bh = summary["benchmark"]
    lines = [
        "# Track A v3.1 Hybrid 评测报告（离线零泄漏，Gold-43 + r02）",
        "",
        f"- 生成时间：{summary['metadata']['timestamp']}",
        f"- 结构：v2 专用 hand_strip_yolo（宽手牌框）+ v3 top_card_yolo 定位 + v3 顶牌 heads + v2 手牌 heads",
        f"- Gold SHA256 前后一致：`{summary['metadata']['gold_unchanged']}` (`{summary['metadata']['gold_sha_after']}`)",
        "- r02/Gold-43 仅评估，不进入训练/模板/阈值调优。",
        "",
        "## 1. Gold-43 对比",
        "",
        "| 指标 | v2 Route B | v3 Route B | v3.1 Hybrid |",
        "|---|---:|---:|---:|",
    ]
    rows = [
        ("Top card strict (all 36)", "top_card", lambda x: x["top_card"]["accuracy"]),
        ("Top card excl typo g07/g09", "top_card", lambda x: x["top_card"]["excluding_g07_g09"]["accuracy"]),
        ("Action type", "action_type", lambda x: x["action_type"]["accuracy"]),
        ("Coord hit", "coord_hit_rate", lambda x: x["coord_hit_rate"]["accuracy"]),
        ("Key hand cards exact", "key_hand_cards_exact", lambda x: x["key_hand_cards_exact"]["accuracy"]),
        ("Hand count", "hand_count", lambda x: x["hand_count"]["accuracy"]),
        ("Effective color", "effective_color", lambda x: x["effective_color"]["accuracy"]),
        ("UI state", "ui_state", lambda x: x["ui_state"]["accuracy"]),
        ("Fence compliance", "fence_compliance", lambda x: x["fence_compliance"]["accuracy"]),
        ("Protocol compliance", "protocol_compliance", lambda x: x["protocol_compliance"]["accuracy"]),
    ]
    for label, _, fn in rows:
        lines.append(f"| {label} | {pct(fn(v2g))} | {pct(fn(v3g))} | {pct(fn(hg))} |")
    lines += [
        "",
        f"- Gold top strict: v2 {v2g['top_card']['correct']}/{v2g['top_card']['n']} -> v3 {v3g['top_card']['correct']}/{v3g['top_card']['n']} -> v3.1 {hg['top_card']['correct']}/{hg['top_card']['n']}",
        f"- Gold key hand: v2 {v2g['key_hand_cards_exact']['correct']}/{v2g['key_hand_cards_exact']['n']} -> v3 {v3g['key_hand_cards_exact']['correct']}/{v3g['key_hand_cards_exact']['n']} -> v3.1 {hg['key_hand_cards_exact']['correct']}/{hg['key_hand_cards_exact']['n']}",
        f"- Gold effective color: v2 {v2g['effective_color']['correct']}/{v2g['effective_color']['n']} -> v3 {v3g['effective_color']['correct']}/{v3g['effective_color']['n']} -> v3.1 {hg['effective_color']['correct']}/{hg['effective_color']['n']}",
        "",
        "## 2. r02 107 帧对比（vs DS/fused silver）",
        "",
        "| 指标 | v2 Route B | v3 Route B | v3.1 Hybrid |",
        "|---|---:|---:|---:|",
    ]

    def line(label, a, b, c):
        lines.append(f"| {label} | {a} | {b} | {c} |")

    line("Hand count all", _fmt_rate(v2r["hand_count_vs_ds_silver"]), _fmt_rate(v3r["hand_count_vs_ds_silver"]), _fmt_rate(hr["hand_count_vs_ds_silver"]))
    line("Hand count DS>=7 wide", _fmt_rate(v2r["hand_count_vs_ds_silver"]["ds_ge7_wide"]), _fmt_rate(v3r["hand_count_vs_ds_silver"]["ds_ge7_wide"]), _fmt_rate(hr["hand_count_vs_ds_silver"]["ds_ge7_wide"]))
    line("Aligned key hand", _fmt_rate(v2r["aligned_key_hand_vs_ds_silver"]["aligned_with_cards"]), _fmt_rate(v3r["aligned_key_hand_vs_ds_silver"]["aligned_with_cards"]), _fmt_rate(hr["aligned_key_hand_vs_ds_silver"]["aligned_with_cards"]))
    line("Aligned key DS>=7", _fmt_rate(v2r["aligned_key_hand_vs_ds_silver"]["aligned_ge7_wide"]), _fmt_rate(v3r["aligned_key_hand_vs_ds_silver"]["aligned_ge7_wide"]), _fmt_rate(hr["aligned_key_hand_vs_ds_silver"]["aligned_ge7_wide"]))
    line("Top card vs fused silver", _fmt_rate(v2r["top_card_vs_fused_silver"]), _fmt_rate(v3r["top_card_vs_fused_silver"]), _fmt_rate(hr["top_card_vs_fused_silver"]))
    line("Top card vs DS raw silver", _fmt_rate(v2r.get("top_card_vs_ds_raw_silver")), _fmt_rate(v3r.get("top_card_vs_ds_raw_silver")), _fmt_rate(hr.get("top_card_vs_ds_raw_silver")))
    for key, label in (("color", "Positionwise color"), ("symbol", "Positionwise symbol"), ("joint", "Positionwise joint")):
        line(label, _fmt_rate(v2r.get("aligned_card_positionwise", {}).get(key, {})), _fmt_rate(v3r.get("aligned_card_positionwise", {}).get(key, {})), _fmt_rate(hr.get("aligned_card_positionwise", {}).get(key, {})))
    line("Fence compliance", _fmt_rate(v2r["fence"], False), _fmt_rate(v3r["fence"], False), _fmt_rate(hr["fence"], False))
    line("Coord hit", _fmt_rate(v2r["coord_hit"], False), _fmt_rate(v3r["coord_hit"], False), _fmt_rate(hr["coord_hit"], False))
    lines += [
        "",
        "## 3. 100 次预热压测（r02 真实帧；compute P95<100ms，VRAM<200MB）",
        "",
        "| 项 | v2 Route B | v3 Route B | v3.1 Hybrid |",
        "|---|---:|---:|---:|",
        f"| compute P50/P95/P99 ms | {_ms_val(b2.get('stages', {}).get('compute_total'))} | {_ms_val(b3.get('stages', {}).get('compute_total'))} | {_ms_val(bh.get('stages', {}).get('compute_total'))} |",
        f"| with decode P50/P95/P99 ms | {_ms_val(b2.get('stages', {}).get('total_with_decode'))} | {_ms_val(b3.get('stages', {}).get('total_with_decode'))} | {_ms_val(bh.get('stages', {}).get('total_with_decode'))} |",
        f"| hand_strip_yolo P50/P95 ms | {_ms_val(b2.get('stages', {}).get('hand_strip_yolo'))} | {_ms_val(b3.get('stages', {}).get('hand_strip_yolo'))} | {_ms_val(bh.get('stages', {}).get('hand_strip_yolo'))} |",
        f"| top_card_yolo P50/P95 ms | {_ms_val(b2.get('stages', {}).get('top_card_yolo'))} | {_ms_val(b3.get('stages', {}).get('top_card_yolo'))} | {_ms_val(bh.get('stages', {}).get('top_card_yolo'))} |",
        f"| top_card_cls P50/P95 ms | {_ms_val(b2.get('stages', {}).get('top_card_cls'))} | {_ms_val(b3.get('stages', {}).get('top_card_cls'))} | {_ms_val(bh.get('stages', {}).get('top_card_cls'))} |",
        f"| VRAM alloc/max/alloc/reserved MB | {b2.get('vram', {}).get('allocated_mb')} / {b2.get('vram', {}).get('max_allocated_mb')} / {b2.get('vram', {}).get('reserved_mb')} | {b3.get('vram', {}).get('allocated_mb')} / {b3.get('vram', {}).get('max_allocated_mb')} / {b3.get('vram', {}).get('reserved_mb')} | {bh.get('vram', {}).get('allocated_mb')} / {bh.get('vram', {}).get('max_allocated_mb')} / {bh.get('vram', {}).get('reserved_mb')} |",
        f"| budget pass compute<100ms / VRAM<200MB | {b2.get('compute_p95_under_100ms')} / {b2.get('vram_under_200mb')} | {b3.get('compute_p95_under_100ms')} / {b3.get('vram_under_200mb')} | {bh.get('compute_p95_under_100ms')} / {bh.get('vram_under_200mb')} |",
        "",
        "## 4. 目标校验",
        "",
        f"- r02 wide-hand DS>=7 accuracy: v2 {pct(v2r['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy'])} ; v3 {pct(v3r['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy'])} ; v3.1 {pct(hr['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy'])} (target >=90%) => {hr['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy'] >= 0.90}",
        f"- v3 top gain retained on r02: v2 {pct(v2r['top_card_vs_fused_silver']['accuracy'])} ; v3 {pct(v3r['top_card_vs_fused_silver']['accuracy'])} ; v3.1 {pct(hr['top_card_vs_fused_silver']['accuracy'])}",
        f"- compute P95 <100ms: {bh.get('compute_p95_under_100ms')} ({_ms_val(bh.get('stages', {}).get('compute_total'))})",
        f"- VRAM <200MB: {bh.get('vram_under_200mb')} (reserved {bh.get('vram', {}).get('reserved_mb')} MB)",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(V31_EVAL_DIR))
    ap.add_argument("--n-runs", type=int, default=100)
    ap.add_argument("--skip-benchmark", action="store_true")
    args = ap.parse_args(argv)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sha_before = audit_gold()
    gts = load_gold()
    sources = _load_r02_sources()

    from track_a_v3.pipeline_v3 import TrackAV3Predictor

    pred = TrackAV3Predictor(
        hand_color_ckpt=V3_CKPTS["hand_color_ckpt"],
        hand_symbol_ckpt=V3_CKPTS["hand_symbol_ckpt"],
        top_color_ckpt=V3_CKPTS["top_color_ckpt"],
        top_symbol_ckpt=V3_CKPTS["top_symbol_ckpt"],
        yolo_onnx=V3_CKPTS["yolo_onnx"],
        hand_yolo_onnx=V2_TRAIN_DIR / "yolo/hand_strip_yolo.onnx",
        route="B",
        top_crop_mode="yolo",
        auto_penalty_on_plus2=False,  # frozen Gold-43/r02 offline benchmark compatibility
        enable_float_constraint=False,  # frozen offline benchmark (new runtime auto-float gate)
    )
    pred.reset_stream_state()

    gold_rows, gold_score = evaluate_gold_route(pred, gts, "B")
    _save_jsonl(out_dir / "predictions_gold43_routeB.jsonl", gold_rows)
    print(f"[gold v3.1] top={gold_score['top_card']['accuracy']} excl={gold_score['top_card']['excluding_g07_g09']['accuracy']} action={gold_score['action_type']['accuracy']} key={gold_score['key_hand_cards_exact']['accuracy']} color={gold_score['effective_color']['accuracy']}", flush=True)

    pred.reset_stream_state()
    r02_rows, r02_summ = evaluate_r02_route(pred, sources, "B")
    _save_jsonl(out_dir / "predictions_r02_routeB.jsonl", r02_rows)
    print(f"[r02 v3.1] count={r02_summ['hand_count_vs_ds_silver']['accuracy']} ge7={r02_summ['hand_count_vs_ds_silver']['ds_ge7_wide']['accuracy']} aligned_key={r02_summ['aligned_key_hand_vs_ds_silver']['aligned_with_cards']['accuracy']} top={r02_summ['top_card_vs_fused_silver']['accuracy']}", flush=True)

    if args.skip_benchmark:
        bench = {"route": "B", "top_crop_mode": "yolo", "stages": {}, "vram": {}}
        (out_dir / "latency_vram_benchmark_routeB.json").write_text(json.dumps(bench, indent=2), encoding="utf-8")
    else:
        bench = benchmark_route_v3(pred, sources, "B", out_dir / "latency_vram_benchmark_routeB.json", n_runs=args.n_runs)
        print(f"[bench v3.1] compute={bench['stages']['compute_total']['p50_ms']}/{bench['stages']['compute_total']['p95_ms']}ms with_decode={bench['stages']['total_with_decode']['p50_ms']}/{bench['stages']['total_with_decode']['p95_ms']}ms vram_reserved={bench['vram'].get('reserved_mb')}MB", flush=True)
    (out_dir / "latency_vram_benchmark.json").write_text(json.dumps(bench, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "r02_summary.json").write_text(json.dumps(r02_summ, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "gold_summary.json").write_text(json.dumps(gold_score, ensure_ascii=False, indent=2), encoding="utf-8")

    v2_path = (V2_EVAL_DIR / "summary.json") if V2_EVAL_DIR is not None else None
    v3_path = (V3_EVAL_DIR / "summary.json") if V3_EVAL_DIR is not None else None
    baselines = None
    if v2_path is not None and v2_path.exists() and v3_path is not None and v3_path.exists():
        v2_sum = json.loads(v2_path.read_text(encoding="utf-8"))
        v3_sum = json.loads(v3_path.read_text(encoding="utf-8"))
        baselines = {
            "v2": {"gold": v2_sum["gold"]["routeB"], "r02": v2_sum["r02"]["routeB"], "benchmark": v2_sum["benchmark"]["chosen"]},
            "v3": {"gold": v3_sum["gold"]["routeB"], "r02": v3_sum["r02"]["routeB"], "benchmark": v3_sum["benchmark"]["chosen"]},
        }
    else:
        print("[baseline] v2/v3 baselines not available (set TRACK_A_V2_EVAL_DIR and TRACK_A_V3_EVAL_DIR to include comparison)", flush=True)
    summary = {
        "metadata": {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gold_sha_before": sha_before,
            "gold_sha_after": audit_gold(),
            "gold_unchanged": audit_gold() == sha_before,
            "note": "Gold-43 + r02 zero-leakage offline evaluation; runtime stream stabilisers disabled.",
        },
        "gold": gold_score,
        "r02": r02_summ,
        "benchmark": bench,
        "baselines": baselines,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "report.md").write_text(_render_report(summary), encoding="utf-8")
    print(f"[done] -> {out_dir / 'report.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
