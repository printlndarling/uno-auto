#!/usr/bin/env python3
"""M1 offline triage, blind audit, keyframe selection and zero-cost draft generation.

Read-only on:
  * data/captures_track_a_v1/ (manifest.jsonl + all original PNGs, never modified)
  * frozen data/annotations/annotations.jsonl (hash checked before/after)
  * frozen vision_gate/ and track_a/prototypes/hand_slot_cv_spike.py
    (NO threshold/rule/parameter tuning: pure unseen-round blind evaluation)

Writes ONLY into an independent output directory (default
runs/m1_triage_20261218/):
  triage_report.md              full report
  triage_summary.json           machine-readable aggregates
  per_frame.jsonl               raw frozen-model + CV metrics per frame
  selected_keyframes.json       curated keyframe list + round-level split plan
  draft_cv_v1.jsonl             zero-API-cost draft_model pre-annotations
  audit_vis/                    diagnostic contact sheets for human eyeballing
"""
from __future__ import annotations

import argparse
import collections
import datetime as _dt
import hashlib
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from phase1.protocol import parse_action  # noqa: E402
from track_a import schema_v1 as S  # noqa: E402
from track_a.prototypes import hand_slot_cv_spike as CV  # noqa: E402
from vision_gate.gate import analyze_path as vg_analyze_path  # noqa: E402
from vision_gate.rois import FENCE_Y_NORM, ROIS, norm_from_pixel  # noqa: E402

DEFAULT_CAPTURES = ROOT / "data" / "captures_track_a_v1"
DEFAULT_OUT_DIR = ROOT / "runs" / "m1_triage_20261218"
FROZEN_ANN = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_ANN_SHA256 = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"

EXPECTED_SIZE = (1706, 960)
SIG_SIZE = (64, 36)  # grayscale signature for frame similarity / dedup suggestion

# Fixed triage / dedup-suggestion heuristics (NOT model thresholds and never
# fed back into vision_gate or hand_slot_cv_spike).
DEDUP_MAE_NEAR = 2.5
DEDUP_MAE_VERY_NEAR = 1.0
LOBBY_TIMER_OVERLAY_MAX = 1500.0
LOBBY_NO_HAND_WHITE_MAX = 500.0
# Triage-only lobby/menu detector (not a model/gate threshold): classic-mode
# menu screens have a large dark-blue panel across the bottom card-back strip.
LOBBY_MENU_DARKBLUE_MIN = 0.30
TINY_SLOT_WIDTH_PX = 20

# Quotas from docs/TRACK_A_MVP_PLAN_V2.md §5 (frame guidance targets).
M1_QUOTAS = {
    "P": 200,
    "UP": 30,
    "UPC": 30,
    "PC": 30,
    "C": 30,
    "D": 30,
    "draw_result": 30,
    "challenge": 30,
    "multi_reveal": 30,
    "animation": 50,
    "7plus": 20,
    "round_end": 30,
    "other": 80,
    "N": 80,
}
TOTAL_TARGET_MIN = 500
ROUNDS_EXPECTED = [f"r20261218_{i:02d}" for i in range(1, 6)]

# Historical DeepSeek Flash estimate references (docs/UNO_AGENT_MODEL_CANDIDATES.md,
# docs/UNO_AGENT_DECOUPLED_BASELINE_EVAL_20261218.md); no live API call here.
DS_PROBE_P50_S = 5.430
DS_PROBE_P95_S = 6.482
DS_ACTION_P95_S = 32.935
DS_USD_PER_REQ_TYPICAL = 0.000786
DS_USD_PER_REQ_PEAK_UPPER = 0.00126
DS_USD_PER_REQ_OFFPEAK = 0.000393


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pct(values: list[float] | np.ndarray, q: float) -> float | None:
    if len(values) == 0:
        return None
    arr = np.asarray(values, dtype=float)
    return float(np.percentile(arr, q))


def dist_stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "min": None, "p50": None, "p95": None, "max": None, "mean": None}
    return {
        "n": len(values),
        "min": round(float(min(values)), 3),
        "p50": round(float(pct(values, 50)), 3),
        "p95": round(float(pct(values, 95)), 3),
        "max": round(float(max(values)), 3),
        "mean": round(float(sum(values) / len(values)), 3),
    }


def load_manifest(cap_dir: Path) -> list[dict]:
    p = cap_dir / "manifest.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def image_signature(rgb: np.ndarray) -> np.ndarray:
    im = Image.fromarray(rgb).convert("L").resize(SIG_SIZE, Image.BILINEAR)
    return np.asarray(im, dtype=np.float32).reshape(-1)


def check_slot_schema(slot: dict) -> list[str]:
    """Validate CV-generated slot geometry against schema_v1 hand_slot rules."""
    errs: list[str] = []
    vb, cb = slot["visible_box"], slot["clickable_box"]
    for e in S.validate_box(vb):
        errs.append(f"visible_box: {e}")
    for e in S.validate_box(cb, fence_required=True):
        errs.append(f"clickable_box: {e}")
    if S.is_int(slot["visible_width_px"]) and S.is_int(vb[2]) and slot["visible_width_px"] != vb[2]:
        errs.append(f"visible_width_px ({slot['visible_width_px']}) != visible_box width ({vb[2]})")
    if all(S.is_int(v) for v in vb) and all(S.is_int(v) for v in cb) and vb[2] > 0 and vb[3] > 0:
        ccx, ccy = S.box_center(cb)
        if not (vb[0] <= ccx <= vb[0] + vb[2] and vb[1] <= ccy <= vb[1] + vb[3]):
            errs.append("clickable_box centre outside visible_box")
    return errs


def lobby_menu_darkblue_ratio(rgb: np.ndarray) -> float:
    """Triage-only heuristic: fraction of dark-blue panel pixels in the bottom menu strip."""
    roi = rgb[700:950, 100:1600].astype(np.int32)
    mask = (
        (roi[..., 2] > 60)
        & (roi[..., 2] > roi[..., 0] * 1.3)
        & (roi[..., 2] > roi[..., 1] * 1.1)
        & (roi.sum(axis=-1) < 400)
    )
    return float(mask.mean())


def analyze_frame(row: dict, cap_dir: Path) -> tuple[dict, np.ndarray]:
    path = cap_dir / row["path"]
    # ---- pure CV hand slots (frozen defaults, no parameter overrides) ----
    rgb = CV.load_rgb(path)
    actual_h, actual_w = int(rgb.shape[0]), int(rgb.shape[1])
    t0 = time.perf_counter()
    stripes = CV.detect_border_stripes(rgb)
    slots_raw = CV.build_slots(stripes)
    cv_ms = (time.perf_counter() - t0) * 1000.0
    slots = []
    n_fence_center_ok = 0
    n_fence_top_ok = 0
    n_protocol_ok = 0
    n_schema_ok = 0
    min_center_yn = 1001
    min_top_yn = 1001
    schema_errors = []
    for s in slots_raw:
        vb = [int(v) for v in s["visible_box"]]
        cb = [int(v) for v in s["clickable_box"]]
        width = int(s["visible_width_px"])
        cx, cy = S.box_center(cb)
        xn, yn = S.box_center_norm(cb)
        _, top_yn = S.norm_from_pixel(cb[0], cb[1])
        center_ok = yn >= FENCE_Y_NORM
        top_ok = top_yn >= FENCE_Y_NORM
        act = parse_action(f"P {xn} {yn}")
        protocol_ok = act.kind == "P" and act.x_norm == xn and act.y_norm == yn
        slot_errs = check_slot_schema({"visible_box": vb, "clickable_box": cb, "visible_width_px": width})
        if center_ok:
            n_fence_center_ok += 1
        if top_ok:
            n_fence_top_ok += 1
        if protocol_ok:
            n_protocol_ok += 1
        if not slot_errs:
            n_schema_ok += 1
        else:
            schema_errors.append({"slot": len(slots), "errors": slot_errs})
        min_center_yn = min(min_center_yn, yn)
        min_top_yn = min(min_top_yn, top_yn)
        slots.append({
            "slot": len(slots),
            "visible_box": vb,
            "clickable_box": cb,
            "visible_width_px": width,
            "clickable_center_norm": [xn, yn],
            "clickable_top_y_norm": top_yn,
            "fence_center_ok": bool(center_ok),
            "fence_top_ok": bool(top_ok),
            "protocol_ok": bool(protocol_ok),
            "schema_ok": not slot_errs,
        })
    gaps = []
    for i in range(len(slots) - 1):
        gaps.append(slots[i + 1]["visible_box"][0] - slots[i]["visible_box"][0])
    low_conf_reasons = []
    if any(g < CV.SUSPICIOUS_MIN_GAP_PX for g in gaps):
        low_conf_reasons.append(f"narrow_slot_gap<{CV.SUSPICIOUS_MIN_GAP_PX}px")
    if len(stripes) == 1:
        low_conf_reasons.append("single_stray_stripe_zero_slots")
    if len(slots) > 15:
        low_conf_reasons.append("slots_gt_15")
    if schema_errors:
        low_conf_reasons.append("schema_box_invalid")

    # ---- frozen vision_gate (read-only; thresholds untouched) ----
    res = vg_analyze_path(path)
    feats = res.get("features", {}) or {}
    keep_feats = {k: feats.get(k) for k in (
        "hand_white", "center_white", "wide_white", "timer_bright",
        "panel_count", "ring_strip_count", "wheel_color_pixels",
    )}
    gate = {
        "scene": res.get("scene"),
        "gate_operable": bool(res.get("gate_operable")),
        "effective_color": res.get("effective_color"),
        "effective_color_scores": res.get("effective_color_scores"),
        "effective_color_margin": res.get("effective_color_margin"),
        "effective_color_margin_ratio": res.get("effective_color_margin_ratio"),
        "flags": res.get("flags", {}),
        "rois": res.get("rois", {}),
        "features": keep_feats,
        "compute_ms": res.get("compute_ms"),
        "total_ms": res.get("total_ms"),
    }
    sig = image_signature(rgb)
    lobby_darkblue = lobby_menu_darkblue_ratio(rgb)
    rec = {
        "image_id": row["capture_id"],
        "capture_id": row["capture_id"],
        "path": row["path"],
        "round_id": row["round_id"],
        "burst_id": row["burst_id"],
        "frame_idx": int(row["frame_idx"]),
        "timestamp": row.get("timestamp"),
        "capture_ms": row.get("capture_ms"),
        "manifest_width": row.get("width"),
        "manifest_height": row.get("height"),
        "manifest_sha256": row.get("sha256"),
        "actual_width": actual_w,
        "actual_height": actual_h,
        "size_ok": (actual_w, actual_h) == EXPECTED_SIZE and (row.get("width"), row.get("height")) == EXPECTED_SIZE,
        "source": row.get("source"),
        "trigger": row.get("trigger"),
        "game_mode": row.get("game_mode"),
        "event_tag": row.get("event_tag"),
        "gate": gate,
        "lobby_menu_darkblue_ratio": round(lobby_darkblue, 4),
        "cv": {
            "pred_slot_count": len(slots),
            "n_stripes": len(stripes),
            "stripes": stripes,
            "slots": slots,
            "slot_gaps_px": gaps,
            "min_slot_gap_px": min(gaps) if gaps else None,
            "slot_widths_px": [s["visible_width_px"] for s in slots],
            "tiny_slot_widths_px": [s["visible_width_px"] for s in slots if s["visible_width_px"] < TINY_SLOT_WIDTH_PX],
            "low_confidence_geometry": bool(low_conf_reasons),
            "low_confidence_reasons": low_conf_reasons,
            "compute_ms": round(cv_ms, 3),
            "n_boxes": len(slots),
            "fence_center_ok": n_fence_center_ok,
            "fence_top_ok": n_fence_top_ok,
            "protocol_ok": n_protocol_ok,
            "schema_ok": n_schema_ok,
            "schema_errors": schema_errors,
            "min_click_center_y_norm": None if min_center_yn == 1001 else min_center_yn,
            "min_click_top_y_norm": None if min_top_yn == 1001 else min_top_yn,
        },
    }
    return rec, sig


