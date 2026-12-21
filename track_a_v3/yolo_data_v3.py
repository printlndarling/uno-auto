"""Track A v3 zero-manual YOLO dataset: 2 classes (card_strip + top_card).

ROI covers both top card and hand strip: (430, 270, 980, 690), same resize
scale (0.9796) as v2's hand ROI -> hand strip pixel density is unchanged.

Sources (strictly train r01/r04/r05; val r03; never r02/Gold-43):
  * real hand boxes from frozen v1 hand manifests converted to ROI-relative;
  * real top_card boxes from r01/r04/r05 definite top rows via programmatic
    colour/wild mask segmentation (fallback centered box if occluded);
  * synthetic pasted top cards (real templates + procedural faces) with exact
    rotated card boxes, and synthetic heavy-overlap hands; NO flips anywhere.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

from track_a import schema_v1 as S
from track_a.dataset_builder import CAPTURES_ROOT, ROOT, TRAIN_ROUNDS, VAL_ROUNDS
from track_a_v2.top_data_v2 import extract_full_card_templates
from track_a_v2.yolo_data_v2 import _group_by_image, _make_table_bg, make_synthetic_hand
from track_a_v3.top_data_v3 import (
    PROCEDURAL_SYMBOLS,
    STANDARD_COLORS,
    extract_glyph_assets,
    render_procedural_card,
)

ROI_X, ROI_Y, ROI_W, ROI_H = 430, 270, 980, 690
HAND_ROI_Y_V2 = 575
HAND_H_V2 = 385
DEFAULT_OUT = ROOT / "runs/track_a_v3_train_20261218/yolo_dataset"
FALLBACK_TOP_BOX_ABS = [730, 310, 320, 320]
SEARCH_REGION = (560, 250, 1260, 720)


def box_to_yolo(box, img_w: int = ROI_W, img_h: int = ROI_H, cls: int = 0) -> str:
    x, y, w, h = (float(v) for v in box)
    cx = (x + w / 2.0) / img_w
    cy = (y + h / 2.0) / img_h
    return f"{int(cls)} {cx:.6f} {cy:.6f} {w / img_w:.6f} {h / img_h:.6f}"


def yolo_to_box(line: str, img_w: int = ROI_W, img_h: int = ROI_H):
    parts = line.strip().split()
    cls = int(float(parts[0]))
    cx, cy, bw, bh = (float(v) for v in parts[1:5])
    w, h = bw * img_w, bh * img_h
    return cls, cx * img_w - w / 2.0, cy * img_h - h / 2.0, w, h


def _load_manifest(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _clip_abs_box_to_roi(box) -> list[int] | None:
    x, y, w, h = (int(round(v)) for v in box)
    x0, y0 = max(0, x - ROI_X), max(0, y - ROI_Y)
    x1, y1 = min(ROI_W, x + w - ROI_X), min(ROI_H, y + h - ROI_Y)
    if x1 - x0 < 8 or y1 - y0 < 20:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def segment_top_card_box(rgb: np.ndarray, color: str, symbol: str):
    """Programmatic colour/wild mask top-card box in full-frame abs coords."""
    x0, y0, x1, y1 = SEARCH_REGION
    roi = rgb[y0:min(y1, rgb.shape[0]), x0:min(x1, rgb.shape[1])]
    if roi.size == 0:
        return None
    hsv = cv2.cvtColor(roi, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0].astype(np.int16), hsv[..., 1], hsv[..., 2]
    if symbol in ("wild", "wild4"):
        white = ((v > 185) & (s < 55)).astype(np.uint8)
        black = ((v < 90) & (s < 150)).astype(np.uint8)
        mask = np.maximum(white, black)
    else:
        target = {"R": 178, "Y": 26, "G": 64, "B": 103}.get(color)
        if target is None:
            return None
        dh = np.abs(h - target)
        dh = np.minimum(dh, 180 - dh)
        mask = ((dh <= 12) & (s > 90) & (v > 50)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
    n, _lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    rh, rw = roi.shape[:2]
    best = None
    for k in range(1, n):
        x, y, w, hh, area = (int(val) for val in stats[k])
        if area < 2500:
            continue
        if w < 40 or hh < 50 or w > 480 or hh > 480:
            continue
        aspect = w / max(1, hh)
        if aspect < 0.30 or aspect > 2.2:
            continue
        cx, cy = cent[k]
        dist = math.hypot((cx - rw / 2.0) / rw, (cy - rh / 2.0) / rh)
        score = area / (1.0 + 0.5 * dist)
        if best is None or score > best[0]:
            best = (score, x, y, w, hh)
    if best is None:
        return None
    _sc, x, y, w, hh = best
    exp = 0.14
    ex, ey = int(round(w * exp)), int(round(hh * exp))
    ax0, ay0 = max(0, x - ex), max(0, y - ey)
    ax1, ay1 = min(rw, x + w + ex), min(rh, y + hh + ey)
    return [ax0 + x0, ay0 + y0, ax1 - ax0, ay1 - ay0]


def _paste_rotated_card(base: Image.Image, tile: Image.Image, rng: random.Random, cx: int, cy: int, target_w: int):
    """Paste rotated card with rounded alpha; return clipped ROI-relative box."""
    aspect = tile.width / max(1, tile.height)
    target_h = max(70, int(round(target_w / max(0.75, min(1.35, aspect)))))
    im = tile.convert("RGB").resize((target_w, target_h), Image.Resampling.BICUBIC)
    im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.78, 1.22))
    im = ImageEnhance.Contrast(im).enhance(rng.uniform(0.82, 1.22))
    rgba = im.convert("RGBA")
    alpha = Image.new("L", rgba.size, 0)
    rad = max(4, int(min(rgba.width, rgba.height) * 0.09))
    ImageDraw.Draw(alpha).rounded_rectangle([0, 0, rgba.width - 1, rgba.height - 1], radius=rad, fill=255)
    rgba.putalpha(alpha)
    angle = rng.uniform(0.0, 360.0)  # full rotation, never flip
    rot = rgba.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    bbox = rot.getchannel("A").getbbox() or (0, 0, rot.width, rot.height)
    px = int(cx - rot.width // 2)
    py = int(cy - rot.height // 2)
    base.paste(rot, (px, py), rot)
    bx0, by0, bx1, by1 = bbox
    ax0, ay0 = max(0, px + bx0), max(0, py + by0)
    ax1, ay1 = min(ROI_W, px + bx1), min(ROI_H, py + by1)
    if ax1 - ax0 < 24 or ay1 - ay0 < 30:
        return None
    return [int(ax0), int(ay0), int(ax1 - ax0), int(ay1 - ay0)]


def _table_bg(strips: list[Image.Image], rng: random.Random) -> Image.Image:
    strip = strips[rng.randrange(len(strips))]
    strip = strip.resize((ROI_W, 130), Image.Resampling.BICUBIC)
    strip = ImageEnhance.Brightness(strip).enhance(rng.uniform(0.92, 1.08))
    strip = ImageEnhance.Contrast(strip).enhance(rng.uniform(0.92, 1.08))
    bg = Image.new("RGB", (ROI_W, 690))
    for row in range(6):
        bg.paste(strip, (0, row * 130))
    return bg.crop((0, 0, ROI_W, ROI_H))


def _v3_tiles(hand_rows: list[dict], seed: int) -> list[dict]:
    real_templates, _skip = extract_full_card_templates(hand_rows, CAPTURES_ROOT)
    tiles = [{**t, "kind": "real_template"} for t in real_templates]
    glyphs, _gm = extract_glyph_assets(hand_rows, CAPTURES_ROOT)
    rng = random.Random(seed + 17)
    for sym in PROCEDURAL_SYMBOLS:
        cols = ["WILD"] if sym in ("wild", "wild4") else list(STANDARD_COLORS)
        for col in cols:
            img = render_procedural_card(sym, col, glyphs, rng)
            tiles.append({"_image": img, "color": col, "symbol": sym, "kind": "procedural_face", "image_id": f"proc_{sym}_{col}"})
    return tiles


def _clean_table_strips(hand_groups: dict[str, list[dict]]) -> list[Image.Image]:
    cand: list[tuple[float, Image.Image]] = []
    for k in sorted(hand_groups.keys()):
        p = CAPTURES_ROOT / k
        if not p.exists():
            continue
        with Image.open(p) as im0:
            im = im0.convert("RGB")
        strip = im.crop((ROI_X, HAND_ROI_Y_V2, ROI_X + 880, HAND_ROI_Y_V2 + 130))
        arr = np.asarray(strip, dtype=np.float32) / 255.0
        white = float((arr.min(axis=-1) > 0.82).mean())
        if white >= 0.006:
            continue
        r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
        green = float(((g > r + 0.02) & (g > b + 0.08) & (g > 0.30)).mean())
        cand.append((green, strip))
    cand.sort(key=lambda t: -t[0])
    strips = [s for _g, s in cand[:50]]
    if not strips:
        raise RuntimeError("no clean background strips")
    return strips


def build_yolo_v3_dataset(
    out_dir: str | Path = DEFAULT_OUT,
    *,
    n_synth: int = 850,
    seed: int = 20261220,
) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_root = ROOT / "runs/track_a_v1_train_20261218/dataset"
    hand_train = _load_manifest(manifest_root / "hand_train.jsonl")
    hand_val = _load_manifest(manifest_root / "hand_val.jsonl")
    top_root = ROOT / "runs/track_a_v3_train_20261218/top_v3/dataset"
    top_train = _load_manifest(top_root / "top_train_real.jsonl")
    top_val = _load_manifest(top_root / "top_val_real.jsonl")
    train_groups = _group_by_image(hand_train)
    val_groups = _group_by_image(hand_val)
    train_top_by_path = {r["image_path"]: r for r in top_train}
    val_top_by_path = {r["image_path"]: r for r in top_val}

    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
        for p in (out_dir / sub).glob("*"):
            if p.is_file():
                p.unlink()

    top_box_stats = {"train_real_segment_ok": 0, "train_real_fallback": 0, "val_real_segment_ok": 0, "val_real_fallback": 0}
    top_box_examples: list[dict] = []

    def _write_real(groups: dict[str, list[dict]], top_map: dict[str, dict], split: str, suffix_map: dict[str, str] | None = None):
        n_img = n_hand = n_top = 0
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
            hand_boxes = []
            for r in rows:
                b = _clip_abs_box_to_roi(r["visible_box"])
                if b is None:
                    continue
                lines.append(box_to_yolo(b, cls=0))
                hand_boxes.append(b)
            if not lines:
                continue
            top_row = top_map.get(image_path)
            top_box = None
            if top_row is not None and top_row.get("symbol") != "UNKNOWN" and top_row.get("color") != "UNKNOWN":
                rgb = np.asarray(im)
                tb = segment_top_card_box(rgb, str(top_row["color"]), str(top_row["symbol"]))
                if tb is not None:
                    top_box_stats[f"{split}_real_segment_ok"] += 1
                else:
                    tb = list(FALLBACK_TOP_BOX_ABS)
                    top_box_stats[f"{split}_real_fallback"] += 1
                cb = _clip_abs_box_to_roi(tb)
                if cb is not None:
                    top_box = cb
                    lines.append(box_to_yolo(cb, cls=1))
                    n_top += 1
                    if len(top_box_examples) < 12:
                        top_box_examples.append({"image_path": image_path, "split": split, "label": f"{top_row['color']}/{top_row['symbol']}", "box_abs": list(tb), "box_roi": cb})
            stem = Path(image_path).stem
            if suffix_map and image_path in suffix_map:
                stem = stem + suffix_map[image_path]
            roi.save(out_dir / f"images/{split}/{stem}.png", compress_level=3)
            (out_dir / f"labels/{split}/{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            n_img += 1
            n_hand += len(hand_boxes)
        return n_img, n_hand, n_top

    real_train_imgs, real_train_hand, real_train_top = _write_real(train_groups, train_top_by_path, "train")
    hard_candidates = []
    for image_path, rows in train_groups.items():
        widths = [int(r["visible_box"][2]) for r in rows]
        hard_candidates.append((len(rows), -min(widths) if widths else 0, image_path))
    hard_candidates.sort(reverse=True)
    hard_paths = [p for _n, _w, p in hard_candidates[:15]]
    hard_groups = {p: train_groups[p] for p in hard_paths if p in train_groups}
    hard_imgs, hard_hand, hard_top = _write_real(hard_groups, train_top_by_path, "train", suffix_map={p: "_hard" for p in hard_groups})
    val_imgs, val_hand, val_top = _write_real(val_groups, val_top_by_path, "val")

    # Synthetics for top_card + hand_strip joint detection.
    rng = random.Random(seed)
    tiles = _v3_tiles(hand_train, seed)
    if not tiles:
        raise RuntimeError("no v3 tiles")
    strips = _clean_table_strips(train_groups)

    synth_counts = Counter()
    for i in range(n_synth):
        canvas = _table_bg(strips, rng)
        boxes: list[tuple[int, list[int]]] = []
        with_hands = i % 7 != 0  # ~86% include synthetic hand
        with_top = i % 8 != 1   # ~87% include synthetic top card
        if with_hands:
            hand_img, hboxes, _meta = make_synthetic_hand(tiles, strips[rng.randrange(len(strips))], rng)
            yoff = ROI_H - HAND_H_V2
            canvas.paste(hand_img, (0, yoff))
            for bx, by, bw, bh in hboxes:
                bx2, by2 = int(bx), int(by + yoff)
                bw2, bh2 = int(min(bw, ROI_W - bx2)), int(min(bh, ROI_H - by2))
                if bw2 >= 8 and bh2 >= 20 and bx2 >= 0 and by2 >= 0:
                    boxes.append((0, [bx2, by2, bw2, bh2]))
        if with_top:
            t = tiles[rng.randrange(len(tiles))]
            target_w = rng.randint(110, 185)
            cx = ROI_W // 2 + rng.randint(-95, 95)
            cy = 190 + rng.randint(-65, 65)
            tb = _paste_rotated_card(canvas, t["_image"], rng, cx, cy, target_w)
            if tb is not None:
                boxes.append((1, tb))
            else:
                # retry once at centre without jitter
                tb = _paste_rotated_card(canvas, t["_image"], rng, ROI_W // 2, 190, target_w)
                if tb is not None:
                    boxes.append((1, tb))
        if not boxes:
            continue
        lines = [box_to_yolo(b, cls=c) for c, b in boxes]
        stem = f"synth_{i:05d}"
        canvas.save(out_dir / f"images/train/{stem}.png", compress_level=3)
        (out_dir / f"labels/train/{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        synth_counts[(sum(1 for c, _ in boxes if c == 0), sum(1 for c, _ in boxes if c == 1))] += 1

    data_yaml = (
        f"path: {out_dir}\n"
        "train: images/train\n"
        "val: images/val\n"
        "names:\n"
        "  0: card_strip\n"
        "  1: top_card\n"
        "nc: 2\n"
    )
    (out_dir / "data.yaml").write_text(data_yaml, encoding="utf-8")

    def _stats(split: str) -> dict:
        per_class = Counter()
        w_by_cls = {0: [], 1: []}
        h_by_cls = {0: [], 1: []}
        per_img = []
        for lp in sorted((out_dir / f"labels/{split}").glob("*.txt")):
            lines = [l for l in lp.read_text(encoding="utf-8").splitlines() if l.strip()]
            per_img.append(len(lines))
            for l in lines:
                c, _x, _y, w, h = yolo_to_box(l)
                per_class[c] += 1
                w_by_cls[c].append(w)
                h_by_cls[c].append(h)
        out = {"n_images": len(per_img), "n_boxes_per_class": {str(k): int(v) for k, v in sorted(per_class.items())}, "boxes_per_image_hist": dict(sorted(Counter(per_img).items()))}
        for c in (0, 1):
            ws, hs = w_by_cls[c], h_by_cls[c]
            out[f"class{c}_width_px"] = {"p50": round(float(np.percentile(ws, 50)), 1), "min": round(float(min(ws)), 1), "max": round(float(max(ws)), 1)} if ws else None
            out[f"class{c}_height_px"] = {"p50": round(float(np.percentile(hs, 50)), 1), "min": round(float(min(hs)), 1), "max": round(float(max(hs)), 1)} if hs else None
        return out

    summary = {
        "roi": [ROI_X, ROI_Y, ROI_W, ROI_H],
        "hand_roi_v2": [430, 575, 980, 385],
        "same_resize_scale_as_v2": True,
        "class_names": ["card_strip", "top_card"],
        "train": {
            "real_images": real_train_imgs,
            "real_hand_boxes": real_train_hand,
            "real_top_boxes": real_train_top,
            "hard_real_images": hard_imgs,
            "hard_hand_boxes": hard_hand,
            "hard_top_boxes": hard_top,
            "synthetic_images": int(sum(synth_counts.values())),
            "stats": _stats("train"),
        },
        "val": {"real_images": val_imgs, "real_hand_boxes": val_hand, "real_top_boxes": val_top, "stats": _stats("val")},
        "top_box_segmentation": top_box_stats,
        "top_box_examples": top_box_examples,
        "synthetic_counts": {f"hand{h}_top{t}": int(v) for (h, t), v in sorted(synth_counts.items())},
        "tile_policy": {"n_tiles": len(tiles), "procedural_symbols": list(PROCEDURAL_SYMBOLS), "tiles_kind_counts": dict(sorted(Counter(t["kind"] for t in tiles).items()))},
        "flip_policy": "no horizontal/vertical flip anywhere; 0..360 rotation",
        "leakage_guards": {"r02_used": False, "gold43_used": False, "train_rounds": list(TRAIN_ROUNDS), "val_rounds": list(VAL_ROUNDS)},
    }
    (out_dir / "dataset_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--n-synth", type=int, default=850)
    ap.add_argument("--seed", type=int, default=20261220)
    args = ap.parse_args()
    s = build_yolo_v3_dataset(args.out_dir, n_synth=args.n_synth, seed=args.seed)
    print(json.dumps({k: s[k] for k in ("train", "val", "top_box_segmentation", "synthetic_counts", "tile_policy")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
