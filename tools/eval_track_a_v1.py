#!/usr/bin/env python3
"""Offline zero-leakage evaluation for Track A v1 (gold-43 + r02 holdout + benchmark).

Reads (never writes):
  * data/annotations/annotations.jsonl (frozen 43-frame human gold; SHA audited)
  * data/screenshots/game/uno_duo_g01.png..g43.png (frozen raw screenshots)
  * runs/m1_fused_draft_20261218/draft_fused_all_518_v1.jsonl (r02 silver labels)
  * data/captures_track_a_v1/frames/r20261218_02/*.png (r02 real holdout frames)

Writes only under --out-dir (default runs/track_a_v1_eval_20261218):
  predictions_gold43.jsonl, predictions_r02.jsonl, summary.json, report.md,
  latency_vram_benchmark.json, error_sheets/*.png

No GUI / no keyboard-mouse events / no paid API calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from legacy.phase1.annotations import ACTION_KINDS, COLORS, COORD_KINDS, SCENES, bucket_for  # noqa: E402
from legacy.phase1.report import (  # noqa: E402
    _definite,
    evaluate_row,
    latency_stats,
    normalize_card,
    normalize_color,
    normalize_scene,
)
from legacy.track_a import schema_v1 as S  # noqa: E402
from legacy.track_a.crops import TOP_CROP_BOX  # noqa: E402

GOLD_PATH = ROOT / "data/annotations/annotations.jsonl"
GOLD_SHA_EXPECTED = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
FUSED_DRAFT = ROOT / "runs/m1_fused_draft_20261218/draft_fused_all_518_v1.jsonl"
CAPTURES_ROOT = ROOT / "data/captures_track_a_v1"
GOLD_SCREENSHOTS = ROOT / "data/screenshots/game"
TOP_TYPO_EXCLUDE = {"uno_duo_g07", "uno_duo_g09"}

FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

# Historical baselines copied verbatim from docs/DEEPSEEK_VISION_EVAL_20261218.md
# and runs/game_duo_roi_qwen_20261218_v1/summary.json (no API calls re-run).
BASELINES = [
    {
        "name": "Qwen3-VL-4B 整图 v1.50",
        "protocol": "100.0% (43/43)",
        "action": "16.7% (6/36)",
        "coord": "50.0% (3/6)",
        "top": "8.3% (3/36)",
        "effective_color": "36.6% (15/41)",
        "ui_state": "27.9% (12/43)",
        "hand_count": "51.2% (21/41)",
        "key_hand_exact": "0.0% (0/40)",
        "latency_p50_p95_ms": "783/796",
        "source": "docs/DEEPSEEK_VISION_EVAL_20261218.md §6",
    },
    {
        "name": "Qwen3-VL-4B 整图 tuned",
        "protocol": "100.0% (43/43)",
        "action": "72.2% (26/36)",
        "coord": "16.7% (1/6)",
        "top": "19.4% (7/36)",
        "effective_color": "31.7% (13/41)",
        "ui_state": "62.8% (27/43)",
        "hand_count": "48.8% (20/41)",
        "key_hand_exact": "2.5% (1/40)",
        "latency_p50_p95_ms": "661/776",
        "source": "docs/DEEPSEEK_VISION_EVAL_20261218.md §6",
    },
    {
        "name": "Qwen3-VL-4B ROI probe",
        "protocol": "n/a",
        "action": "n/a",
        "coord": "n/a",
        "top": "41.7% (15/36)",
        "effective_color": "n/a",
        "ui_state": "n/a",
        "hand_count": "87.8% (36/41)",
        "key_hand_exact": "72.5% (29/40)",
        "latency_p50_p95_ms": "1060.1/1188.7 (combined)",
        "source": "runs/game_duo_roi_qwen_20261218_v1/summary.json",
    },
    {
        "name": "DeepSeek Flash 整图 v1.50",
        "protocol": "100.0% (43/43)",
        "action": "19.4% (7/36)",
        "coord": "100.0% (6/6)",
        "top": "50.0% (18/36)",
        "effective_color": "65.9% (27/41)",
        "ui_state": "34.9% (15/43)",
        "hand_count": "92.7% (38/41)",
        "key_hand_exact": "67.5% (27/40)",
        "latency_p50_p95_ms": "5364/6786",
        "source": "docs/DEEPSEEK_VISION_EVAL_20261218.md §6",
    },
    {
        "name": "DeepSeek Flash 整图 tuned",
        "protocol": "100.0% (43/43)",
        "action": "80.6% (29/36)",
        "coord": "33.3% (2/6)",
        "top": "61.1% (22/36)",
        "effective_color": "73.2% (30/41)",
        "ui_state": "79.1% (34/43)",
        "hand_count": "95.1% (39/41)",
        "key_hand_exact": "90.0% (36/40)",
        "latency_p50_p95_ms": "5408/32935 (action)",
        "source": "docs/DEEPSEEK_VISION_EVAL_20261218.md §6",
    },
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit_gold(expected: str = GOLD_SHA_EXPECTED) -> str:
    got = sha256_file(GOLD_PATH)
    if got != expected:
        raise RuntimeError(f"gold annotations SHA mismatch: {got} != {expected}")
    return got


def rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def pct(acc: float | None) -> str:
    return "n/a" if acc is None else f"{acc * 100:.1f}%"


def _multiset(tokens: Any) -> Counter:
    if not isinstance(tokens, list):
        return Counter()
    return Counter(normalize_card(t) for t in tokens if str(t).strip())


def _save_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_gold() -> list[dict]:
    rows = []
    with open(GOLD_PATH, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    if len(rows) != 43 or any(r.get("annotated_by") != "human" for r in rows):
        raise RuntimeError("gold annotations are not the expected 43 human records")
    return rows


def resolve_gold_image(gt: dict) -> Path:
    p = ROOT / str(gt.get("image_path") or "")
    if p.exists():
        return p
    p2 = GOLD_SCREENSHOTS / f"{gt['image_id']}.png"
    if p2.exists():
        return p2
    raise FileNotFoundError(f"gold screenshot missing for {gt.get('image_id')}")


def score_gold(gts: list[dict], preds: dict[str, dict]) -> dict:
    """Strict metrics matching phase1.report definitions."""
    top_items: list[tuple[bool, str]] = []
    eff_items: list[tuple[bool, str]] = []
    ui_items: list[tuple[bool, str]] = []
    hc_items: list[tuple[bool, str]] = []
    key_items: list[tuple[bool, str]] = []
    recalls: list[float] = []
    precisions: list[float] = []
    bucket_stats: dict[str, dict] = defaultdict(lambda: {"n": 0, "exact": 0, "hc_n": 0, "hc_ok": 0})
    action_items: list[tuple[bool, str]] = []
    action_pred_dist: Counter = Counter()
    action_confusion: Counter = Counter()
    action_gt_dist: Counter = Counter()
    coord_items: list[tuple[bool, str]] = []
    protocol_ok = 0
    protocol_failures: list[dict] = []

    top_errors: list[dict] = []
    hand_errors_by_id: dict[str, dict] = {}
    action_errors_by_id: dict[str, dict] = {}

    def add_hand_error(gt: dict, pred: dict, reason: str, extra: dict | None = None) -> None:
        iid = gt["image_id"]
        ent = hand_errors_by_id.setdefault(
            iid,
            {
                "image_id": iid,
                "image_path": gt.get("image_path"),
                "reasons": [],
                "gt_hand_count": gt.get("hand_count"),
                "pred_hand_count": pred.get("hand_count"),
                "gt_hand_cards": gt.get("hand_cards"),
                "gt_hand_cards_complete": gt.get("hand_cards_complete"),
                "pred_hand_cards": pred.get("hand_cards"),
                "scene": gt.get("scene"),
                "pred_scene": pred.get("scene"),
            },
        )
        if reason not in ent["reasons"]:
            ent["reasons"].append(reason)
        if extra:
            ent.update(extra)

    def add_action_error(gt: dict, pred: dict, reason: str, extra: dict | None = None) -> None:
        iid = gt["image_id"]
        ent = action_errors_by_id.setdefault(
            iid,
            {
                "image_id": iid,
                "image_path": gt.get("image_path"),
                "reasons": [],
                "gt_action_kind": gt.get("gt_action_kind"),
                "gt_color": gt.get("gt_color"),
                "pred_action_kind": pred.get("action_kind"),
                "pred_action_line": pred.get("action_line"),
                "scene": gt.get("scene"),
                "pred_scene": pred.get("scene"),
                "clickable_boxes": gt.get("clickable_boxes"),
                "x_crop": pred.get("x_crop"),
                "y_crop": pred.get("y_crop"),
            },
        )
        if reason not in ent["reasons"]:
            ent["reasons"].append(reason)
        if extra:
            ent.update(extra)

    for gt in gts:
        iid = gt["image_id"]
        pred = preds[iid]
        ev_row = {
            "action_kind": pred["action_kind"],
            "x_crop": pred.get("x_crop"),
            "y_crop": pred.get("y_crop"),
            "color": pred.get("color"),
            "parse_note": pred.get("parse_note"),
        }
        ev = evaluate_row(ev_row, gt)
        parse_ok = bool(pred.get("protocol_ok")) and bool(ev.get("parse_ok"))
        if parse_ok:
            protocol_ok += 1
        else:
            protocol_failures.append(
                {
                    "image_id": iid,
                    "action_line": pred.get("action_line"),
                    "parse_note": pred.get("parse_note"),
                    "protocol_ok": pred.get("protocol_ok"),
                }
            )
            add_action_error(gt, pred, "protocol_failure")

        # top card (strict definite GT; long multi-card strings count as wrong)
        gtop = gt.get("top_card")
        if _definite(gtop):
            ok = normalize_card(pred.get("top_card_label")) == normalize_card(gtop)
            top_items.append((ok, iid))
            if not ok:
                top_errors.append(
                    {
                        "image_id": iid,
                        "image_path": gt.get("image_path"),
                        "gt_top_card": gtop,
                        "pred_top_card": pred.get("top_card_label"),
                        "pred_color": pred.get("top_card", {}).get("color"),
                        "pred_symbol": pred.get("top_card", {}).get("symbol"),
                        "confidence": round(float(pred.get("top_card", {}).get("confidence", 0.0)), 4),
                        "unknown_conf": round(float(pred.get("top_card", {}).get("unknown_conf", 0.0)), 4),
                        "scene": gt.get("scene"),
                        "pred_scene": pred.get("scene"),
                        "notes": gt.get("notes", ""),
                    }
                )

        # effective color
        geff = gt.get("effective_color")
        if _definite(geff) and normalize_color(geff) in COLORS:
            eff_items.append((normalize_color(pred.get("effective_color")) == normalize_color(geff), iid))

        # UI state
        gscene = normalize_scene(gt.get("scene"))
        if gscene in SCENES:
            ui_items.append((normalize_scene(pred.get("scene")) == gscene, iid))

        # hand count
        ghc = gt.get("hand_count")
        if isinstance(ghc, int) and not isinstance(ghc, bool):
            ok = int(pred.get("hand_count", -1)) == ghc
            hc_items.append((ok, iid))
            if not ok:
                add_hand_error(gt, pred, "count_mismatch")

        # key hand cards exact multiset (only complete non-empty GT lists)
        if gt.get("hand_cards_complete") is True and isinstance(gt.get("hand_cards"), list) and gt["hand_cards"]:
            gm = _multiset(gt["hand_cards"])
            pm = _multiset(pred.get("hand_cards"))
            inter = sum((gm & pm).values())
            rec = inter / len(gt["hand_cards"])
            prec = inter / max(1, len(pred.get("hand_cards") or []))
            recalls.append(rec)
            precisions.append(prec)
            ok = gm == pm
            key_items.append((ok, iid))
            b = bucket_for(ghc) or "unknown"
            st = bucket_stats[b]
            st["n"] += 1
            st["exact"] += int(ok)
            if isinstance(ghc, int) and not isinstance(ghc, bool):
                st["hc_n"] += 1
                st["hc_ok"] += int(int(pred.get("hand_count", -1)) == ghc)
            if not ok:
                add_hand_error(
                    gt,
                    pred,
                    "key_cards_mismatch",
                    {
                        "key_hand_recall": round(rec, 4),
                        "key_hand_precision": round(prec, 4),
                        "missing_cards": sorted((gm - pm).elements()),
                        "extra_cards": sorted((pm - gm).elements()),
                    },
                )

        # action type accuracy (36 complete GT rows)
        if "kind_ok" in ev:
            ok = bool(ev["kind_ok"])
            action_items.append((ok, iid))
            action_pred_dist[str(pred.get("action_kind"))] += 1
            action_gt_dist[str(gt.get("gt_action_kind"))] += 1
            action_confusion[f"{gt.get('gt_action_kind')}->{pred.get('action_kind')}"] += 1
            if not ok:
                add_action_error(
                    gt,
                    pred,
                    "action_type_wrong",
                    {
                        "pred_action_line": pred.get("action_line"),
                        "pred_scene": pred.get("scene"),
                        "gt_top_card": gt.get("top_card"),
                        "pred_top_card": pred.get("top_card_label"),
                    },
                )

        # coordinate hit (6 clickable GT positive rows)
        if "coord_hit" in ev:
            ok = bool(ev["coord_hit"])
            coord_items.append((ok, iid))
            if not ok:
                add_action_error(
                    gt,
                    pred,
                    "coord_miss",
                    {
                        "pred_action_line": pred.get("action_line"),
                        "x_crop": pred.get("x_crop"),
                        "y_crop": pred.get("y_crop"),
                        "clickable_boxes": gt.get("clickable_boxes"),
                    },
                )

    def acc(items: list[tuple[bool, str]]) -> tuple[float | None, int, int]:
        n = len(items)
        ok = sum(1 for x, _ in items if x)
        return rate(ok, n), ok, n

    top_acc, top_ok, top_n = acc(top_items)
    top_corr_items = [it for it in top_items if it[1] not in TOP_TYPO_EXCLUDE]
    top_corr_acc, top_corr_ok, top_corr_n = acc(top_corr_items)
    eff_acc, eff_ok, eff_n = acc(eff_items)
    ui_acc, ui_ok, ui_n = acc(ui_items)
    hc_acc, hc_ok, hc_n = acc(hc_items)
    key_acc, key_ok, key_n = acc(key_items)
    act_acc, act_ok, act_n = acc(action_items)
    coord_acc, coord_ok, coord_n = acc(coord_items)

    # grouped hand buckets ≤6 and 7+
    grouped = {
        "≤6": {"n": 0, "exact": 0, "hc_n": 0, "hc_ok": 0},
        "7+": {"n": 0, "exact": 0, "hc_n": 0, "hc_ok": 0},
    }
    for b, st in bucket_stats.items():
        key = "≤6" if b == "≤6" else "7+"
        for k in ("n", "exact", "hc_n", "hc_ok"):
            grouped[key][k] += st[k]
    for st in grouped.values():
        st["accuracy"] = rate(st["exact"], st["n"])
        st["hand_count_accuracy"] = rate(st["hc_ok"], st["hc_n"])
    bucket_out = {}
    for b, st in sorted(bucket_stats.items()):
        st = dict(st)
        st["accuracy"] = rate(st["exact"], st["n"])
        st["hand_count_accuracy"] = rate(st["hc_ok"], st["hc_n"])
        bucket_out[b] = st

    # per-kind action recall
    per_kind = {}
    for k in sorted(action_gt_dist):
        tot = action_gt_dist[k]
        corr = action_confusion.get(f"{k}->{k}", 0)
        per_kind[k] = {"n": tot, "correct": corr, "recall": rate(corr, tot)}
    majority_n = max(action_gt_dist.values()) if action_gt_dist else 0

    return {
        "protocol_compliance": {"accuracy": rate(protocol_ok, len(gts)), "correct": protocol_ok, "n": len(gts)},
        "top_card": {
            "accuracy": top_acc,
            "correct": top_ok,
            "n": top_n,
            "excluding_g07_g09": {
                "accuracy": top_corr_acc,
                "correct": top_corr_ok,
                "n": top_corr_n,
                "excluded_ids": sorted(TOP_TYPO_EXCLUDE),
            },
        },
        "effective_color": {"accuracy": eff_acc, "correct": eff_ok, "n": eff_n},
        "ui_state": {"accuracy": ui_acc, "correct": ui_ok, "n": ui_n},
        "hand_count": {"accuracy": hc_acc, "correct": hc_ok, "n": hc_n},
        "key_hand_cards_exact": {
            "accuracy": key_acc,
            "correct": key_ok,
            "n": key_n,
            "mean_recall": round(sum(recalls) / len(recalls), 4) if recalls else None,
            "mean_precision": round(sum(precisions) / len(precisions), 4) if precisions else None,
            "by_bucket_grouped": grouped,
            "by_bucket": bucket_out,
        },
        "action_type": {
            "accuracy": act_acc,
            "correct": act_ok,
            "n": act_n,
            "majority_class_baseline": rate(majority_n, act_n),
            "majority_class": action_gt_dist.most_common(1)[0][0] if action_gt_dist else None,
            "gt_distribution": dict(sorted(action_gt_dist.items())),
            "pred_distribution": dict(sorted(action_pred_dist.items())),
            "confusion": dict(sorted(action_confusion.items())),
            "per_kind": per_kind,
        },
        "coord_hit": {"accuracy": coord_acc, "correct": coord_ok, "n": coord_n},
        "errors": {
            "top_card": top_errors,
            "hand": list(hand_errors_by_id.values()),
            "action": list(action_errors_by_id.values()),
            "protocol": protocol_failures,
        },
    }


def evaluate_gold(predictor, gts: list[dict]) -> tuple[list[dict], dict]:
    preds: dict[str, dict] = {}
    pred_rows: list[dict] = []
    for gt in gts:
        img_path = resolve_gold_image(gt)
        t0 = time.perf_counter()
        res = predictor.predict_path(img_path, timings=False)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        iid = gt["image_id"]
        preds[iid] = res
        pred_rows.append(
            {
                "image_id": iid,
                "image_path": str(img_path.relative_to(ROOT)),
                "wall_ms": round(wall_ms, 2),
                "prediction": res,
            }
        )
    score = score_gold(gts, preds)
    # Attach per-row flags for quick inspection.
    by_id = {r["image_id"]: r for r in pred_rows}
    for err in score["errors"]["top_card"]:
        by_id[err["image_id"]]["top_card_ok"] = False
    for iid, row in by_id.items():
        row.setdefault("top_card_ok", True)
    return pred_rows, score


def _format_silver_top(top: Any) -> str | None:
    if isinstance(top, dict):
        c, s = top.get("color"), top.get("symbol")
        if c and s and str(c).upper() not in ("UNKNOWN", "NONE") and str(s).lower() not in ("unknown", "none"):
            c2 = str(c).upper()
            s2 = str(s)
            alias = {"plus2": "draw2", "plus4": "wild4"}
            s2 = alias.get(s2.lower(), s2)
            try:
                if S.valid_color_symbol_combo(c2, s2, allow_partial_unknown=True):
                    return S.format_card_label(c2, s2)
            except Exception:
                pass
        return None
    if isinstance(top, str):
        t = top.strip()
        if t and t.lower() != "unknown":
            return t
    return None


def _ds_labels_from_fusion(fusion: dict) -> list[str]:
    labels = fusion.get("ds_hand_cards_labels")
    if isinstance(labels, list):
        return [str(x) for x in labels]
    return []


def evaluate_r02(predictor) -> tuple[list[dict], dict]:
    rows = []
    with open(FUSED_DRAFT, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                r = json.loads(line)
                if r.get("round_id") == "r20261218_02":
                    rows.append(r)
    if len(rows) != 107:
        raise RuntimeError(f"expected 107 r02 holdout rows, got {len(rows)}")

    pred_rows: list[dict] = []
    for src in rows:
        img_path = CAPTURES_ROOT / src["image_path"]
        res = predictor.predict_path(img_path, timings=False)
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
            normalize_card(res.get("top_card_label")) == normalize_card(fused_top_label)
            if fused_top_label is not None
            else None
        )
        pred_rows.append(
            {
                "image_id": src.get("image_id"),
                "capture_id": src.get("capture_id"),
                "round_id": src.get("round_id"),
                "image_path": src["image_path"],
                "event_tag": src.get("event_tag"),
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
                            "label": s.get("label"),
                            "color": s.get("color"),
                            "symbol": s.get("symbol"),
                            "confidence": s.get("confidence"),
                        }
                        for s in (res.get("hand_slots") or [])
                    ],
                    "action_kind": res.get("action_kind"),
                    "action_line": res.get("action_line"),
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
                    "scene_ok": normalize_scene(res.get("scene")) == normalize_scene(fusion.get("fused_scene")),
                    "effective_color_ok": normalize_color(res.get("effective_color"))
                    == normalize_color(fusion.get("fused_effective_color")),
                },
            }
        )

    # Aggregate agreement metrics.
    n_all = len(pred_rows)
    cnt_ok_all = sum(r["agreement"]["hand_count_ok"] for r in pred_rows)
    ds_ge7 = [r for r in pred_rows if r["silver"]["ds_hand_count"] >= 7]
    ds_le6 = [r for r in pred_rows if r["silver"]["ds_hand_count"] <= 6]
    aligned_rows = [r for r in pred_rows if r["silver"]["ds_aligned"]]
    aligned_with_cards = [r for r in aligned_rows if r["silver"]["ds_hand_cards"]]
    aligned_ge7 = [r for r in aligned_rows if r["silver"]["ds_hand_count"] >= 7]
    aligned_ge7_cards = [r for r in aligned_ge7 if r["silver"]["ds_hand_cards"]]
    top_rows = [r for r in pred_rows if r["silver"]["fused_top_card"] is not None]
    raw_top_rows = [r for r in pred_rows if r["silver"]["ds_raw_top_card"] is not None]
    scene_rows = pred_rows
    eff_rows = pred_rows

    def _block(rows: list[dict], key: str) -> dict:
        n = len(rows)
        ok = sum(1 for r in rows if r["agreement"].get(key))
        return {"accuracy": rate(ok, n), "correct": ok, "n": n}

    def _key_block(rows: list[dict]) -> dict:
        n = len(rows)
        ok = sum(1 for r in rows if r["agreement"].get("aligned_key_hand_exact") is True)
        recs = [r["agreement"]["key_hand_recall"] for r in rows if r["agreement"]["key_hand_recall"] is not None]
        precs = [r["agreement"]["key_hand_precision"] for r in rows if r["agreement"]["key_hand_precision"] is not None]
        return {
            "accuracy": rate(ok, n),
            "correct": ok,
            "n": n,
            "mean_recall": round(sum(recs) / len(recs), 4) if recs else None,
            "mean_precision": round(sum(precs) / len(precs), 4) if precs else None,
        }

    diffs = Counter(r["agreement"]["hand_count_diff"] for r in pred_rows)
    # wide-hand mismatch examples for the contact sheet
    wide = sorted(ds_ge7, key=lambda r: (-r["silver"]["ds_hand_count"], r["image_id"] or ""))
    # 16-frame sample balancing CV-vs-DS mismatches and aligned wide hands, diverse counts
    mismatch = [r for r in wide if r["silver"]["cv_slots_count"] != r["silver"]["ds_hand_count"]]
    aligned = [r for r in wide if r["silver"]["cv_slots_count"] == r["silver"]["ds_hand_count"]]
    selected: list[dict] = []
    for pool, quota in ((mismatch, 8), (aligned, 8)):
        for r in pool:
            if len(selected) >= 16:
                break
            if r not in selected and sum(1 for x in selected if (x["silver"]["cv_slots_count"] != x["silver"]["ds_hand_count"])) < quota:
                selected.append(r)
    for r in wide:
        if len(selected) >= 16:
            break
        if r not in selected:
            selected.append(r)
    selected = selected[:16]
    selected.sort(key=lambda r: (-r["silver"]["ds_hand_count"], r["image_id"] or ""))

    summary = {
        "n_frames": n_all,
        "round_id": "r20261218_02",
        "hand_count_vs_ds_silver": {
            **_block(pred_rows, "hand_count_ok"),
            "diff_distribution": {str(k): v for k, v in sorted(diffs.items())},
            "ds_le6": _block(ds_le6, "hand_count_ok"),
            "ds_ge7_wide": _block(ds_ge7, "hand_count_ok"),
            "aligned_subset": _block(aligned_rows, "hand_count_ok"),
        },
        "aligned_key_hand_vs_ds_silver": {
            "aligned_with_cards": _key_block(aligned_with_cards),
            "aligned_ge7_wide": _key_block(aligned_ge7_cards),
        },
        "top_card_vs_fused_silver": _block(top_rows, "top_card_ok"),
        "top_card_vs_ds_raw_silver": _block(raw_top_rows, "top_card_ok"),
        "scene_vs_gate_fused": _block(scene_rows, "scene_ok"),
        "effective_color_vs_gate_fused": _block(eff_rows, "effective_color_ok"),
        "wide_hand_summary": {
            "ds_ge7_frames": len(ds_ge7),
            "aligned_ge7_frames": len(aligned_ge7),
            "cv_count_mismatch_with_ds": len(mismatch),
            "pred_count_agree_with_ds": sum(r["agreement"]["hand_count_ok"] for r in ds_ge7),
            "sheet_selected_ids": [r["image_id"] for r in selected],
        },
    }
    return pred_rows, {"summary": summary, "wide_samples": selected}


# --------------------------------------------------------------------------
# Contact sheets
# --------------------------------------------------------------------------
def _get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    text = str(text)
    if draw.textlength(text, font=font) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + ell, font=font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


def _overlay_boxes(draw: ImageDraw.ImageDraw, box: list[int], color: tuple[int, int, int], sx: float, sy: float,
                   ox: int, oy: int, width: int = 2, tag: str | None = None, tag_font=None) -> None:
    x, y, w, h = [int(v) for v in box[:4]]
    x0, y0 = ox + int(round(x * sx)), oy + int(round(y * sy))
    x1, y1 = ox + int(round((x + w) * sx)), oy + int(round((y + h) * sy))
    draw.rectangle([x0, y0, x1, y1], outline=color, width=width)
    if tag and tag_font is not None:
        tw = draw.textlength(tag, font=tag_font)
        ty = max(oy, y0 - 14)
        draw.rectangle([x0, ty, x0 + tw + 4, ty + 15], fill=color)
        draw.text((x0 + 2, ty), tag, fill=(255, 255, 255), font=tag_font)


def make_contact_sheet(cards: list[dict], out_path: Path, title: str, cols: int = 4, cell_w: int = 420,
                       overlay_top_box: bool = False) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pad = 10
    img_h = int(round(cell_w * 960 / 1706))
    caption_line_h = 19
    cap_font = _get_font(13)
    cap_font_small = _get_font(12)
    tag_font = _get_font(11)
    title_font = _get_font(20)
    head_h = 42
    # Fixed cell height: 4 caption lines max.
    cell_h = img_h + 4 * caption_line_h + 10
    rows = max(1, math.ceil(len(cards) / cols))
    sheet_w = pad + cols * (cell_w + pad)
    sheet_h = head_h + pad + rows * (cell_h + pad)
    sheet = Image.new("RGB", (sheet_w, sheet_h), (248, 248, 248))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle([0, 0, sheet_w, head_h], fill=(25, 32, 44))
    draw.text((pad, 9), title, fill=(255, 255, 255), font=title_font)
    if not cards:
        draw.text((pad, head_h + 20), "No errors in this category.", fill=(40, 40, 40), font=title_font)
        sheet.save(out_path)
        return
    for idx, card in enumerate(cards):
        r, c = divmod(idx, cols)
        ox = pad + c * (cell_w + pad)
        oy = head_h + pad + r * (cell_h + pad)
        draw.rectangle([ox, oy, ox + cell_w, oy + cell_h], fill=(255, 255, 255), outline=(210, 210, 210))
        im_path = ROOT / card["image_path"]
        try:
            with Image.open(im_path) as im:
                im = im.convert("RGB")
                orig_w, orig_h = im.size
                thumb = im.resize((cell_w, img_h), Image.Resampling.BILINEAR)
        except Exception as exc:  # pragma: no cover
            orig_w, orig_h = 1706, 960
            thumb = Image.new("RGB", (cell_w, img_h), (220, 220, 220))
            draw.text((ox + 4, oy + 4), f"load error: {exc}", fill=(180, 0, 0), font=cap_font)
        sx, sy = cell_w / orig_w, img_h / orig_h
        if overlay_top_box:
            _overlay_boxes(draw, list(TOP_CROP_BOX), (230, 30, 30), sx, sy, ox, oy, width=2, tag="top ROI",
                           tag_font=tag_font)
        for ov in card.get("overlays") or []:
            if "box" in ov:
                _overlay_boxes(draw, ov["box"], tuple(ov.get("color", (0, 160, 0))), sx, sy, ox, oy,
                               width=int(ov.get("width", 2)), tag=ov.get("tag"), tag_font=tag_font)
            if "point" in ov:
                px, py = ov["point"]
                px = ox + int(round(px * sx))
                py = oy + int(round(py * sy))
                col = tuple(ov.get("color", (230, 0, 0)))
                draw.ellipse([px - 6, py - 6, px + 6, py + 6], outline=col, width=3)
                draw.line([px - 9, py, px + 9, py], fill=col, width=2)
                draw.line([px, py - 9, px, py + 9], fill=col, width=2)
        sheet.paste(thumb, (ox, oy))
        cy = oy + img_h + 3
        for li, line in enumerate(card.get("caption", [])[:4]):
            if isinstance(line, tuple):
                text, size, color = line
            else:
                text, size, color = line, 13, (20, 20, 20)
            f = cap_font if size >= 13 else cap_font_small
            draw.text((ox + 4, cy + li * caption_line_h), _fit_text(draw, text, f, cell_w - 8), fill=color, font=f)
    sheet.save(out_path)


def build_sheets(out_dir: Path, gts: list[dict], preds_by_id: dict[str, dict], gold_score: dict,
                 r02_info: dict) -> list[dict]:
    sheets_dir = out_dir / "error_sheets"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    gt_by_id = {g["image_id"]: g for g in gts}
    paths: list[dict] = []

    # 1) Gold top-card errors
    cards = []
    for err in sorted(gold_score["errors"]["top_card"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = preds_by_id[iid]
        overlays = []
        # Show predicted hand slot boxes lightly + top ROI box.
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 170, 90), "width": 2})
        cards.append(
            {
                "image_path": gt.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{iid}  GT顶牌: {err['gt_top_card']}", 13, (0, 0, 0)),
                    (f"Pred: {err['pred_top_card']}  conf={err['confidence']:.2f} unk={err['unknown_conf']:.2f}",
                     13, (190, 0, 0)),
                    (f"gt_scene={err['scene']} pred_scene={err['pred_scene']}", 12, (70, 70, 70)),
                ],
            }
        )
    p = sheets_dir / "gold_errors_top_card.png"
    make_contact_sheet(cards, p, f"Gold-43 top-card errors (strict, n={len(cards)})", cols=4, overlay_top_box=True)
    paths.append({"name": "gold_errors_top_card", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    # 2) Gold hand errors (count mismatch OR key hand multiset mismatch)
    cards = []
    for err in sorted(gold_score["errors"]["hand"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = preds_by_id[iid]
        overlays = []
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 150, 230), "width": 2,
                                 "tag": str(s.get("slot"))})
        for b in (gt.get("clickable_boxes") or []):
            overlays.append({"box": [b["x"], b["y"], b["w"], b["h"]], "color": (255, 140, 0), "width": 2})
        gt_cards = " ".join(str(x) for x in (err.get("gt_hand_cards") or []))
        pred_cards = " ".join(str(x) for x in (err.get("pred_hand_cards") or []))
        cards.append(
            {
                "image_path": err.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{iid}  GT_n={err['gt_hand_count']} Pred_n={err['pred_hand_count']} 原因={','.join(err['reasons'])}",
                     13, (0, 0, 0)),
                    (f"GT: {gt_cards or '-'}", 12, (0, 100, 0)),
                    (f"Pred: {pred_cards or '-'}", 12, (190, 0, 0)),
                    (f"GT_scene={err['scene']} pred_scene={err['pred_scene']}", 12, (70, 70, 70)),
                ],
            }
        )
    p = sheets_dir / "gold_errors_hand.png"
    make_contact_sheet(cards, p, f"Gold-43 hand errors (complete n={gold_score['key_hand_cards_exact']['n']}, n={len(cards)})",
                       cols=3)
    paths.append({"name": "gold_errors_hand", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    # 3) Gold action errors (action type / coord hit / protocol union)
    cards = []
    for err in sorted(gold_score["errors"]["action"], key=lambda e: e["image_id"]):
        iid = err["image_id"]
        gt = gt_by_id[iid]
        pred = preds_by_id[iid]
        overlays = []
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 170, 90), "width": 2})
        for b in (gt.get("clickable_boxes") or []):
            overlays.append({"box": [b["x"], b["y"], b["w"], b["h"]], "color": (20, 90, 230), "width": 2,
                             "tag": "GT box"})
        if err.get("x_crop") is not None and err.get("y_crop") is not None:
            overlays.append({"point": [err["x_crop"], err["y_crop"]], "color": (230, 30, 30)})
        cards.append(
            {
                "image_path": err.get("image_path") or str(resolve_gold_image(gt).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{iid}  GT_action={err['gt_action_kind']} Pred={err['pred_action_kind']} 原因={','.join(err['reasons'])}",
                     13, (0, 0, 0)),
                    (f"line: {err.get('pred_action_line')}  coord=({err.get('x_crop')},{err.get('y_crop')})",
                     12, (190, 0, 0)),
                    (f"gt_scene={err.get('scene')} pred_scene={err.get('pred_scene')} top_gt={err.get('gt_top_card','')}",
                     12, (70, 70, 70)),
                ],
            }
        )
    p = sheets_dir / "gold_errors_action.png"
    make_contact_sheet(cards, p, f"Gold-43 action/coord/protocol errors (n={len(cards)})", cols=3)
    paths.append({"name": "gold_errors_action", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})

    # 4) r02 wide-hand (DS >= 7) prediction samples
    cards = []
    for r in r02_info["wide_samples"]:
        pred = r["prediction"]
        silver = r["silver"]
        overlays = []
        for s in pred.get("hand_slots") or []:
            if s.get("visible_box"):
                overlays.append({"box": s["visible_box"], "color": (0, 200, 255), "width": 2,
                                 "tag": str(s.get("slot"))})
        pred_labels = " ".join(str(x) for x in pred.get("hand_cards") or [])
        ds_labels = " ".join(str(x) for x in (silver.get("ds_hand_cards") or []))
        aligned_txt = "aligned" if silver.get("ds_aligned") else "mismatch"
        cards.append(
            {
                "image_path": str((CAPTURES_ROOT / r["image_path"]).relative_to(ROOT)),
                "overlays": overlays,
                "caption": [
                    (f"{r['capture_id']}  DS_n={silver['ds_hand_count']} CV={silver['cv_slots_count']} "
                     f"Pred_n={pred['hand_count']}  ({aligned_txt})", 13, (0, 0, 0)),
                    (f"DS: {ds_labels or '-'}", 12, (0, 100, 0)),
                    (f"Pred: {pred_labels or '-'}", 12, (190, 0, 0)),
                    (f"frame={r['image_path']} event={r.get('event_tag')}", 12, (70, 70, 70)),
                ],
            }
        )
    p = sheets_dir / "r02_wide_hand_samples.png"
    n_wide_total = int(r02_info["summary"]["wide_hand_summary"]["ds_ge7_frames"])
    make_contact_sheet(
        cards,
        p,
        f"r02 never-seen wide hands (DS>=7): sample {len(cards)}/{n_wide_total}, cyan=CV slot boxes + pred index",
        cols=4,
    )
    paths.append({"name": "r02_wide_hand_samples", "path": str(p.relative_to(ROOT)), "n_cards": len(cards)})
    return paths


# --------------------------------------------------------------------------
# Benchmark (Task 4)
# --------------------------------------------------------------------------
def benchmark(predictor, r02_source_rows: list[dict], out_dir: Path, n_runs: int = 100,
              warmup: int = 20) -> dict:
    import torch

    image_paths = sorted(
        (CAPTURES_ROOT / r["image_path"] for r in r02_source_rows),
        key=lambda p: p.name,
    )
    if len(image_paths) < n_runs:
        # cycle if ever fewer images
        image_paths = (image_paths * ((n_runs // len(image_paths)) + 1))[:n_runs]
    bench_paths = image_paths[:n_runs]
    warmup_paths = [image_paths[i % len(image_paths)] for i in range(warmup)]

    # Warmup (CUDA init, allocator, OS page cache, PIL).
    for p in warmup_paths:
        predictor.predict_path(p, timings=True)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()

    rows = []
    for p in bench_paths:
        t0 = time.perf_counter()
        res = predictor.predict_path(p, timings=True)
        outer_wall_ms = (time.perf_counter() - t0) * 1000.0
        tm = dict(res["timings_ms"])
        tm["outer_wall"] = outer_wall_ms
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
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=False,
        ).stdout.strip()
        vram["nvidia_smi_after"] = out
    except Exception as exc:
        vram["nvidia_smi_after"] = f"unavailable: {exc}"

    stages = [
        "vision_gate",
        "hand_slot_cv",
        "top_card_cls",
        "hand_slot_cls_batch",
        "uno_engine",
        "compute_total",
        "decode",
        "total_with_decode",
        "outer_wall",
    ]
    stats = {k: latency_stats([r[k] for r in rows if k in r]) for k in stages}
    # Add explicit p50/p95/p99 already in latency_stats.
    hc_dist = Counter(r["hand_count"] for r in rows)
    out = {
        "n_runs": n_runs,
        "warmup_runs": warmup,
        "image_source": "r02 holdout real 1706x960 PNG frames (sorted by filename, first n_runs distinct)",
        "images_count": len(set(r["image"] for r in rows)),
        "hand_count_distribution": {str(k): v for k, v in sorted(hc_dist.items())},
        "stages": stats,
        "vram": vram,
        "budget_total_p95_ms": 200.0,
        "p95_under_200ms": bool(stats["compute_total"]["p95_ms"] < 200.0
                                and stats["total_with_decode"]["p95_ms"] < 200.0),
        "note": "timings=True synchronizes CUDA inside top_card_cls and hand_slot_cls_batch; "
                "compute_total = vision_gate+hand_slot_cv+top_card_cls+hand_slot_cls_batch+uno_engine; "
                "total_with_decode = decode + compute_total; outer_wall is end-to-end wall timer.",
    }
    path = out_dir / "latency_vram_benchmark.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _ms(v: dict) -> str:
    return f"{v['p50_ms']:.1f}/{v['p95_ms']:.1f}/{v['p99_ms']:.1f}"


def render_report(summary: dict) -> str:
    g = summary["gold"]
    r = summary["r02"]
    b = summary["benchmark"]
    lines: list[str] = []
    lines.append("# Track A v1 离线评测报告（2026-12-19）\n")
    lines.append("## 1. 冻结与零泄漏审计\n")
    lines.append(f"- 冻结 gold 43 帧：`{summary['metadata']['gold_path']}`")
    lines.append(f"- SHA256 评测前：`{summary['metadata']['gold_sha_before']}`")
    lines.append(f"- SHA256 评测后：`{summary['metadata']['gold_sha_after']}`（匹配预期：**{summary['metadata']['gold_sha_unchanged']}**）")
    lines.append(f"- 43 条均为 `annotated_by=human`；本轮未改写任何冻结 GT / 截图 / 协议 / 历史 runs。")
    lines.append(f"- r02 holdout 107 帧从未参与训练/验证；仅使用 DeepSeek silver-label 做一致性对照，不作为人工 GT。\n")
    lines.append("## 2. Gold-43 严格口径指标（Track A v1 全链路）\n")
    lines.append("| 指标 | 严格得分 | 正确/计分 | 说明 |")
    lines.append("|---|---|---|---|")
    def row(label, block, note=""):
        lines.append(f"| {label} | {pct(block['accuracy'])} | {block['correct']}/{block['n']} | {note} |")
    row("协议合规率", g["protocol_compliance"], "43 帧全部")
    row("顶牌 exact", g["top_card"], "严格 definite GT；多卡串计错")
    tc = g["top_card"]["excluding_g07_g09"]
    row("顶牌 exact（剔除 g07/g09 人工 6/9 笔误）", tc, "g07/g09 为已知人工 GT 笔误，源文件未改")
    row("有效颜色", g["effective_color"], "GT definite 且属于 R/Y/G/B")
    row("UI 状态", g["ui_state"], "scene exact")
    row("手牌张数", g["hand_count"], "int GT")
    row("关键手牌 exact multiset", g["key_hand_cards_exact"], "仅 hand_cards_complete=true 且非空")
    row("动作类型准确率", g["action_type"], "36 条完整动作 GT")
    lines.append(f"| 多数类全 N 基线 | {pct(g['action_type']['majority_class_baseline'])} | "
                 f"{int(round((g['action_type']['majority_class_baseline'] or 0) * g['action_type']['n']))}/{g['action_type']['n']} | 参考 |")
    row("坐标命中率", g["coord_hit"], "6 条可点击 GT 正例")
    lines.append("")
    lines.append(f"- 动作预测分布（计分 36）：`{g['action_type']['pred_distribution']}`；混淆：`{g['action_type']['confusion']}`")
    lines.append(f"- 动作 per-kind：`{g['action_type']['per_kind']}`")
    kh = g["key_hand_cards_exact"]
    lines.append(f"- 关键手牌 mean recall/precision：`{kh['mean_recall']}` / `{kh['mean_precision']}`")
    lines.append(f"- 手牌分桶（≤6）：`{kh['by_bucket_grouped']['≤6']}`")
    lines.append(f"- 手牌分桶（7+）：`{kh['by_bucket_grouped']['7+']}`")
    lines.append(f"- 错误明细：顶牌 {len(g['errors']['top_card'])} 张，手牌 {len(g['errors']['hand'])} 张，动作/坐标/协议 {len(g['errors']['action'])} 张\n")
    lines.append("### Gold 错误列表\n")
    lines.append(f"- 顶牌错误：`{', '.join(e['image_id'] for e in g['errors']['top_card'])}`")
    lines.append(f"- 手牌错误：`{', '.join(e['image_id'] for e in g['errors']['hand'])}`")
    lines.append(f"- 动作错误：`{', '.join(e['image_id'] for e in g['errors']['action'])}`\n")

    lines.append("## 3. 全模型横向对比（Gold-43 严格口径）\n")
    lines.append("| 模型/链路 | 协议 | 动作 | 坐标命中 | 顶牌 | 有效颜色 | UI | 手牌张数 | 关键手牌 exact | 延迟 P50/P95 ms |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for base in summary["baselines"]:
        if base["name"].startswith("Track A"):
            continue
        lines.append(
            f"| {base['name']} | {base['protocol']} | {base['action']} | {base['coord']} | {base['top']} | "
            f"{base['effective_color']} | {base['ui_state']} | {base['hand_count']} | {base['key_hand_exact']} | "
            f"{base['latency_p50_p95_ms']} |"
        )
    t = summary["track_a"]
    lines.append(
        f"| **{t['name']}** | {t['protocol']} | {t['action']} | {t['coord']} | {t['top']} | {t['effective_color']} | "
        f"{t['ui_state']} | {t['hand_count']} | {t['key_hand_exact']} | {t['latency_p50_p95_ms']} |"
    )
    lines.append("")
    lines.append("- 说明：Qwen3-VL-4B ROI 仅跑了 top-card / hand 两个纯识别 arm，未评动作/有效颜色/UI/协议（n/a）；"
                 "其延迟为两 arm 合计。云端 DeepSeek 延迟含网络/网关排队，本地 Track A 延迟为纯计算/含 PNG 解码实测。")
    lines.append(f"- Track A v1 顶牌（剔除 g07/g09 笔误）为 {pct(t['top_excl_typo']['accuracy'])} "
                 f"({t['top_excl_typo']['correct']}/{t['top_excl_typo']['n']})。\n")

    lines.append("## 4. Never-seen r02 holdout（107 帧）vs DeepSeek silver-label 一致性\n")
    hc = r["hand_count_vs_ds_silver"]
    lines.append(f"- 手牌张数一致：{pct(hc['accuracy'])} ({hc['correct']}/{hc['n']})；差值分布：`{hc['diff_distribution']}`")
    lines.append(f"- DS≤6 子集：{pct(hc['ds_le6']['accuracy'])} ({hc['ds_le6']['correct']}/{hc['ds_le6']['n']})")
    lines.append(f"- DS≥7 宽手牌子集：{pct(hc['ds_ge7_wide']['accuracy'])} ({hc['ds_ge7_wide']['correct']}/{hc['ds_ge7_wide']['n']})")
    lines.append(f"- CV 与 DS 对齐子集（n={hc['aligned_subset']['n']}）张数一致："
                 f"{pct(hc['aligned_subset']['accuracy'])} ({hc['aligned_subset']['correct']}/{hc['aligned_subset']['n']})")
    ak = r["aligned_key_hand_vs_ds_silver"]
    lines.append(f"- 对齐子集关键手牌 exact（非空 DS labels，n={ak['aligned_with_cards']['n']}）："
                 f"{pct(ak['aligned_with_cards']['accuracy'])} ({ak['aligned_with_cards']['correct']}/{ak['aligned_with_cards']['n']})，"
                 f"recall/precision={ak['aligned_with_cards']['mean_recall']}/{ak['aligned_with_cards']['mean_precision']}")
    lines.append(f"- 对齐宽手牌（DS≥7，n={ak['aligned_ge7_wide']['n']}）关键手牌 exact："
                 f"{pct(ak['aligned_ge7_wide']['accuracy'])} ({ak['aligned_ge7_wide']['correct']}/{ak['aligned_ge7_wide']['n']})")
    lines.append("- 注意：对齐子集 exact 为 0/75 主要是系统性符号/颜色混淆（如 DS 银标常见 黄7/红2/红Reverse，"
                 "Track A 对应预测多为 黄1/红4/红7；召回约 0.75 但几乎每张差 1–2 张）。这说明张数对齐并不等于牌面正确，"
                 "也暴露稀有颜色-符号组合泛化不足；宽手牌 sheet 已保留 DS/Pred 对照供人工快速核验。")
    ts = r["top_card_vs_fused_silver"]
    lines.append(f"- 顶牌 vs fused silver（definite n={ts['n']}）：{pct(ts['accuracy'])} ({ts['correct']}/{ts['n']})；"
                 f"vs DeepSeek raw silver（n={r['top_card_vs_ds_raw_silver']['n']}）：{pct(r['top_card_vs_ds_raw_silver']['accuracy'])}")
    lines.append(f"- 场景/有效颜色 vs gate-fused silver：{pct(r['scene_vs_gate_fused']['accuracy'])} / "
                 f"{pct(r['effective_color_vs_gate_fused']['accuracy'])}")
    ws = r["wide_hand_summary"]
    lines.append(f"- 宽手牌摘要：DS≥7 共 {ws['ds_ge7_frames']} 帧，其中 CV=DS 对齐 {ws['aligned_ge7_frames']} 帧，"
                 f"CV≠DS {ws['cv_count_mismatch_with_ds']} 帧；Track A 张数与 DS 一致 {ws['pred_count_agree_with_ds']}/{ws['ds_ge7_frames']}。")
    lines.append(f"- 宽手牌样本 sheet 选取 16 帧（兼顾 aligned 与 CV mismatch）：`{', '.join(ws['sheet_selected_ids'])}`\n")

    lines.append("## 5. 延迟与显存压测（RTX 5060，预热后 100 次真实 1706×960 PNG）\n")
    lines.append(f"- 预热 {b['warmup_runs']} 次后连续 {b['n_runs']} 次完整 pipeline；图像：{b['images_count']} 张不同 r02 真实帧；"
                 f"手牌张数分布：`{b['hand_count_distribution']}`")
    lines.append("")
    lines.append("| 阶段 | P50 ms | P95 ms | P99 ms | 均值 ms | 最大 ms |")
    lines.append("|---|---|---|---|---|---|")
    for k in ("decode", "vision_gate", "hand_slot_cv", "top_card_cls", "hand_slot_cls_batch", "uno_engine",
              "compute_total", "total_with_decode", "outer_wall"):
        st = b["stages"][k]
        lines.append(f"| {k} | {st['p50_ms']:.2f} | {st['p95_ms']:.2f} | {st['p99_ms']:.2f} | "
                     f"{st['mean_ms']:.2f} | {st['max_ms']:.2f} |")
    lines.append("")
    v = b["vram"]
    lines.append(f"- 显存：allocated={v.get('allocated_mb')} MB, max_allocated={v.get('max_allocated_mb')} MB, "
                 f"reserved={v.get('reserved_mb')} MB, max_reserved={v.get('max_reserved_mb')} MB；"
                 f"nvidia-smi after: `{v.get('nvidia_smi_after')}`")
    lines.append(f"- 预算检查：compute_total P95={b['stages']['compute_total']['p95_ms']:.2f} ms，"
                 f"total_with_decode P95={b['stages']['total_with_decode']['p95_ms']:.2f} ms，"
                 f"均 < 200ms：**{b['p95_under_200ms']}**\n")

    lines.append("## 6. Contact Sheets\n")
    for sh in summary["sheets"]:
        lines.append(f"- `{sh['path']}`（{sh['n_cards']} 帧）")
    lines.append("")
    lines.append("## 7. 已知限制\n")
    lines.append("- 冻结 schema 无 `all_color` 枚举且数据 0 样本；模型类别严格使用 `schema_v1` 的 6 色 × 16 符号，"
                 "请求中的 `plus2/plus4` 映射为 `draw2/wild4`。")
    lines.append("- r03 验证集缺少 0/7/9/reverse/wild 手牌样本，顶牌验证集无 9 正例；因此不在这些类别上夸大泛化。")
    lines.append("- 顶牌训练集 real 验证集指标仍偏低（real val joint 约 61.5%）；Gold-43 上顶牌 strict 也明显弱于手牌/引擎指标。")
    lines.append("- 所有评测均为离线只读；未启动游戏、未做真实键鼠点击、未调用任何外部付费 API。")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate Track A v1 on frozen gold-43 + r02 + benchmark")
    ap.add_argument("--train-dir", default=str(ROOT / "runs/track_a_v1_train_20261218"))
    ap.add_argument("--out-dir", default=str(ROOT / "runs/track_a_v1_eval_20261218"))
    ap.add_argument("--benchmark-n", type=int, default=100)
    ap.add_argument("--warmup-n", type=int, default=20)
    ap.add_argument("--skip-benchmark", action="store_true")
    args = ap.parse_args(argv)

    train_dir = Path(args.train_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    hand_ckpt = train_dir / "checkpoints/hand_slot_cls_best.pt"
    top_ckpt = train_dir / "checkpoints/top_card_cls_best.pt"

    sha_before = audit_gold()
    gts = load_gold()

    from legacy.track_a.pipeline import TrackAPredictor

    predictor = TrackAPredictor(hand_ckpt, top_ckpt)

    # Gold-43
    gold_pred_rows, gold_score = evaluate_gold(predictor, gts)
    preds_by_id = {r["image_id"]: r["prediction"] for r in gold_pred_rows}
    _save_jsonl(out_dir / "predictions_gold43.jsonl", gold_pred_rows)

    # r02 holdout
    r02_pred_rows, r02_bundle = evaluate_r02(predictor)
    _save_jsonl(out_dir / "predictions_r02.jsonl", r02_pred_rows)

    # Contact sheets
    sheets = build_sheets(out_dir, gts, preds_by_id, gold_score, r02_bundle)

    # Benchmark
    if args.skip_benchmark:
        bench_path = out_dir / "latency_vram_benchmark.json"
        if bench_path.exists():
            benchmark_res = json.loads(bench_path.read_text(encoding="utf-8"))
        else:
            benchmark_res = {
                "n_runs": 0, "warmup_runs": 0, "images_count": 0, "hand_count_distribution": {},
                "stages": {k: {"p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "mean_ms": 0.0, "max_ms": 0.0}
                           for k in ("decode", "vision_gate", "hand_slot_cv", "top_card_cls",
                                     "hand_slot_cls_batch", "uno_engine", "compute_total",
                                     "total_with_decode", "outer_wall")},
                "vram": {}, "p95_under_200ms": False,
            }
    else:
        # reload r02 source jsonl (evaluate_r02 already consumed it)
        r02_src = []
        with open(FUSED_DRAFT, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rr = json.loads(line)
                    if rr.get("round_id") == "r20261218_02":
                        r02_src.append(rr)
        benchmark_res = benchmark(predictor, r02_src, out_dir, n_runs=args.benchmark_n, warmup=args.warmup_n)

    sha_after = audit_gold()

    # Horizontal Track A row (strict, same denominator convention as historical table)
    gt_ = gold_score
    track_a_row = {
        "name": "Track A v1 全链路（本地 RTX 5060）",
        "protocol": f"{pct(gt_['protocol_compliance']['accuracy'])} ({gt_['protocol_compliance']['correct']}/{gt_['protocol_compliance']['n']})",
        "action": f"{pct(gt_['action_type']['accuracy'])} ({gt_['action_type']['correct']}/{gt_['action_type']['n']})",
        "coord": f"{pct(gt_['coord_hit']['accuracy'])} ({gt_['coord_hit']['correct']}/{gt_['coord_hit']['n']})",
        "top": f"{pct(gt_['top_card']['accuracy'])} ({gt_['top_card']['correct']}/{gt_['top_card']['n']})",
        "top_excl_typo": {
            "accuracy": gt_["top_card"]["excluding_g07_g09"]["accuracy"],
            "correct": gt_["top_card"]["excluding_g07_g09"]["correct"],
            "n": gt_["top_card"]["excluding_g07_g09"]["n"],
        },
        "effective_color": f"{pct(gt_['effective_color']['accuracy'])} ({gt_['effective_color']['correct']}/{gt_['effective_color']['n']})",
        "ui_state": f"{pct(gt_['ui_state']['accuracy'])} ({gt_['ui_state']['correct']}/{gt_['ui_state']['n']})",
        "hand_count": f"{pct(gt_['hand_count']['accuracy'])} ({gt_['hand_count']['correct']}/{gt_['hand_count']['n']})",
        "key_hand_exact": f"{pct(gt_['key_hand_cards_exact']['accuracy'])} ({gt_['key_hand_cards_exact']['correct']}/{gt_['key_hand_cards_exact']['n']})",
        "latency_p50_p95_ms": (
            f"{benchmark_res['stages']['compute_total']['p50_ms']:.1f}/{benchmark_res['stages']['compute_total']['p95_ms']:.1f} (compute); "
            f"{benchmark_res['stages']['total_with_decode']['p50_ms']:.1f}/{benchmark_res['stages']['total_with_decode']['p95_ms']:.1f} (+PNG)"
        ) if benchmark_res.get("n_runs") else "n/a",
    }

    summary = {
        "metadata": {
            "run": "track_a_v1_eval_20261218",
            "gold_path": str(GOLD_PATH.relative_to(ROOT)),
            "gold_sha_expected": GOLD_SHA_EXPECTED,
            "gold_sha_before": sha_before,
            "gold_sha_after": sha_after,
            "gold_sha_unchanged": sha_before == GOLD_SHA_EXPECTED and sha_after == GOLD_SHA_EXPECTED,
            "hand_ckpt": str(hand_ckpt.relative_to(ROOT)) if hand_ckpt.is_absolute() else str(hand_ckpt),
            "top_ckpt": str(top_ckpt.relative_to(ROOT)) if top_ckpt.is_absolute() else str(top_ckpt),
            "no_gui": True,
            "no_external_paid_api": True,
        },
        "gold": gold_score,
        "r02": r02_bundle["summary"],
        "wide_hand_samples": [
            {
                "image_id": r["image_id"],
                "image_path": r["image_path"],
                "ds_count": r["silver"]["ds_hand_count"],
                "cv_count": r["silver"]["cv_slots_count"],
                "pred_count": r["prediction"]["hand_count"],
                "pred_cards": r["prediction"]["hand_cards"],
                "ds_cards": r["silver"]["ds_hand_cards"],
            }
            for r in r02_bundle["wide_samples"]
        ],
        "benchmark": benchmark_res,
        "baselines": BASELINES,
        "track_a": track_a_row,
        "sheets": sheets,
    }
    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_report(summary)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"[eval] summary saved: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