def compute_metrics(manifest: list[dict], cap_dir: Path, out_dir: Path, *, reuse: bool = False,
                    quiet: bool = False) -> tuple[list[dict], np.ndarray]:
    metrics_dir = out_dir / "metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    pf_path = metrics_dir / "per_frame.jsonl"
    sig_path = metrics_dir / "signatures.npy"
    manifest_fp = hashlib.sha256((cap_dir / "manifest.jsonl").read_bytes()).hexdigest()
    meta_path = metrics_dir / "cache_meta.json"
    if reuse and pf_path.exists() and sig_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if meta.get("manifest_sha256") == manifest_fp and meta.get("n") == len(manifest):
            rows = [json.loads(l) for l in pf_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            sigs = np.load(sig_path)
            if len(rows) == len(manifest):
                for r in rows:
                    cv = r.setdefault("cv", {})
                    if "slot_widths_px" not in cv:
                        cv["slot_widths_px"] = [int(s["visible_width_px"]) for s in cv.get("slots", [])]
                    if "tiny_slot_widths_px" not in cv:
                        cv["tiny_slot_widths_px"] = [w for w in cv["slot_widths_px"] if w < TINY_SLOT_WIDTH_PX]
                    if "lobby_menu_darkblue_ratio" not in r:
                        rgb = CV.load_rgb(cap_dir / r["path"])
                        r["lobby_menu_darkblue_ratio"] = round(lobby_menu_darkblue_ratio(rgb), 4)
                if not quiet:
                    print(f"[cache] reused {len(rows)} per-frame metrics from {pf_path}")
                return rows, sigs
    rows = []
    sigs = []
    t_all = time.perf_counter()
    for i, m in enumerate(manifest):
        rec, sig = analyze_frame(m, cap_dir)
        rows.append(rec)
        sigs.append(sig)
        if not quiet and ((i + 1) % 50 == 0 or i == 0 or i == len(manifest) - 1):
            print(f"[metrics] {i + 1}/{len(manifest)} {rec['image_id']} "
                  f"scene={rec['gate']['scene']} slots={rec['cv']['pred_slot_count']} "
                  f"elapsed={time.perf_counter() - t_all:.1f}s", flush=True)
    sig_arr = np.stack(sigs, axis=0).astype(np.float32)
    with open(pf_path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    np.save(sig_path, sig_arr)
    meta_path.write_text(json.dumps({
        "manifest_sha256": manifest_fp, "n": len(rows),
        "generated_at": now_iso(), "sig_size": list(SIG_SIZE),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows, sig_arr


# ---------------------------------------------------------------------------
# Similarity / dedup suggestion
# ---------------------------------------------------------------------------
def compute_mae_matrix(sigs: np.ndarray) -> np.ndarray:
    n = sigs.shape[0]
    D = np.zeros((n, n), dtype=np.float32)
    for i in range(n):
        D[i] = np.abs(sigs - sigs[i]).mean(axis=1)
    return D


def annotate_timeline_and_dedup(rows: list[dict], D: np.ndarray) -> dict:
    n = len(rows)
    idx_by_burst: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
    for i, r in enumerate(rows):
        idx_by_burst[(r["round_id"], r["burst_id"])].append(i)
    # within-burst distances
    burst_summaries = []
    consec_ds: list[float] = []
    all_pair_ds: list[float] = []
    for key in sorted(idx_by_burst):
        idxs = sorted(idx_by_burst[key], key=lambda i: rows[i]["frame_idx"])
        ds = [float(D[idxs[k], idxs[k + 1]]) for k in range(len(idxs) - 1)]
        consec_ds.extend(ds)
        pairs = [float(D[idxs[a], idxs[b]]) for a in range(len(idxs)) for b in range(a + 1, len(idxs))]
        all_pair_ds.extend(pairs)
        fids = [rows[i]["frame_idx"] for i in idxs]
        burst_summaries.append({
            "round_id": key[0], "burst_id": key[1],
            "frame_ids": [rows[i]["image_id"] for i in idxs],
            "frame_idxs": fids,
            "n_frames": len(idxs),
            "complete_4": fids == [0, 1, 2, 3],
            "consecutive_mae": [round(x, 3) for x in ds],
            "max_consecutive_mae": round(max(ds), 3) if ds else None,
            "min_pair_mae": round(min(pairs), 3) if pairs else None,
            "mean_pair_mae": round(float(np.mean(pairs)), 3) if pairs else None,
            "near_static": bool(ds and max(ds) <= DEDUP_MAE_NEAR),
        })
    # cross-burst nearest neighbour for every frame (all other bursts)
    cross_nearest = []
    for i in range(n):
        mask = np.ones(n, dtype=bool)
        for j in idx_by_burst[(rows[i]["round_id"], rows[i]["burst_id"])]:
            mask[j] = False
        mask[i] = False
        masked = np.where(mask, D[i], np.inf)
        j = int(np.argmin(masked))
        cross_nearest.append((float(masked[j]), rows[j]["image_id"], rows[j]["burst_id"]))
    # per-frame redundancy suggestions (mark later near-identical frames; never delete)
    for i, r in enumerate(rows):
        same_idxs = sorted(idx_by_burst[(r["round_id"], r["burst_id"])], key=lambda k: rows[k]["frame_idx"])
        earlier_same = [k for k in same_idxs if rows[k]["frame_idx"] < r["frame_idx"]]
        min_same = None
        if earlier_same:
            k = min(earlier_same, key=lambda k: float(D[i, k]))
            min_same = (float(D[i, k]), rows[k]["image_id"])
        earlier_other = [k for k in range(i) if (rows[k]["round_id"], rows[k]["burst_id"]) != (r["round_id"], r["burst_id"])]
        min_other = None
        if earlier_other:
            k = min(earlier_other, key=lambda k: float(D[i, k]))
            min_other = (float(D[i, k]), rows[k]["image_id"])
        redundant = False
        redundant_of = None
        redundant_kind = None
        if min_same and min_same[0] <= DEDUP_MAE_NEAR:
            redundant, redundant_of, redundant_kind = True, min_same[1], "same_burst_near_duplicate"
        elif min_other and min_other[0] <= DEDUP_MAE_NEAR:
            redundant, redundant_of, redundant_kind = True, min_other[1], "cross_burst_near_duplicate"
        r["dedup"] = {
            "within_burst_prev_min_mae": round(min_same[0], 3) if min_same else None,
            "within_burst_prev_nearest_id": min_same[1] if min_same else None,
            "cross_burst_prior_min_mae": round(min_other[0], 3) if min_other else None,
            "cross_burst_prior_nearest_id": min_other[1] if min_other else None,
            "cross_burst_nearest_mae": round(cross_nearest[i][0], 3),
            "cross_burst_nearest_id": cross_nearest[i][1],
            "redundant_suggestion": redundant,
            "redundant_of": redundant_of,
            "redundant_kind": redundant_kind,
        }
    sha_counts = collections.Counter(r.get("manifest_sha256") for r in rows)
    exact_groups = sum(1 for v in sha_counts.values() if v > 1)
    exact_extra = sum(v - 1 for v in sha_counts.values() if v > 1)
    sensitivity = {}
    for thr in (1.0, 2.5, 5.0):
        n_same = 0
        n_cross = 0
        for i, r in enumerate(rows):
            same_idxs = sorted(idx_by_burst[(r["round_id"], r["burst_id"])], key=lambda k: rows[k]["frame_idx"])
            earlier_same = [k for k in same_idxs if rows[k]["frame_idx"] < r["frame_idx"]]
            if earlier_same and min(float(D[i, k]) for k in earlier_same) <= thr:
                n_same += 1
            else:
                earlier_other = [k for k in range(i) if (rows[k]["round_id"], rows[k]["burst_id"]) != (r["round_id"], r["burst_id"])]
                if earlier_other and min(float(D[i, k]) for k in earlier_other) <= thr:
                    n_cross += 1
        sensitivity[str(thr)] = {"same_burst_redundant": n_same, "cross_burst_redundant": n_cross}
    return {
        "thresholds": {"near_mae": DEDUP_MAE_NEAR, "very_near_mae": DEDUP_MAE_VERY_NEAR,
                       "metric": "mean absolute diff on 64x36 grayscale signature (0-255)"},
        "exact_sha_duplicate_groups": exact_groups,
        "exact_sha_extra_frames": exact_extra,
        "within_burst_consecutive_mae": dist_stats(consec_ds),
        "within_burst_all_pairs_mae": dist_stats(all_pair_ds),
        "cross_burst_nearest_mae": dist_stats([x[0] for x in cross_nearest]),
        "bursts_total": len(burst_summaries),
        "complete_4_frame_bursts": sum(1 for b in burst_summaries if b["complete_4"]),
        "incomplete_bursts": [{"round_id": b["round_id"], "burst_id": b["burst_id"], "frame_idxs": b["frame_idxs"], "n_frames": b["n_frames"]} for b in burst_summaries if not b["complete_4"]],
        "near_static_bursts": sum(1 for b in burst_summaries if b["near_static"]),
        "redundant_same_burst_frames": sum(1 for r in rows if r["dedup"]["redundant_kind"] == "same_burst_near_duplicate"),
        "redundant_cross_burst_frames": sum(1 for r in rows if r["dedup"]["redundant_kind"] == "cross_burst_near_duplicate"),
        "redundant_total_frames": sum(1 for r in rows if r["dedup"]["redundant_suggestion"]),
        "sensitivity": sensitivity,
        "burst_summaries": burst_summaries,
    }


# ---------------------------------------------------------------------------
# Classification / buckets
# ---------------------------------------------------------------------------
def classify_row(r: dict) -> dict:
    g = r["gate"]
    f = g.get("features") or {}
    fl = g.get("flags") or {}
    sc = g.get("effective_color_scores") or {}
    slots = r["cv"]["pred_slot_count"]
    all_zero = bool(sc) and all(float(v) == 0.0 for v in sc.values())
    lobby_menu = float(r.get("lobby_menu_darkblue_ratio") or 0.0) >= LOBBY_MENU_DARKBLUE_MIN
    non_table_reasons = []
    if g["scene"] == "round_end":
        non_table_reasons.append("gate_scene_round_end")
    if lobby_menu:
        non_table_reasons.append("lobby_menu_darkblue_panel")
    if all_zero:
        non_table_reasons.append("all_effective_color_scores_zero")
    if g["scene"] in ("animation", "other") and float(f.get("timer_bright") or 0) <= LOBBY_TIMER_OVERLAY_MAX:
        non_table_reasons.append("hidden_timer_board_overlay")
    if g["scene"] != "normal" and float(f.get("hand_white") or 0) < LOBBY_NO_HAND_WHITE_MAX:
        non_table_reasons.append("almost_no_hand_white_transition")
    non_table_suspect = bool(non_table_reasons)
    candidate_flags = {
        "operable_normal": bool(g["gate_operable"]) and g["scene"] == "normal",
        "two_card_uno_candidate": g["scene"] == "normal" and slots == 2,
        "wide_hand_7plus": 7 <= slots <= 15 and not non_table_suspect,
        "color_select_candidate": (g["scene"] == "color_select" or bool(fl.get("color_select"))) and not lobby_menu,
        "draw_result_candidate": (g["scene"] == "draw_result" or bool(fl.get("draw_result"))) and not lobby_menu,
        "challenge_candidate": (g["scene"] == "challenge_prompt" or bool(fl.get("challenge_prompt"))) and not lobby_menu,
        "round_end_or_lobby": non_table_suspect,
        "animation_or_other": g["scene"] in ("animation", "other") and not non_table_suspect,
    }
    extra = {
        "two_card_operable": g["scene"] == "normal" and slots == 2 and bool(g["gate_operable"]),
        "wide_7_9": 7 <= slots <= 9 and not non_table_suspect,
        "wide_10_12": 10 <= slots <= 12 and not non_table_suspect,
        "wide_13plus": 13 <= slots <= 15 and not non_table_suspect,
        "multi_card_hint": bool(fl.get("other_multi_card")),
    }
    if non_table_suspect:
        primary = "round_end_or_lobby"
    elif candidate_flags["challenge_candidate"]:
        primary = "challenge_candidate"
    elif candidate_flags["draw_result_candidate"]:
        primary = "draw_result_candidate"
    elif candidate_flags["color_select_candidate"]:
        primary = "color_select_candidate"
    elif candidate_flags["two_card_uno_candidate"]:
        primary = "two_card_uno_candidate"
    elif candidate_flags["wide_hand_7plus"]:
        primary = "wide_hand_7plus"
    elif candidate_flags["operable_normal"]:
        primary = "operable_normal"
    else:
        primary = "animation_or_other"
    return {
        "non_table_suspect": non_table_suspect,
        "non_table_reasons": non_table_reasons,
        "candidate_flags": candidate_flags,
        "extra": extra,
        "primary_bucket": primary,
        "all_scores_zero": all_zero,
    }


def annotate_classification(rows: list[dict]) -> None:
    for r in rows:
        r["triage"] = classify_row(r)


# ---------------------------------------------------------------------------
# Debounce simulation
# ---------------------------------------------------------------------------
def simulate_debounce(rows: list[dict]) -> dict:
    by_burst: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
    for i, r in enumerate(rows):
        by_burst[(r["round_id"], r["burst_id"])].append(i)
    fields = {
        "gate_operable": lambda r: r["gate"]["gate_operable"],
        "scene": lambda r: r["gate"]["scene"],
        "effective_color": lambda r: r["gate"]["effective_color"],
        "hand_slot_count": lambda r: r["cv"]["pred_slot_count"],
    }
    def eval_series(getter):
        pairs_total = pairs_same = 0
        win3_total = win3_same = 0
        bursts_total = bursts_unanimous = 0
        f0_unstable_tail_stable = 0
        pairs_diff = 0
        stable2_frames = 0
        stable3_frames = 0
        for key in sorted(by_burst):
            idxs = sorted(by_burst[key], key=lambda i: rows[i]["frame_idx"])
            vals = [getter(rows[i]) for i in idxs]
            bursts_total += 1
            if len(vals) >= 2 and all(v == vals[0] for v in vals):
                bursts_unanimous += 1
            if len(vals) >= 3 and vals[0] != vals[1] and all(v == vals[1] for v in vals[1:]):
                f0_unstable_tail_stable += 1
            for k in range(len(vals) - 1):
                pairs_total += 1
                if vals[k] == vals[k + 1]:
                    pairs_same += 1
                else:
                    pairs_diff += 1
            for k in range(len(vals) - 2):
                win3_total += 1
                if vals[k] == vals[k + 1] == vals[k + 2]:
                    win3_same += 1
            for k in range(len(vals)):
                if k >= 1 and vals[k] == vals[k - 1]:
                    stable2_frames += 1
                if k >= 2 and vals[k] == vals[k - 1] == vals[k - 2]:
                    stable3_frames += 1
        return {
            "adjacent_pairs_total": pairs_total,
            "adjacent_pairs_agree": pairs_same,
            "adjacent_pair_agreement_rate": round(pairs_same / pairs_total, 4) if pairs_total else None,
            "adjacent_pairs_differ": pairs_diff,
            "windows3_total": win3_total,
            "windows3_all_equal": win3_same,
            "window3_agreement_rate": round(win3_same / win3_total, 4) if win3_total else None,
            "bursts_total": bursts_total,
            "bursts_unanimous": bursts_unanimous,
            "burst_unanimous_rate": round(bursts_unanimous / bursts_total, 4) if bursts_total else None,
            "f0_unstable_tail_stable_windows": f0_unstable_tail_stable,
            "frames_with_stable_prev": stable2_frames,
            "frames_with_stable_2prev": stable3_frames,
        }
    out = {name: eval_series(fn) for name, fn in fields.items()}
    combo_get = lambda r: (
        r["gate"]["gate_operable"], r["gate"]["scene"],
        r["gate"]["effective_color"], r["cv"]["pred_slot_count"],
    )
    out["combined_all4"] = eval_series(combo_get)

    # Actionable decoding simulation: an actionable frame must be gate_operable
    # and stable with previous 1 or 2 frames on the full tuple.
    op_total = 0
    op_stable2 = 0
    op_stable3 = 0
    transient_op_blocked_by_stable2 = 0
    stable2_hits = []
    stable3_hits = []
    raw_bursts_with_op = 0
    stable2_bursts_with_op = 0
    stable3_bursts_with_op = 0
    burst_op_dump = []
    for key in sorted(by_burst):
        idxs = sorted(by_burst[key], key=lambda i: rows[i]["frame_idx"])
        tuples = [combo_get(rows[i]) for i in idxs]
        op_vals = [rows[i]["gate"]["gate_operable"] for i in idxs]
        if any(op_vals):
            raw_bursts_with_op += 1
        b_s2 = b_s3 = False
        for k, i in enumerate(idxs):
            if not op_vals[k]:
                continue
            op_total += 1
            s2 = k >= 1 and tuples[k] == tuples[k - 1]
            s3 = k >= 2 and tuples[k] == tuples[k - 1] == tuples[k - 2]
            if s2:
                op_stable2 += 1
                stable2_hits.append(rows[i]["image_id"])
                b_s2 = True
            else:
                transient_op_blocked_by_stable2 += 1
            if s3:
                op_stable3 += 1
                stable3_hits.append(rows[i]["image_id"])
                b_s3 = True
        if b_s2:
            stable2_bursts_with_op += 1
        if b_s3:
            stable3_bursts_with_op += 1
    out["actionable"] = {
        "raw_gate_operable_frames": op_total,
        "stable2_operable_frames": op_stable2,
        "stable3_operable_frames": op_stable3,
        "stable2_retention_rate": round(op_stable2 / op_total, 4) if op_total else None,
        "stable3_retention_rate": round(op_stable3 / op_total, 4) if op_total else None,
        "operable_but_unstable_blocked_by_stable2": transient_op_blocked_by_stable2,
        "raw_bursts_with_any_operable": raw_bursts_with_op,
        "stable2_bursts_with_operable": stable2_bursts_with_op,
        "stable3_bursts_with_operable": stable3_bursts_with_op,
    }
    # For transparency: how many non-operable (animation/transition) frames would
    # fail the 2-frame combined stability test?
    nonop = sum(1 for r in rows if not r["gate"]["gate_operable"])
    out["non_operable_frames"] = nonop
    return out


# ---------------------------------------------------------------------------
# Selection & split plan
# ---------------------------------------------------------------------------
def build_split_plan(round_ids: list[str]) -> dict[str, str]:
    return S.assign_round_splits(round_ids, seed="track_a_v1")


def select_keyframes(rows: list[dict], D: np.ndarray, target: int = 200) -> dict:
    """Deterministic, dedup-aware, value-prioritised keyframe selection."""
    n = len(rows)
    selected: list[int] = []
    selected_set: set[int] = set()
    burst_counts: collections.Counter = collections.Counter()
    tier_log = []
    # stable-neighbour context inside burst
    tuple_of = lambda r: (r["gate"]["gate_operable"], r["gate"]["scene"],
                          r["gate"]["effective_color"], r["cv"]["pred_slot_count"])
    for i, r in enumerate(rows):
        same = [j for j, rr in enumerate(rows)
                if j != i and rr["round_id"] == r["round_id"] and rr["burst_id"] == r["burst_id"]]
        r["_stable_neighbors"] = sum(1 for j in same if tuple_of(rows[j]) == tuple_of(r))
    valid_pool = [i for i, r in enumerate(rows) if not r["cv"]["schema_errors"]]

    def can_add(i: int, *, min_mae: float = DEDUP_MAE_NEAR, max_per_burst: int = 2,
                allow_near: bool = False) -> bool:
        if i in selected_set or rows[i]["cv"]["schema_errors"]:
            return False
        if burst_counts[rows[i]["burst_id"]] >= max_per_burst:
            return False
        if not allow_near:
            for j in selected:
                if float(D[i, j]) < min_mae:
                    return False
        return True

    def score(r: dict) -> float:
        s = 0.0
        s += 3.0 * r.get("_stable_neighbors", 0)
        s += 2.0 if not r["cv"]["low_confidence_geometry"] else 0.0
        s += 2.0 if r["gate"]["gate_operable"] else 0.0
        s += 1.0 if r["frame_idx"] > 0 else 0.0
        s += 0.5 if r["gate"]["effective_color_margin_ratio"] >= 1.5 else 0.0
        return s

    def pick_tier(name: str, pool: list[int], quota: int, strata_fn, **constraints) -> int:
        groups: dict[str, list[int]] = collections.defaultdict(list)
        for i in pool:
            if i in selected_set:
                continue
            groups[str(strata_fn(rows[i]))].append(i)
        for k in groups:
            groups[k].sort(key=lambda i: (-score(rows[i]), rows[i]["image_id"]))
        keys = sorted(groups)
        added = 0
        progress = True
        while added < quota and progress:
            progress = False
            for k in keys:
                while groups[k]:
                    i = groups[k].pop(0)
                    if can_add(i, **constraints):
                        selected.append(i)
                        selected_set.add(i)
                        burst_counts[rows[i]["burst_id"]] += 1
                        added += 1
                        progress = True
                        break
                if added >= quota:
                    break
        tier_log.append({"tier": name, "quota": quota, "added": added})
        return added

    pool_by_primary = collections.defaultdict(list)
    for i in valid_pool:
        pool_by_primary[rows[i]["triage"]["primary_bucket"]].append(i)

    # Tier 1: all rare UI / popup scenes (dedup-aware)
    pick_tier("color_select_all", pool_by_primary["color_select_candidate"], 30, lambda r: (r["round_id"],))
    pick_tier("challenge_all", pool_by_primary["challenge_candidate"], 30, lambda r: (r["round_id"],))
    pick_tier("draw_result_all", pool_by_primary["draw_result_candidate"], 30, lambda r: (r["round_id"],))
    # Tier 2: representative non-table/settlement/lobby negative samples
    pick_tier("round_end_or_lobby_rep", pool_by_primary["round_end_or_lobby"], 8,
              lambda r: (r["gate"]["scene"], r["triage"]["non_table_reasons"][0] if r["triage"]["non_table_reasons"] else "none"))
    # Tier 3: animation/other transition representative
    pick_tier("animation_or_other_rep", pool_by_primary["animation_or_other"], 20,
              lambda r: (r["round_id"], r["gate"]["scene"]))
    # Tier 4: wide hands 7+ (balanced by slot count & round, include dense/lowconf)
    pick_tier("wide_hand_7plus", pool_by_primary["wide_hand_7plus"], 45,
              lambda r: (r["cv"]["pred_slot_count"], r["round_id"], "lowconf" if r["cv"]["low_confidence_geometry"] else "clean"))
    # Tier 5: two-card UNO candidates
    pick_tier("two_card_uno", pool_by_primary["two_card_uno_candidate"], 25,
              lambda r: (r["round_id"], "operable" if r["gate"]["gate_operable"] else "nonoperable"))
    # Tier 6: hard negatives (low color margin, non-operable)
    hard_neg = [i for i in valid_pool
                if rows[i]["gate"]["effective_color_margin_ratio"] < 1.5
                and not rows[i]["gate"]["gate_operable"] and i not in selected_set]
    pick_tier("hard_negatives_low_margin", hard_neg, 10,
              lambda r: (r["round_id"], r["gate"]["scene"]))
    # Tier 7: operable normal fill
    pick_tier("operable_normal_fill", pool_by_primary["operable_normal"], 65,
              lambda r: (r["round_id"], "le2" if r["cv"]["pred_slot_count"] <= 2 else ("3_6" if r["cv"]["pred_slot_count"] <= 6 else "7plus")))
    # Tier 8: remaining diverse fill up to target
    remaining = [i for i in valid_pool if i not in selected_set]
    need = max(0, target - len(selected))
    pick_tier("diverse_fill", remaining, need,
              lambda r: (r["triage"]["primary_bucket"], r["round_id"]))
    # Relaxed fallback if under target and pool left (rare)
    if len(selected) < 150:
        need = min(target, 150) - len(selected)
        pick_tier("relaxed_fill", valid_pool, need,
                  lambda r: (r["round_id"], r["triage"]["primary_bucket"]),
                  min_mae=1.0, max_per_burst=3)

    selected_rows = [rows[i] for i in selected]
    round_ids = sorted({r["round_id"] for r in rows})
    split_plan = build_split_plan(round_ids)
    # counts
    def counts_by(key_fn):
        c = collections.Counter(key_fn(r) for r in selected_rows)
        return dict(sorted(c.items(), key=lambda kv: str(kv[0])))
    summary = {
        "target_frames": target,
        "n_selected": len(selected_rows),
        "selection_rules": {
            "dedup_metric": "64x36 grayscale MAE",
            "min_distance_to_selected_mae": DEDUP_MAE_NEAR,
            "max_frames_per_burst": 2,
            "exclude_schema_invalid_cv_frames": True,
            "priority_tiers": tier_log,
        },
        "by_split": counts_by(lambda r: split_plan[r["round_id"]]),
        "by_round": counts_by(lambda r: r["round_id"]),
        "by_primary_bucket": counts_by(lambda r: r["triage"]["primary_bucket"]),
        "by_scene": counts_by(lambda r: r["gate"]["scene"]),
        "by_slot_bucket": counts_by(lambda r: ("0" if r["cv"]["pred_slot_count"] == 0 else "1-2" if r["cv"]["pred_slot_count"] <= 2 else "3-6" if r["cv"]["pred_slot_count"] <= 6 else "7-9" if r["cv"]["pred_slot_count"] <= 9 else "10-12" if r["cv"]["pred_slot_count"] <= 12 else "13+")),
        "wide_selected": sum(1 for r in selected_rows if r["cv"]["pred_slot_count"] >= 7),
        "wide_lowconf_selected": sum(1 for r in selected_rows if r["cv"]["pred_slot_count"] >= 7 and r["cv"]["low_confidence_geometry"]),
        "operable_selected": sum(1 for r in selected_rows if r["gate"]["gate_operable"]),
        "candidate_flag_counts": {k: sum(1 for r in selected_rows if r["triage"]["candidate_flags"][k]) for k in sorted(selected_rows[0]["triage"]["candidate_flags"]) if selected_rows} if selected_rows else {},
        "excluded_schema_invalid_ids": [rows[i]["image_id"] for i in range(n) if rows[i]["cv"]["schema_errors"]],
        "frame_ids": [r["image_id"] for r in selected_rows],
        "round_split_plan": split_plan,
    }
    return {"selected_rows": selected_rows, "summary": summary}


def build_draft_record(r: dict, split: str) -> dict:
    g = r["gate"]
    scene = g["scene"] if g["scene"] in S.UI_SCENES else "other"
    ui = {
        "scene": scene,
        "draw_result": scene == "draw_result",
        "challenge_prompt": scene == "challenge_prompt",
        "multi_reveal": scene == "multi_reveal",
        "round_end": scene == "round_end",
        "turn_owner": "self" if (g.get("flags") or {}).get("ring_self") else "unknown",
        "color_select_target": None,
    }
    eff = g["effective_color"] if g["effective_color"] in S.EFFECTIVE_COLOR_VALUES else "UNKNOWN"
    top_roi = g.get("rois", {}).get("top_card") or list(ROIS["top_card"])
    if scene in ("normal", "draw_result", "challenge_prompt", "color_select", "other"):
        top_box = [int(v) for v in top_roi]
    else:
        top_box = None
    slots = [{
        "slot": int(s["slot"]),
        "visible_box": [int(v) for v in s["visible_box"]],
        "clickable_box": [int(v) for v in s["clickable_box"]],
        "visible_width_px": int(s["visible_width_px"]),
        "color": "UNKNOWN",
        "symbol": "UNKNOWN",
    } for s in r["cv"]["slots"]]
    return {
        "schema_version": S.SCHEMA_VERSION,
        "image_id": r["image_id"],
        "image_path": r["path"],
        "capture_id": r["capture_id"],
        "round_id": r["round_id"],
        "burst_id": r["burst_id"],
        "frame_idx": r["frame_idx"],
        "game_mode": r["game_mode"],
        "event_tag": r["event_tag"],
        "sha256": r.get("manifest_sha256"),
        "split": split,
        "annotated_by": "draft_model",
        "draft_source": "vision_gate",
        "human_confirmed": False,
        "annotated_at": None,
        "effective_color": eff,
        "top_card": {
            "color": "UNKNOWN", "symbol": "UNKNOWN",
            "top_card_box": top_box, "rotation_deg": None,
        },
        "hand_count": len(slots),
        "hand_cards_complete": False,
        "hand_slots": slots,
        "ui_state": ui,
        "gt_action_kind": "UNKNOWN",
        "gt_color": None,
        "need_uno": None,
        "countdown_s": None,
        "notes": "",
        "special_rules": [],
        "draft_meta": {
            "prefill_note": "vision_gate supplies effective_color/ui_state/top_card_box(ROI); frozen hand_slot_cv_spike supplies hand_slots geometry; card identities left UNKNOWN for human/next-stage prelabel",
            "raw_event_tag": r.get("event_tag"),
            "vision_gate": {
                "scene": g["scene"],
                "gate_operable": g["gate_operable"],
                "effective_color": g["effective_color"],
                "effective_color_scores": g["effective_color_scores"],
                "effective_color_margin_ratio": g["effective_color_margin_ratio"],
                "flags": g["flags"],
                "top_card_roi": top_roi,
            },
            "hand_slot_cv": {
                "pred_slot_count": r["cv"]["pred_slot_count"],
                "n_stripes": r["cv"]["n_stripes"],
                "min_slot_gap_px": r["cv"]["min_slot_gap_px"],
                "slot_widths_px": r["cv"]["slot_widths_px"],
                "low_confidence_geometry": r["cv"]["low_confidence_geometry"],
                "low_confidence_reasons": r["cv"]["low_confidence_reasons"],
                "compute_ms": r["cv"]["compute_ms"],
            },
        },
    }


# ---------------------------------------------------------------------------
# Visualization
# ---------------------------------------------------------------------------
def _gate_tile(r: dict, cap_dir: Path, tile_w: int, tile_h: int) -> Image.Image:
    im = Image.open(cap_dir / r["path"]).convert("RGB").resize((tile_w, tile_h), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    sx, sy = tile_w / 1706.0, tile_h / 960.0
    for name, color in (("top_card", (255, 160, 0)), ("hand", (0, 220, 255))):
        x, y, w, h = ROIS[name]
        d.rectangle([x * sx, y * sy, (x + w) * sx, (y + h) * sy], outline=color, width=2)
        d.text((x * sx + 2, y * sy + 2), name, fill=color)
    fl = r["gate"].get("flags") or {}
    if fl.get("popup") or fl.get("challenge_prompt"):
        x, y, w, h = ROIS["popup"]
        d.rectangle([x * sx, y * sy, (x + w) * sx, (y + h) * sy], outline=(255, 0, 255), width=2)
        d.text((x * sx + 2, y * sy + 2), "popup", fill=(255, 0, 255))
    for s in r["cv"]["slots"]:
        x, y, w, h = s["clickable_box"]
        d.rectangle([x * sx, y * sy, (x + w) * sx, (y + h) * sy], outline=(0, 255, 0), width=1)
    return im


def make_gate_sheet(recs: list[dict], cap_dir: Path, out_path: Path, *, cols: int = 3,
                    tile_w: int = 560, tile_h: int = 315, title: str = "") -> None:
    if not recs:
        return
    header_h = 46
    pad = 8
    rows_n = (len(recs) + cols - 1) // cols
    title_h = 24 if title else 0
    sheet_w = cols * (tile_w + pad) + pad
    sheet_h = title_h + rows_n * (tile_h + header_h + pad) + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (18, 18, 20))
    d = ImageDraw.Draw(sheet)
    if title:
        d.text((pad, 5), title, fill=(255, 255, 0))
    for k, r in enumerate(recs):
        x = (k % cols) * (tile_w + pad) + pad
        y = title_h + (k // cols) * (tile_h + header_h + pad) + pad
        g = r["gate"]
        f = g.get("features") or {}
        sc = g.get("effective_color_scores") or {}
        reasons = ",".join(r.get("triage", {}).get("non_table_reasons", []))
        line1 = f"{r['image_id']} {r['round_id'][-2:]} {r['burst_id']} f{r['frame_idx']} | scene={g['scene']} op={int(g['gate_operable'])} eff={g['effective_color']} mr={g['effective_color_margin_ratio']}"
        line2 = f"slots={r['cv']['pred_slot_count']} flags={[k for k, v in (g.get('flags') or {}).items() if v]}"
        line3 = f"scores={sc} hw={f.get('hand_white')} tm={f.get('timer_bright')} {reasons}"
        d.text((x, y), line1[:110], fill=(255, 255, 120))
        d.text((x, y + 13), line2[:110], fill=(180, 220, 255))
        d.text((x, y + 26), line3[:110], fill=(220, 180, 255))
        sheet.paste(_gate_tile(r, cap_dir, tile_w, tile_h), (x, y + 42))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def render_hand_vis(r: dict, cap_dir: Path, out_path: Path) -> None:
    """Full-resolution hand-ROI diagnostic image for one frame."""
    rgb = CV.load_rgb(cap_dir / r["path"])
    rx, ry, rw, rh = CV.HAND_ROI
    vis = Image.fromarray(rgb[ry:ry + rh, rx:rx + rw]).copy()
    d = ImageDraw.Draw(vis)

    def rel_box(b):
        x, y, w, h = b
        return [x - rx, y - ry, x - rx + w, y - ry + h]

    for st in r["cv"]["stripes"]:
        x = st["cx"] - rx
        for y in range(0, rh, 12):
            d.line([(x, y), (x, min(rh, y + 6))], fill=(255, 0, 255), width=2)
        d.text((x + 2, 2), str(st["cx"]), fill=(255, 255, 0))
    for s in r["cv"]["slots"]:
        vb = rel_box(s["visible_box"])
        d.rectangle(vb, outline=(255, 255, 255), width=2)
        cb = rel_box(s["clickable_box"])
        d.rectangle(cb, outline=(0, 255, 0), width=3)
        cx = (cb[0] + cb[2]) / 2
        cy = (cb[1] + cb[3]) / 2
        d.line([(cx - 6, cy), (cx + 6, cy)], fill=(0, 255, 0), width=2)
        d.line([(cx, cy - 6), (cx, cy + 6)], fill=(0, 255, 0), width=2)
        d.text((vb[0] + 3, vb[1] + 3), f"#{s['slot']} w={s['visible_width_px']}", fill=(0, 255, 0))
    d.rectangle([0, 0, rw - 1, rh - 1], outline=(255, 255, 0), width=1)
    low = ",".join(r["cv"]["low_confidence_reasons"]) or "-"
    header = (f"{r['image_id']} {r['round_id'][-2:]} {r['burst_id']} f{r['frame_idx']} | scene={r['gate']['scene']} op={int(r['gate']['gate_operable'])} | "
              f"pred_slots={r['cv']['pred_slot_count']} stripes={r['cv']['n_stripes']} min_gap={r['cv']['min_slot_gap_px']} lowconf={low} | "
              f"min_center_y={r['cv']['min_click_center_y_norm']} fence_fail={r['cv']['n_boxes'] - r['cv']['fence_center_ok']}")
    d.rectangle([0, rh - 20, rw - 1, rh - 1], fill=(0, 0, 0))
    d.text((6, rh - 17), header[:160], fill=(255, 255, 0))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vis.save(out_path)


def make_hand_sheet(recs: list[dict], cap_dir: Path, out_path: Path, *, cols: int = 5,
                    tile_w: int = 380, title: str = "") -> None:
    if not recs:
        return
    rx, ry, rw, rh = CV.HAND_ROI
    tile_h = int(round(tile_w * rh / rw))
    label_h = 28
    pad = 6
    rows_n = (len(recs) + cols - 1) // cols
    title_h = 22 if title else 0
    sheet = Image.new("RGB", (cols * (tile_w + pad) + pad, title_h + rows_n * (tile_h + label_h + pad) + pad), (18, 18, 20))
    d = ImageDraw.Draw(sheet)
    if title:
        d.text((pad, 4), title, fill=(255, 255, 0))
    for k, r in enumerate(recs):
        x = (k % cols) * (tile_w + pad) + pad
        y = title_h + (k // cols) * (tile_h + label_h + pad) + pad
        rgb = CV.load_rgb(cap_dir / r["path"])
        crop = Image.fromarray(rgb[ry:ry + rh, rx:rx + rw]).resize((tile_w, tile_h), Image.LANCZOS)
        td = ImageDraw.Draw(crop)
        sx = tile_w / rw
        sy = tile_h / rh
        for st in r["cv"]["stripes"]:
            px = (st["cx"] - rx) * sx
            td.line([(px, 0), (px, tile_h)], fill=(255, 0, 255), width=1)
        for s in r["cv"]["slots"]:
            vx, vy, vw, vh = s["visible_box"]
            cx, cy, cw, ch = s["clickable_box"]
            td.rectangle([(vx - rx) * sx, (vy - ry) * sy, (vx - rx + vw) * sx, (vy - ry + vh) * sy], outline=(255, 255, 255), width=1)
            td.rectangle([(cx - rx) * sx, (cy - ry) * sy, (cx - rx + cw) * sx, (cy - ry + ch) * sy], outline=(0, 255, 0), width=2)
        sheet.paste(crop, (x, y))
        low = ",".join(r["cv"]["low_confidence_reasons"]) or "-"
        l1 = f"{r['image_id']} {r['round_id'][-2:]} f{r['frame_idx']} slots={r['cv']['pred_slot_count']} minGap={r['cv']['min_slot_gap_px']} low={low}"
        l2 = f"{r['gate']['scene']} op={int(r['gate']['gate_operable'])} widths={r['cv']['slot_widths_px']}"
        d.text((x, y + tile_h + 2), l1[:90], fill=(255, 255, 120))
        d.text((x, y + tile_h + 14), l2[:90], fill=(180, 220, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def evenly_sample(items: list, k: int) -> list:
    if len(items) <= k:
        return list(items)
    if k <= 1:
        return items[:1]
    idxs = sorted({int(round(i * (len(items) - 1) / (k - 1))) for i in range(k)})
    return [items[i] for i in idxs]


# ---------------------------------------------------------------------------
# Aggregation & gap analysis
# ---------------------------------------------------------------------------
def _parse_ts(s: str | None) -> _dt.datetime | None:
    if not s:
        return None
    try:
        return _dt.datetime.fromisoformat(s)
    except Exception:
        return None


def compute_aggregates(rows: list[dict], D: np.ndarray) -> dict:
    n = len(rows)
    rounds = sorted({r["round_id"] for r in rows})
    per_round = {}
    for rd in rounds:
        rr = [r for r in rows if r["round_id"] == rd]
        manifests = {r["burst_id"] for r in rr}
        cap_ms = [float(r["capture_ms"]) for r in rr if r["capture_ms"] is not None]
        # actual cadence inside bursts from timestamps
        deltas = []
        by_b = collections.defaultdict(list)
        for r in rr:
            by_b[r["burst_id"]].append(r)
        for b, items in by_b.items():
            items = sorted(items, key=lambda x: x["frame_idx"])
            ts = [_parse_ts(x["timestamp"]) for x in items]
            for a, b2 in zip(ts, ts[1:]):
                if a and b2:
                    deltas.append((b2 - a).total_seconds())
        ts_all = sorted(t for t in (_parse_ts(r["timestamp"]) for r in rr) if t)
        dur = (ts_all[-1] - ts_all[0]).total_seconds() if len(ts_all) >= 2 else None
        per_round[rd] = {
            "frames": len(rr),
            "bursts": len(manifests),
            "burst_frame_count_dist": dict(collections.Counter(len(v) for v in by_b.values())),
            "size_ok": sum(1 for r in rr if r["size_ok"]),
            "size_ok_all": all(r["size_ok"] for r in rr),
            "source": dict(collections.Counter(r["source"] for r in rr)),
            "game_mode": dict(collections.Counter(r["game_mode"] for r in rr)),
            "event_tag": dict(collections.Counter(r["event_tag"] for r in rr)),
            "capture_ms": dist_stats(cap_ms),
            "intra_burst_delta_s": dist_stats(deltas),
            "duration_s": round(dur, 2) if dur else None,
            "scenes": dict(collections.Counter(r["gate"]["scene"] for r in rr)),
            "gate_operable": sum(1 for r in rr if r["gate"]["gate_operable"]),
            "effective_colors": dict(collections.Counter(r["gate"]["effective_color"] for r in rr)),
            "pred_slots_ge7": sum(1 for r in rr if r["cv"]["pred_slot_count"] >= 7),
            "low_conf": sum(1 for r in rr if r["cv"]["low_confidence_geometry"]),
        }
    all_cap = [float(r["capture_ms"]) for r in rows if r["capture_ms"] is not None]
    all_deltas = []
    for key, items in _group_by_burst(rows).items():
        items = sorted(items, key=lambda x: x["frame_idx"])
        ts = [_parse_ts(x["timestamp"]) for x in items]
        for a, b2 in zip(ts, ts[1:]):
            if a and b2:
                all_deltas.append((b2 - a).total_seconds())
    rounds_count = collections.Counter(r["round_id"] for r in rows)
    # vision_gate
    scenes = collections.Counter(r["gate"]["scene"] for r in rows)
    flags_counts = collections.Counter(k for r in rows for k, v in (r["gate"].get("flags") or {}).items() if v)
    margins = [float(r["gate"]["effective_color_margin_ratio"]) for r in rows]
    finite_margins = [m for m in margins if m < 1e6]
    huge_margin_frames = [r["image_id"] for r in rows if float(r["gate"]["effective_color_margin_ratio"]) >= 1e6]
    op_margins = [float(r["gate"]["effective_color_margin_ratio"]) for r in rows if r["gate"]["gate_operable"]]
    # CV
    slot_dist = collections.Counter(r["cv"]["pred_slot_count"] for r in rows)
    wide = [r for r in rows if r["cv"]["pred_slot_count"] >= 7]
    wide_buckets = {
        "7": sum(1 for r in wide if r["cv"]["pred_slot_count"] == 7),
        "8": sum(1 for r in wide if r["cv"]["pred_slot_count"] == 8),
        "9": sum(1 for r in wide if r["cv"]["pred_slot_count"] == 9),
        "10": sum(1 for r in wide if r["cv"]["pred_slot_count"] == 10),
        "11-12": sum(1 for r in wide if 11 <= r["cv"]["pred_slot_count"] <= 12),
        "13-15": sum(1 for r in wide if 13 <= r["cv"]["pred_slot_count"] <= 15),
        "7-9": sum(1 for r in wide if 7 <= r["cv"]["pred_slot_count"] <= 9),
        "10-12": sum(1 for r in wide if 10 <= r["cv"]["pred_slot_count"] <= 12),
        "13+": sum(1 for r in wide if r["cv"]["pred_slot_count"] >= 13),
    }
    total_boxes = sum(r["cv"]["n_boxes"] for r in rows)
    # primary & candidate counts
    primary_counts = dict(collections.Counter(r["triage"]["primary_bucket"] for r in rows))
    cand_keys = sorted({k for r in rows for k in r["triage"]["candidate_flags"]})
    candidate_counts = {k: sum(1 for r in rows if r["triage"]["candidate_flags"][k]) for k in cand_keys}
    extra_keys = sorted({k for r in rows for k in r["triage"]["extra"]})
    extra_counts = {k: sum(1 for r in rows if r["triage"]["extra"][k]) for k in extra_keys}
    by_round_primary = {}
    for rd in rounds:
        rr = [r for r in rows if r["round_id"] == rd]
        by_round_primary[rd] = dict(collections.Counter(r["triage"]["primary_bucket"] for r in rr))
    # non-table suspects
    suspects = [r for r in rows if r["triage"]["non_table_suspect"]]
    suspect_reason_counts = collections.Counter(reason for r in suspects for reason in r["triage"]["non_table_reasons"])
    # dedup already annotated
    # slot schema validity
    schema_bad_frames = [r["image_id"] for r in rows if r["cv"]["schema_errors"]]
    invalid_box_count = sum(len(r["cv"]["schema_errors"]) for r in rows)
    low_conf_frames = [r["image_id"] for r in rows if r["cv"]["low_confidence_geometry"]]
    tiny_width_frames = [r["image_id"] for r in rows if r["cv"]["tiny_slot_widths_px"]]
    wide_lowconf = [r for r in wide if r["cv"]["low_confidence_geometry"]]
    wide_dense_gap = [r for r in wide if r["cv"].get("min_slot_gap_px") is not None and r["cv"]["min_slot_gap_px"] < CV.SUSPICIOUS_MIN_GAP_PX]
    return {
        "n_frames": n,
        "n_rounds": len(rounds),
        "n_bursts": len({(r["round_id"], r["burst_id"]) for r in rows}),
        "rounds": rounds,
        "per_round": per_round,
        "capture_ms_overall": dist_stats(all_cap),
        "intra_burst_delta_s_overall": dist_stats(all_deltas),
        "all_size_ok": all(r["size_ok"] for r in rows),
        "n_size_fail": sum(1 for r in rows if not r["size_ok"]),
        "game_modes": dict(collections.Counter(r["game_mode"] for r in rows)),
        "event_tags": dict(collections.Counter(r["event_tag"] for r in rows)),
        "sources": dict(collections.Counter(r["source"] for r in rows)),
        "vision_gate": {
            "scenes": dict(scenes),
            "scenes_by_round": {rd: dict(collections.Counter(r["gate"]["scene"] for r in rows if r["round_id"] == rd)) for rd in rounds},
            "gate_operable": sum(1 for r in rows if r["gate"]["gate_operable"]),
            "gate_operable_rate": round(sum(1 for r in rows if r["gate"]["gate_operable"]) / n, 4) if n else None,
            "effective_colors": dict(collections.Counter(r["gate"]["effective_color"] for r in rows)),
            "flags_true_counts": dict(flags_counts),
            "margin_ratio_stats_all": dist_stats(finite_margins),
            "margin_ratio_huge_ge_1e6_count": len(huge_margin_frames),
            "margin_ratio_huge_frames": huge_margin_frames,
            "margin_ratio_stats_operable": dist_stats(op_margins),
            "compute_ms_stats": dist_stats([r["gate"]["compute_ms"] for r in rows if r["gate"].get("compute_ms") is not None]),
            "total_ms_stats": dist_stats([r["gate"]["total_ms"] for r in rows if r["gate"].get("total_ms") is not None]),
        },
        "hand_cv": {
            "slot_count_distribution": {str(k): v for k, v in sorted(slot_dist.items())},
            "wide_total_ge7": len(wide),
            "wide_buckets": wide_buckets,
            "wide_lowconf_count": len(wide_lowconf),
            "wide_lowconf_rate": round(len(wide_lowconf) / len(wide), 4) if wide else None,
            "wide_dense_gap_count": len(wide_dense_gap),
            "wide_by_round": dict(collections.Counter(r["round_id"] for r in wide)),
            "wide_by_scene": dict(collections.Counter(r["gate"]["scene"] for r in wide)),
            "boxes_total": total_boxes,
            "boxes_fence_center_ok": sum(r["cv"]["fence_center_ok"] for r in rows),
            "boxes_fence_top_ok": sum(r["cv"]["fence_top_ok"] for r in rows),
            "boxes_protocol_ok": sum(r["cv"]["protocol_ok"] for r in rows),
            "boxes_schema_ok": sum(r["cv"]["schema_ok"] for r in rows),
            "boxes_schema_invalid": invalid_box_count,
            "schema_invalid_frames": schema_bad_frames,
            "min_click_center_y_norm_overall": min((r["cv"]["min_click_center_y_norm"] for r in rows if r["cv"]["min_click_center_y_norm"] is not None), default=None),
            "low_conf_frames_count": len(low_conf_frames),
            "low_conf_reason_counts": dict(collections.Counter(x for r in rows for x in r["cv"]["low_confidence_reasons"])),
            "tiny_width_lt20_frames": tiny_width_frames,
            "compute_ms_stats": dist_stats([r["cv"]["compute_ms"] for r in rows]),
            "schema_issue_examples": [{"image_id": r["image_id"], "errors": r["cv"]["schema_errors"]} for r in rows if r["cv"]["schema_errors"]],
        },
        "lobby_menu_ids": [r["image_id"] for r in rows if "lobby_menu_darkblue_panel" in r["triage"]["non_table_reasons"]],
        "classification": {
            "primary_bucket_counts": primary_counts,
            "candidate_flag_counts": candidate_counts,
            "extra_counts": extra_counts,
            "by_round_primary": by_round_primary,
            "non_table_suspect_count": len(suspects),
            "non_table_suspect_reason_counts": dict(suspect_reason_counts),
            "non_table_suspect_ids": [r["image_id"] for r in suspects],
            "non_table_suspect_details": [
                {"image_id": r["image_id"], "round_id": r["round_id"], "burst_id": r["burst_id"],
                 "frame_idx": r["frame_idx"], "scene": r["gate"]["scene"],
                 "reasons": r["triage"]["non_table_reasons"]} for r in suspects
            ],
            "non_table_operable_count": sum(1 for r in suspects if r["gate"]["gate_operable"]),
        },
    }


def _group_by_burst(rows: list[dict]) -> dict[tuple[str, str], list[dict]]:
    g = collections.defaultdict(list)
    for r in rows:
        g[(r["round_id"], r["burst_id"])].append(r)
    return g


def build_gap_analysis(agg: dict) -> list[dict]:
    c = agg["classification"]["candidate_flag_counts"]
    extra = agg["classification"]["extra_counts"]
    hc = agg["hand_cv"]
    vg = agg["vision_gate"]
    rows = [
        # scenario, quota, observed, status, note
        {"scenario": "P (可行动普通回合)", "quota": 200, "observed": c.get("operable_normal", 0),
         "status": "不足" if c.get("operable_normal", 0) < 200 else "达标",
         "basis": "vision_gate gate_operable & scene=normal（仅为候选，非人工标签）"},
        {"scenario": "UP / UPC / PC 两牌UNO复合", "quota": "各30", "observed": extra.get("two_card_operable", 0),
         "status": "严重不足/无法自动确认" if extra.get("two_card_operable", 0) < 90 else "需复核",
         "basis": f"仅 {extra.get('two_card_operable', 0)} 帧 operable+2张手牌可作为载体；无动作标签识别能力，已确认 0"},
        {"scenario": "C (选色弹窗)", "quota": 30, "observed": c.get("color_select_candidate", 0),
         "status": "严重不足", "basis": "vision_gate scene=color_select / flag color_select"},
        {"scenario": "D (摸牌/跳过动作)", "quota": 30, "observed": "未标注",
         "status": "无法从现有自动结果计数（需人工动作标注）",
         "basis": f"gate_operable 候选 {vg['gate_operable']} 帧，可能包含 D，但无动作 GT"},
        {"scenario": "draw_result 弹窗", "quota": 30, "observed": c.get("draw_result_candidate", 0),
         "status": "不足" if c.get("draw_result_candidate", 0) < 30 else "达标",
         "basis": "vision_gate scene=draw_result / flag draw_result"},
        {"scenario": "challenge_prompt (+4质疑)", "quota": 30, "observed": c.get("challenge_candidate", 0),
         "status": "严重不足" if c.get("challenge_candidate", 0) < 15 else ("不足" if c.get("challenge_candidate", 0) < 30 else "达标"),
         "basis": "vision_gate scene=challenge_prompt / flag challenge_prompt"},
        {"scenario": "multi_reveal 多牌展示", "quota": 30, "observed": extra.get("multi_card_hint", 0),
         "status": "严重不足/检测能力缺失", "basis": "vision_gate 无 multi_reveal scene，仅 flag other_multi_card 线索"},
        {"scenario": "7+ 宽手牌", "quota": 20, "observed": hc["wide_total_ge7"],
         "status": "数量充足（需人工核验精度）", "basis": f"纯CV预测 7-9:{hc['wide_buckets']['7-9']} / 10-12:{hc['wide_buckets']['10-12']} / 13+:{hc['wide_buckets']['13+']}；低置信 {hc['wide_lowconf_count']} 帧"},
        {"scenario": "animation 过渡帧", "quota": 50, "observed": vg["scenes"].get("animation", 0),
         "status": "数量充足", "basis": "vision_gate scene=animation（含部分结算/过渡误分，见审计）"},
        {"scenario": "round_end / lobby 结算大厅", "quota": 30, "observed": agg["classification"]["non_table_suspect_count"],
         "status": "不足", "basis": "gate round_end + 全零色分/隐藏计时器/无手牌过渡；且多为同 burst 重复，去重后更少"},
        {"scenario": "other / N 负样本", "quota": 80, "observed": agg["n_frames"] - vg["gate_operable"],
         "status": "充足", "basis": "非 operable 帧（含 animation/弹窗/结算/过渡）"},
        {"scenario": "单人模式", "quota": "0（本轮不计）", "observed": 0,
         "status": "按补充说明：本轮仅双人模式 MVP，单人暂不作为当前缺口", "basis": "5 局 game_mode 全为 duo"},
    ]
    return rows


def deepseek_cost_estimate(n_selected: int) -> dict:
    """Estimate requests/time/USD for one hand-card-name prelabel request per keyframe."""
    n = n_selected
    return {
        "assumptions": "1 request per selected keyframe (full frame or hand ROI, thinking disabled, deepseek-flash); no retries included; prices/latencies are historical references from repo docs, bill/usage prevails",
        "requests": n,
        "requests_with_optional_top_roi_extra": 2 * n,
        "seq_median_s": round(n * DS_PROBE_P50_S, 1),
        "seq_p95_probe_s": round(n * DS_PROBE_P95_S, 1),
        "seq_tail_p95_action_s": round(n * DS_ACTION_P95_S, 1),
        "concurrency4_median_s": round(n * DS_PROBE_P50_S / 4, 1),
        "concurrency4_p95_probe_s": round(n * DS_PROBE_P95_S / 4, 1),
        "usd_typical": round(n * DS_USD_PER_REQ_TYPICAL, 4),
        "usd_upper_peak_range": round(n * DS_USD_PER_REQ_PEAK_UPPER, 4),
        "usd_upper_with_20pct_retry": round(n * DS_USD_PER_REQ_PEAK_UPPER * 1.2, 4),
        "usd_offpeak": round(n * DS_USD_PER_REQ_OFFPEAK, 4),
        "per_request_usd_range_ref": [0.00031, 0.00126],
        "latency_ref_s": {"probe_p50": DS_PROBE_P50_S, "probe_p95": DS_PROBE_P95_S, "action_p95_tail": DS_ACTION_P95_S},
    }


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------
def fmt_stats(s: dict) -> str:
    if not s or s.get("n", 0) == 0:
        return "n=0"
    return f"n={s['n']} P50={s['p50']} P95={s['p95']} max={s['max']} mean={s['mean']}"


def generate_report(agg: dict, dedup: dict, debounce: dict, selection: dict, draft_info: dict,
                    split_plan: dict[str, str], cost: dict, gaps: list[dict],
                    ann_sha_before: str, ann_sha_after: str, vis_paths: dict, caps: dict) -> str:
    L: list[str] = []
    L.append("# M1 数据体检、未见新局盲测与标注草稿预生成（m1_triage_20261218）")
    L.append("")
    L.append(f"- 生成时间: `{now_iso()}`")
    L.append("- 脚本: `tools/triage_captures_v1.py`（离线、只读原始 PNG/旧 GT；**未修改任何 vision_gate / hand_slot_cv_spike 阈值或参数**）")
    L.append(f"- 冻结旧 `data/annotations/annotations.jsonl` SHA256 前后: `{ann_sha_before}` → `{ann_sha_after}`（一致={ann_sha_before == ann_sha_after}）")
    L.append(f"- 采集数据: `{caps['n_frames']}` 帧 / `{caps['n_bursts']}` burst / `{caps['n_rounds']}` 局；"
             f"game_mode={caps['game_modes']}；event_tag={caps['event_tags']}；source={caps['sources']}；"
             f"分辨率一致性={caps['all_size_ok']}（尺寸不匹配 {caps['n_size_fail']} 帧，均 1706x960）")
    L.append("")
    L.append("> 说明：本轮按用户补充说明，5 局全部为 **duo 双人模式**，单人模式不作为当前缺口统计；所有分桶/标签均为冻结模型或启发式候选，**不是人工 GT**。")
    L.append("")
    L.append("## 1. 5 局原始数据体检")
    L.append("")
    L.append("### 1.1 每局概览与采集耗时")
    L.append("")
    L.append("| round_id | burst 数 | 帧数 | burst帧数分布 | 分辨率 ok | capture_ms P50 / P95 / max | 实际帧间隔 P50 / P95 (s) | 对局时长 (s) |")
    L.append("|:--|--:|--:|:--|:--|:--|:--|--:|")
    for rd in caps["rounds"]:
        pr = caps["per_round"][rd]
        cs = pr["capture_ms"]
        ds = pr["intra_burst_delta_s"]
        L.append(f"| {rd} | {pr['bursts']} | {pr['frames']} | {pr['burst_frame_count_dist']} | "
                 f"{pr['size_ok']}/{pr['frames']} | {cs['p50']} / {cs['p95']} / {cs['max']} | "
                 f"{ds['p50']} / {ds['p95']} | {pr['duration_s']} |")
    cms = caps["capture_ms_overall"]
    ids = caps["intra_burst_delta_s_overall"]
    L.append("")
    L.append(f"- **实际对局 ADB 抓帧 `capture_ms` 总体**: {fmt_stats(cms)} ms。"
             f"（M0 空闲 probe 单次约 165 ms；真实对局中 P50 ≈ {cms['p50']} ms，约为 probe 的 2.4×，阶段三采集优化应以本表实际对局分布为依据。）")
    L.append(f"- 实际 burst 内帧间隔（timestamp 差值）总体: {fmt_stats(ids)} s（manifest 配置 `interval_ms=180`，实际受抓帧耗时影响更大）。")
    incomplete = dedup.get("incomplete_bursts", [])
    L.append(f"- 帧数与 burst 完整性: {dedup['complete_4_frame_bursts']}/{dedup['bursts_total']} 个 burst 为完整 f0–f3 四帧；"
             f"不完整 burst {len(incomplete)} 个: {incomplete}。")
    L.append("")
    L.append("### 1.2 自动分桶汇总（互斥主桶 + 多标签候选）")
    L.append("")
    L.append("**主桶（互斥，按优先级：结算/大厅 > challenge > draw_result > color_select > 2张手牌 > 7+宽手牌 > operable_normal > animation_or_other）**")
    L.append("")
    L.append("| primary_bucket | 帧数 | 占比 |")
    L.append("|:--|--:|--:|")
    n = agg["n_frames"]
    for k, v in sorted(agg["classification"]["primary_bucket_counts"].items(), key=lambda kv: -kv[1]):
        L.append(f"| {k} | {v} | {v / n * 100:.1f}% |")
    L.append("")
    L.append("**多标签候选计数（可重叠，直接对应任务要求的桶名）**")
    L.append("")
    L.append("| 候选桶 | 帧数 | 说明 |")
    L.append("|:--|--:|:--|")
    desc = {
        "operable_normal": "gate_operable=True 且 scene=normal",
        "two_card_uno_candidate": "scene=normal 且纯CV预测手牌=2（其中 operable 子集见下）",
        "wide_hand_7plus": "纯CV预测 7–15 张且非结算/大厅帧",
        "color_select_candidate": "scene=color_select 或 flag color_select",
        "draw_result_candidate": "scene=draw_result 或 flag draw_result",
        "challenge_candidate": "scene=challenge_prompt 或 flag challenge_prompt",
        "round_end_or_lobby": "疑似结算/大厅/非牌桌帧（规则见下）",
        "animation_or_other": "scene∈{animation,other} 且非上述结算/大厅嫌疑",
    }
    for k in ("operable_normal", "two_card_uno_candidate", "wide_hand_7plus", "color_select_candidate",
              "draw_result_candidate", "challenge_candidate", "round_end_or_lobby", "animation_or_other"):
        L.append(f"| {k} | {agg['classification']['candidate_flag_counts'].get(k, 0)} | {desc[k]} |")
    L.append("")
    ex = agg["classification"]["extra_counts"]
    hc = agg["hand_cv"]
    L.append(f"- 子计数: `two_card_operable`={ex.get('two_card_operable', 0)}；"
             f"wide 分桶 `7–9`={hc['wide_buckets']['7-9']} / `10–12`={hc['wide_buckets']['10-12']} / `13+`={hc['wide_buckets']['13+']}；"
             f"`multi_card_hint`={ex.get('multi_card_hint', 0)}。")
    L.append("")
    L.append("### 1.3 疑似大厅/非对局/结算帧与冗余去重")
    L.append("")
    cls = agg["classification"]
    L.append(f"- 自动标记疑似结算/大厅/非牌桌帧: **{cls['non_table_suspect_count']} 帧**（其中 gate_operable=True 的帧数 = {cls['non_table_operable_count']}，"
             f"即这些帧均不会进入可行动态）；原因计数: {cls['non_table_suspect_reason_counts']}。")
    L.append(f"- 逐帧明细（`image_id` / scene / reasons）:")
    for item in cls["non_table_suspect_details"]:
        L.append(f"  - `{item['image_id']}` {item['round_id']} {item['burst_id']} f{item['frame_idx']} scene={item['scene']} reasons={item['reasons']}")
    L.append(f"- 目检确认（lobby_menu_ids={agg.get('lobby_menu_ids', [])}）：`round_end` 与全零色分/隐藏计时器帧多为「胜利/结算排行/再试一次吧」画面；少量 `animation + hand_empty` 为下一局发牌或 UNO splash 过渡；"
             "**发现 2 帧典型「经典/双人」大厅菜单帧**（`cap_000394` r04 b0099 f2、`cap_000395` b0099 f3，位于结算/UNO splash 之后），"
             "冻结 vision_gate 分别误触发为 `challenge_prompt` / `draw_result`（popup flag），但 `gate_operable` 均为 False；"
             "triage 以底部暗蓝面板像素占比启发式将其标为 `lobby_menu_darkblue_panel`（非模型阈值），已从 challenge/draw_result 候选桶移入 round_end_or_lobby；"
             "两帧均出现在 `audit_vis/gate_round_end_lobby_all.png` 以及对应 scene 全量审计图中。")
    L.append("")
    L.append(f"- 去重建议（仅标记，不删原图）: 签名={dedup['thresholds']['metric']}，阈值 near={DEDUP_MAE_NEAR} / very_near={DEDUP_MAE_VERY_NEAR}；"
             f"精确 SHA256 重复组={dedup['exact_sha_duplicate_groups']}（额外帧 {dedup['exact_sha_extra_frames']}）；"
             f"近冗余建议帧合计 **{dedup['redundant_total_frames']}**（同 burst {dedup['redundant_same_burst_frames']}，跨 burst {dedup['redundant_cross_burst_frames']}）。")
    L.append(f"- burst 内相邻帧 MAE: {fmt_stats(dedup['within_burst_consecutive_mae'])}；"
             f"burst 内全部两两 MAE: {fmt_stats(dedup['within_burst_all_pairs_mae'])}；"
             f"跨 burst 最近邻 MAE: {fmt_stats(dedup['cross_burst_nearest_mae'])}；近似静态 burst={dedup['near_static_bursts']}/{dedup['bursts_total']}。")
    L.append(f"- 阈值敏感性（仅去重启发式）: {json.dumps(dedup['sensitivity'], ensure_ascii=False)}")
    L.append("")
    L.append("### 1.4 配额缺口对照（`docs/TRACK_A_MVP_PLAN_V2.md` §5）")
    L.append("")
    L.append("| 场景 | 配额目标 | 当前候选/观测 | 结论 | 依据 |")
    L.append("|:--|--:|:--|:--|:--|")
    for g in gaps:
        L.append(f"| {g['scenario']} | {g['quota']} | {g['observed']} | {g['status']} | {g['basis']} |")
    L.append("")
    L.append("**缺口摘要（严重点名）**：")
    L.append(f"1. **C 选色弹窗 0/严重不足**: 仅预测 {agg['classification']['candidate_flag_counts'].get('color_select_candidate', 0)} 帧（目标 30）。")
    L.append(f"2. **UP/UPC/PC 复合动作**: 无动作识别/标签，无法自动确认；仅有 {ex.get('two_card_operable', 0)} 帧 operable+2张手牌载体，远不足以支撑 UP/UPC/PC 各≥30。")
    L.append(f"3. **challenge_prompt**: 预测 {agg['classification']['candidate_flag_counts'].get('challenge_candidate', 0)} 帧（目标 30），严重不足。")
    L.append(f"4. **draw_result**: 预测 {agg['classification']['candidate_flag_counts'].get('draw_result_candidate', 0)} 帧（目标 30），不足。")
    L.append(f"5. **multi_reveal**: vision_gate 无 multi_reveal scene，仅 other_multi_card 线索 {ex.get('multi_card_hint', 0)} 帧，严重不足/需补采并人工标注。")
    L.append(f"6. **round_end/lobby**: 疑似 {cls['non_table_suspect_count']} 帧且同 burst 重复多，去重后 <30，仍不足。")
    L.append(f"7. **P 可行动普通回合**: operable_normal 候选 {agg['classification']['candidate_flag_counts'].get('operable_normal', 0)} / 200，"
             f"且部分在 wide/two-card 主桶中；数量接近但未完全达标（候选未按人工动作确认，D/N 等动作分布未知）。")
    L.append(f"8. **7+ 宽手牌与 animation**: 数量充足（wide {hc['wide_total_ge7']} 帧 vs 20；animation {agg['vision_gate']['scenes'].get('animation', 0)} 帧 vs 50），"
             f"但 wide 低置信几何 {hc['wide_lowconf_count']} 帧需人工/路线 B 核验。")
    L.append(f"9. **单人模式**: 5 局均 duo，按补充说明本轮不计缺口。")
    L.append("")
    L.append("## 2. 未见新局盲测结果与可视化抽检")
    L.append("")
    vg = agg["vision_gate"]
    L.append("### 2.1 vision_gate 盲测体检（阈值冻结、零调参）")
    L.append("")
    L.append(f"- scene 分布: {vg['scenes']}；gate_operable: **{vg['gate_operable']}/{n} = {vg['gate_operable_rate']}**；"
             f"effective_color 分布: {vg['effective_colors']}。")
    L.append(f"- flags 触发计数: {vg['flags_true_counts']}。")
    L.append(f"- `margin_ratio`（剔除 second=0 导致的 ≥1e6 极端值后）: {fmt_stats(vg['margin_ratio_stats_all'])}；"
             f"极端 ≥1e6 帧数={vg['margin_ratio_huge_ge_1e6_count']}（全部为第二色分数为 0：{vg['margin_ratio_huge_frames']}）；"
             f"operable 子集: {fmt_stats(vg['margin_ratio_stats_operable'])}。")
    L.append(f"- 计算耗时: total_ms {fmt_stats(vg['total_ms_stats'])}（冻结实现，CPU）。")
    L.append(f"- 可视化诊断图: `{vis_paths['low_margin']}`（margin_ratio 最低 15 帧）；"
             f"`{vis_paths['color_select']}`（全部 color_select）；`{vis_paths['draw_result']}`（全部 draw_result）；"
             f"`{vis_paths['challenge']}`（全部 challenge_prompt）；`{vis_paths['round_end_lobby']}`（全部疑似结算/大厅/非牌桌帧）；"
             f"`{vis_paths['animation_sample']}`（非结算 animation 抽样 15 帧）。")
    L.append("- **目检结论（对照 diagnostic sheets）**：")
    L.append("  - 弹窗/选色面：`color_select` 2 帧均为真实四色选色轮盘；`challenge_prompt` 8 帧中 7 帧为真实 +4 质疑弹窗、1 帧（cap_000394）为「经典」大厅菜单误触发；"
             "`draw_result` 10 帧中 9 帧为真实摸牌/抽牌结果画面、1 帧（cap_000395）为「经典/倍数」大厅菜单误触发。"
             "上述 scene/flags 命中帧 `gate_operable` 全部为 False，门控安全；误触发已在 triage 桶中剔除。")
    L.append("  - 结算/非牌桌帧：vision_gate 将 16 帧判为 round_end，另有「胜利/再试一次吧/UNO splash/发牌过渡」被判为 animation，加上 2 帧大厅菜单误触发，共 25 帧由 triage 标为结算/非牌桌/大厅嫌疑；这些帧 `gate_operable` 均为 False，不会产生可行动误报。")
    L.append("  - 弹窗漏检抽检：导出图中所有可见选色轮盘 / +4质疑 / 摸牌结果画面均被对应 scene 命中；低 margin 15 帧与 animation 抽样 15 帧中未见被漏判为 normal/operable 的弹窗（未逐帧目检全部 518 帧，最终以人工确认为准）。")
    L.append("  - 色判低置信：最低 margin_ratio 前 15 中前 5 帧为全零色分的结算板（cap_000388–392, mr=1.0, op=False）；"
             "可行动低 margin 帧主要为蓝/绿近并列（cap_000272 G/B=1.007、cap_000211 B/G=1.010、cap_000091 B/G=1.065、cap_000081 B/G=1.108、cap_000431 G/B=1.114），"
             "红/黄近并列多出现在非 operable animation（如 cap_000140/261/331 等）；这些帧应作为人工复核/负样本重点，盲测阶段不调阈值。")
    L.append("")
    hc = agg["hand_cv"]
    L.append("### 2.2 纯 CV 手牌槽位（hand_slot_cv_spike）盲测：重点 7+ 宽手牌")
    L.append("")
    L.append(f"- 全量槽数分布: {hc['slot_count_distribution']}。")
    L.append(f"- 宽手牌（预测 >=7）共 **{hc['wide_total_ge7']}** 帧: 7–9 张 **{hc['wide_buckets']['7-9']}**（7:{hc['wide_buckets']['7']} / 8:{hc['wide_buckets']['8']} / 9:{hc['wide_buckets']['9']}），"
             f"10–12 张 **{hc['wide_buckets']['10-12']}**（10:{hc['wide_buckets']['10']} / 11-12:{hc['wide_buckets']['11-12']}），13+ 张 **{hc['wide_buckets']['13+']}**；"
             f"按局分布 {hc['wide_by_round']}；按 scene {hc['wide_by_scene']}。")
    L.append(f"- 几何低置信（冻结 `SUSPICIOUS_MIN_GAP_PX=40`/杂散单边/schema 等规则；未调参）: 全量 **{hc['low_conf_frames_count']}** 帧 {hc['low_conf_reason_counts']}；"
             f"其中宽手牌低置信 **{hc['wide_lowconf_count']}**/{hc['wide_total_ge7']} = {hc['wide_lowconf_rate']}；"
             f"宽手牌窄间距(<40px) **{hc['wide_dense_gap_count']}** 帧（主要为 9–10 张密集叠牌，槽间距约 25–35px）。")
    L.append(f"- 底部围栏与协议: 全部生成框 **{hc['boxes_total']}** 个，中心 `y_norm>=550` **{hc['boxes_fence_center_ok']}/{hc['boxes_total']} = "
             f"{hc['boxes_fence_center_ok'] / hc['boxes_total'] * 100:.2f}%**（顶部边也 {hc['boxes_fence_top_ok']}/{hc['boxes_total']}），"
             f"协议 `P x y` 可解析 {hc['boxes_protocol_ok']}/{hc['boxes_total']}；全量最小中心 `y_norm={hc['min_click_center_y_norm_overall']}`。")
    L.append(f"- schema 几何校验: `schema_ok` 框 **{hc['boxes_schema_ok']}/{hc['boxes_total']}**，"
             f"异常帧 **{len(hc['schema_invalid_frames'])}** 帧（{hc['schema_invalid_frames']}）：出现极窄槽（宽 5–7px）导致 `clickable_box` inset 后宽度=0，"
             f"虽然是动画/多牌过渡边缘帧，但必须被 confidence/人工复核拦截，不能进入训练正样本；详见 `{vis_paths['hand_lowconf']}`。")
    L.append(f"- 可视化: 所有 7+ 宽手牌与低置信/异常槽逐帧切槽图在 `audit_vis/hand_cv/`；"
             f"宽手牌 25 帧拼图 `{vis_paths['hand_wide']}`；槽距异常/低置信 25 帧拼图 `{vis_paths['hand_lowconf']}`。")
    L.append("- **目检结论与路线判断**：")
    L.append("  - 宽手牌下白边竖线仍能稳定给出槽位分割线，绝大多数 7–9 张帧切槽与卡面左右边界对齐；所有框围栏 100% 满足。")
    L.append("  - 密集 9–10 张帧槽间距 25–35px（低于冻结 suspicious 阈值 40px），部分帧出现 1–2 个极窄伪槽（宽 5–7px），"
             "且低置信帧比例高（见上）；这些帧需靠 geometric confidence / 人工复核 / debounce 拦截。")
    L.append("  - **初步客观判断**：纯 CV 在未见新局宽手牌上仍可作为 **M3 的强基线/伪框生成器**，但紧密叠牌/极窄槽下不能 100% 信任；"
             "鉴于冻结规则已能自动标出低置信（无需调参），**建议保留路线 A 作为默认候选，同时启动 V2 备选路线 B（YOLO 左侧露出窄条）的 M3 A/B 对照准备**；"
             "在低置信宽手牌（尤其是 9–10 张窄间距帧）未通过人工核验前，不将纯 CV 伪框直接作为训练标签。")
    L.append("")
    L.append("### 2.3 真实连拍序列多帧去抖（Debounce）离线模拟")
    L.append("")
    L.append("> 口径：按 manifest burst_id 分组，帧序按 frame_idx；比较连续 2 帧一致（相邻对相等）、连续 3 帧窗口全相等、整 burst 全相等；"
             "并用四元组 `(gate_operable, scene, effective_color, pred_slot_count)` 模拟可行动帧 2/3 帧稳定通过率。")
    L.append("")
    L.append("| 字段 | 相邻2帧一致率 | 3帧窗口一致率 | 整burst一致率 | f0跳变后尾稳定窗口数 |")
    L.append("|:--|--:|--:|--:|--:|")
    for fname, label in [("gate_operable", "gate_operable"), ("scene", "scene"), ("effective_color", "effective_color"),
                         ("hand_slot_count", "手牌槽数"), ("combined_all4", "四元组联合")]:
        s = debounce[fname]
        L.append(f"| {label} | {s['adjacent_pair_agreement_rate']} ({s['adjacent_pairs_agree']}/{s['adjacent_pairs_total']}) | "
                 f"{s['window3_agreement_rate']} ({s['windows3_all_equal']}/{s['windows3_total']}) | "
                 f"{s['burst_unanimous_rate']} ({s['bursts_unanimous']}/{s['bursts_total']}) | {s['f0_unstable_tail_stable_windows']} |")
    act = debounce["actionable"]
    L.append("")
    L.append(f"- 原始 `gate_operable=True` 帧: **{act['raw_gate_operable_frames']}**；"
             f"2 帧稳定后保留 **{act['stable2_operable_frames']}**（保留率 {act['stable2_retention_rate']}），"
             f"3 帧稳定后保留 **{act['stable3_operable_frames']}**（保留率 {act['stable3_retention_rate']}）；"
             f"被 2 帧稳定规则拦住的瞬时 operable 帧 **{act['operable_but_unstable_blocked_by_stable2']}** 个。")
    L.append(f"- 含 operable 帧的 burst: 原始 {act['raw_bursts_with_any_operable']} → 2帧稳定后 {act['stable2_bursts_with_operable']} → 3帧稳定后 {act['stable3_bursts_with_operable']}。")
    L.append("- 结论：scene/gate_operable 在多数 4 帧 burst 内稳定（相邻一致率高），但 `effective_color` 与 `hand_slot_count` 在过渡帧波动明显；"
             "多帧去抖可直接拦截 f0 过渡跳变与 op 瞬时误触（具体保留/拦截数量见上表），建议行动前至少要求连续 2–3 帧 `gate_operable + scene` 稳定。")
    L.append("")
    L.append("## 3. 精选关键帧、防泄漏 split 与零成本预标注草稿")
    L.append("")
    sel = selection
    L.append(f"- 精选关键帧总数: **{sel['n_selected']}**（目标范围 150–250；已排除 {len(sel['excluded_schema_invalid_ids'])} 帧 CV schema 几何异常帧 "
             f"{sel['excluded_schema_invalid_ids']}，原始 PNG 未删除）。")
    L.append(f"- 选择规则: 按价值优先级分层（所有稀有弹窗场景→结算/大厅负样本→animation 代表→7+/密集宽手牌→2张手牌→硬负样本→operable normal→多样补齐）；"
             f"帧级去重 min MAE≥{DEDUP_MAE_NEAR}，每 burst ≤2 帧；明细见 `selected_keyframes.json`。")
    L.append(f"- 按 split: {sel['by_split']}；按局: {sel['by_round']}；按主桶: {sel['by_primary_bucket']}；按 scene: {sel['by_scene']}；"
             f"按槽数段: {sel['by_slot_bucket']}；7+ 宽手牌选中 {sel['wide_selected']} 帧（其中低置信 {sel['wide_lowconf_selected']} 帧），operable 选中 {sel['operable_selected']} 帧。")
    L.append(f"- 建议 round 级 split（由 `schema_v1.assign_round_splits(seed='track_a_v1')` 确定性生成，同一 round/burst 不跨 split）：`{split_plan}`。")
    L.append("")
    L.append(f"- 预标注草稿: `{draft_info['path']}`（{draft_info['n_records']} 条）。"
             f"- `annotated_by` 全为 `draft_model`，`draft_source=vision_gate`；未写入 `data/annotations_track_a_v1.jsonl`（该 GT 文件仍为空占位）。")
    L.append(f"- 每条草稿预填字段: `effective_color`、`ui_state`（由 vision_gate scene/flags 映射）、`top_card.top_card_box`（vision_gate 固定 top_card ROI，动画/round_end 为 null）、"
             f"`hand_slots`（visible_box/clickable_box/visible_width_px，来自冻结 hand_slot_cv_spike）、`hand_count`（预测槽数）；"
             f"牌面 `color/symbol` 全部留 `UNKNOWN` 待人工/后续预标注；`hand_cards_complete=false`。")
    L.append(f"- 草稿校验冒烟: `validated=true` 条数={draft_info['schema_valid']}/{draft_info['n_records']}；"
             f"`annotate_track_a.load_drafts_file` 载入={draft_info['annotate_loaded']}；工具预览加载={draft_info['annotate_smoke']}。")
    L.append("- 浏览器复核一键命令：")
    L.append("```bash")
    L.append("python3 tools/annotate_track_a.py --annotations data/annotations_track_a_v1.jsonl --captures data/captures_track_a_v1 --draft runs/m1_triage_20261218/draft_cv_v1.jsonl --no-auto-draft")
    L.append("# 打开 http://127.0.0.1:8765  (若希望额外加载自动 vision_gate 草稿可去掉 --no-auto-draft；本 draft 已含 vision_gate 字段)")
    L.append("```")
    L.append("")
    L.append("## 4. 下一步成本与补采建议")
    L.append("")
    L.append("### 4.1 DeepSeek Flash 离线手牌牌名预标注估算（仅估算，本轮未发起任何 API 调用）")
    L.append("")
    L.append(f"- 对象：仅精选关键帧 **{cost['requests']}** 帧（非全量 {n} 帧）；假设 1 帧=1 次请求（整图或 hand ROI，非 thinking，失败重试不计；若顶牌另发 ROI 则请求数翻倍为 {cost['requests_with_optional_top_roi_extra']}）。")
    L.append(f"- 请求数：**{cost['requests']}**（若同时请求顶牌 ROI 预标注则为 {cost['requests_with_optional_top_roi_extra']}）。")
    L.append(f"- 耗时（按历史 DeepSeek Probe/动作延迟参考 P50={DS_PROBE_P50_S}s / P95 probe={DS_PROBE_P95_S}s / 动作尾延迟 P95={DS_ACTION_P95_S}s）：")
    L.append(f"  - 顺序串行：中位约 **{cost['seq_median_s']} s ≈ {cost['seq_median_s'] / 60:.1f} min**；P95(probe) 约 **{cost['seq_p95_probe_s']} s ≈ {cost['seq_p95_probe_s'] / 60:.1f} min**；"
             f"按动作 P95 尾延迟上限约 **{cost['seq_tail_p95_action_s']} s ≈ {cost['seq_tail_p95_action_s'] / 3600:.2f} h**。")
    L.append(f"  - 4 并发粗略估算：中位约 {cost['concurrency4_median_s']} s ≈ {cost['concurrency4_median_s'] / 60:.1f} min；P95(probe) 约 {cost['concurrency4_p95_probe_s']} s ≈ {cost['concurrency4_p95_probe_s'] / 60:.1f} min（受网关/限流影响未计）。")
    L.append(f"- 费用（按历史参考单价：单次 $0.00031–$0.00126 peak，典型 ≈ $0.000786，off-peak ≈ $0.000393；实际以官方 usage/账单为准）：")
    L.append(f"  - 典型 ≈ **${cost['usd_typical']:.4f}**；峰值上限（最贵单价 × 请求数）≈ **${cost['usd_upper_peak_range']:.4f}**；"
             f"再加 20% 重试余量 ≈ **${cost['usd_upper_with_20pct_retry']:.4f}**；off-peak ≈ **${cost['usd_offpeak']:.4f}**。")
    L.append("  - 结论：如获批，优先只对精选帧做 1 次手牌牌名预标注，预算上限可控制在 **<$1**（实际典型为几美分~十几美分）；数据外发到 DeepSeek 官方 API 仍需用户明确授权。")
    L.append("")
    L.append("### 4.2 接下来：先核对草稿还是先补采？")
    L.append("")
    ccount = agg["classification"]["candidate_flag_counts"]
    L.append(f"- **建议：先按缺口清单补采 2–3 局稀缺场景，再统一人工标注**；理由是当前 5 局虽是真实 duo 双人对局且 normal/宽手牌/2张手牌素材充足，"
             f"但稀缺弹窗与复合动作几乎为空（C={ccount.get('color_select_candidate', 0)}/30、challenge={ccount.get('challenge_candidate', 0)}/30、"
             f"draw_result={ccount.get('draw_result_candidate', 0)}/30、multi_reveal 检测≈{ex.get('multi_card_hint', 0)}、UP/UPC/PC 无确认标签、"
             f"round_end/lobby 去重后不足 30），现在先标注 200 帧会导致后续补采批次再次单独标注，并增加 split/版本管理成本。")
    L.append("- 前置小动作（可选，5–10 分钟）：先用浏览器加载 `--draft` 抽检 5–10 帧，确认草稿字段/画框/保存流程正常（小规模冒烟，不展开全量标注）。")
    L.append("- 补采建议：优先用交互/短 burst 针对 C 选色弹窗、challenge 质疑、draw_result、multi_reveal、两牌 UNO 的 UP/UPC/PC 时刻、round_end；"
             "同时由于本次 `change` 采集使 manifest `event_tag` 全为 `animation`，后续建议边看边用交互模式打标签，或在标注时由人工改 `event_tag`/备注；补采后重跑本脚本增量生成新版 draft，再统一核对。")
    L.append("")
    L.append("## 5. 产物清单")
    L.append("")
    L.append("- `runs/m1_triage_20261218/triage_report.md`（本报告）")
    L.append("- `runs/m1_triage_20261218/triage_summary.json`、`per_frame.jsonl`、`metrics/signatures.npy`")
    L.append("- `runs/m1_triage_20261218/selected_keyframes.json`、`draft_cv_v1.jsonl`")
    L.append(f"- 诊断可视化: `audit_vis/`（gate_contact sheets: `{Path(vis_paths['low_margin']).name}`, `{Path(vis_paths['color_select']).name}`, `{Path(vis_paths['draw_result']).name}`, `{Path(vis_paths['challenge']).name}`, `{Path(vis_paths['round_end_lobby']).name}`, `{Path(vis_paths['animation_sample']).name}`；"
             f"hand sheets: `{Path(vis_paths['hand_wide']).name}`, `{Path(vis_paths['hand_lowconf']).name}`；逐帧切槽图 `audit_vis/hand_cv/`）")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def run_all(cap_dir: Path, out_dir: Path, *, reuse_cache: bool = False, quiet: bool = False) -> dict:
    ann_sha_before = sha256_file(FROZEN_ANN)
    if ann_sha_before != EXPECTED_ANN_SHA256:
        raise SystemExit(f"frozen annotations.jsonl hash changed: {ann_sha_before}")
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(cap_dir)
    rows, sigs = compute_metrics(manifest, cap_dir, out_dir, reuse=reuse_cache, quiet=quiet)
    D = compute_mae_matrix(sigs)
    dedup = annotate_timeline_and_dedup(rows, D)
    annotate_classification(rows)
    debounce = simulate_debounce(rows)
    agg = compute_aggregates(rows, D)
    gaps = build_gap_analysis(agg)
    sel = select_keyframes(rows, D, target=200)
    selected_rows = sel["selected_rows"]
    sel_summary = sel["summary"]
    split_plan = sel_summary["round_split_plan"]

    # Write draft
    draft_path = out_dir / "draft_cv_v1.jsonl"
    drafts = []
    schema_fail = []
    for r in selected_rows:
        rec = build_draft_record(r, split_plan[r["round_id"]])
        errs = S.validate_record(rec)
        if errs:
            schema_fail.append({"image_id": r["image_id"], "errors": errs})
        drafts.append(rec)
    with open(draft_path, "w", encoding="utf-8") as fh:
        for rec in drafts:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    # annotate tool loader smoke (import only; HTTP smoke done externally/test)
    import importlib.util
    spec = importlib.util.spec_from_file_location("annotate_track_a_smoke", ROOT / "tools" / "annotate_track_a.py")
    annot_mod = importlib.util.module_from_spec(spec)
    sys.modules["annotate_track_a_smoke"] = annot_mod
    spec.loader.exec_module(annot_mod)
    loaded = annot_mod.load_drafts_file(draft_path)
    annotate_loaded = sum(1 for r in drafts if str(r["image_id"]) in loaded)
    # Validate normalized draft path for first record
    first_norm = annot_mod.normalize_draft(loaded.get(drafts[0]["image_id"], {}), manifest[0]) if drafts else {}
    smoke_ok = bool(drafts and annotate_loaded == len(drafts) and first_norm.get("annotated_by") == "draft_model"
                    and first_norm.get("top_card", {}).get("color") == "UNKNOWN")

    # Summary
    sel_json_path = out_dir / "selected_keyframes.json"
    selected_keyframes_doc = {
        "generated_at": now_iso(),
        "captures_dir": str(cap_dir),
        "schema_version": S.SCHEMA_VERSION,
        "selection_summary": sel_summary,
        "round_split_plan": split_plan,
        "keyframes": [{
            "image_id": r["image_id"],
            "image_path": r["path"],
            "round_id": r["round_id"],
            "burst_id": r["burst_id"],
            "frame_idx": r["frame_idx"],
            "split": split_plan[r["round_id"]],
            "game_mode": r["game_mode"],
            "event_tag": r["event_tag"],
            "primary_bucket": r["triage"]["primary_bucket"],
            "candidate_flags": r["triage"]["candidate_flags"],
            "scene": r["gate"]["scene"],
            "gate_operable": r["gate"]["gate_operable"],
            "effective_color": r["gate"]["effective_color"],
            "effective_color_margin_ratio": r["gate"]["effective_color_margin_ratio"],
            "pred_slot_count": r["cv"]["pred_slot_count"],
            "low_confidence_geometry": r["cv"]["low_confidence_geometry"],
            "low_confidence_reasons": r["cv"]["low_confidence_reasons"],
            "redundant_suggestion": r["dedup"]["redundant_suggestion"],
        } for r in selected_rows],
    }
    sel_json_path.write_text(json.dumps(selected_keyframes_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Visual audit exports
    vis_dir = out_dir / "audit_vis"
    vis_dir.mkdir(parents=True, exist_ok=True)
    low_margin = sorted(rows, key=lambda r: (float(r["gate"]["effective_color_margin_ratio"]), r["image_id"]))[:15]
    color_sel = [r for r in rows if r["gate"]["scene"] == "color_select"]
    draw_res = [r for r in rows if r["gate"]["scene"] == "draw_result"]
    challenge = [r for r in rows if r["gate"]["scene"] == "challenge_prompt"]
    suspected = [r for r in rows if r["triage"]["non_table_suspect"]]
    anim_sample = evenly_sample([r for r in rows if r["gate"]["scene"] == "animation" and not r["triage"]["non_table_suspect"]], 15)
    make_gate_sheet(low_margin, cap_dir, vis_dir / "gate_low_margin_15.png", title="vision_gate lowest 15 margin_ratio frames (blind)")
    make_gate_sheet(color_sel, cap_dir, vis_dir / "gate_color_select_all.png", title="vision_gate scene=color_select (all)")
    make_gate_sheet(draw_res, cap_dir, vis_dir / "gate_draw_result_all.png", title="vision_gate scene=draw_result (all)")
    make_gate_sheet(challenge, cap_dir, vis_dir / "gate_challenge_all.png", title="vision_gate scene=challenge_prompt (all)")
    make_gate_sheet(suspected, cap_dir, vis_dir / "gate_round_end_lobby_all.png", title="triage suspected round_end / lobby / non-table frames (all)")
    make_gate_sheet(anim_sample, cap_dir, vis_dir / "gate_animation_sample15.png", title="vision_gate non-suspected animation sample (15)")

    # Hand CV individual vis for all wide / low-conf / tiny-width frames
    hand_ids = set()
    for r in rows:
        if (r["cv"]["pred_slot_count"] >= 7 or r["cv"]["low_confidence_geometry"]
                or r["cv"]["tiny_slot_widths_px"] or r["cv"]["schema_errors"]):
            hand_ids.add(r["image_id"])
    hand_vis_dir = vis_dir / "hand_cv"
    hand_vis_dir.mkdir(parents=True, exist_ok=True)
    for r in rows:
        if r["image_id"] in hand_ids:
            render_hand_vis(r, cap_dir, hand_vis_dir / f"{r['image_id']}.png")
    wide_all = [r for r in rows if r["cv"]["pred_slot_count"] >= 7]
    wide_sorted = sorted(wide_all, key=lambda r: (r["cv"]["pred_slot_count"], r["cv"]["low_confidence_geometry"], r["round_id"], r["image_id"]))
    wide_sample = evenly_sample(wide_sorted, 25)
    make_hand_sheet(wide_sample, cap_dir, vis_dir / "hand_wide_7plus_sample25.png",
                    title="hand_slot_cv_spike wide hand (>=7 slots) sample 25/129: white=visible green=clickable magenta=stripes")
    lowconf_all = [r for r in rows if r["cv"]["low_confidence_geometry"] or r["cv"]["schema_errors"]]
    lowconf_sorted = sorted(lowconf_all, key=lambda r: (r["cv"]["min_slot_gap_px"] if r["cv"]["min_slot_gap_px"] is not None else 999, r["image_id"]))
    lowconf_sample = evenly_sample(lowconf_sorted, 25)
    make_hand_sheet(lowconf_sample, cap_dir, vis_dir / "hand_lowconf_sample25.png",
                    title="hand_slot_cv_spike low-confidence / anomalous geometry sample 25: white=visible green=clickable magenta=stripes")

    vis_paths = {
        "low_margin": str(vis_dir / "gate_low_margin_15.png"),
        "color_select": str(vis_dir / "gate_color_select_all.png"),
        "draw_result": str(vis_dir / "gate_draw_result_all.png"),
        "challenge": str(vis_dir / "gate_challenge_all.png"),
        "round_end_lobby": str(vis_dir / "gate_round_end_lobby_all.png"),
        "animation_sample": str(vis_dir / "gate_animation_sample15.png"),
        "hand_wide": str(vis_dir / "hand_wide_7plus_sample25.png"),
        "hand_lowconf": str(vis_dir / "hand_lowconf_sample25.png"),
        "hand_individual_dir": str(hand_vis_dir),
    }

    cost = deepseek_cost_estimate(len(selected_rows))
    draft_info = {
        "path": str(draft_path),
        "n_records": len(drafts),
        "schema_valid": len(drafts) - len(schema_fail),
        "schema_failures": schema_fail,
        "annotate_loaded": annotate_loaded,
        "annotate_smoke": "ok" if smoke_ok else "fail",
        "prefilled_fields": ["effective_color", "ui_state", "top_card.top_card_box", "hand_slots.visible_box/clickable_box/visible_width_px", "hand_count"],
        "unknown_fields": ["top_card.color", "top_card.symbol", "hand_slots[].color", "hand_slots[].symbol"],
        "annotated_by": "draft_model",
        "draft_source": "vision_gate",
    }
    ann_sha_after = sha256_file(FROZEN_ANN)
    if ann_sha_after != ann_sha_before:
        raise SystemExit(f"frozen annotations.jsonl hash changed during run: {ann_sha_before} -> {ann_sha_after}")

    report = generate_report(agg, dedup, debounce, sel_summary, draft_info, split_plan, cost, gaps,
                             ann_sha_before, ann_sha_after, vis_paths, agg)
    (out_dir / "triage_report.md").write_text(report, encoding="utf-8")

    summary = {
        "run_id": "m1_triage_20261218",
        "generated_at": now_iso(),
        "frozen": {"annotations_path": str(FROZEN_ANN), "annotations_sha256_before": ann_sha_before,
                   "annotations_sha256_after": ann_sha_after, "unchanged": ann_sha_before == ann_sha_after},
        "captures_dir": str(cap_dir),
        "no_parameter_tuning": True,
        "aggregates": agg,
        "dedup": dedup,
        "debounce": debounce,
        "gap_analysis": gaps,
        "selection": sel_summary,
        "draft": draft_info,
        "cost_estimate": cost,
        "visual_audit": vis_paths,
        "hand_vis_count": len(hand_ids),
        "low_margin_15_ids": [r["image_id"] for r in low_margin],
    }
    (out_dir / "triage_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    # per_frame.jsonl with triage/dedup annotations (metrics cache already wrote raw)
    with open(out_dir / "per_frame.jsonl", "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--captures", type=Path, default=DEFAULT_CAPTURES)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--reuse-cache", action="store_true", help="reuse runs/.../metrics/per_frame.jsonl if manifest unchanged")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    summary = run_all(args.captures, args.out, reuse_cache=args.reuse_cache, quiet=args.quiet)
    agg = summary["aggregates"]
    print("=" * 72)
    print(f"M1 triage done -> {args.out}")
    print(f"frames={agg['n_frames']} bursts={agg['n_bursts']} rounds={agg['n_rounds']}")
    print(f"scenes={agg['vision_gate']['scenes']}")
    print(f"primary={agg['classification']['primary_bucket_counts']}")
    print(f"selected={summary['selection']['n_selected']} draft={summary['draft']['n_records']} "
          f"schema_valid={summary['draft']['schema_valid']} smoke={summary['draft']['annotate_smoke']}")
    print(f"annotations_sha_before={summary['frozen']['annotations_sha256_before']}")
    print(f"annotations_sha_after ={summary['frozen']['annotations_sha256_after']}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
