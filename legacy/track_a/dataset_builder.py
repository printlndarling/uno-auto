"""Zero-manual silver-label dataset builder for Track A v1.

Inputs (read-only):
  * runs/m1_fused_draft_20261218/draft_fused_all_518_v1.jsonl
  * raw 1706x960 PNG captures under data/captures_track_a_v1/

Strict round split:
  train   : r20261218_01, r20261218_04, r20261218_05
  val     : r20261218_03
  holdout : r20261218_02  (never used for training or checkpoint selection)

The frozen 43-frame human GT (data/annotations/annotations.jsonl and
data/screenshots/game/*.png) is NEVER read as a training/validation sample.
Only its SHA256 is audited in the output summary.

Outputs under ``out_dir`` (default runs/track_a_v1_train_20261218/dataset/):
  * crops/... PNG files
  * hand_train.jsonl, hand_val.jsonl
  * top_train_real.jsonl, top_val_real.jsonl
  * top_train_synth.jsonl, top_val_synth.jsonl
  * dataset_summary.json with class distributions and audit fields

Hand-slot labels use the fused draft only where CV slot count == DeepSeek hand
count (hand_aligned), with geometry validation and abnormal narrow-slot
exclusion.  Top-card real silver labels are kept only for train rounds
(r01/r04/r05) and r03 validation (never training), after removing every
[CHECK_6_9] teacher label and enforcing non-wild color consistency with
vision_gate.  Synthetic top-card samples are generated from upright hand-slot
slices with random 0..360 degree rotation, scaling and brightness jitter on
real tabletop background patches.  NO horizontal/vertical flip is used
anywhere in synthetic generation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402
from legacy.track_a.crops import TOP_CROP_BOX, hand_slot_crop_box  # noqa: E402

FUSED_DRAFT = ROOT / "runs/m1_fused_draft_20261218/draft_fused_all_518_v1.jsonl"
CAPTURES_ROOT = ROOT / "data/captures_track_a_v1"
GOLD_ANNOTATIONS = ROOT / "data/annotations/annotations.jsonl"
EXPECTED_GOLD_SHA256 = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"

TRAIN_ROUNDS = ("r20261218_01", "r20261218_04", "r20261218_05")
VAL_ROUNDS = ("r20261218_03",)
HOLDOUT_ROUNDS = ("r20261218_02",)
ALL_ROUNDS = TRAIN_ROUNDS + VAL_ROUNDS + HOLDOUT_ROUNDS

# Safe tabletop background patches (different real frames give colour/lighting variety).
BG_BOXES = ((450, 300, 240, 260), (1050, 300, 220, 260))

MIN_VISIBLE_WIDTH_PX = 40   # exclude abnormal narrow strips / broken stripe pairs
MIN_VISIBLE_HEIGHT_PX = 100
SYNTH_CANVAS = 360
SYNTH_ASPECT = 0.62        # approximate portrait card width/height
DEFINITE_SYMBOLS = [s for s in S.SYMBOL_VALUES if s != "UNKNOWN"]
DEFINITE_COLORS = [c for c in S.COLOR_VALUES if c != "UNKNOWN"]

# target synthetic sample counts (train heavily boosts 6/9 to defeat rotation errors)
TRAIN_SYNTH_PER_SYMBOL = {s: (260 if s in ("6", "9") else 140) for s in DEFINITE_SYMBOLS}
TRAIN_SYNTH_UNKNOWN = 260
VAL_SYNTH_PER_SYMBOL = {s: (50 if s in ("6", "9") else 24) for s in DEFINITE_SYMBOLS}
VAL_SYNTH_UNKNOWN = 60


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit_gold() -> str:
    got = sha256_file(GOLD_ANNOTATIONS)
    if got != EXPECTED_GOLD_SHA256:
        raise RuntimeError(
            f"frozen gold annotations SHA mismatch: got {got}, expected {EXPECTED_GOLD_SHA256}"
        )
    return got


def split_for_round(round_id: str) -> str | None:
    if round_id in TRAIN_ROUNDS:
        return "train"
    if round_id in VAL_ROUNDS:
        return "val"
    if round_id in HOLDOUT_ROUNDS:
        return "holdout"
    return None


def load_fused(path: Path = FUSED_DRAFT) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _capture_image_path(rec: dict, captures_root: Path) -> Path:
    rel = str(rec["image_path"])
    # Defensive: never permit a gold-screenshot or annotation path here.
    if "data/screenshots" in rel or "annotations.jsonl" in rel or "uno_duo_g" in str(rec.get("image_id", "")):
        raise ValueError(f"gold path leaked into capture builder: {rec.get('image_id')} {rel}")
    p = (captures_root / rel).resolve()
    root = captures_root.resolve()
    if root not in p.parents:
        raise ValueError(f"capture path escapes captures root: {rel}")
    return p


def _open_rgb(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB")


def _clamp_box(box: Iterable[int], w: int, h: int) -> tuple[int, int, int, int] | None:
    x, y, bw, bh = (int(v) for v in box)
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + bw), min(h, y + bh)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return x0, y0, x1 - x0, y1 - y0


def _valid_combo(color: str, symbol: str) -> bool:
    return bool(S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=True))


def _aligned_hand_info(rec: dict) -> tuple[bool, str]:
    fusion = rec.get("draft_meta", {}).get("fusion", {})
    if not fusion.get("hand_aligned"):
        return False, "not_aligned"
    if fusion.get("hand_mismatch") is not None:
        return False, "hand_mismatch_present"
    notes = str(rec.get("notes") or "")
    if "hand_count_conflict" in notes:
        return False, "hand_count_conflict_note"
    slots = rec.get("hand_slots") or []
    cv_n = fusion.get("cv_slots_count", len(slots))
    ds_n = fusion.get("ds_hand_cards_count")
    if not (len(slots) == cv_n == ds_n):
        return False, f"count_mismatch:{len(slots)}/{cv_n}/{ds_n}"
    return True, "ok"


def _slot_geometry_ok(slot: dict, canvas_w: int = S.CANVAS_W, canvas_h: int = S.CANVAS_H) -> tuple[bool, str]:
    box = slot.get("visible_box")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False, "bad_box"
    x, y, w, h = (int(v) for v in box)
    if w < MIN_VISIBLE_WIDTH_PX:
        return False, f"narrow_width<{MIN_VISIBLE_WIDTH_PX}"
    if h < MIN_VISIBLE_HEIGHT_PX:
        return False, f"short_height<{MIN_VISIBLE_HEIGHT_PX}"
    if x < 0 or y < 0 or x + w > canvas_w or y + h > canvas_h:
        return False, "box_outside_canvas"
    if abs(int(slot.get("visible_width_px", w)) - w) > 2:
        return False, "visible_width_mismatch"
    cb = slot.get("clickable_box")
    if isinstance(cb, (list, tuple)) and len(cb) == 4:
        cx, cy, cw, ch = (int(v) for v in cb)
        if cw <= 0 or ch <= 0 or cx < 0 or cy < 0 or cx + cw > canvas_w or cy + ch > canvas_h:
            return False, "bad_clickable_box"
    return True, "ok"


def _top_consistency(rec: dict, color: str, symbol: str) -> tuple[bool, str]:
    if not _valid_combo(color, symbol):
        return False, "invalid_combo"
    if symbol in S.WILD_SYMBOLS:
        return (color == "WILD"), "wild"
    gate_col = rec.get("draft_meta", {}).get("fusion", {}).get("vision_gate_effective_color")
    if gate_col in S.STANDARD_COLORS and color == gate_col:
        return True, "color_matches_gate"
    return False, f"color_conflict:{color}!={gate_col}"


def _stats(items: list[dict], prefix: str = "") -> dict:
    colors = Counter(x["color"] for x in items)
    symbols = Counter(x["symbol"] for x in items)
    return {
        f"{prefix}n": len(items),
        f"{prefix}colors": {c: int(colors.get(c, 0)) for c in S.COLOR_VALUES},
        f"{prefix}symbols": {s: int(symbols.get(s, 0)) for s in S.SYMBOL_VALUES},
    }


def _write_manifest(path: Path, items: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, sort_keys=True) for x in items)
        + ("\n" if items else ""),
        encoding="utf-8",
    )


def extract_hand_rows(
    recs: list[dict],
    captures_root: Path = CAPTURES_ROOT,
) -> tuple[list[dict], dict]:
    """Build crop records for aligned r01/r04/r05 train and r03 val frames."""
    out: list[dict] = []
    skipped = Counter()
    per_round = defaultdict(Counter)
    for rec in recs:
        round_id = str(rec.get("round_id"))
        split = split_for_round(round_id)
        if split not in ("train", "val"):
            skipped["round_not_train_val_or_holdout"] += 1
            continue
        aligned, reason = _aligned_hand_info(rec)
        if not aligned:
            skipped[reason] += 1
            per_round[round_id][reason] += 1
            continue
        img_path = _capture_image_path(rec, captures_root)
        with Image.open(img_path) as im0:
            im = im0.convert("RGB")
            W, H = im.size
            if (W, H) != (S.CANVAS_W, S.CANVAS_H):
                skipped[f"unexpected_size:{W}x{H}"] += 1
                continue
            for slot in rec.get("hand_slots") or []:
                geo_ok, greason = _slot_geometry_ok(slot, W, H)
                if not geo_ok:
                    skipped[greason] += 1
                    per_round[round_id][greason] += 1
                    continue
                color = str(slot.get("color", "UNKNOWN"))
                symbol = str(slot.get("symbol", "UNKNOWN"))
                if color not in S.COLOR_VALUES or symbol not in S.SYMBOL_VALUES:
                    skipped["label_enum_invalid"] += 1
                    continue
                if not _valid_combo(color, symbol):
                    skipped["label_combo_invalid"] += 1
                    continue
                vx, vy, vw, vh = (int(v) for v in slot["visible_box"])
                cx, cy, cw, ch = hand_slot_crop_box(slot["visible_box"])
                crop = im.crop((cx, cy, cx + cw, cy + ch))
                rel = Path("crops/hand") / split / f"{rec['image_id']}_s{int(slot.get('slot', 0)):02d}.png"
                out.append(
                    {
                        "_crop_image": crop,
                        "crop_rel": str(rel),
                        "split": split,
                        "source": "real_hand_slot",
                        "color": color,
                        "symbol": symbol,
                        "round_id": round_id,
                        "image_id": rec["image_id"],
                        "image_path": rec["image_path"],
                        "slot": int(slot.get("slot", 0)),
                        "visible_box": [vx, vy, vw, vh],
                        "crop_box": [cx, cy, cw, ch],
                    }
                )
    return out, {"skipped": dict(skipped), "per_round": {k: dict(v) for k, v in per_round.items()}}


def extract_top_real_rows(
    recs: list[dict],
    captures_root: Path = CAPTURES_ROOT,
) -> tuple[list[dict], dict]:
    """Extract real top-card crops with consistency filter and CHECK_6_9 removal.

    Training real silver labels come only from r01/r04/r05.  r03 is extracted
    for validation only and is never included in train manifests.
    """
    out: list[dict] = []
    skipped = Counter()
    reasons = Counter()
    for rec in recs:
        round_id = str(rec.get("round_id"))
        split = split_for_round(round_id)
        if split not in ("train", "val"):
            skipped["round_not_train_val_or_holdout"] += 1
            continue
        notes = str(rec.get("notes") or "")
        if "[CHECK_6_9]" in notes:
            skipped["check_6_9_removed"] += 1
            reasons["check_6_9_removed"] += 1
            continue
        tc = rec.get("top_card") or {}
        color = str(tc.get("color", "UNKNOWN"))
        symbol = str(tc.get("symbol", "UNKNOWN"))
        scene = str((rec.get("ui_state") or {}).get("scene") or rec.get("draft_meta", {}).get("fusion", {}).get("fused_scene") or "")
        definite = color != "UNKNOWN" and symbol != "UNKNOWN"
        label_source = ""
        if scene == "round_end":
            # Settlement / lobby frame: explicit UNKNOWN negative fallback.
            color, symbol = "UNKNOWN", "UNKNOWN"
            label_source = "real_top_negative_round_end"
            reasons["negative_round_end"] += 1
        elif not definite:
            if scene == "animation":
                color, symbol = "UNKNOWN", "UNKNOWN"
                label_source = "real_top_negative_animation_occluded"
                reasons["negative_animation_occluded"] += 1
            else:
                skipped["top_not_definite_non_animation"] += 1
                reasons["top_not_definite_non_animation"] += 1
                continue
        else:
            ok, why = _top_consistency(rec, color, symbol)
            if not ok:
                skipped[f"top_inconsistent:{why}"] += 1
                reasons[f"top_inconsistent:{why}"] += 1
                continue
            if color not in S.COLOR_VALUES or symbol not in S.SYMBOL_VALUES:
                skipped["top_enum_invalid"] += 1
                continue
            label_source = "real_top_consistent" if scene != "round_end" else "real_top_negative_round_end"

        img_path = _capture_image_path(rec, captures_root)
        with Image.open(img_path) as im0:
            im = im0.convert("RGB")
            if im.size != (S.CANVAS_W, S.CANVAS_H):
                skipped["unexpected_size"] += 1
                continue
            box = _clamp_box(TOP_CROP_BOX, im.width, im.height)
            if box is None:
                skipped["top_crop_box_invalid"] += 1
                continue
            x, y, w, h = box
            crop = im.crop((x, y, x + w, y + h))
        rel = Path("crops/top_real") / split / f"{rec['image_id']}.png"
        out.append(
            {
                "_crop_image": crop,
                "crop_rel": str(rel),
                "split": split,
                "source": label_source,
                "color": color,
                "symbol": symbol,
                "round_id": round_id,
                "image_id": rec["image_id"],
                "image_path": rec["image_path"],
                "scene": scene,
                "source_box": list(box),
                "teacher_top_card": tc,
            }
        )
    return out, {"skipped": dict(skipped), "reasons": dict(reasons)}


def _load_bg_pool(
    recs: list[dict],
    rounds: tuple[str, ...],
    captures_root: Path,
    *,
    max_frames: int = 48,
    seed: int = 0,
) -> list[Image.Image]:
    rng = random.Random(seed)
    frames = [r for r in recs if r.get("round_id") in rounds]
    rng.shuffle(frames)
    pool: list[Image.Image] = []
    seen: set[str] = set()
    for rec in frames[:max_frames]:
        if rec["image_id"] in seen:
            continue
        seen.add(rec["image_id"])
        try:
            im = _open_rgb(_capture_image_path(rec, captures_root))
        except Exception:
            continue
        for bx, by, bw, bh in BG_BOXES:
            for _attempt in range(3):
                box = _clamp_box(
                    (bx + rng.randint(-30, 30), by + rng.randint(-20, 20), bw, bh),
                    im.width,
                    im.height,
                )
                if box is None:
                    continue
                x, y, w, h = box
                cand = im.crop((x, y, x + w, y + h))
                # Reject patches that still contain white card borders / dense cards.
                arr = np.asarray(cand, dtype=np.uint8)
                white_frac = float(((arr[..., 0] > 200) & (arr[..., 1] > 200) & (arr[..., 2] > 200)).mean())
                if white_frac > 0.012:
                    continue
                bg = cand.resize((SYNTH_CANVAS, SYNTH_CANVAS), Image.Resampling.BICUBIC)
                pool.append(bg)
                break
            if len(pool) >= max_frames * 2:
                return pool
    return pool


def _paste_synthetic_card(
    base: Image.Image,
    tile: Image.Image,
    rng: random.Random,
    *,
    occluded: bool = False,
    center_jitter: tuple[int, int] = (-55, 55),
) -> None:
    target_h = rng.randint(150, 255)
    target_w = max(60, int(round(target_h * SYNTH_ASPECT)))
    tile_rgb = tile.convert("RGB").resize((target_w, target_h), Image.Resampling.BICUBIC)
    if occluded:
        tile_rgb = tile_rgb.filter(ImageFilter.GaussianBlur(radius=rng.uniform(3.0, 8.0)))
        cover = Image.new("RGB", tile_rgb.size)
        cover.paste(base.crop((0, 0, min(SYNTH_CANVAS, tile_rgb.width), min(SYNTH_CANVAS, tile_rgb.height))))
        cut_y = rng.randint(int(target_h * 0.35), int(target_h * 0.75))
        tile_rgb.paste(cover.crop((0, 0, target_w, target_h - cut_y)), (0, cut_y))
    tile_rgb = ImageEnhance.Brightness(tile_rgb).enhance(rng.uniform(0.75, 1.25))
    tile_rgb = ImageEnhance.Contrast(tile_rgb).enhance(rng.uniform(0.8, 1.25))
    angle = rng.uniform(0.0, 360.0)  # full-circle rotation, never a flip
    rot = tile_rgb.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    dx = rng.randint(*center_jitter)
    dy = rng.randint(*center_jitter)
    px = SYNTH_CANVAS // 2 + dx - rot.width // 2
    py = SYNTH_CANVAS // 2 + dy - rot.height // 2
    base.paste(rot, (px, py))


def _make_synthetic_top(
    tile: Image.Image,
    bg: Image.Image,
    rng: random.Random,
    *,
    label_kind: str = "card",
    distractors: list[Image.Image] | None = None,
) -> Image.Image:
    """Create one synthetic top-card crop.

    No mirror/flip operations are ever used.  Rotation is uniform 0..360 deg,
    preserving the relative direction of the 6/9 underline.  Optional
    distractor cards are pasted underneath the target card to mimic the real
    discard pile.
    """
    base = bg.resize((SYNTH_CANVAS, SYNTH_CANVAS), Image.Resampling.BICUBIC).copy()
    base = ImageEnhance.Brightness(base).enhance(rng.uniform(0.85, 1.15))
    base = ImageEnhance.Contrast(base).enhance(rng.uniform(0.9, 1.12))

    if label_kind == "background_only":
        return base

    for dist in distractors or []:
        _paste_synthetic_card(base, dist, rng, occluded=False, center_jitter=(-78, 78))
    _paste_synthetic_card(base, tile, rng, occluded=(label_kind == "occluded"))
    return base


def build_synthetic_top_rows(
    hand_rows: list[dict],
    recs: list[dict],
    split: str,
    out_dir: Path,
    *,
    seed: int,
    captures_root: Path = CAPTURES_ROOT,
) -> tuple[list[dict], dict]:
    """Generate deterministic synthetic top-card crops for one split."""
    rounds = TRAIN_ROUNDS if split == "train" else VAL_ROUNDS
    rng = random.Random(seed)
    per_symbol_target = TRAIN_SYNTH_PER_SYMBOL if split == "train" else VAL_SYNTH_PER_SYMBOL
    unknown_target = TRAIN_SYNTH_UNKNOWN if split == "train" else VAL_SYNTH_UNKNOWN

    # Source tiles must come only from the same split (no cross-split leakage).
    tiles_by_symbol: dict[str, list[tuple[Image.Image, str, int]]] = defaultdict(list)
    for h in hand_rows:
        if h["split"] != split:
            continue
        if h["color"] == "UNKNOWN" or h["symbol"] == "UNKNOWN" or h["symbol"] not in DEFINITE_SYMBOLS:
            continue
        if not S.valid_color_symbol_combo(h["color"], h["symbol"], allow_partial_unknown=False):
            continue
        # Keep the tile's true colour paired with the image so synthetic labels are exact.
        tiles_by_symbol[h["symbol"]].append((h["_crop_image"], h["color"], int(h["visible_box"][2])))
    if not tiles_by_symbol:
        return [], {"error": "no_source_tiles"}

    bg_pool = _load_bg_pool(recs, rounds, captures_root, seed=seed + 17)
    if not bg_pool:
        raise RuntimeError(f"no real background patches found for {split}")

    rows: list[dict] = []
    missing_symbols = [s for s in DEFINITE_SYMBOLS if not tiles_by_symbol.get(s)]
    synth_dir = out_dir / "crops" / "top_synth" / split
    synth_dir.mkdir(parents=True, exist_ok=True)

    # Deterministic but wide variety; reuse tiles with different rotations/scales/backgrounds.
    case_idx = 0
    for symbol in DEFINITE_SYMBOLS:
        tiles = tiles_by_symbol.get(symbol)
        if not tiles:
            continue
        target = int(per_symbol_target.get(symbol, 0))
        full_tiles = [t for t in tiles if t[2] >= 150]
        for k in range(target):
            use_full = bool(full_tiles) and (rng.random() < 0.72)
            chosen_list = full_tiles if use_full else tiles
            tile, tile_color, _tw = chosen_list[rng.randrange(len(chosen_list))]
            bg = bg_pool[rng.randrange(len(bg_pool))]
            img = _make_synthetic_top(tile, bg, rng, label_kind="card")
            rel = Path("crops/top_synth") / split / f"syn_{split}_{case_idx:05d}_{symbol}.png"
            img.save(out_dir / rel, compress_level=3)
            c2 = "WILD" if symbol in S.WILD_SYMBOLS else tile_color
            rows.append(
                {
                    "crop_rel": str(rel),
                    "split": split,
                    "source": "synthetic_top_card",
                    "color": c2,
                    "symbol": symbol,
                    "round_id": "synthetic_" + split,
                    "image_id": f"syn_{split}_{case_idx:05d}",
                    "rotation_deg": None,
                    "seed": seed,
                    "source_symbol_tile": symbol,
                }
            )
            case_idx += 1

    # UNKNOWN fallback negatives: real empty background patches + occluded/blurred card.
    weights_src = [s for s in DEFINITE_SYMBOLS if tiles_by_symbol.get(s)]
    for k in range(unknown_target):
        bg = bg_pool[rng.randrange(len(bg_pool))]
        kind = "background_only" if k % 2 == 0 else "occluded"
        if kind == "background_only":
            img = _make_synthetic_top(bg, bg, rng, label_kind="background_only")
        else:
            sym = weights_src[rng.randrange(len(weights_src))]
            tile_list = tiles_by_symbol[sym]
            full_list = [t for t in tile_list if t[2] >= 150]
            tile_list = full_list if (full_list and k % 3 == 0) else tile_list
            tile, _tile_color, _tw = tile_list[rng.randrange(len(tile_list))]
            img = _make_synthetic_top(tile, bg, rng, label_kind="occluded")
        rel = Path("crops/top_synth") / split / f"syn_{split}_{case_idx:05d}_UNKNOWN.png"
        img.save(out_dir / rel, compress_level=3)
        rows.append(
            {
                "crop_rel": str(rel),
                "split": split,
                "source": "synthetic_top_negative",
                "color": "UNKNOWN",
                "symbol": "UNKNOWN",
                "round_id": "synthetic_" + split,
                "image_id": f"syn_{split}_{case_idx:05d}",
                "seed": seed,
                "negative_kind": kind,
            }
        )
        case_idx += 1

    meta = {
        "split": split,
        "seed": seed,
        "source_tile_counts_by_symbol": {s: len(tiles_by_symbol.get(s, [])) for s in DEFINITE_SYMBOLS},
        "missing_source_symbols": missing_symbols,
        "background_pool_size": len(bg_pool),
        "rotation_degrees": "0..360 uniform; no horizontal/vertical flip",
    }
    return rows, meta


def build_datasets(
    out_dir: str | Path = ROOT / "runs/track_a_v1_train_20261218/dataset",
    *,
    fused_path: Path = FUSED_DRAFT,
    captures_root: Path = CAPTURES_ROOT,
    seed: int = 20261218,
    write_crops: bool = True,
) -> dict:
    """Build all manifests and crop PNGs; return summary dict."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    gold_sha_before = audit_gold()

    recs = load_fused(fused_path)
    # Safety: validate every source rec is from one of the five capture rounds.
    bad_rounds = Counter(r.get("round_id") for r in recs if r.get("round_id") not in ALL_ROUNDS)
    if bad_rounds:
        raise RuntimeError(f"unexpected round ids in fused draft: {dict(bad_rounds)}")

    hand_rows, hand_meta = extract_hand_rows(recs, captures_root)
    top_real_rows, top_real_meta = extract_top_real_rows(recs, captures_root)

    # Sort for deterministic output.
    hand_rows.sort(key=lambda r: (r["split"], r["round_id"], r["image_id"], r["slot"]))
    top_real_rows.sort(key=lambda r: (r["split"], r["round_id"], r["image_id"]))

    # Save hand crops first (synthetic tiles reuse in-memory _crop_image).
    if write_crops:
        for r in hand_rows:
            dst = out_dir / r["crop_rel"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            r["_crop_image"].save(dst, compress_level=3)
        for r in top_real_rows:
            dst = out_dir / r["crop_rel"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            r["_crop_image"].save(dst, compress_level=3)

    top_synth_train, synth_train_meta = build_synthetic_top_rows(
        hand_rows, recs, "train", out_dir, seed=seed + 101, captures_root=captures_root
    )
    top_synth_val, synth_val_meta = build_synthetic_top_rows(
        hand_rows, recs, "val", out_dir, seed=seed + 202, captures_root=captures_root
    )

    def clean(rows: list[dict]) -> list[dict]:
        return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]

    hand_train = [r for r in hand_rows if r["split"] == "train"]
    hand_val = [r for r in hand_rows if r["split"] == "val"]
    top_train_real = [r for r in top_real_rows if r["split"] == "train"]
    top_val_real = [r for r in top_real_rows if r["split"] == "val"]

    # Final leakage assertions (including holdout / gold image naming).
    for rows in (hand_train, hand_val, top_train_real, top_val_real, top_synth_train, top_synth_val):
        for r in rows:
            if r["round_id"] in HOLDOUT_ROUNDS:
                raise RuntimeError(f"holdout round leaked: {r['image_id']}")
            if "uno_duo_g" in str(r["image_id"]) or "data/screenshots" in str(r.get("image_path", "")):
                raise RuntimeError(f"gold data leaked: {r['image_id']}")
    for r in top_synth_train:
        if r["round_id"] != "synthetic_train":
            raise RuntimeError("cross-split synthetic train contamination")
    for r in top_synth_val:
        if r["round_id"] != "synthetic_val":
            raise RuntimeError("cross-split synthetic val contamination")

    if write_crops:
        _write_manifest(out_dir / "hand_train.jsonl", clean(hand_train))
        _write_manifest(out_dir / "hand_val.jsonl", clean(hand_val))
        _write_manifest(out_dir / "top_train_real.jsonl", clean(top_train_real))
        _write_manifest(out_dir / "top_val_real.jsonl", clean(top_val_real))
        _write_manifest(out_dir / "top_train_synth.jsonl", top_synth_train)
        _write_manifest(out_dir / "top_val_synth.jsonl", top_synth_val)

    gold_sha_after = audit_gold()

    summary = {
        "schema_version": S.SCHEMA_VERSION,
        "fused_draft": str(fused_path.relative_to(ROOT)),
        "captures_root": str(captures_root.relative_to(ROOT)),
        "split_policy": {
            "train_rounds": list(TRAIN_ROUNDS),
            "val_rounds": list(VAL_ROUNDS),
            "holdout_rounds": list(HOLDOUT_ROUNDS),
            "gold_43_used_for_train_or_val": False,
        },
        "gold_audit": {
            "path": "data/annotations/annotations.jsonl",
            "sha256_before": gold_sha_before,
            "sha256_after": gold_sha_after,
            "unchanged": gold_sha_before == gold_sha_after == EXPECTED_GOLD_SHA256,
            "expected_sha256": EXPECTED_GOLD_SHA256,
        },
        "top_crop_box": list(TOP_CROP_BOX),
        "hand_crop_policy": {
            "helper": "track_a.crops.hand_slot_crop_box",
            "left_anchored_width_ratio_of_height": 0.42,
            "min_width_px": 48,
            "note": "standardises overlapped strips (~80px) and full last cards (~205px) to the same aspect",
        },
        "hand_slot_filter": {
            "min_visible_width_px": MIN_VISIBLE_WIDTH_PX,
            "min_visible_height_px": MIN_VISIBLE_HEIGHT_PX,
            "aligned_required": True,
            "extraction_meta": hand_meta,
        },
        "hand": {
            "train": _stats(hand_train),
            "val": _stats(hand_val),
            "train_symbols_empty": [s for s in S.SYMBOL_VALUES if sum(1 for x in hand_train if x["symbol"] == s) == 0],
            "val_symbols_empty": [s for s in S.SYMBOL_VALUES if sum(1 for x in hand_val if x["symbol"] == s) == 0],
            "train_colors_empty": [c for c in S.COLOR_VALUES if sum(1 for x in hand_train if x["color"] == c) == 0],
            "val_colors_empty": [c for c in S.COLOR_VALUES if sum(1 for x in hand_val if x["color"] == c) == 0],
        },
        "top_real": {
            "train": {**_stats(top_train_real), "sources": dict(Counter(x["source"] for x in top_train_real))},
            "val": {**_stats(top_val_real), "sources": dict(Counter(x["source"] for x in top_val_real))},
            "extraction_meta": top_real_meta,
        },
        "top_synth": {
            "train": {**_stats(top_synth_train), "meta": synth_train_meta},
            "val": {**_stats(top_synth_val), "meta": synth_val_meta},
            "rotation_policy": "uniform 0..360 deg; NO horizontal/vertical flip",
        },
        "expected_files": [
            "hand_train.jsonl", "hand_val.jsonl", "top_train_real.jsonl",
            "top_val_real.jsonl", "top_train_synth.jsonl", "top_val_synth.jsonl",
        ],
    }
    if write_crops:
        (out_dir / "dataset_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
    return summary




def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(ROOT / "runs/track_a_v1_train_20261218/dataset"))
    ap.add_argument("--fused", default=str(FUSED_DRAFT))
    ap.add_argument("--captures-root", default=str(CAPTURES_ROOT))
    ap.add_argument("--seed", type=int, default=20261218)
    args = ap.parse_args()
    summary = build_datasets(
        args.out_dir, fused_path=Path(args.fused), captures_root=Path(args.captures_root), seed=args.seed
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
