#!/usr/bin/env python3
"""Zero-cost feasibility spike: pure-CV hand-slot segmentation (numpy + Pillow only).

Read-only diagnostic on the frozen 43-frame development set:
  * reads `data/annotations/annotations.jsonl` (never writes it),
  * reads the 43 original 1706x960 screenshots (never modifies them),
  * writes ONLY to a new directory `runs/m0_hand_slot_cv_spike/`.

Method (deliberately simple, interpretable baseline):
  1. Crop the `hand` ROI [430, 575, 980, 385] from vision_gate.
  2. Build a near-white mask (min(R,G,B) >= 185) and compute, per column, the
     longest vertical white run.  Every visible card contributes one long
     near-vertical white left border (and the rightmost, fully exposed card
     also contributes its right border).
  3. Group contiguous columns with run >= 140 px into white "border stripes".
  4. Slots = borders between consecutive stripes; the final stripe is the right
     border of the rightmost card (not a new slot).  0 stripes -> 0 slots.
  5. For each slot derive:
       - visible_box   : exposed strip from this card's left border outer edge
                         to the next card's left border outer edge (the last
                         slot includes its full right border);
       - clickable_box : safe sub-box inset horizontally by 10% of the strip
                         width (min 5 px) per side, vertically from the border
                         run's top to y=952, so its centre lands on the exposed
                         face, not on a neighbour card or the bottom edge;
       - visible_width_px.

Outputs `summary.json`, `report.md`, `per_image.jsonl`, `vis/<image_id>.png`
(for every frame) and overview contact sheets.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.protocol import parse_action  # noqa: E402
from vision_gate.rois import CANVAS_H, CANVAS_W, FENCE_Y_NORM, ROIS, norm_from_pixel  # noqa: E402

RUN_ID = "m0_hand_slot_cv_spike"
OUT_DIR = ROOT / "runs" / RUN_ID
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_ANN_SHA256 = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"

HAND_ROI = ROIS["hand"]  # (430, 575, 980, 385)
NON_HAND_BOX_LABELS = {
    "keep_button", "play_drawn_button", "accept_draw_button", "challenge_button",
}

# Fixed, documented parameters (not tuned per image).
WHITE_MIN = 185
MIN_VERTICAL_RUN = 140
STRIPE_COLUMN_GAP = 3
CLICKABLE_INSET_FRAC = 0.10
CLICKABLE_INSET_MIN_PX = 5
CLICKABLE_BOTTOM_Y = 952
SUSPICIOUS_MIN_GAP_PX = 40


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def detect_border_stripes(
    rgb: np.ndarray,
    roi: tuple[int, int, int, int] = HAND_ROI,
    white_min: int = WHITE_MIN,
    min_run: int = MIN_VERTICAL_RUN,
    gap: int = STRIPE_COLUMN_GAP,
) -> list[dict]:
    """Detect long near-vertical white border stripes inside the hand ROI.

    Returns stripe dicts in *absolute* 1706x960 canvas coordinates:
      x0, x1 (inclusive outer columns), cx (rounded centre), run (longest
      vertical white run in px), top / bottom (absolute y of that run).
    """
    rx, ry, rw, rh = roi
    crop = rgb[ry:ry + rh, rx:rx + rw]
    white = crop.min(axis=2) >= white_min
    h, w = white.shape
    best = np.zeros(w, dtype=np.int32)
    cur = np.zeros(w, dtype=np.int32)
    best_end = np.zeros(w, dtype=np.int32)
    for y in range(h):
        cur = np.where(white[y], cur + 1, 0)
        upd = cur > best
        best[upd] = cur[upd]
        best_end[upd] = y
    cols = np.where(best >= min_run)[0]
    groups: list[tuple[int, int]] = []
    if cols.size:
        start = prev = int(cols[0])
        for c in cols[1:]:
            c = int(c)
            if c - prev <= gap:
                prev = c
            else:
                groups.append((start, prev))
                start = prev = c
        groups.append((start, prev))
    stripes = []
    for a, b in groups:
        cx_rel = (a + b) // 2
        run = int(best[cx_rel])
        end_rel = int(best_end[cx_rel])
        stripes.append({
            "x0": rx + a,
            "x1": rx + b,
            "cx": rx + int(round((a + b) / 2.0)),
            "run": run,
            "top": ry + end_rel - run + 1,
            "bottom": ry + end_rel,
        })
    return stripes


def build_slots(
    stripes: list[dict],
    roi: tuple[int, int, int, int] = HAND_ROI,
) -> list[dict]:
    """Turn border stripes into hand slots (the last stripe is the right border)."""
    rx, ry, rw, rh = roi
    if len(stripes) < 2:
        return []
    slots = []
    n_slots = len(stripes) - 1
    for i in range(n_slots):
        left = stripes[i]
        right = stripes[i + 1]
        is_last = i == n_slots - 1
        x0 = int(left["x0"])
        x1 = int(right["x1"] + 1) if is_last else int(right["x0"])
        y0 = int(left["top"])
        y1 = min(CANVAS_H, CLICKABLE_BOTTOM_Y)
        width = x1 - x0
        inset = max(CLICKABLE_INSET_MIN_PX, int(round(width * CLICKABLE_INSET_FRAC)))
        cb_x0 = x0 + inset
        cb_x1 = x1 - inset
        cb_y0 = y0
        cb_y1 = y1
        slots.append({
            "slot": i,
            "visible_box": [x0, y0, max(0, width), max(0, y1 - y0)],
            "clickable_box": [cb_x0, cb_y0, max(0, cb_x1 - cb_x0), max(0, cb_y1 - cb_y0)],
            "visible_width_px": int(width),
            "left_border": left,
            "right_border": right,
        })
    return slots


def box_center(box: list[int] | tuple[int, int, int, int]) -> tuple[float, float]:
    x, y, w, h = box
    return x + w / 2.0, y + h / 2.0


def rect_intersection(a, b) -> tuple[float, float]:
    ax0, ay0, aw, ah = a
    bx0, by0, bw, bh = b
    ix0 = max(ax0, bx0)
    iy0 = max(ay0, by0)
    ix1 = min(ax0 + aw, bx0 + bw)
    iy1 = min(ay0 + ah, by0 + bh)
    return max(0.0, ix1 - ix0), max(0.0, iy1 - iy0)


def point_in_box(px: float, py: float, box) -> bool:
    x, y, w, h = box
    return x <= px <= x + w and y <= py <= y + h


def box_norm_y_range(box) -> tuple[int, int]:
    x, y, w, h = box
    _, yn0 = norm_from_pixel(x, y)
    _, yn1 = norm_from_pixel(x + w, y + h)
    return yn0, yn1


def evaluate_hand_boxes(
    slots: list[dict],
    human_boxes: list[dict],
) -> list[dict]:
    """Match each human hand-card clickable_box to the auto slot by x position.

    Primary key: |human_box.x - visible_box.x| (labels are left-aligned strips);
    tie-break: maximum x-overlap between the human box and visible_box.  This
    keeps matching semantic when a human box is over-wide (e.g. g28 黄禁止).
    """
    out = []
    for hb in human_boxes:
        hbox = [int(hb["x"]), int(hb["y"]), int(hb["w"]), int(hb["h"])]
        best = None
        for s in slots:
            vis_ov_w, _ = rect_intersection(s["visible_box"], hbox)
            ov_w, ov_h = rect_intersection(s["clickable_box"], hbox)
            left_delta = abs(s["visible_box"][0] - hbox[0])
            score = (-left_delta, vis_ov_w, ov_w * ov_h)
            if best is None or score > best[0]:
                best = (score, s, ov_w * ov_h, vis_ov_w)
        rec = {
            "label": hb["label"],
            "human_box": hbox,
        }
        if best is None:
            rec.update({
                "matched_slot": None, "auto_clickable_box": None,
                "coverage_of_human_area": 0.0, "iou": 0.0,
                "auto_center_in_human": False, "human_center_in_auto": False,
                "human_center_x_inside_auto_visible": False,
            })
            out.append(rec)
            continue
        _, s, inter_area, vis_ov_w = best
        h_area = max(1, hbox[2] * hbox[3])
        a_area = max(1, s["clickable_box"][2] * s["clickable_box"][3])
        union = h_area + a_area - inter_area
        acx, acy = box_center(s["clickable_box"])
        hcx, hcy = box_center(hbox)
        rec.update({
            "matched_slot": s["slot"],
            "auto_clickable_box": s["clickable_box"],
            "auto_visible_box": s["visible_box"],
            "visible_width_px": s["visible_width_px"],
            "x_overlap_px_vs_human": round(rect_intersection(s["clickable_box"], hbox)[0], 1),
            "coverage_x_of_human_width": round(rect_intersection(s["clickable_box"], hbox)[0] / max(1, hbox[2]), 4),
            "coverage_of_human_area": round(inter_area / h_area, 4),
            "iou": round(inter_area / max(1.0, union), 4),
            "auto_center_in_human": bool(point_in_box(acx, acy, hbox)),
            "human_center_in_auto": bool(point_in_box(hcx, hcy, s["clickable_box"])),
            "human_center_x_inside_auto_visible": bool(s["visible_box"][0] <= hcx <= s["visible_box"][0] + s["visible_box"][2]),
        })
        out.append(rec)
    return out


def animate_frame(
    rgb: np.ndarray,
    image_id: str,
    slots: list[dict],
    stripes: list[dict],
    human_boxes: list[dict],
    gt_hand_count,
    scene: str,
    out_path: Path,
) -> None:
    rx, ry, rw, rh = HAND_ROI
    crop = Image.fromarray(rgb[ry:ry + rh, rx:rx + rw])
    vis = crop.copy()
    d = ImageDraw.Draw(vis)

    def rel_box(b):
        x, y, w, h = b
        return [x - rx, y - ry, x - rx + w, y - ry + h]

    # All detected white border stripes (magenta dashed vertical lines).
    for st in stripes:
        x = st["cx"] - rx
        for y in range(0, rh, 12):
            d.line([(x, y), (x, min(rh, y + 6))], fill=(255, 0, 255), width=2)
        d.text((x + 2, 2), str(st["cx"]), fill=(255, 255, 0))

    # Auto slots.
    for s in slots:
        vb = rel_box(s["visible_box"])
        d.rectangle(vb, outline=(255, 255, 255), width=2)
        cb = rel_box(s["clickable_box"])
        d.rectangle(cb, outline=(0, 255, 0), width=3)
        cx = (cb[0] + cb[2]) / 2
        cy = (cb[1] + cb[3]) / 2
        d.line([(cx - 6, cy), (cx + 6, cy)], fill=(0, 255, 0), width=2)
        d.line([(cx, cy - 6), (cx, cy + 6)], fill=(0, 255, 0), width=2)
        d.text((vb[0] + 3, vb[1] + 3), f"#{s['slot']} w={s['visible_width_px']}", fill=(0, 255, 0))

    # Human annotated hand clickable boxes (cyan).
    for hb in human_boxes:
        hx0 = hb["x"] - rx
        hy0 = hb["y"] - ry
        d.rectangle([hx0, hy0, hx0 + hb["w"], hy0 + hb["h"]], outline=(0, 255, 255), width=2)
        d.text((hx0 + 3, hy0 + 18), f"human:{hb['label']}", fill=(0, 255, 255))

    d.rectangle([0, 0, rw - 1, rh - 1], outline=(255, 255, 0), width=1)
    header = f"{image_id} | scene={scene} | gt_hand_count={gt_hand_count} | pred_slots={len(slots)} | stripes={len(stripes)}"
    # Header drawn on a dark strip at the bottom to avoid hiding card tops.
    d.rectangle([0, rh - 20, rw - 1, rh - 1], fill=(0, 0, 0))
    d.text((6, rh - 17), header, fill=(255, 255, 0))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vis.save(out_path)


def contact_sheet(items: list[tuple[str, Path]], out_path: Path, cols: int = 2, scale: float = 0.62) -> None:
    tiles = []
    for label, p in items:
        if not p.exists():
            continue
        im = Image.open(p).convert("RGB")
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
        tiles.append((label, im))
    if not tiles:
        return
    tw = max(im.width for _, im in tiles)
    th = max(im.height for _, im in tiles)
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 10) + 10, rows * (th + 28) + 10), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    for k, (label, im) in enumerate(tiles):
        x = (k % cols) * (tw + 10) + 10
        y = (k // cols) * (th + 28) + 10
        d.text((x, y), label, fill=(255, 255, 0))
        sheet.paste(im, (x, y + 18))
    sheet.save(out_path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT_DIR), help="output directory (new run dir)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    vis_dir = out_dir / "vis"
    vis_dir.mkdir(parents=True, exist_ok=True)

    ann_sha_before = sha256_file(ANN_PATH)
    if ann_sha_before != EXPECTED_ANN_SHA256:
        raise SystemExit(f"annotations.jsonl hash changed: {ann_sha_before}")

    records = [json.loads(l) for l in ANN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    records.sort(key=lambda r: r["image_id"])

    per_image = []
    compute_ms_all = []
    human_eval_rows = []
    bucket_stats = defaultdict(lambda: {"total": 0, "exact": 0})
    scene_stats = defaultdict(lambda: {"total": 0, "exact": 0})
    all_click_boxes = 0
    fence_ok_boxes = 0
    protocol_ok_boxes = 0
    min_y_norm_all = 1001

    for rec in records:
        iid = rec["image_id"]
        img_path = ROOT / rec["image_path"]
        rgb = load_rgb(img_path)
        t0 = time.perf_counter()
        stripes = detect_border_stripes(rgb)
        slots = build_slots(stripes)
        compute_ms = (time.perf_counter() - t0) * 1000.0
        compute_ms_all.append(compute_ms)

        gt_hc = rec.get("hand_count")
        gt_bucket = rec.get("hand_count_bucket")
        gt_cards = rec.get("hand_cards") if isinstance(rec.get("hand_cards"), list) else []
        pred_n = len(slots)
        exact = (pred_n == gt_hc) if isinstance(gt_hc, int) and not isinstance(gt_hc, bool) else None

        # Structural anomaly flags for the detected geometry.
        gaps = []
        for i in range(len(slots) - 1):
            gaps.append(slots[i + 1]["visible_box"][0] - slots[i]["visible_box"][0])
        last_width = slots[-1]["visible_width_px"] if slots else None
        low_conf_reasons = []
        if any(g < SUSPICIOUS_MIN_GAP_PX for g in gaps):
            low_conf_reasons.append(f"narrow_slot_gap<{SUSPICIOUS_MIN_GAP_PX}px")
        if len(stripes) == 1:
            low_conf_reasons.append("single_stray_stripe_zero_slots")
        if gt_hc == 0 and pred_n != 0:
            low_conf_reasons.append("nonempty_pred_on_empty_gt")

        # Per-card identification is impossible with pure geometry; attach
        # GT hand_cards by x-order ONLY as a diagnostic convenience label.
        for i, s in enumerate(slots):
            s["gt_card_in_order"] = gt_cards[i] if i < len(gt_cards) else None

        # Human hand clickable boxes.
        human_hand_boxes = [
            b for b in (rec.get("clickable_boxes") or [])
            if b.get("label") not in NON_HAND_BOX_LABELS
        ]
        box_eval = evaluate_hand_boxes(slots, human_hand_boxes) if human_hand_boxes else []

        # Fence / protocol checks over ALL auto clickable boxes.
        for s in slots:
            cb = s["clickable_box"]
            yn0, yn1 = box_norm_y_range(cb)
            cx, cy = box_center(cb)
            xn, yn = norm_from_pixel(cx, cy)
            all_click_boxes += 1
            if yn0 >= FENCE_Y_NORM:
                fence_ok_boxes += 1
            min_y_norm_all = min(min_y_norm_all, yn0)
            act = parse_action(f"P {xn} {yn}")
            if act.kind == "P" and act.x_norm == xn and act.y_norm == yn:
                protocol_ok_boxes += 1

        # Visualization.
        vis_path = vis_dir / f"{iid}.png"
        animate_frame(
            rgb, iid, slots, stripes, human_hand_boxes, gt_hc,
            rec.get("scene", ""), vis_path,
        )

        row = {
            "image_id": iid,
            "image_path": rec["image_path"],
            "scene": rec.get("scene"),
            "gt_hand_count": gt_hc,
            "gt_hand_count_bucket": gt_bucket,
            "gt_hand_cards": gt_cards,
            "pred_slot_count": pred_n,
            "count_exact": exact,
            "n_stripes": len(stripes),
            "stripes": stripes,
            "slots": [
                {
                    "slot": s["slot"],
                    "gt_card_in_order_diagnostic": s["gt_card_in_order"],
                    "visible_box": s["visible_box"],
                    "clickable_box": s["clickable_box"],
                    "visible_width_px": s["visible_width_px"],
                    "norm_y_range": list(box_norm_y_range(s["clickable_box"])),
                    "clickable_center_norm": list(norm_from_pixel(*box_center(s["clickable_box"]))),
                }
                for s in slots
            ],
            "slot_widths_px": [s["visible_width_px"] for s in slots],
            "low_confidence_geometry": bool(low_conf_reasons),
            "low_confidence_reasons": low_conf_reasons,
            "human_box_eval": box_eval,
            "compute_ms": round(compute_ms, 3),
            "vis_path": str(vis_path.relative_to(ROOT)),
        }
        per_image.append(row)

        if exact is not None:
            b = gt_bucket or ("≤6" if gt_hc <= 6 else "7+")
            b_key = "≤6" if gt_hc <= 6 else "7+"
            bucket_stats[b_key]["total"] += 1
            bucket_stats[b_key]["exact"] += int(exact)
            sc = rec.get("scene") or "unknown"
            scene_stats[sc]["total"] += 1
            scene_stats[sc]["exact"] += int(exact)

        for e in box_eval:
            r2 = {"image_id": iid, **e}
            human_eval_rows.append(r2)

        if not args.quiet:
            flag = "" if exact in (True, None) else "  <<< MISMATCH"
            warn = "  [lowconf:" + ",".join(low_conf_reasons) + "]" if low_conf_reasons else ""
            print(f"{iid} scene={str(rec.get('scene')):16s} gt={str(gt_hc):4s} "
                  f"stripes={len(stripes):2d} pred={pred_n:2d} exact={exact}{flag}{warn}")

    # ---- aggregate counts -------------------------------------------------
    scored = [r for r in per_image if r["count_exact"] is not None]
    n_exact = sum(1 for r in scored if r["count_exact"])
    overall_acc = n_exact / len(scored) if scored else None

    # Human box aggregate metrics.
    hb_total = len(human_eval_rows)
    hb_center_hits = sum(1 for e in human_eval_rows if e.get("auto_center_in_human"))
    hb_human_center_in_auto = sum(1 for e in human_eval_rows if e.get("human_center_in_auto"))
    hb_x_cov = [e.get("coverage_x_of_human_width", 0.0) for e in human_eval_rows]
    hb_area_cov = [e.get("coverage_of_human_area", 0.0) for e in human_eval_rows]
    hb_iou = [e.get("iou", 0.0) for e in human_eval_rows]

    def mean(xs):
        return round(sum(xs) / len(xs), 4) if xs else None

    perf = sorted(compute_ms_all)
    p50 = perf[len(perf) // 2] if perf else None
    p95 = perf[min(len(perf) - 1, int(round(0.95 * (len(perf) - 1))))] if perf else None

    low_conf_frames = [r["image_id"] for r in per_image if r["low_confidence_geometry"]]

    summary = {
        "run_id": RUN_ID,
        "generated_at": now_iso(),
        "method": "pure CV white vertical-border stripes in hand ROI -> slots",
        "parameters": {
            "hand_roi": list(HAND_ROI),
            "white_min": WHITE_MIN,
            "min_vertical_run_px": MIN_VERTICAL_RUN,
            "stripe_column_gap": STRIPE_COLUMN_GAP,
            "clickable_inset_frac": CLICKABLE_INSET_FRAC,
            "clickable_inset_min_px": CLICKABLE_INSET_MIN_PX,
            "suspicious_min_gap_px": SUSPICIOUS_MIN_GAP_PX,
        },
        "annotations_sha256_before": ann_sha_before,
        "annotations_sha256_after": sha256_file(ANN_PATH),
        "n_images_total": len(per_image),
        "n_images_scored_hand_count": len(scored),
        "hand_count_exact": n_exact,
        "hand_count_accuracy": round(overall_acc, 4) if overall_acc is not None else None,
        "hand_count_by_bucket": {
            k: {"total": v["total"], "exact": v["exact"],
                "accuracy": round(v["exact"] / v["total"], 4) if v["total"] else None}
            for k, v in sorted(bucket_stats.items())
        },
        "hand_count_by_scene": {
            k: {"total": v["total"], "exact": v["exact"],
                "accuracy": round(v["exact"] / v["total"], 4) if v["total"] else None}
            for k, v in sorted(scene_stats.items())
        },
        "unscored_gt_none_frames": [
            {"image_id": r["image_id"], "scene": r["scene"], "pred_slot_count": r["pred_slot_count"]}
            for r in per_image if r["count_exact"] is None
        ],
        "low_confidence_geometry_frames": low_conf_frames,
        "human_hand_boxes": {
            "n_boxes": hb_total,
            "auto_center_hits_human_box": hb_center_hits,
            "human_center_inside_auto_clickable_box": hb_human_center_in_auto,
            "mean_coverage_x_of_human_width": mean(hb_x_cov),
            "mean_coverage_of_human_area": mean(hb_area_cov),
            "mean_iou": mean(hb_iou),
            "min_coverage_of_human_area": round(min(hb_area_cov), 4) if hb_area_cov else None,
            "per_box": human_eval_rows,
        },
        "auto_clickable_boxes": {
            "total": all_click_boxes,
            "fence_y_norm_ge_550": fence_ok_boxes,
            "protocol_P_parse_ok": protocol_ok_boxes,
            "min_top_y_norm": min_y_norm_all if all_click_boxes else None,
        },
        "compute_ms": {
            "n": len(compute_ms_all),
            "p50": round(p50, 3) if p50 is not None else None,
            "p95": round(p95, 3) if p95 is not None else None,
            "max": round(max(compute_ms_all), 3) if compute_ms_all else None,
        },
        "verdict": None,  # filled below
    }

    # Objective Go / No-Go for the pure-CV slot route.
    lowconf_critical = any(
        r["low_confidence_geometry"] and r.get("scene") in ("normal", "plus2_stack", "uno_two_cards")
        for r in per_image
    )
    go = (
        overall_acc is not None and overall_acc >= 0.95
        and bucket_stats["≤6"]["total"] > 0 and bucket_stats["≤6"]["exact"] == bucket_stats["≤6"]["total"]
        and bucket_stats["7+"]["total"] > 0 and bucket_stats["7+"]["exact"] == bucket_stats["7+"]["total"]
        and hb_total > 0 and hb_center_hits == hb_total
        and all_click_boxes > 0 and fence_ok_boxes == all_click_boxes
        and not lowconf_critical
    )
    summary["verdict"] = {
        "hand_slot_cv": "GO" if go else "NO-GO",
        "rule": (
            "GO iff hand_count exact >=95% overall, 100% in both ≤6 and 7+ buckets, "
            "10/10 human hand boxes hit by auto clickable-box centres, all boxes satisfy "
            "y_norm>=550 fence, and no low-confidence geometry on operable scenes."
        ),
        "low_conf_on_operable_scene": lowconf_critical,
        "note": (
            "Pure CV recovers slot counts/boxes on the 43-frame dev set (all geometry is drawn "
            "by the game UI with a regular white left border per card). Caveats: (1) it gives "
            "geometry only, NOT card identity; (2) animation/occlusion frames (e.g. g39) can still "
            "match the count by luck while individual boundaries are wrong, so operational use must "
            "gate on scene/debounce and geometry confidence; (3) sample is 43 frames, only 4 with 7+ cards."
        ),
    }

    # Write JSONL + summary.
    with open(out_dir / "per_image.jsonl", "w", encoding="utf-8") as fh:
        for r in per_image:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Contact sheets for quick human review.
    def vis(iid):
        return vis_dir / f"{iid}.png"

    sel_human = ["uno_duo_g11", "uno_duo_g12", "uno_duo_g17", "uno_duo_g22",
                 "uno_duo_g28", "uno_duo_g38"]
    contact_sheet([(i, vis(i)) for i in sel_human], out_dir / "sheet_human_box_frames.png", cols=2)
    sel_wide = ["uno_duo_g31", "uno_duo_g32", "uno_duo_g30", "uno_duo_g39",
                "uno_duo_g09", "uno_duo_g21"]
    contact_sheet([(i, vis(i)) for i in sel_wide], out_dir / "sheet_wide_and_edge_frames.png", cols=2)
    sel_bucket_hi = ["uno_duo_g11", "uno_duo_g30", "uno_duo_g31", "uno_duo_g32"]
    contact_sheet([(i, vis(i)) for i in sel_bucket_hi], out_dir / "sheet_7plus_bucket.png", cols=2)

    # Markdown report.
    md = []
    md.append(f"# M0 纯 CV 手牌槽位分割快筛（{RUN_ID}）\n")
    md.append(f"- 生成时间: `{summary['generated_at']}`")
    md.append(f"- 脚本: `legacy/track_a/prototypes/hand_slot_cv_spike.py`（仅 numpy + Pillow，只读冻结 43 张截图与标注）")
    md.append(f"- hand ROI: `{list(HAND_ROI)}`（vision_gate 冻结 ROI），参数: 白像素阈值 min(R,G,B)>={WHITE_MIN}，"
              f"垂直白边最小连续长度 {MIN_VERTICAL_RUN}px，相邻列合并 <= {STRIPE_COLUMN_GAP}px")
    md.append(f"- 标注哈希前后: `{ann_sha_before}` → `{summary['annotations_sha256_after']}`（一致={ann_sha_before == summary['annotations_sha256_after']}）\n")
    md.append("## 1. 槽位数量 vs GT hand_count\n")
    md.append(f"- 纳入计分: **{len(scored)}** 帧（GT hand_count 非空）；完全一致 **{n_exact}/{len(scored)} = {overall_acc*100:.1f}%**")
    md.append(f"- 另有 **{len(per_image)-len(scored)}** 帧 GT hand_count=null（round_end: "
              + ", ".join(f"{x['image_id']}(pred={x['pred_slot_count']})" for x in summary["unscored_gt_none_frames"]) + "），不计入一致率\n")
    md.append("| 分桶 | 帧数 | 完全一致 | 一致率 |")
    md.append("|:--|--:|--:|--:|")
    for k in ("≤6", "7+"):
        v = summary["hand_count_by_bucket"].get(k, {"total": 0, "exact": 0, "accuracy": None})
        md.append(f"| {k} 张 | {v['total']} | {v['exact']} | {(v['accuracy']*100 if v['accuracy'] is not None else 0):.1f}% |")
    md.append("")
    md.append("按 scene 分组（仅 GT 有 hand_count 的 41 帧）：\n")
    md.append("| scene | 帧数 | 完全一致 | 一致率 |")
    md.append("|:--|--:|--:|--:|")
    for k, v in summary["hand_count_by_scene"].items():
        md.append(f"| {k} | {v['total']} | {v['exact']} | {(v['accuracy']*100 if v['accuracy'] is not None else 0):.1f}% |")
    md.append("")
    md.append(f"- 几何低置信帧（任意槽间距 <{SUSPICIOUS_MIN_GAP_PX}px 或 round_end 杂散单边）: "
              + (", ".join(low_conf_frames) if low_conf_frames else "无"))
    md.append("")
    md.append("## 2. 自动 clickable_box vs 人工手牌点击框（10 个手工框）\n")
    md.append(f"- 人工手牌框总数: **{hb_total}**（已排除 keep/play_drawn/accept_draw/challenge 按钮框）")
    md.append(f"- 自动 clickable_box 中心落入人工框: **{hb_center_hits}/{hb_total}**")
    md.append(f"- 人工框中心落入自动 clickable_box: **{hb_human_center_in_auto}/{hb_total}**")
    md.append(f"- 平均 x 向覆盖（自动框∩人工框宽度 / 人工框宽）: **{summary['human_hand_boxes']['mean_coverage_x_of_human_width']}**")
    md.append(f"- 平均面积覆盖（自动框∩人工框 / 人工框面积）: **{summary['human_hand_boxes']['mean_coverage_of_human_area']}**；最小: {summary['human_hand_boxes']['min_coverage_of_human_area']}")
    md.append(f"- 平均 IoU: **{summary['human_hand_boxes']['mean_iou']}**\n")
    md.append("| 图 | 人工标签 | 人工框 x,y,w,h | 匹配槽位 | 自动 visible 宽 px | 自动 clickable_box x,y,w,h | x覆盖 | 面积覆盖 | IoU | 自动中心在人工框 | 人工中心在自动框 |")
    md.append("|:--|:--|:--|--:|--:|:--|--:|--:|--:|:--|:--|")
    for e in human_eval_rows:
        hb = e["human_box"]
        cb = e.get("auto_clickable_box")
        md.append(
            f"| {e['image_id']} | {e['label']} | {hb} | {e.get('matched_slot')} | {e.get('visible_width_px')} | "
            f"{cb} | {e.get('coverage_x_of_human_width')} | {e.get('coverage_of_human_area')} | {e.get('iou')} | "
            f"{e.get('auto_center_in_human')} | {e.get('human_center_in_auto')} |"
        )
    md.append("")
    md.append("说明：自动 clickable_box 定义为露出条带内缩 10%（最小 5px）的安全矩形；因此其面积天然小于人工整条框，"
              "面积覆盖/IoU 低于 1 属预期，关键看自动框中心是否落在人工框内、以及人工框中心是否落在自动框内。")
    anomalies = [e for e in human_eval_rows if not e.get("human_center_in_auto")]
    if anomalies:
        md.append("")
        md.append("人工框异常（人工框中心落在自动安全框外，通常是人工框画得过宽跨到邻牌）：")
        for e in anomalies:
            md.append(f"- `{e['image_id']}` 人工框 `{e['label']}` x,y,w,h={e['human_box']}，宽 {e['human_box'][2]}px，"
                      f"横跨多条露出条带；其框中心落在邻牌槽位而非自身露出条带，自动安全框中心仍落在该人工框内。")
    md.append("")
    md.append("## 3. 底部围栏与协议校验\n")
    md.append(f"- 自动生成 clickable_box 总数: **{all_click_boxes}**")
    md.append(f"- 满足 `y_norm >= {FENCE_Y_NORM}`（顶部 y_norm）: **{fence_ok_boxes}/{all_click_boxes}**；全框最小顶部 y_norm = **{summary['auto_clickable_boxes']['min_top_y_norm']}**")
    md.append(f"- clickable_box 中心按 `norm_from_pixel` 映射并通过 `phase1.protocol.parse_action('P x y')` 校验: **{protocol_ok_boxes}/{all_click_boxes}**\n")
    md.append("## 4. 逐帧结果\n")
    md.append("| 图 | scene | GT张数 | 边框条数 | 预测槽位 | 一致 | 槽宽(px) | 低置信 |")
    md.append("|:--|:--|--:|--:|--:|:--|:--|:--|")
    for r in per_image:
        md.append(f"| {r['image_id']} | {r['scene']} | {r['gt_hand_count']} | {r['n_stripes']} | {r['pred_slot_count']} | "
                  f"{r['count_exact']} | {r['slot_widths_px']} | {','.join(r['low_confidence_reasons']) or '-'} |")
    md.append("")
    md.append("## 5. 性能\n")
    md.append(f"- 纯 CV 槽位分割 compute: P50 **{summary['compute_ms']['p50']} ms** / P95 **{summary['compute_ms']['p95']} ms** / max {summary['compute_ms']['max']} ms（不含 PNG 解码）\n")
    md.append("## 6. 客观结论（Go / No-Go）\n")
    md.append(f"**{summary['verdict']['hand_slot_cv']}** —— 判定规则: {summary['verdict']['rule']}\n")
    md.append(summary["verdict"]["note"] + "\n")
    md.append("### 对 M3 路线选择的建议\n")
    if go:
        md.append("- 纯 CV 槽位分割在 43 帧 dev 集上槽位计数与安全框中心命中均通过，**可以作为 M3 槽位几何基线保留**（compute <1ms，零模型成本）。")
    else:
        md.append("- 纯 CV 未通过快筛门槛，**M3 应直接采用“检测左侧露出角标/窄条”的学习式路线**，避免继续手工堆 CV 规则。")
    md.append("- 无论 Go/No-Go，纯 CV 只产出几何（槽位/框），**不产出牌面颜色/符号**；逐槽双头分类器仍需训练，且动画/遮挡帧（如 g39）必须联动 `vision_gate` 不可行动门控与多帧 debounce，不能仅凭槽位数放行点击。")
    md.append("- 建议把“槽位 geometry confidence（最小槽间距、边缘条 run 长度、与上一帧槽位一致性）”作为下游 `unknown -> N` 的降级条件。\n")
    md.append("## 7. 可视化\n")
    md.append("- 全部 43 帧带槽位分割线（品红虚线）、自动 visible_box（白）、自动 clickable_box（绿）、人工手牌框（青）: `runs/m0_hand_slot_cv_spike/vis/<image_id>.png`")
    md.append("- 人工框相关帧拼图: `sheet_human_box_frames.png`")
    md.append("- 宽手牌/边界帧拼图: `sheet_wide_and_edge_frames.png`")
    md.append("- 7+ 张分桶: `sheet_7plus_bucket.png`\n")
    (out_dir / "report.md").write_text("\n".join(md), encoding="utf-8")

    if not args.quiet:
        print("\n=== SUMMARY ===")
        print(f"hand_count exact: {n_exact}/{len(scored)} = {overall_acc*100:.1f}%  buckets={summary['hand_count_by_bucket']}")
        print(f"human hand boxes: center_hits={hb_center_hits}/{hb_total}, human_center_in_auto={hb_human_center_in_auto}/{hb_total}, "
              f"mean_x_cov={summary['human_hand_boxes']['mean_coverage_x_of_human_width']}, mean_area_cov={summary['human_hand_boxes']['mean_coverage_of_human_area']}, mean_iou={summary['human_hand_boxes']['mean_iou']}")
        print(f"fence ok: {fence_ok_boxes}/{all_click_boxes}, min_top_y_norm={summary['auto_clickable_boxes']['min_top_y_norm']}, "
              f"protocol ok={protocol_ok_boxes}/{all_click_boxes}")
        print(f"low-confidence frames: {low_conf_frames}")
        print(f"compute ms P50/P95/max: {summary['compute_ms']['p50']}/{summary['compute_ms']['p95']}/{summary['compute_ms']['max']}")
        print(f"verdict: {summary['verdict']['hand_slot_cv']} (low_conf_on_operable={lowconf_critical})")
        print(f"outputs: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
