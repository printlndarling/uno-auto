"""Task 4 zero-manual dataset builder for yolo11n hand_strip_yolo.

Dataset layout (YOLO single class ``card_strip``):
  runs/track_a_v2_train_20261218/yolo_dataset/
    images/{train,val}  labels/{train,val}  data.yaml

Sources (strictly zero manual boxes, train r01/r04/r05, val r03, never r02/gold):
  * Real aligned frames from frozen v1 hand manifests: hand ROI [430,575,980,385]
    crop + visible_box labels converted to ROI-relative YOLO boxes.
  * 15 hard real frames (widest hands / narrowest exposed strips) duplicated
    once with suffix ``_hard`` to supplement extreme narrow overlaps.
  * Synthetic heavy-overlap hands (1..15 cards, emphasis 7..15, exposed widths
    25..75 px) assembled from clean full-card hand tiles on real bottom table
    background strips.  Labels are exact left-exposed strip boxes by geometry;
    NO horizontal/vertical flip is used.
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance

from legacy.track_a import schema_v1 as S
from legacy.track_a.dataset_builder import CAPTURES_ROOT, ROOT, TRAIN_ROUNDS, VAL_ROUNDS, load_fused
from legacy.track_a_v2.top_data_v2 import extract_full_card_templates

ROI_X, ROI_Y, ROI_W, ROI_H = 430, 575, 980, 385
DEFAULT_OUT = ROOT / "runs/track_a_v2_train_20261218/yolo_dataset"


def box_to_yolo(box: list[float] | tuple[float, ...], img_w: int = ROI_W, img_h: int = ROI_H) -> str:
    x, y, w, h = (float(v) for v in box)
    cx = (x + w / 2.0) / img_w
    cy = (y + h / 2.0) / img_h
    return f"0 {cx:.6f} {cy:.6f} {w / img_w:.6f} {h / img_h:.6f}"


def yolo_to_box(line: str, img_w: int = ROI_W, img_h: int = ROI_H) -> tuple[float, float, float, float]:
    parts = line.strip().split()
    _cls = int(float(parts[0]))
    cx, cy, bw, bh = (float(v) for v in parts[1:5])
    w = bw * img_w
    h = bh * img_h
    return cx * img_w - w / 2.0, cy * img_h - h / 2.0, w, h


def _load_manifest(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _group_by_image(rows: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["image_path"], []).append(r)
    for k in groups:
        groups[k].sort(key=lambda r: (r.get("slot", 0), r["visible_box"][0]))
    return groups


def _clip_box_to_roi(box: list[int]) -> list[int] | None:
    x, y, w, h = (int(v) for v in box)
    x0 = max(0, x - ROI_X)
    y0 = max(0, y - ROI_Y)
    x1 = min(ROI_W, x + w - ROI_X)
    y1 = min(ROI_H, y + h - ROI_Y)
    if x1 - x0 < 8 or y1 - y0 < 20:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def _make_table_bg(strip: Image.Image, rng: random.Random) -> Image.Image:
    """Real card-free green table strip tiled vertically to the ROI canvas."""
    strip = strip.resize((ROI_W, 130), Image.Resampling.BICUBIC)
    strip = ImageEnhance.Brightness(strip).enhance(rng.uniform(0.92, 1.08))
    strip = ImageEnhance.Contrast(strip).enhance(rng.uniform(0.92, 1.08))
    bg = Image.new("RGB", (ROI_W, 390))
    for row in range(3):
        bg.paste(strip, (0, row * 130))
    return bg.crop((0, 0, ROI_W, ROI_H))


def make_synthetic_hand(
    tiles: list[dict], bg_strip: Image.Image, rng: random.Random
) -> tuple[Image.Image, list[list[int]], dict]:
    """Assemble one synthetic overlapping hand with exact exposed-strip labels."""
    canvas = _make_table_bg(bg_strip, rng)
    r = rng.random()
    if r < 0.10:
        n = rng.randint(1, 6)
    elif r < 0.25:
        n = rng.randint(7, 9)
    else:
        n = rng.randint(10, 15)
    h_base = rng.randint(190, 220)
    h_last = h_base + rng.randint(0, 10)
    w_last = rng.randint(196, 218)
    if n >= 10:
        exp_lo, exp_hi = 25, 62
    elif n >= 7:
        exp_lo, exp_hi = 32, 75
    else:
        exp_lo, exp_hi = 55, 85
    exps = [rng.randint(exp_lo, exp_hi) for _ in range(n - 1)]
    # Fit inside ROI width with margins.
    while sum(exps) + w_last > ROI_W - 20:
        i = rng.randrange(len(exps))
        exps[i] = max(25, exps[i] - rng.randint(2, 8))
        if all(e <= 25 for e in exps):
            break
    total = sum(exps) + w_last
    margin = max(4, (ROI_W - total) // 2 + rng.randint(-30, 30))
    margin = min(margin, max(4, ROI_W - total - 4))
    bottom = ROI_H - rng.randint(0, 14)
    xs = []
    cur = margin
    for e in exps:
        xs.append(cur)
        cur += e
    xs.append(cur)
    boxes: list[list[int]] = []
    for i in range(n):
        is_last = i == n - 1
        w_full = w_last if is_last else rng.randint(196, 218)
        h = h_last if is_last else h_base
        y = bottom - h
        t = tiles[rng.randrange(len(tiles))]["_image"].convert("RGB")
        t = t.resize((w_full, h), Image.Resampling.BICUBIC)
        t = ImageEnhance.Brightness(t).enhance(rng.uniform(0.90, 1.10))
        t = ImageEnhance.Contrast(t).enhance(rng.uniform(0.93, 1.07))
        canvas.paste(t, (xs[i], y))
        if is_last:
            bx = xs[i]
            bw = min(w_full, ROI_W - bx)
            if ROI_W - bx < 40:
                continue
            boxes.append([int(bx), int(max(0, y)), int(bw), int(min(ROI_H, bottom) - max(0, y))])
        else:
            boxes.append([int(xs[i]), int(max(0, y)), int(exps[i]), int(min(ROI_H, bottom) - max(0, y))])
    meta = {"n_cards": n, "exposed_widths": exps, "last_width": w_last, "height": h_base}
    return canvas, boxes, meta


def build_yolo_dataset(
    out_dir: str | Path = DEFAULT_OUT,
    *,
    n_synth_train: int = 800,
    seed: int = 20261219,
) -> dict:
    out_dir = Path(out_dir)
    manifest_root = ROOT / "runs/track_a_v1_train_20261218/dataset"
    hand_train = _load_manifest(manifest_root / "hand_train.jsonl")
    hand_val = _load_manifest(manifest_root / "hand_val.jsonl")
    train_groups = _group_by_image(hand_train)
    val_groups = _group_by_image(hand_val)

    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    # Clean stale generated files.
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        for p in (out_dir / sub).glob("*"):
            if p.is_file():
                p.unlink()

    def _write_real(groups: dict[str, list[dict]], split: str, suffix_map: dict[str, str] | None = None) -> tuple[int, int]:
        n_img = 0
        n_box = 0
        for image_path, rows in sorted(groups.items()):
            src = CAPTURES_ROOT / image_path
            if not src.exists():
                continue
            with Image.open(src) as im0:
                im = im0.convert("RGB")
            if im.size != (S.CANVAS_W, S.CANVAS_H):
                continue
            roi = im.crop((ROI_X, ROI_Y, ROI_X + ROI_W, ROI_Y + ROI_H))
            lines = []
            for r in rows:
                b = _clip_box_to_roi(r["visible_box"])
                if b is None:
                    continue
                lines.append(box_to_yolo(b))
            if not lines:
                continue
            stem = Path(image_path).stem
            if suffix_map and image_path in suffix_map:
                stem = stem + suffix_map[image_path]
            roi.save(out_dir / f"images/{split}/{stem}.png", compress_level=3)
            (out_dir / f"labels/{split}/{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            n_img += 1
            n_box += len(lines)
        return n_img, n_box

    real_train_imgs, real_train_boxes = _write_real(train_groups, "train")
    # 15 hard real train frames: most cards & narrowest min exposed width.
    hard_candidates = []
    for image_path, rows in train_groups.items():
        widths = [int(r["visible_box"][2]) for r in rows]
        hard_candidates.append((len(rows), -min(widths) if widths else 0, image_path))
    hard_candidates.sort(reverse=True)
    hard_paths = [p for _n, _w, p in hard_candidates[:15]]
    hard_groups = {p: train_groups[p] for p in hard_paths if p in train_groups}
    hard_imgs, hard_boxes = _write_real(hard_groups, "train", suffix_map={p: "_hard" for p in hard_groups})

    val_imgs, val_boxes = _write_real(val_groups, "val")

    # Synthetic generation.
    rng = random.Random(seed)
    templates, _skip = extract_full_card_templates(hand_train, CAPTURES_ROOT)
    if not templates:
        raise RuntimeError("no full-card templates")
    # Real table background strips: top 130px of train hand ROI (always above
    # cards; keep only frames whose strip has no UI/card clutter).
    cand: list[tuple[float, Image.Image]] = []
    frame_keys = sorted(train_groups.keys())
    for k in frame_keys:
        p = CAPTURES_ROOT / k
        if not p.exists():
            continue
        with Image.open(p) as im0:
            im = im0.convert("RGB")
        strip = im.crop((ROI_X, ROI_Y, ROI_X + 880, ROI_Y + 130))
        arr = np.asarray(strip, dtype=np.float32) / 255.0
        mn = arr.min(axis=-1)
        white = float((mn > 0.82).mean())
        if white >= 0.006:
            continue
        r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
        green_frac = float(((g > r + 0.02) & (g > b + 0.08) & (g > 0.30)).mean())
        cand.append((green_frac, strip))
    cand.sort(key=lambda t: -t[0])
    strips = [s for _g, s in cand[:45]]
    if not strips:
        raise RuntimeError("no clean background strips")

    synth_meta = []
    for i in range(n_synth_train):
        img, boxes, meta = make_synthetic_hand(templates, strips[rng.randrange(len(strips))], rng)
        assert boxes, "synthetic sample must contain at least one card_strip box"
        for bx, by, bw, bh in boxes:
            assert 0 <= bx < ROI_W and 0 <= by < ROI_H and bw > 0 and bh > 0
            assert bx + bw <= ROI_W + 1 and by + bh <= ROI_H + 1
        stem = f"synth_{i:05d}"
        img.save(out_dir / f"images/train/{stem}.png", compress_level=3)
        (out_dir / f"labels/train/{stem}.txt").write_text(
            "\n".join(box_to_yolo(b) for b in boxes) + "\n", encoding="utf-8"
        )
        if i < 50:
            synth_meta.append(meta)

    synth_counts = Counter()
    for p in (out_dir / "labels/train").glob("synth_*.txt"):
        n = len(p.read_text(encoding="utf-8").splitlines())
        synth_counts[n] += 1
    data_yaml = (
        f"path: {out_dir}\n"
        "train: images/train\n"
        "val: images/val\n"
        "names:\n"
        "  0: card_strip\n"
        "nc: 1\n"
    )
    (out_dir / "data.yaml").write_text(data_yaml, encoding="utf-8")

    def _box_width_stats(split: str) -> dict:
        widths = []
        heights = []
        per_img = []
        for lp in sorted((out_dir / f"labels/{split}").glob("*.txt")):
            lines = [l for l in lp.read_text(encoding="utf-8").splitlines() if l.strip()]
            per_img.append(len(lines))
            for l in lines:
                _x, _y, w, h = yolo_to_box(l)
                widths.append(w)
                heights.append(h)
        return {
            "n_boxes": len(widths),
            "per_image_hist": dict(sorted(Counter(per_img).items())),
            "width_min_px": round(float(min(widths)), 2) if widths else None,
            "width_p05_px": round(float(np.percentile(widths, 5)), 2) if widths else None,
            "width_p50_px": round(float(np.percentile(widths, 50)), 2) if widths else None,
            "width_max_px": round(float(max(widths)), 2) if widths else None,
            "height_p50_px": round(float(np.percentile(heights, 50)), 2) if heights else None,
        }

    summary = {
        "roi": [ROI_X, ROI_Y, ROI_W, ROI_H],
        "class_names": ["card_strip"],
        "train": {
            "real_images": real_train_imgs,
            "real_boxes": real_train_boxes,
            "hard_real_images": hard_imgs,
            "hard_real_boxes": hard_boxes,
            "hard_real_stems": [Path(p).stem + "_hard" for p in sorted(hard_groups)],
            "synthetic_images": n_synth_train,
            "stats": _box_width_stats("train"),
        },
        "synthetic_boxes_per_image_counts": dict(sorted(synth_counts.items())),
        "synthetic_preview_meta": synth_meta,
        "val": {
            "real_images": val_imgs,
            "real_boxes": val_boxes,
            "stats": _box_width_stats("val"),
        },
        "template_policy": {
            "n_templates": len(templates),
            "min_visible_width_px": 140,
            "narrow_strips_as_full_tiles": 0,
        },
        "flip_policy": "no horizontal/vertical flip anywhere",
        "leakage_guards": {"r02_used": False, "gold43_used": False},
    }
    (out_dir / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    return summary


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--n-synth-train", type=int, default=800)
    ap.add_argument("--seed", type=int, default=20261219)
    args = ap.parse_args()
    summary = build_yolo_dataset(args.out_dir, n_synth_train=args.n_synth_train, seed=args.seed)
    print(json.dumps({k: summary[k] for k in ("train", "val", "synthetic_boxes_per_image_counts", "template_policy")}, ensure_ascii=False, indent=2)[:4000])


if __name__ == "__main__":
    main()
