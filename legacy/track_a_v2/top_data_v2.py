"""Task 3 data builder: top_card_v2 (clean full-card templates + real tops).

Key changes vs Track A v1 synthetic top data:
  * Source card faces are ONLY fully-exposed rightmost hand cards (visible_box
    width >= 140 px) from r01/r04/r05, plus high-confidence real top cards.
    Partial narrow hand strips are strictly forbidden as full-card templates.
  * Synthetic top cards are composited onto real table/discard backgrounds at
    the tighter v2 crop (320x320) with uniform 0-360 deg rotation, slight
    perspective, brightness/contrast jitter and soft edge occlusion.
    NO horizontal/vertical flip is ever applied (preserves 6/9 underline).
  * Hue-transfer colour augmentation is label-consistent: a clean tile may be
    recoloured to any standard card colour by shifting only saturated pixels'
    hue; the label colour is updated to match.
  * Real train top rows additionally include clear CHECK_6_9 rows whose
    colour matches vision_gate effective colour (only 6/9 real positives).
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from legacy.track_a import schema_v1 as S
from legacy.track_a.dataset_builder import (
    BG_BOXES,
    CAPTURES_ROOT,
    FUSED_DRAFT,
    HOLDOUT_ROUNDS,
    ROOT,
    TRAIN_ROUNDS,
    VAL_ROUNDS,
    _capture_image_path,
    _clamp_box,
    _top_consistency,
    load_fused,
    split_for_round,
)
from legacy.track_a_v2.features import TOP_V2_CROP_BOX

CANVAS = int(TOP_V2_CROP_BOX[2])  # 320
FULL_TILE_MIN_WIDTH = 140
COLOR_HUES = {"R": 0, "Y": 43, "G": 85, "B": 171}
STANDARD_COLORS = ("R", "Y", "G", "B")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def extract_full_card_templates(
    hand_train_rows: list[dict], captures_root: Path = CAPTURES_ROOT
) -> list[dict]:
    """Clean full-card faces from rightmost fully-exposed hand cards.

    Only r01/r04/r05 train rows with visible_box width >= 140 px and a definite
    schema-valid label are kept.  Narrow partial strips are never admitted.
    """
    out: list[dict] = []
    skipped = Counter()
    for r in hand_train_rows:
        vb = r.get("visible_box") or []
        if len(vb) != 4:
            skipped["bad_box"] += 1
            continue
        x, y, w, h = (int(v) for v in vb)
        if w < FULL_TILE_MIN_WIDTH:
            skipped["narrow_partial_strip"] += 1
            continue
        color, symbol = str(r.get("color")), str(r.get("symbol"))
        if color == "UNKNOWN" or symbol == "UNKNOWN":
            skipped["unknown_label"] += 1
            continue
        if not S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=False):
            skipped["invalid_combo"] += 1
            continue
        if r.get("round_id") not in TRAIN_ROUNDS:
            skipped["non_train_round"] += 1
            continue
        path = captures_root / str(r["image_path"])
        if not path.exists():
            skipped["missing_image"] += 1
            continue
        with Image.open(path) as im0:
            im = im0.convert("RGB")
        box = _clamp_box((x, y, w, h), im.width, im.height)
        if box is None or box[2] < FULL_TILE_MIN_WIDTH:
            skipped["clamped_too_small"] += 1
            continue
        cx, cy, cw, ch = box
        tile = im.crop((cx, cy, cx + cw, cy + ch))
        out.append(
            {
                "_image": tile,
                "color": color,
                "symbol": symbol,
                "image_id": r["image_id"],
                "round_id": r["round_id"],
                "slot": r.get("slot"),
                "visible_box": list(box),
                "tile_width": cw,
                "tile_height": ch,
            }
        )
    return out, dict(skipped)


def extract_top_real_rows_v2(
    recs: list[dict], captures_root: Path = CAPTURES_ROOT
) -> tuple[list[dict], dict]:
    """Real top-card rows at the v2 tighter crop box.

    Keeps v1's validation-selection logic (r03, no CHECK_6_9) for apples-to-
    apples val, and adds clear CHECK_6_9 train positives (r01/r04/r05 only)
    whose colour matches vision_gate effective colour.
    """
    out: list[dict] = []
    skipped = Counter()
    extra_69 = 0
    for rec in recs:
        round_id = str(rec.get("round_id"))
        split = split_for_round(round_id)
        if split not in ("train", "val"):
            skipped["round_not_train_val_or_holdout"] += 1
            continue
        notes = str(rec.get("notes") or "")
        is_check69 = "[CHECK_6_9]" in notes
        tc = rec.get("top_card") or {}
        color = str(tc.get("color", "UNKNOWN"))
        symbol = str(tc.get("symbol", "UNKNOWN"))
        scene = str(
            (rec.get("ui_state") or {}).get("scene")
            or rec.get("draft_meta", {}).get("fusion", {}).get("fused_scene")
            or ""
        )
        definite = color != "UNKNOWN" and symbol != "UNKNOWN"
        if is_check69:
            # Only admit clear real 6/9 train positives with gate-consistent colour.
            if split != "train":
                skipped["check_6_9_val_removed"] += 1
                continue
            if not definite:
                skipped["check_6_9_not_definite"] += 1
                continue
            ok, why = _top_consistency(rec, color, symbol)
            if not ok:
                skipped[f"check_6_9_inconsistent:{why}"] += 1
                continue
            if color not in S.COLOR_VALUES or symbol not in S.SYMBOL_VALUES:
                skipped["top_enum_invalid"] += 1
                continue
            label_source = "real_top_check69_consistent"
            extra_69 += 1
        elif scene == "round_end":
            color, symbol = "UNKNOWN", "UNKNOWN"
            label_source = "real_top_negative_round_end"
        elif not definite:
            if scene == "animation":
                color, symbol = "UNKNOWN", "UNKNOWN"
                label_source = "real_top_negative_animation_occluded"
            else:
                skipped["top_not_definite_non_animation"] += 1
                continue
        else:
            ok, why = _top_consistency(rec, color, symbol)
            if not ok:
                skipped[f"top_inconsistent:{why}"] += 1
                continue
            if color not in S.COLOR_VALUES or symbol not in S.SYMBOL_VALUES:
                skipped["top_enum_invalid"] += 1
                continue
            label_source = "real_top_consistent"

        img_path = _capture_image_path(rec, captures_root)
        if not img_path.exists():
            skipped["missing_image"] += 1
            continue
        with Image.open(img_path) as im0:
            im = im0.convert("RGB")
            if im.size != (S.CANVAS_W, S.CANVAS_H):
                skipped["unexpected_size"] += 1
                continue
            box = _clamp_box(TOP_V2_CROP_BOX, im.width, im.height)
            if box is None:
                skipped["top_crop_box_invalid"] += 1
                continue
            x, y, w, h = box
            crop = im.crop((x, y, x + w, y + h))
        gate_col = rec.get("draft_meta", {}).get("fusion", {}).get("vision_gate_effective_color")
        out.append(
            {
                "_crop_image": crop,
                "split": split,
                "source": label_source,
                "color": color,
                "symbol": symbol,
                "round_id": round_id,
                "image_id": rec["image_id"],
                "image_path": rec["image_path"],
                "scene": scene,
                "source_box": list(box),
                "gate_effective_color": gate_col,
                "teacher_top_card": tc,
            }
        )
    return out, {"skipped": dict(skipped), "extra_check69_train_added": extra_69}


def load_real_background_pool(
    recs: list[dict],
    rounds: tuple[str, ...],
    captures_root: Path = CAPTURES_ROOT,
    *,
    max_frames: int = 40,
    seed: int = 0,
) -> list[Image.Image]:
    """Real table background patches from safe regions (no white cards)."""
    rng = random.Random(seed)
    frames = [r for r in recs if r.get("round_id") in rounds]
    rng.shuffle(frames)
    pool: list[Image.Image] = []
    seen: set[str] = set()
    for rec in frames:
        if len(pool) >= max_frames:
            break
        if rec["image_id"] in seen:
            continue
        seen.add(rec["image_id"])
        path = _capture_image_path(rec, captures_root)
        if not path.exists():
            continue
        try:
            with Image.open(path) as im0:
                im = im0.convert("RGB")
        except Exception:
            continue
        for bx, by, bw, bh in BG_BOXES:
            for _ in range(3):
                box = _clamp_box(
                    (bx + rng.randint(-30, 30), by + rng.randint(-20, 20), bw, bh),
                    im.width,
                    im.height,
                )
                if box is None:
                    continue
                x, y, w, h = box
                cand = im.crop((x, y, x + w, y + h))
                arr = np.asarray(cand, dtype=np.uint8)
                white_frac = float(
                    ((arr[..., 0] > 200) & (arr[..., 1] > 200) & (arr[..., 2] > 200)).mean()
                )
                if white_frac > 0.012:
                    continue
                pool.append(cand.resize((CANVAS, CANVAS), Image.Resampling.BICUBIC))
                break
            if len(pool) >= max_frames:
                break
    return pool


def recolor_tile_hue(
    tile: Image.Image, target_color: str, rng: random.Random
) -> Image.Image:
    """Label-consistent hue transfer: shift saturated card bg to target colour.

    White glyphs / black outlines / low-saturation highlights are untouched.
    """
    if target_color not in COLOR_HUES:
        return tile
    hsv = np.asarray(tile.convert("HSV")).copy()
    h = hsv[..., 0].astype(np.int16)
    s = hsv[..., 1]
    sat_mask = s > 55
    if int(sat_mask.sum()) < 80:
        return tile
    hist = np.bincount(h[sat_mask].ravel(), minlength=256)
    dom = int(hist.argmax())
    delta = int(COLOR_HUES[target_color]) - dom
    h[sat_mask] = (h[sat_mask] + delta) % 256
    hsv[..., 0] = h.astype(np.uint8)
    return Image.fromarray(hsv, mode="HSV").convert("RGB")


def _perspective_warp(tile: Image.Image, rng: random.Random, strength: float = 0.045) -> Image.Image:
    arr = np.asarray(tile.convert("RGB"))
    h, w = arr.shape[:2]
    src = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=np.float32)
    dx = strength * w
    dy = strength * h
    dst = src + np.array(
        [
            [rng.uniform(-dx, dx), rng.uniform(-dy, dy)],
            [rng.uniform(-dx, dx), rng.uniform(-dy, dy)],
            [rng.uniform(-dx, dx), rng.uniform(-dy, dy)],
            [rng.uniform(-dx, dx), rng.uniform(-dy, dy)],
        ],
        dtype=np.float32,
    )
    dst[:, 0] = np.clip(dst[:, 0], 0, w - 1)
    dst[:, 1] = np.clip(dst[:, 1], 0, h - 1)
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(arr, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(warped)


def _paste_card(
    base: Image.Image,
    tile: Image.Image,
    rng: random.Random,
    *,
    size_range: tuple[int, int] = (105, 170),
    center_jitter: int = 34,
    blur: float = 0.0,
    edge_occlude: bool = False,
) -> None:
    target_w = rng.randint(*size_range)
    aspect = tile.width / max(1, tile.height)
    target_h = max(70, int(round(target_w / max(0.75, min(1.35, aspect)))))
    tile_rgb = tile.convert("RGB").resize((target_w, target_h), Image.Resampling.BICUBIC)
    if rng.random() < 0.6:
        tile_rgb = _perspective_warp(tile_rgb, rng)
    tile_rgb = ImageEnhance.Brightness(tile_rgb).enhance(rng.uniform(0.78, 1.22))
    tile_rgb = ImageEnhance.Contrast(tile_rgb).enhance(rng.uniform(0.82, 1.22))
    if blur > 0:
        tile_rgb = tile_rgb.filter(ImageFilter.GaussianBlur(radius=blur))
    angle = rng.uniform(0.0, 360.0)  # full circle, never a flip
    # Rounded-rectangle alpha mask removes the black fill corners produced by
    # PIL rotate(expand=True); the real background shows through around the card.
    rgba = tile_rgb.convert("RGBA")
    alpha = Image.new("L", rgba.size, 0)
    radius = max(4, int(min(rgba.width, rgba.height) * 0.09))
    ImageDraw.Draw(alpha).rounded_rectangle(
        [0, 0, rgba.width - 1, rgba.height - 1], radius=radius, fill=255
    )
    rgba.putalpha(alpha)
    rot = rgba.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    px = CANVAS // 2 + rng.randint(-center_jitter, center_jitter) - rot.width // 2
    py = CANVAS // 2 + rng.randint(-center_jitter, center_jitter) - rot.height // 2
    pre_card = base.copy() if edge_occlude else None
    base.paste(rot, (px, py), rot)
    if edge_occlude and pre_card is not None:
        # Soft edge occlusion: cover only an outer strip <= 14% of a canvas
        # side with a blurred background patch, leaving the glyph centre clear.
        bg_soft = pre_card.filter(ImageFilter.GaussianBlur(radius=rng.uniform(2.0, 5.0)))
        side = rng.choice(("top", "bottom", "left", "right"))
        frac = rng.uniform(0.05, 0.14)
        if side in ("top", "bottom"):
            bh = max(8, int(CANVAS * frac))
            box = (0, 0, CANVAS, bh) if side == "top" else (0, CANVAS - bh, CANVAS, CANVAS)
        else:
            bw = max(8, int(CANVAS * frac))
            box = (0, 0, bw, CANVAS) if side == "left" else (CANVAS - bw, 0, CANVAS, CANVAS)
        base.paste(bg_soft.crop(box), (box[0], box[1]))


def make_synthetic_top(
    tile: Image.Image | None,
    bg: Image.Image,
    rng: random.Random,
    *,
    label_kind: str,
    distractors: list[Image.Image] | None = None,
) -> Image.Image:
    base = bg.resize((CANVAS, CANVAS), Image.Resampling.BICUBIC).copy()
    base = ImageEnhance.Brightness(base).enhance(rng.uniform(0.85, 1.15))
    base = ImageEnhance.Contrast(base).enhance(rng.uniform(0.90, 1.12))
    if label_kind == "background_only":
        return base
    # Optional real-tile distractors (other cards) pasted with random offset
    # and size before the target card; clean config keeps these mild so the
    # target face stays the clear visual centre (ablation showed heavy
    # same-centre rosettes hurt r03 real validation).
    for dist in distractors or []:
        _paste_card(base, dist, rng, size_range=(95, 155), center_jitter=70)
    if label_kind == "occluded":
        tile = tile.filter(ImageFilter.GaussianBlur(radius=rng.uniform(3.0, 7.0)))
        _paste_card(base, tile, rng, size_range=(110, 165), blur=rng.uniform(3.0, 7.0))
        # Heavy occlusion: cover >=55% of the card centre with background patch.
        cover = base.crop((CANVAS // 2 - 80, CANVAS // 2 + 10, CANVAS // 2 + 80, CANVAS))
        cover = cover.filter(ImageFilter.GaussianBlur(radius=4.0))
        base.paste(cover, (CANVAS // 2 - 80, CANVAS // 2 + 10))
        return base
    assert tile is not None
    _paste_card(
        base,
        tile,
        rng,
        size_range=(108, 168),
        center_jitter=30,
        edge_occlude=(rng.random() < 0.28),
    )
    return base


def build_top_v2_dataset(
    out_dir: str | Path | None = None,
    *,
    fused_path: Path = FUSED_DRAFT,
    captures_root: Path = CAPTURES_ROOT,
    seed: int = 20261219,
) -> dict:
    out_dir = Path(out_dir) if out_dir else ROOT / "runs/track_a_v2_train_20261218/top_v2/dataset"
    out_dir.mkdir(parents=True, exist_ok=True)
    recs = load_fused(fused_path)

    # Templates strictly from r01/r04/r05 aligned hand_train full faces.
    hand_manifest = ROOT / "runs/track_a_v1_train_20261218/dataset/hand_train.jsonl"
    hand_rows = [json.loads(l) for l in hand_manifest.read_text(encoding="utf-8").splitlines() if l.strip()]
    templates, tile_skip = extract_full_card_templates(hand_rows, captures_root)
    tiles_by_symbol: dict[str, list[dict]] = defaultdict(list)
    for t in templates:
        tiles_by_symbol[t["symbol"]].append(t)
    all_tiles = [t for t in templates if t["symbol"] not in S.WILD_SYMBOLS]

    top_real_rows, top_meta = extract_top_real_rows_v2(recs, captures_root)
    top_real_rows.sort(key=lambda r: (r["split"], r["round_id"], r["image_id"]))

    # Save real crops.
    for r in top_real_rows:
        rel = Path("crops/real") / r["split"] / f"{r['image_id']}.png"
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        r["_crop_image"].save(dst, compress_level=3)
        r["crop_rel"] = str(rel)
    real_train = [r for r in top_real_rows if r["split"] == "train"]
    real_val = [r for r in top_real_rows if r["split"] == "val"]

    # Synthetic generation.
    missing_symbols = [s for s in S.SYMBOL_VALUES if s != "UNKNOWN" and not tiles_by_symbol.get(s)]
    def _synth_split(split: str, total: int, n_unknown: int, bg_seed: int, gen_seed: int) -> tuple[list[dict], dict]:
        rng = random.Random(gen_seed)
        rounds = TRAIN_ROUNDS if split == "train" else VAL_ROUNDS
        bg_pool = load_real_background_pool(recs, rounds, captures_root, seed=bg_seed)
        if not bg_pool:
            raise RuntimeError("empty background pool")
        avail = [s for s in S.SYMBOL_VALUES if s != "UNKNOWN" and tiles_by_symbol.get(s)]
        weights = {s: 1.0 / (len(tiles_by_symbol[s]) ** 0.3) for s in avail}
        wsum = sum(weights.values())
        per_sym = {s: max(30, int(round(total * weights[s] / wsum))) for s in avail}
        rows: list[dict] = []
        idx = 0
        synth_dir = out_dir / "crops/synth" / split
        synth_dir.mkdir(parents=True, exist_ok=True)
        for sym in avail:
            for _ in range(per_sym[sym]):
                t = tiles_by_symbol[sym][rng.randrange(len(tiles_by_symbol[sym]))]
                tile = t["_image"]
                color = t["color"]
                if color in STANDARD_COLORS and rng.random() < 0.72:
                    color = STANDARD_COLORS[rng.randrange(len(STANDARD_COLORS))]
                    tile = recolor_tile_hue(tile, color, rng)
                elif rng.random() < 0.5:
                    # light hue jitter within same colour family only
                    pass
                dists = []
                if all_tiles and rng.random() < 0.35:
                    for _d in range(rng.randint(1, 2)):
                        dists.append(all_tiles[rng.randrange(len(all_tiles))]["_image"])
                bg = bg_pool[rng.randrange(len(bg_pool))]
                img = make_synthetic_top(tile, bg, rng, label_kind="card", distractors=dists)
                rel = Path("crops/synth") / split / f"syn_{split}_{idx:05d}_{sym}.png"
                img.save(out_dir / rel, compress_level=3)
                rows.append(
                    {
                        "crop_rel": str(rel),
                        "split": split,
                        "source": "synthetic_top_card",
                        "color": color,
                        "symbol": sym,
                        "round_id": "synthetic_" + split,
                        "image_id": f"syn_{split}_{idx:05d}",
                        "seed": gen_seed,
                        "source_symbol_tile": sym,
                        "source_tile_image_id": t["image_id"],
                        "source_tile_color": t["color"],
                    }
                )
                idx += 1
        for k in range(n_unknown):
            bg = bg_pool[rng.randrange(len(bg_pool))]
            if k % 2 == 0:
                kind = "background_only"
                img = make_synthetic_top(None, bg, rng, label_kind="background_only")
            else:
                kind = "occluded"
                t = all_tiles[rng.randrange(len(all_tiles))]
                img = make_synthetic_top(t["_image"], bg, rng, label_kind="occluded")
            rel = Path("crops/synth") / split / f"syn_{split}_{idx:05d}_UNKNOWN.png"
            img.save(out_dir / rel, compress_level=3)
            rows.append(
                {
                    "crop_rel": str(rel),
                    "split": split,
                    "source": "synthetic_top_negative",
                    "color": "UNKNOWN",
                    "symbol": "UNKNOWN",
                    "round_id": "synthetic_" + split,
                    "image_id": f"syn_{split}_{idx:05d}",
                    "seed": gen_seed,
                    "negative_kind": kind,
                }
            )
            idx += 1
        meta = {
            "per_symbol_counts": per_sym,
            "unknown": n_unknown,
            "background_pool_size": len(bg_pool),
            "colour_hue_transfer_prob": 0.72,
            "perspective_strength": 0.045,
            "edge_occlusion_prob": 0.28,
            "rotation": "uniform 0..360 deg; NO horizontal/vertical flip",
        }
        return rows, meta

    synth_train, synth_train_meta = _synth_split("train", 2000, 260, seed + 11, seed + 101)
    synth_val, synth_val_meta = _synth_split("val", 360, 50, seed + 22, seed + 202)

    # Leakage guards.
    for rows in (real_train, real_val, synth_train, synth_val):
        for r in rows:
            if r["round_id"] in HOLDOUT_ROUNDS:
                raise RuntimeError(f"holdout leaked: {r['image_id']}")
            if "uno_duo_g" in str(r["image_id"]) or "data/screenshots" in str(r.get("image_path", "")):
                raise RuntimeError(f"gold leaked: {r['image_id']}")
    if any(r["round_id"] != "synthetic_train" for r in synth_train):
        raise RuntimeError("synth train round contamination")
    if any(r["round_id"] != "synthetic_val" for r in synth_val):
        raise RuntimeError("synth val round contamination")
    if any(r["visible_box"] is not None and r["visible_box"][2] < FULL_TILE_MIN_WIDTH for r in templates):
        raise RuntimeError("narrow partial strip admitted as template")

    def _clean(rows: list[dict]) -> list[dict]:
        return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]

    for name, rows in (
        ("top_train_real.jsonl", real_train),
        ("top_val_real.jsonl", real_val),
        ("top_train_synth.jsonl", synth_train),
        ("top_val_synth.jsonl", synth_val),
    ):
        _write_jsonl(out_dir / name, _clean(rows))

    def _stats(rows: list[dict]) -> dict:
        return {
            "n": len(rows),
            "colors": dict(sorted(Counter(r["color"] for r in rows).items())),
            "symbols": dict(sorted(Counter(r["symbol"] for r in rows).items())),
            "sources": dict(sorted(Counter(r["source"] for r in rows).items())),
        }

    summary = {
        "schema_version": S.SCHEMA_VERSION,
        "crop_box": list(TOP_V2_CROP_BOX),
        "canvas": CANVAS,
        "template_policy": {
            "min_visible_width_px": FULL_TILE_MIN_WIDTH,
            "n_templates": len(templates),
            "template_symbols": {s: len(v) for s, v in sorted(tiles_by_symbol.items())},
            "template_colors": dict(sorted(Counter(t["color"] for t in templates).items())),
            "skipped": tile_skip,
            "missing_template_symbols": missing_symbols,
            "narrow_strips_admitted": 0,
        },
        "real": {"train": _stats(real_train), "val": _stats(real_val), "meta": top_meta},
        "synth": {
            "train": {**_stats(synth_train), "meta": synth_train_meta},
            "val": {**_stats(synth_val), "meta": synth_val_meta},
        },
    }
    (out_dir / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    return summary


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--seed", type=int, default=20261219)
    args = ap.parse_args()
    summary = build_top_v2_dataset(args.out_dir, seed=args.seed)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
