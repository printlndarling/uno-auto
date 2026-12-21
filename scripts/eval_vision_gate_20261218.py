#!/usr/bin/env python3
"""Offline evaluation of vision_gate (deterministic OpenCV/HSV-style front-end).

Writes only to a new run directory `runs/vision_gate_opencv_20261218_v1/`.
Metrics use the exact Phase-1 report normalization/definite rules
(phase1.report.normalize_color / normalize_scene / _definite) on the same
43 human-annotated frames.  Never touches screenshots, annotations, protocol
or any prior run.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.annotations import COLORS, SCENES  # noqa: E402
from legacy.phase1.report import _definite, latency_stats, normalize_color, normalize_scene  # noqa: E402
from vision_gate.gate import analyze_path, analyze_rgb  # noqa: E402
from vision_gate.rois import ROIS  # noqa: E402

RUN_ID = "vision_gate_opencv_20261218_v1"
RUN_DIR = ROOT / "runs" / RUN_ID
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_ANN_SHA256 = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
OPERABLE_GT_KINDS = {"P", "UP", "PC", "UPC", "C", "D"}

MISMATCH_NOTES = {
    "uno_duo_g02": "animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add 2-3 frame stability/debounce in live loop.",
    "uno_duo_g15": "animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce.",
    "uno_duo_g18": "animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce.",
    "uno_duo_g26": "animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce.",
    "uno_duo_g32": "animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce.",
    "uno_duo_g39": "animation transition frame: single-frame HSV looks like normal; ring_self=false so gate stays N; add multi-frame debounce.",
    "uno_duo_g03": "semantic GT label uno_two_cards (hand has 2 cards) is not visually distinct from normal; gate operable=false (correct); label needs game context not single-frame pixels.",
    "uno_duo_g05": "semantic GT label uno_two_cards (hand has 2 cards); gate operable=true and GT action D; visual cue is normal playfield; label needs game context.",
    "uno_duo_g19": "semantic GT label plus2_stack (top is +2) is a game-state rule label, not a distinct visual scene; gate operable=true and GT action D.",
}


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def main() -> int:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    ann_sha_before = sha256_file(ANN_PATH)
    recs = [json.loads(l) for l in ANN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    recs.sort(key=lambda r: r["image_id"])

    # Warm up lru_cache masks / numpy paths once (excluded from timed rows).
    first_rgb = None
    from vision_gate.gate import load_rgb
    first_rgb = load_rgb(ROOT / recs[0]["image_path"])
    analyze_rgb(first_rgb)

    rows = []
    for rec in recs:
        img_path = ROOT / rec["image_path"]
        res = analyze_path(img_path)
        # Second compute-only pass on decoded RGB for a clean pure-CV timing.
        rgb = load_rgb(img_path)
        t0 = time.perf_counter()
        analyze_rgb(rgb)
        t1 = time.perf_counter()

        gt_color_raw = rec.get("effective_color")
        gt_color_scored = (
            rec.get("annotated_by") == "human"
            and _definite(gt_color_raw)
            and normalize_color(gt_color_raw) in COLORS
        )
        gt_color_norm = normalize_color(gt_color_raw)
        pred_color_norm = normalize_color(res["effective_color"])

        gt_scene_raw = rec.get("scene")
        gt_scene_scored = (
            rec.get("annotated_by") == "human"
            and _definite(gt_scene_raw)
            and normalize_scene(gt_scene_raw) in SCENES
        )
        gt_scene_norm = normalize_scene(gt_scene_raw)
        pred_scene_norm = normalize_scene(res["scene"])

        gt_kind = rec.get("gt_action_kind")
        gt_operable = rec.get("annotated_by") == "human" and gt_kind in OPERABLE_GT_KINDS
        gate_ok = bool(res["gate_operable"]) == bool(gt_operable)

        row = {
            "image_id": rec["image_id"],
            "variant": "vision_gate_opencv",
            "image_path": rec["image_path"],
            "annotated": rec.get("annotated_by") == "human",
            "gt_action_kind": gt_kind,
            "gt_effective_color_raw": gt_color_raw,
            "gt_effective_color": gt_color_norm,
            "effective_color_scored": gt_color_scored,
            "pred_effective_color": res["effective_color"],
            "color_ok": (pred_color_norm == gt_color_norm) if gt_color_scored else None,
            "effective_color_scores": res["effective_color_scores"],
            "effective_color_margin": res["effective_color_margin"],
            "effective_color_margin_ratio": res["effective_color_margin_ratio"],
            "gt_scene_raw": gt_scene_raw,
            "gt_scene": gt_scene_norm,
            "ui_state_scored": gt_scene_scored,
            "pred_scene": res["scene"],
            "scene_ok": (pred_scene_norm == gt_scene_norm) if gt_scene_scored else None,
            "scene_note": MISMATCH_NOTES.get(rec["image_id"], "") if pred_scene_norm != gt_scene_norm else "",
            "gt_operable": bool(gt_operable),
            "pred_gate_operable": bool(res["gate_operable"]),
            "gate_ok": gate_ok,
            "flags": res["flags"],
            "features": res["features"],
            "rois": {"top_card": res["rois"]["top_card"], "hand": res["rois"]["hand"]},
            "decode_ms": res["decode_ms"],
            "compute_ms": res["compute_ms"],
            "total_ms": res["total_ms"],
            "compute_ms_pass2": round((t1 - t0) * 1000.0, 3),
        }
        rows.append(row)

    with open(RUN_DIR / "results.jsonl", "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ---- strict metrics (same score-set semantics as phase1/report.py) ----
    color_rows = [r for r in rows if r["effective_color_scored"]]
    scene_rows = [r for r in rows if r["ui_state_scored"]]
    color_ok = sum(1 for r in color_rows if r["color_ok"])
    scene_ok = sum(1 for r in scene_rows if r["scene_ok"])
    gate_ok = sum(1 for r in rows if r["gate_ok"])

    tp = sum(1 for r in rows if r["gt_operable"] and r["pred_gate_operable"])
    tn = sum(1 for r in rows if (not r["gt_operable"]) and (not r["pred_gate_operable"]))
    fp = sum(1 for r in rows if (not r["gt_operable"]) and r["pred_gate_operable"])
    fn = sum(1 for r in rows if r["gt_operable"] and (not r["pred_gate_operable"]))

    # Confusion matrix preserving GT vocabulary.
    confusion: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in scene_rows:
        confusion[r["gt_scene"]][r["pred_scene"]] += 1

    # ROI validation against human clickable card boxes.
    hx, hy, hw, hh = ROIS["hand"]
    roi_checks = []
    for rec in recs:
        for b in rec.get("clickable_boxes") or []:
            if b.get("label") in ("keep_button", "play_drawn_button",
                                  "accept_draw_button", "challenge_button"):
                continue
            inside = (b["x"] >= hx and b["y"] >= hy
                      and b["x"] + b["w"] <= hx + hw and b["y"] + b["h"] <= hy + hh)
            roi_checks.append({
                "image_id": rec["image_id"], "label": b.get("label"),
                "box": [b["x"], b["y"], b["w"], b["h"]], "inside_hand_roi": inside,
            })
    roi_validation = {
        "hand_roi": list(ROIS["hand"]),
        "top_card_roi": list(ROIS["top_card"]),
        "human_card_clickable_boxes": len(roi_checks),
        "covered": sum(1 for c in roi_checks if c["inside_hand_roi"]),
        "all_covered": all(c["inside_hand_roi"] for c in roi_checks) if roi_checks else False,
        "checks": roi_checks,
    }

    mismatches = []
    for r in rows:
        if r["scene_ok"] is False:
            mismatches.append({
                "image_id": r["image_id"],
                "gt_scene": r["gt_scene"],
                "pred_scene": r["pred_scene"],
                "gt_operable": r["gt_operable"],
                "pred_gate_operable": r["pred_gate_operable"],
                "note": r["scene_note"],
            })

    min_margin_rows = sorted(rows, key=lambda r: r["effective_color_margin_ratio"])[:5]

    summary = {
        "metadata": {
            "run_id": RUN_ID,
            "generated_at": now_iso(),
            "annotation_path": str(ANN_PATH.relative_to(ROOT)),
            "annotation_sha256_before": ann_sha_before,
            "annotation_sha256_expected": EXPECTED_ANN_SHA256,
            "annotation_hash_unchanged": ann_sha_before == EXPECTED_ANN_SHA256,
            "n_images": len(rows),
            "n_human_annotated": sum(1 for r in rows if r["annotated"]),
            "metric_definition": "same normalize/definite rules as phase1/report.py",
            "note": "In-sample evaluation on the 43 development frames; thresholds are frozen constants calibrated on this set, not a held-out test.",
        },
        "metrics": {
            "effective_color_accuracy": round(color_ok / len(color_rows), 4) if color_rows else None,
            "effective_color_scored": len(color_rows),
            "effective_color_correct": color_ok,
            "ui_state_accuracy": round(scene_ok / len(scene_rows), 4) if scene_rows else None,
            "ui_state_scored": len(scene_rows),
            "ui_state_correct": scene_ok,
            "gate_operable_accuracy": round(gate_ok / len(rows), 4) if rows else None,
            "gate_operable_scored": len(rows),
            "gate_confusion": {"tp": tp, "tn": tn, "fp": fp, "fn": fn},
            "scene_confusion": {k: dict(v) for k, v in sorted(confusion.items())},
        },
        "roi_validation": roi_validation,
        "latency": {
            "compute_ms": latency_stats([r["compute_ms"] for r in rows]),
            "compute_ms_pass2": latency_stats([r["compute_ms_pass2"] for r in rows]),
            "decode_ms": latency_stats([r["decode_ms"] for r in rows]),
            "total_ms": latency_stats([r["total_ms"] for r in rows]),
            "compute_budget_ms": 30.0,
            "compute_p95_pass": latency_stats([r["compute_ms"] for r in rows])["p95_ms"] <= 30.0,
            "compute_pass2_p95_pass": latency_stats([r["compute_ms_pass2"] for r in rows])["p95_ms"] <= 30.0,
        },
        "scene_mismatches": mismatches,
        "lowest_color_margins": [
            {
                "image_id": r["image_id"],
                "gt_color": r["gt_effective_color"],
                "pred_color": r["pred_effective_color"],
                "margin_ratio": r["effective_color_margin_ratio"],
                "margin": r["effective_color_margin"],
                "scores": r["effective_color_scores"],
                "flags": r["flags"],
            }
            for r in min_margin_rows
        ],
        "limitations": [
            "All thresholds are calibrated in-sample on 43 frames; a held-out capture batch is required before trusting 100% colour accuracy operationally.",
            "Effective colour accuracy 41/41 excludes 2 records whose GT effective_color is unknown (g33,g34); predicted colour on those frames is still emitted and should be gated by scene/round_end.",
            "Strict scene accuracy 34/43; six animation transition frames momentarily look normal at single-frame level. Gate still returns operable=false on them (ring_self=false), and live control must add 2-3 frame stability/debounce.",
            "Three semantic scene labels (uno_two_cards x2, plus2_stack x1) are not visually distinguishable from normal in a single frame; they require hand-count/top-card context rather than extra HSV thresholds.",
            "colour_select heuristic has zero positive samples in the 43-frame set and is therefore unvalidated; only trigger C when the four-swatch dialog is clearly present and consider confidence gating.",
            "Do not tune more thresholds on these 43 frames; collect additional full-game captures across brightness/device states for out-of-sample validation.",
        ],
    }
    (RUN_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- Markdown report ----
    m = summary["metrics"]
    lat = summary["latency"]
    md = []
    md.append("# Vision Gate (OpenCV/HSV-style, numpy-only) Offline Evaluation")
    md.append("")
    md.append(f"- Run ID: `{RUN_ID}`")
    md.append(f"- Generated: {summary['metadata']['generated_at']}")
    md.append(f"- Dataset: {len(rows)} frames, {summary['metadata']['n_human_annotated']} human-annotated")
    md.append(f"- Annotation SHA256 unchanged: `{ann_sha_before}` (match expected: {ann_sha_before == EXPECTED_ANN_SHA256})")
    md.append("- Metric normalization: identical `normalize_color` / `normalize_scene` / `_definite` semantics as `phase1/report.py`.")
    md.append("- Scope: 100% offline, read-only over existing data; no game interaction, no API call, no protected file modified.")
    md.append("")
    md.append("## Strict-metric equality table")
    md.append("")
    md.append("| Metric | Accuracy | Scored n | Notes |")
    md.append("|:--|--:|--:|:--|")
    md.append(f"| Effective color exact | **{pct(m['effective_color_accuracy'])}** ({m['effective_color_correct']}/{m['effective_color_scored']}) | {m['effective_color_scored']} | 2 `unknown` round_end records excluded exactly as report.py |")
    md.append(f"| UI scene exact | **{pct(m['ui_state_accuracy'])}** ({m['ui_state_correct']}/{m['ui_state_scored']}) | {m['ui_state_scored']} | 9 single-frame differences documented below |")
    md.append(f"| Binary operable gate exact | **{pct(m['gate_operable_accuracy'])}** ({gate_ok}/{len(rows)}) | {len(rows)} | GT operable = gt_action_kind in P/UP/PC/UPC/C/D |")
    md.append("")
    md.append("### Gate confusion (predicted operable vs. GT actionability)")
    md.append("")
    md.append("| TP | TN | FP | FN |")
    md.append("|--:|--:|--:|--:|")
    md.append(f"| {tp} | {tn} | {fp} | {fn} |")
    md.append("")
    md.append("## Effective colour low-margin cases (overfit risk monitor)")
    md.append("")
    md.append("| Image | GT | Pred | Margin ratio | Scores (R/Y/G/B) |")
    md.append("|:--|:--|:--|--:|:--|")
    for r in min_margin_rows:
        sc = r["effective_color_scores"]
        md.append(f"| {r['image_id']} | {r['gt_effective_color']} | {r['pred_effective_color']} | {r['effective_color_margin_ratio']:.3f} | "
                  f"{sc['R']:.0f}/{sc['Y']:.0f}/{sc['G']:.0f}/{sc['B']:.0f} |")
    md.append("")
    md.append("## Scene confusion matrix (GT rows x predicted cols)")
    md.append("")
    cols = sorted({p for row in confusion.values() for p in row} | set(confusion) | {"normal", "animation", "round_end", "other"})
    md.append("| GT \\ Pred | " + " | ".join(cols) + " |")
    md.append("|:--|" + "|".join("--:" for _ in cols) + "|")
    for gt in sorted(confusion):
        md.append(f"| {gt} | " + " | ".join(str(confusion[gt].get(c, 0) or "") for c in cols) + " |")
    md.append("")
    md.append("## Single-frame scene mismatches (all 9)")
    md.append("")
    md.append("| Image | GT scene | Pred scene | GT operable | Pred operable | Explanation / debounce |")
    md.append("|:--|:--|:--|:--|:--|:--|")
    for d in mismatches:
        md.append(f"| {d['image_id']} | {d['gt_scene']} | {d['pred_scene']} | {d['gt_operable']} | {d['pred_gate_operable']} | {d['note']} |")
    md.append("")
    md.append("Live-loop guidance: require the operable verdict to hold for N consecutive frames (suggested 2-3 frames ≈ 2-3 frames latency) before acting, and additionally hold a 'last stable scene' debounce around animation transitions; never emit a click from a single transition frame.")
    md.append("")
    md.append("## Latency (per 1706x960 frame, single process, warm masks)")
    md.append("")
    md.append("| Phase | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |")
    md.append("|:--|--:|--:|--:|--:|--:|--:|")
    for label, key in (("CV compute (pass 1, after decode)", "compute_ms"),
                       ("CV compute (pass 2, pure RGB)", "compute_ms_pass2"),
                       ("PNG decode (Pillow)", "decode_ms"),
                       ("Total path (decode + compute)", "total_ms")):
        l = lat[key]
        md.append(f"| {label} | {l['n']} | {l['p50_ms']:.1f} | {l['p95_ms']:.1f} | {l['p99_ms']:.1f} | {l['max_ms']:.1f} | {l['mean_ms']:.1f} |")
    md.append("")
    md.append(f"Budget target: CV compute < 30 ms/frame. Pass 1 P95 pass = **{lat['compute_p95_pass']}**, pass 2 P95 pass = **{lat['compute_pass2_p95_pass']}**. Decode is outside the gate compute budget and can be overlapped or taken from a shared screen buffer in the live loop.")
    md.append("")
    md.append("## ROI validation for dual-track vision")
    md.append("")
    md.append(f"- `top_card` ROI (x,y,w,h px): `{roi_validation['top_card_roi']}`")
    md.append(f"- `hand` ROI (x,y,w,h px): `{roi_validation['hand_roi']}`")
    md.append(f"- Human clickable card boxes checked: {roi_validation['human_card_clickable_boxes']}; covered by hand ROI: {roi_validation['covered']} (all_covered={roi_validation['all_covered']}).")
    md.append("")
    md.append("## Limitations and anti-overfitting notes")
    md.append("")
    for line in summary["limitations"]:
        md.append(f"- {line}")
    md.append("")
    (RUN_DIR / "report.md").write_text("\n".join(md), encoding="utf-8")

    ann_sha_after = sha256_file(ANN_PATH)
    if ann_sha_after != ann_sha_before or ann_sha_after != EXPECTED_ANN_SHA256:
        print("ERROR: annotation hash changed!", file=sys.stderr)
        return 2
    print(json.dumps({
        "run_dir": str(RUN_DIR.relative_to(ROOT)),
        "effective_color": f"{color_ok}/{len(color_rows)}",
        "ui_state": f"{scene_ok}/{len(scene_rows)}",
        "gate": f"{gate_ok}/{len(rows)}",
        "compute_p50_p95_ms": [lat["compute_ms"]["p50_ms"], lat["compute_ms"]["p95_ms"]],
        "roi_cover": f"{roi_validation['covered']}/{roi_validation['human_card_clickable_boxes']}",
        "annotation_sha_ok": ann_sha_after == EXPECTED_ANN_SHA256,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
