"""Track A v3 top-card data builder (clean templates + procedural missing faces).

Strict data boundary: templates / synthetic assets are extracted ONLY from
r01/r04/r05 (TRAIN_ROUNDS); r02/Gold-43 never enter training or selection.

Key fixes vs v2:
  * Missing symbols 0/2/6/9/wild/wild4 are procedurally rendered as standard
    game card faces using real clean corner glyphs extracted from r01/r04/r05
    hand strips (digits) plus realistic wild wheel / +4 mini-card artwork.
  * Real top rows are audited for teacher label noise on wild/wild4 (8 bad
    train rows dropped by explicit train-only audit; r03 val kept identical).
  * All 16 symbol classes (15 definite + UNKNOWN) are covered in train/val,
    zero empty classes; rotation is 0..360 deg, NO flip anywhere.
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
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from track_a_v3 import schema_v1 as S
from legacy.track_a.dataset_builder import (
    CAPTURES_ROOT,
    FUSED_DRAFT,
    HOLDOUT_ROUNDS,
    ROOT,
    TRAIN_ROUNDS,
    VAL_ROUNDS,
    _top_consistency,
    load_fused,
    split_for_round,
)
from legacy.track_a_v2.top_data_v2 import (
    CANVAS,
    STANDARD_COLORS,
    _paste_card,
    extract_full_card_templates,
    extract_top_real_rows_v2,
    load_real_background_pool,
    make_synthetic_top,
    recolor_tile_hue,
)

from legacy.track_a_v2.yolo_data_v2 import _load_manifest

DEFAULT_OUT = ROOT / "runs/track_a_v3_train_20261218/top_v3/dataset"
PROCEDURAL_SYMBOLS = ("0", "2", "6", "9", "wild", "wild4")
DIGIT_PROCEDURAL = ("0", "2", "6", "9")
CARD_W, CARD_H = 220, 310
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
CARD_RGB = {
    "R": (206, 34, 40),
    "Y": (236, 194, 28),
    "G": (36, 150, 68),
    "B": (30, 92, 186),
}
# Train-only visual audit of r01/r04/r05 teacher wild/wild4 rows.  Rows whose
# teacher label visibly disagrees with the artwork (+2/4 card labelled wild4,
# wild4 artwork labelled wild, popup/UNO occlusions) are dropped from training.
# r03 val is deliberately not filtered (kept apples-to-apples with v2).
WILD_TRAIN_CLEAN = {
    "cap_000328", "cap_000336", "cap_000337", "cap_000338",
    "cap_000444", "cap_000445", "cap_000446", "cap_000447",
}
WILD4_TRAIN_CLEAN = {
    "cap_000043", "cap_000044", "cap_000318", "cap_000368", "cap_000369",
    "cap_000370", "cap_000373", "cap_000374", "cap_000450", "cap_000451",
}
AUDIT_DROPPED = {
    "cap_000265": "yellow_+2_game_card_labelled_wild4",
    "cap_000270": "yellow_+2_game_card_labelled_wild4",
    "cap_000319": "wild4_artwork_labelled_wild",
    "cap_000320": "wild4_artwork_labelled_wild",
    "cap_000364": "blue_popup_occlusion_labelled_wild",
    "cap_000372": "wild4_yellow_artwork_labelled_wild",
    "cap_000449": "giant_+4_animation_labelled_wild4",
    "cap_000460": "UNO_banner_partial_labelled_wild4",
}


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def _glyph_candidate(im: Image.Image) -> tuple[Image.Image, dict] | None:
    """Extract the top-left white corner glyph (+black outline) from a strip."""
    w, h = im.size
    if w < 78 or h < 70:
        return None
    rw, rh = min(84, w), min(84, h)
    roi = im.crop((0, 0, rw, rh))
    arr = np.asarray(roi, dtype=np.float32)
    mx = arr.max(axis=-1)
    mn = arr.min(axis=-1)
    sat = 1.0 - mn / (mx + 1e-4)
    white = ((mx > 190) & (sat < 0.25)).astype(np.uint8)
    n, _lab, stats, _cent = cv2.connectedComponentsWithStats(white, 8)
    best = None
    for k in range(1, n):
        x, y, ww, hh, area = (int(v) for v in stats[k])
        # Reject the card white border / frame components touching ROI edge.
        if x <= 0 or y <= 0 or x + ww >= rw or y + hh >= rh:
            continue
        if area < 150 or ww > 65 or hh > 65:
            continue
        if best is None or area > best[4]:
            best = (x, y, ww, hh, area)
    if best is None:
        return None
    x, y, ww, hh, area = best
    dark = (mx < 96).astype(np.uint8)
    dil = cv2.dilate(white, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    alpha = ((white > 0) | ((dark > 0) & (dil > 0))).astype(np.uint8) * 255
    pad = 3
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(rw, x + ww + pad), min(rh, y + hh + pad)
    rgb = arr[y0:y1, x0:x1].astype(np.uint8)
    a = alpha[y0:y1, x0:x1]
    rgba = np.dstack([rgb, a]).astype(np.uint8)
    meta = {"bbox_in_roi": [x, y, ww, hh], "area": int(area), "roi": [rw, rh]}
    return Image.fromarray(rgba, mode="RGBA"), meta


def extract_glyph_assets(
    hand_rows: list[dict], captures_root: Path = CAPTURES_ROOT
) -> tuple[dict[str, Image.Image], dict[str, dict]]:
    """Extract clean digit glyph RGBA assets from r01/r04/r05 hand strips."""
    assets: dict[str, Image.Image] = {}
    meta: dict[str, dict] = {}
    for sym in DIGIT_PROCEDURAL:
        cands = []
        seen = set()
        for r in hand_rows:
            if str(r.get("symbol")) != sym or r.get("round_id") not in TRAIN_ROUNDS:
                continue
            if str(r.get("color")) in ("UNKNOWN", ""):
                continue
            if r["image_id"] in seen:
                continue
            seen.add(r["image_id"])
            p = captures_root / str(r["image_path"])
            if not p.exists():
                continue
            x, y, w, h = (int(v) for v in r["visible_box"])
            with Image.open(p) as im0:
                im = im0.convert("RGB").crop((x, y, x + w, y + h))
            got = _glyph_candidate(im)
            if got is None:
                continue
            glyph, gm = got
            # Prefer a crisp wide glyph with white area near 800 px.
            score = abs(gm["area"] - 850) + max(0, glyph.height - 56) * 8
            cands.append((score, r["image_id"], r["round_id"], glyph, gm))
        if not cands:
            raise RuntimeError(f"no clean corner glyph found for symbol {sym}")
        cands.sort(key=lambda t: t[0])
        _score, iid, rid, glyph, gm = cands[0]
        assets[sym] = glyph
        meta[sym] = {
            "source_image_id": iid,
            "source_round_id": rid,
            "glyph_size": [glyph.width, glyph.height],
            **gm,
            "n_candidates": len(cands),
            "method": "white_component+black_outline from r01/r04/r05 hand strip top-left",
        }
    return assets, meta


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD, size)


def _paste_glyph(canvas: Image.Image, glyph: Image.Image, cx: int, cy: int, height: int, rotate: float = 0.0) -> None:
    g = glyph.copy()
    scale = height / max(1, g.height)
    g = g.resize((max(1, int(round(g.width * scale))), height), Image.Resampling.LANCZOS)
    if abs(rotate) > 1e-3:
        g = g.rotate(rotate, resample=Image.Resampling.BICUBIC, expand=True)
    canvas.alpha_composite(g, (int(round(cx - g.width / 2)), int(round(cy - g.height / 2))))


def _draw_underline(d: ImageDraw.ImageDraw, cx: int, y: int, width: int = 84) -> None:
    d.rounded_rectangle([cx - width // 2 - 5, y - 4, cx + width // 2 + 5, y + 14], radius=6, fill=(12, 12, 12, 255))
    d.rounded_rectangle([cx - width // 2, y + 1, cx + width // 2, y + 8], radius=3, fill=(248, 248, 248, 255))


def _draw_wheel_icon(canvas: Image.Image, cx: int, cy: int, rx: int, ry: int) -> None:
    d = ImageDraw.Draw(canvas)
    box = [cx - rx, cy - ry, cx + rx, cy + ry]
    # 4 quadrant colours inside an ellipse mask.
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    cols = [(214, 34, 42, 255), (238, 196, 30, 255), (34, 150, 66, 255), (28, 86, 188, 255)]
    # diagonal quadrant split: top R, right B, bottom G, left Y
    ld.pieslice(box, start=-120, end=30, fill=cols[0])
    ld.pieslice(box, start=30, end=120, fill=cols[3])
    ld.pieslice(box, start=120, end=210, fill=cols[2])
    ld.pieslice(box, start=210, end=300, fill=cols[1])
    mask = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(mask).ellipse(box, fill=255)
    canvas.paste(layer, (0, 0), mask)
    d.ellipse(box, outline=(250, 250, 250, 255), width=max(4, rx // 7))
    # white crossing lines like the game's swirl wheel
    w = max(3, rx // 11)
    d.line([(cx - int(rx * 0.72), cy - int(ry * 0.72)), (cx + int(rx * 0.72), cy + int(ry * 0.72))],
           fill=(250, 250, 250, 255), width=w)
    d.line([(cx - int(rx * 0.72), cy + int(ry * 0.72)), (cx + int(rx * 0.72), cy - int(ry * 0.72))],
           fill=(250, 250, 250, 255), width=w)


def _mini_card(col: tuple[int, int, int], angle: float) -> Image.Image:
    im = Image.new("RGBA", (64, 94), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([2, 2, 61, 91], radius=9, fill=(250, 250, 250, 255))
    d.rounded_rectangle([7, 7, 56, 86], radius=6, fill=tuple(col) + (255,), outline=(20, 20, 20, 255), width=2)
    d.ellipse([14, 26, 49, 68], outline=(250, 250, 250, 255), width=3)
    return im.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)


def _draw_wild4_icon(canvas: Image.Image, cx: int, cy: int, scale: float = 1.0) -> None:
    items = [
        ((30, 92, 186), -0.35, (-26, -30)),
        ((36, 150, 68), 0.42, (-18, 42)),
        ((206, 34, 40), 0.25, (26, 0)),
        ((236, 194, 28), 0.15, (38, -52)),
    ]
    for col, ang, (dx, dy) in items:
        tile = _mini_card(col, ang)
        if scale != 1.0:
            tile = tile.resize((max(1, int(tile.width * scale)), max(1, int(tile.height * scale))), Image.Resampling.LANCZOS)
        canvas.alpha_composite(tile, (int(cx + dx * scale - tile.width / 2), int(cy + dy * scale - tile.height / 2)))


def render_hybrid_digit_card(
    symbol: str,
    color: str,
    glyphs: dict[str, Image.Image],
    template_img: Image.Image,
    rng: random.Random,
) -> Image.Image:
    """Composite extracted missing-digit glyph onto a REAL r01/r04/r05 card face.

    Keeps the real game white oval/swirl artwork and dimensions while replacing
    the central + corner glyphs, closing the synthetic->real domain gap for
    symbols with no full-card template (0/2/6/9).
    """
    W, H = CARD_W, CARD_H
    if symbol not in DIGIT_PROCEDURAL:
        raise ValueError("hybrid renderer only for digit symbols 0/2/6/9")
    im = template_img.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    if color in CARD_RGB:
        im = recolor_tile_hue(im, color, rng)
    arr = np.asarray(im)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    sat = hsv[..., 1] > 70
    if int(sat.sum()) >= 200:
        base_rgb = tuple(int(v) for v in np.median(arr[sat], axis=0))
    else:
        base_rgb = tuple(int(v) for v in np.median(arr.reshape(-1, 3), axis=0))
    base_rgb = tuple(max(0, min(255, c + rng.randint(-10, 10))) for c in base_rgb)
    canvas = im.convert("RGBA")
    d = ImageDraw.Draw(canvas)
    # Erase old central glyph (keep the real oval ring near the card edges).
    d.rounded_rectangle([36, 58, W - 36, 258], radius=12, fill=base_rgb + (255,))
    # Erase old corner glyphs.
    d.rounded_rectangle([6, 4, 70, 74], radius=8, fill=base_rgb + (255,))
    d.rounded_rectangle([W - 70, H - 74, W - 6, H - 4], radius=8, fill=base_rgb + (255,))
    g = glyphs[symbol]
    gh = int(rng.randint(120, 142))
    # Slightly jitter the glyph position around card centre.
    gx = W // 2 + int(rng.randint(-6, 6))
    gy = 150 + int(rng.randint(-7, 7))
    _paste_glyph(canvas, g, gx, gy, gh)
    if symbol in ("6", "9"):
        _draw_underline(d, W // 2, max(gy + gh // 2 + 10, 224), width=84)
    _paste_glyph(canvas, g, 38, 36, 42)
    gr = g.resize((max(1, int(round(g.width * 42 / max(1, g.height)))), 42), Image.Resampling.LANCZOS).rotate(180)
    canvas.alpha_composite(gr, (W - 38 - gr.width // 2, H - 36 - gr.height // 2))
    out = canvas.convert("RGB")
    out = ImageEnhance.Brightness(out).enhance(rng.uniform(0.88, 1.10))
    out = ImageEnhance.Contrast(out).enhance(rng.uniform(0.92, 1.08))
    return out


def render_procedural_card(
    symbol: str,
    color: str,
    glyphs: dict[str, Image.Image],
    rng: random.Random,
    *,
    wild4_bg: str | None = None,
) -> Image.Image:
    """Render a standard game card face 220x310 for missing template symbols."""
    W, H = CARD_W, CARD_H
    canvas = Image.new("RGBA", (W, H), (248, 248, 248, 255))
    d = ImageDraw.Draw(canvas)

    if symbol == "wild":
        base = (248, 248, 248)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=26, fill=base + (255,))
        # subtle colored corner accents / border stripes
        stripe = tuple(min(255, int(c * rng.uniform(0.9, 1.1))) for c in CARD_RGB[rng.choice(STANDARD_COLORS)])
        d.rounded_rectangle([7, 7, W - 8, H - 8], radius=22, outline=stripe + (255,), width=5)
        _draw_wheel_icon(canvas, W // 2, H // 2, 84, 112)
        _draw_wheel_icon(canvas, 39, 39, 19, 20)
        tmp = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        _draw_wheel_icon(tmp, 32, 32, 28, 28)
        tmp = tmp.rotate(180, resample=Image.Resampling.BICUBIC)
        canvas.alpha_composite(tmp, (W - 39 - 32, H - 39 - 32))
        out = canvas.convert("RGB")
        out = ImageEnhance.Brightness(out).enhance(rng.uniform(0.90, 1.08))
        return out

    if symbol == "wild4":
        bg_key = wild4_bg or rng.choices(
            ["R", "Y", "K", "B", "W"], weights=[0.42, 0.22, 0.16, 0.12, 0.08]
        )[0]
        bg_rgb = {
            "R": (208, 34, 40),
            "Y": (238, 198, 34),
            "K": (32, 32, 34),
            "B": (32, 84, 180),
            "W": (244, 244, 240),
        }[bg_key]
        jit = tuple(int(max(0, min(255, c + rng.randint(-12, 12)))) for c in bg_rgb)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=26, fill=jit + (255,))
        # large white central oval
        d.ellipse([12, 24, W - 12, H - 28], fill=(250, 250, 250, 255))
        _draw_wild4_icon(canvas, W // 2, H // 2 + 2, scale=1.35)
        # black "+4" corner marks with white outline (visible on all bases)
        font = _font(48)
        d.text((8, 2), "+4", font=font, fill=(16, 16, 16, 255), stroke_width=3, stroke_fill=(250, 250, 250, 255))
        tmp = Image.new("RGBA", (96, 64), (0, 0, 0, 0))
        ImageDraw.Draw(tmp).text((6, 0), "+4", font=font, fill=(16, 16, 16, 255), stroke_width=3, stroke_fill=(250, 250, 250, 255))
        tmp = tmp.rotate(180, resample=Image.Resampling.BICUBIC)
        canvas.alpha_composite(tmp, (W - tmp.width - 2, H - tmp.height - 2))
        out = canvas.convert("RGB")
        out = ImageEnhance.Brightness(out).enhance(rng.uniform(0.88, 1.10))
        return out

    # Colored card (numbers / draw2 / reverse / skip) with glyph asset.
    if color not in CARD_RGB:
        color = rng.choice(STANDARD_COLORS)
    base = tuple(int(max(0, min(255, c + rng.randint(-14, 14)))) for c in CARD_RGB[color])
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=26, fill=base + (255,))
    # white oval ring + swirl arc (matches clean game card template layout)
    d.ellipse([16, 20, W - 16, H - 20], outline=(250, 250, 250, 255), width=8)
    d.arc([44, 44, W - 44, H - 44], start=205, end=335, fill=(252, 252, 252, 255), width=12)
    d.arc([44, 44, W - 44, H - 44], start=25, end=155, fill=(252, 252, 252, 255), width=12)

    if symbol in DIGIT_PROCEDURAL:
        g = glyphs[symbol]
        # center glyph, slightly larger; underline MUST be present for 6/9
        _paste_glyph(canvas, g, W // 2, 150, 128)
        if symbol in ("6", "9"):
            _draw_underline(d, W // 2, 228)
        _paste_glyph(canvas, g, 40, 38, 40)
        # bottom-right 180deg rotated corner glyph
        gr = g.resize((max(1, int(round(g.width * 40 / g.height))), 40), Image.Resampling.LANCZOS).rotate(180)
        canvas.alpha_composite(gr, (W - 40 - gr.width // 2, H - 38 - gr.height // 2))
    else:
        # Should not be reached for template-covered symbols here.
        raise ValueError(f"render_procedural_card called for non-procedural symbol {symbol}")

    out = canvas.convert("RGB")
    out = ImageEnhance.Brightness(out).enhance(rng.uniform(0.86, 1.12))
    out = ImageEnhance.Contrast(out).enhance(rng.uniform(0.90, 1.10))
    return out


def make_synthetic_top_v3(
    tile: Image.Image | None,
    bg: Image.Image,
    rng: random.Random,
    *,
    label_kind: str,
    distractors: list[Image.Image] | None = None,
) -> Image.Image:
    """v3 synthetic top crop: enlarged cards matching real 320-crop scale.

    Real 320x320 top crops show the top card ~170-215 px wide; v2 pasted at
    108-168 px which caused a strong scale domain gap on real r03/Gold cards.
    Rotation is uniform 0..360 deg with NO flips.
    """
    base = bg.resize((CANVAS, CANVAS), Image.Resampling.BICUBIC).copy()
    base = ImageEnhance.Brightness(base).enhance(rng.uniform(0.85, 1.15))
    base = ImageEnhance.Contrast(base).enhance(rng.uniform(0.90, 1.12))
    if label_kind == "background_only":
        return base
    for dist in distractors or []:
        _paste_card(base, dist, rng, size_range=(135, 200), center_jitter=28)
    if label_kind == "occluded":
        tile = tile.filter(ImageFilter.GaussianBlur(radius=rng.uniform(3.0, 7.0)))
        _paste_card(base, tile, rng, size_range=(150, 205), blur=rng.uniform(3.0, 7.0))
        cover = base.crop((CANVAS // 2 - 80, CANVAS // 2 + 10, CANVAS // 2 + 80, CANVAS))
        cover = cover.filter(ImageFilter.GaussianBlur(radius=4.0))
        base.paste(cover, (CANVAS // 2 - 80, CANVAS // 2 + 10))
        return base
    assert tile is not None
    _paste_card(
        base,
        tile,
        rng,
        size_range=(148, 216),
        center_jitter=24,
        edge_occlude=(rng.random() < 0.28),
    )
    return base


def extract_real_2_tiles_from_train_anim(
    recs: list[dict], captures_root: Path = CAPTURES_ROOT
) -> tuple[list[dict], list[dict]]:
    """Extract real symbol-2 card tiles from r01/r04/r05 animation frames.

    Only train rounds are searched; cap_000457/458 (r05 color-select animation)
    show a clear standalone yellow 2 card near upper-centre.  The white card
    border is detected programmatically (largest white rounded-rect component
    with card aspect in the upper search region), no manual boxes.
    """
    tiles: list[dict] = []
    rows: list[dict] = []
    seen = set()
    for rec in recs:
        if rec.get("round_id") not in TRAIN_ROUNDS:
            continue
        tc = rec.get("top_card") or {}
        if str(tc.get("symbol")) != "2":
            continue
        color = str(tc.get("color", "Y"))
        if color not in STANDARD_COLORS:
            color = "Y"
        iid = str(rec["image_id"])
        if iid in seen:
            continue
        img_path = captures_root / str(rec["image_path"])
        if not img_path.exists():
            continue
        with Image.open(img_path) as im0:
            im = im0.convert("RGB")
        if im.size != (S.CANVAS_W, S.CANVAS_H):
            continue
        arr = np.asarray(im)
        hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
        x0, y0, x1, y1 = 860, 40, 1120, 360
        sub = hsv[y0:y1, x0:x1]
        white = ((sub[..., 2] > 175) & (sub[..., 1] < 75)).astype(np.uint8)
        m = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        n, _lab, st, _cent = cv2.connectedComponentsWithStats(m, 8)
        best = None
        for k in range(1, n):
            x, y, w, h, area = (int(v) for v in st[k])
            if not (70 <= w <= 220 and 110 <= h <= 280 and 0.35 <= w / max(1, h) <= 0.9):
                continue
            if best is None or area > best[0]:
                best = (area, x, y, w, h)
        if best is None:
            continue
        _area, x, y, w, h = best
        bx0, by0 = max(0, x0 + x - 4), max(0, y0 + y - 4)
        bx1, by1 = min(im.width, x0 + x + w + 4), min(im.height, y0 + y + h + 4)
        tile = im.crop((bx0, by0, bx1, by1))
        if tile.width < 70 or tile.height < 110:
            continue
        seen.add(iid)
        tiles.append(
            {
                "_image": tile,
                "color": color,
                "symbol": "2",
                "source_kind": "real_top_train_animation",
                "image_id": iid,
                "round_id": rec.get("round_id"),
                "visible_box": [bx0, by0, bx1 - bx0, by1 - by0],
                "tile_width": tile.width,
                "tile_height": tile.height,
            }
        )
        # Also emit a 320x320 card-centred real top training crop.
        cx, cy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        side = 320
        cx0 = int(round(cx - side / 2.0))
        cy0 = int(round(cy - side / 2.0))
        cx0 = max(0, min(S.CANVAS_W - side, cx0))
        cy0 = max(0, min(S.CANVAS_H - side, cy0))
        crop = im.crop((cx0, cy0, cx0 + side, cy0 + side))
        rows.append(
            {
                "_crop_image": crop,
                "split": "train",
                "source": "real_top_train_animation_symbol2",
                "color": color,
                "symbol": "2",
                "round_id": rec["round_id"],
                "image_id": iid,
                "image_path": rec["image_path"],
                "scene": "animation_symbol2",
                "source_box": [cx0, cy0, side, side],
                "gate_effective_color": color,
                "teacher_top_card": tc,
                "original_gate_effective_color": rec.get("draft_meta", {}).get("fusion", {}).get("vision_gate_effective_color"),
                "audit_note": "r05 standalone yellow 2 card visible upper-centre; gate color wheel frame",
            }
        )
    return tiles, rows


def build_top_v3_dataset(
    out_dir: str | Path | None = None,
    *,
    fused_path: Path = FUSED_DRAFT,
    captures_root: Path = CAPTURES_ROOT,
    seed: int = 20261220,
    n_synth_train: int = 2400,
    n_synth_val: int = 420,
) -> dict:
    out_dir = Path(out_dir) if out_dir else DEFAULT_OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    recs = load_fused(fused_path)

    hand_manifest = ROOT / "runs/track_a_v1_train_20261218/dataset/hand_train.jsonl"
    hand_rows = _load_manifest(hand_manifest)
    real_templates, tile_skip = extract_full_card_templates(hand_rows, captures_root)
    glyph_assets, glyph_meta = extract_glyph_assets(hand_rows, captures_root)
    real2_tiles, real2_top_rows = extract_real_2_tiles_from_train_anim(recs, captures_root)

    # Save glyph assets (audit preview).
    asset_dir = out_dir / "glyph_assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    for sym, g in glyph_assets.items():
        g.save(asset_dir / f"glyph_{sym}.png")

    tiles_by_symbol: dict[str, list[dict]] = defaultdict(list)
    for t in real_templates:
        tiles_by_symbol[t["symbol"]].append({**t, "source_kind": "real_template"})
    for t in real2_tiles:
        tiles_by_symbol["2"].append(t)

    rng_tiles = random.Random(seed + 7)
    for sym in PROCEDURAL_SYMBOLS:
        cols = ["WILD"] if sym in ("wild", "wild4") else list(STANDARD_COLORS)
        for ci, col in enumerate(cols):
            variants = 2 if sym in ("wild", "wild4") else 1
            for vi in range(variants):
                img = render_procedural_card(sym, col, glyph_assets, rng_tiles)
                tiles_by_symbol[sym].append(
                    {
                        "_image": img,
                        "color": col,
                        "symbol": sym,
                        "source_kind": "procedural_face",
                        "image_id": f"proc_{sym}_{col}_{vi}",
                        "round_id": "synthetic_r01_r04_r05",
                    }
                )
    # Hybrid digit cards: real r01/r04/r05 template card artwork + extracted glyph.
    hybrid_by_symbol: dict[str, list[dict]] = defaultdict(list)
    hybrid_templates = [t for t in real_templates if t["symbol"] in ("1", "3", "4", "5", "7", "8")]
    if hybrid_templates:
        for sym in DIGIT_PROCEDURAL:
            for col in STANDARD_COLORS:
                for vi in range(4):
                    tpl = hybrid_templates[rng_tiles.randrange(len(hybrid_templates))]
                    img = render_hybrid_digit_card(sym, col, glyph_assets, tpl["_image"], rng_tiles)
                    rec = {
                        "_image": img,
                        "color": col,
                        "symbol": sym,
                        "source_kind": "hybrid_real_face",
                        "image_id": f"hybrid_{sym}_{col}_{vi}_{tpl['image_id']}",
                        "round_id": "synthetic_r01_r04_r05",
                    }
                    tiles_by_symbol[sym].append(rec)
                    hybrid_by_symbol[sym].append(rec)
    all_tiles = [t for sym in S.SYMBOL_VALUES if sym != "UNKNOWN" for t in tiles_by_symbol.get(sym, [])]

    top_real_rows, top_meta = extract_top_real_rows_v2(recs, captures_root)
    top_real_rows.extend(real2_top_rows)
    # Audit train wild/wild4 rows.
    kept_train, dropped_audit = [], {}
    for r in top_real_rows:
        if r["split"] == "train" and r["symbol"] in ("wild", "wild4"):
            if r["image_id"] in AUDIT_DROPPED:
                dropped_audit[r["image_id"]] = AUDIT_DROPPED[r["image_id"]]
                continue
            allowed = WILD_TRAIN_CLEAN if r["symbol"] == "wild" else WILD4_TRAIN_CLEAN
            if r["image_id"] not in allowed:
                raise RuntimeError(f"unaudited wild train row {r['image_id']} {r['symbol']}")
        kept_train.append(r)
    top_real_rows = kept_train
    top_real_rows.sort(key=lambda r: (r["split"], r["round_id"], r["image_id"]))

    for r in top_real_rows:
        rel = Path("crops/real") / r["split"] / f"{r['image_id']}.png"
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        r["_crop_image"].save(dst, compress_level=3)
        r["crop_rel"] = str(rel)
    real_train = [r for r in top_real_rows if r["split"] == "train"]
    real_val = [r for r in top_real_rows if r["split"] == "val"]

    def _synth_split(split: str, total: int, n_unknown: int, bg_seed: int, gen_seed: int) -> tuple[list[dict], dict]:
        rng = random.Random(gen_seed)
        rounds = TRAIN_ROUNDS if split == "train" else VAL_ROUNDS
        bg_pool = load_real_background_pool(recs, rounds, captures_root, seed=bg_seed)
        if not bg_pool:
            raise RuntimeError("empty background pool")
        avail = [s for s in S.SYMBOL_VALUES if s != "UNKNOWN"]
        for s in avail:
            if not tiles_by_symbol.get(s):
                raise RuntimeError(f"empty symbol class in {split}: {s}")
        # Explicit balanced allocation: equal count for every definite symbol,
        # with procedural missing symbols slightly upweighted (1.25x) to cover
        # unseen fonts/artwork.
        weights = {s: (1.25 if s in PROCEDURAL_SYMBOLS else 1.0) for s in avail}
        wsum = sum(weights.values())
        per_sym = {s: max(40, int(round(total * weights[s] / wsum))) for s in avail}
        rows: list[dict] = []
        idx = 0
        synth_dir = out_dir / "crops/synth" / split
        synth_dir.mkdir(parents=True, exist_ok=True)
        for sym in avail:
            for _ in range(per_sym[sym]):
                t = tiles_by_symbol[sym][rng.randrange(len(tiles_by_symbol[sym]))]
                tile = t["_image"]
                color = t["color"]
                tile_kind = "real_template" if sym not in PROCEDURAL_SYMBOLS else "procedural_or_hybrid_face"
                tile_id = str(t["image_id"])
                tile_src_color = t["color"]
                recolored = False
                if sym in PROCEDURAL_SYMBOLS:
                    real_sym_tiles = [tt for tt in tiles_by_symbol[sym] if tt.get("source_kind") == "real_top_train_animation"]
                    if sym in DIGIT_PROCEDURAL and real_sym_tiles and rng.random() < 0.50:
                        # Real game artwork tile (2 only, r05 animation train frames).
                        rt = real_sym_tiles[rng.randrange(len(real_sym_tiles))]
                        color = rt["color"]
                        tile = rt["_image"]
                        tile_kind = "real_top_train_animation"
                        tile_id = str(rt["image_id"])
                        tile_src_color = rt["color"]
                        if rng.random() < 0.40:
                            color = rng.choice(STANDARD_COLORS)
                            tile = recolor_tile_hue(rt["_image"], color, rng)
                            recolored = True
                    elif sym in DIGIT_PROCEDURAL and hybrid_by_symbol.get(sym) and rng.random() < 0.65:
                        ht = hybrid_by_symbol[sym][rng.randrange(len(hybrid_by_symbol[sym]))]
                        color = ht["color"]
                        tile = render_hybrid_digit_card(sym, color, glyph_assets, ht["_image"].resize((187, 263)), rng)
                        tile_kind = "hybrid_digit_face"
                        tile_id = str(ht["image_id"])
                        tile_src_color = ht["color"]
                    else:
                        # Re-render procedural faces with fresh jitter/params.
                        color = "WILD" if sym in ("wild", "wild4") else rng.choice(STANDARD_COLORS)
                        tile = render_procedural_card(sym, color, glyph_assets, rng)
                        tile_kind = "procedural_face"
                        tile_id = f"proc_{sym}_{color}_{gen_seed}"
                        tile_src_color = color
                else:
                    if color in STANDARD_COLORS and rng.random() < 0.72:
                        color = STANDARD_COLORS[rng.randrange(len(STANDARD_COLORS))]
                        tile = recolor_tile_hue(tile, color, rng)
                        recolored = True
                dists = []
                if all_tiles and rng.random() < 0.85:
                    # Real top cards sit on a pile: paste 2-4 undercards close
                    # to centre so corners/borders peek out around the target.
                    for _d in range(rng.randint(2, 4)):
                        dt = all_tiles[rng.randrange(len(all_tiles))]["_image"]
                        if dt is not tile:
                            dists.append(dt)
                bg = bg_pool[rng.randrange(len(bg_pool))]
                img = make_synthetic_top_v3(tile, bg, rng, label_kind="card", distractors=dists)
                rel = Path("crops/synth") / split / f"syn_{split}_{idx:05d}_{sym}.png"
                img.save(out_dir / rel, compress_level=3)
                rows.append(
                    {
                        "crop_rel": str(rel),
                        "split": split,
                        "source": "synthetic_top_card_v3",
                        "color": color,
                        "symbol": sym,
                        "round_id": "synthetic_" + split,
                        "image_id": f"syn_{split}_{idx:05d}",
                        "seed": gen_seed,
                        "source_symbol_tile": sym,
                        "source_tile_kind": tile_kind,
                        "source_tile_image_id": tile_id,
                        "source_tile_color": tile_src_color,
                        "tile_recolored": recolored,
                    }
                )
                idx += 1
        for k in range(n_unknown):
            bg = bg_pool[rng.randrange(len(bg_pool))]
            if k % 2 == 0:
                kind = "background_only"
                img = make_synthetic_top_v3(None, bg, rng, label_kind="background_only")
            else:
                kind = "occluded"
                t = all_tiles[rng.randrange(len(all_tiles))]
                img = make_synthetic_top_v3(t["_image"], bg, rng, label_kind="occluded")
            rel = Path("crops/synth") / split / f"syn_{split}_{idx:05d}_UNKNOWN.png"
            img.save(out_dir / rel, compress_level=3)
            rows.append(
                {
                    "crop_rel": str(rel),
                    "split": split,
                    "source": "synthetic_top_negative_v3",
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
            "rotation": "uniform 0..360 deg; NO horizontal/vertical flip",
            "procedural_symbols": list(PROCEDURAL_SYMBOLS),
            "hybrid_digit_variants": {k: len(v) for k, v in hybrid_by_symbol.items()},
        }
        return rows, meta

    synth_train, synth_train_meta = _synth_split("train", n_synth_train, 300, seed + 11, seed + 101)
    synth_val, synth_val_meta = _synth_split("val", n_synth_val, 60, seed + 22, seed + 202)

    # Leakage guards.
    for rows in (real_train, real_val, synth_train, synth_val):
        for r in rows:
            if r["round_id"] in HOLDOUT_ROUNDS:
                raise RuntimeError(f"holdout leaked: {r['image_id']}")
            if "uno_duo_g" in str(r["image_id"]) or "data/screenshots" in str(r.get("image_path", "")):
                raise RuntimeError(f"gold leaked: {r['image_id']}")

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

    train_all = real_train + synth_train
    val_all = real_val + synth_val
    train_syms = Counter(r["symbol"] for r in train_all)
    val_syms = Counter(r["symbol"] for r in val_all)
    missing_train = [s for s in S.SYMBOL_VALUES if train_syms[s] == 0]
    missing_val = [s for s in S.SYMBOL_VALUES if val_syms[s] == 0]
    if missing_train or missing_val:
        raise RuntimeError(f"empty symbol classes: train={missing_train} val={missing_val}")
    template_syms = sorted(s for s in S.SYMBOL_VALUES if s != "UNKNOWN" and any(t["source_kind"] == "real_template" for t in tiles_by_symbol[s]))
    missing_template_symbols = [s for s in S.SYMBOL_VALUES if s != "UNKNOWN" and s not in template_syms]
    summary = {
        "model_name": "top_card_cls_v3",
        "crop_box": [730, 310, 320, 320],
        "input_size": [160, 160],
        "dataset_dir": str(out_dir),
        "train_real": _stats(real_train),
        "val_real": _stats(real_val),
        "train_synth": _stats(synth_train),
        "val_synth": _stats(synth_val),
        "train_all_symbols": dict(sorted(train_syms.items())),
        "val_all_symbols": dict(sorted(val_syms.items())),
        "all_16_symbol_coverage": {"symbols": list(S.SYMBOL_VALUES), "train_counts": {s: int(train_syms[s]) for s in S.SYMBOL_VALUES}, "val_counts": {s: int(val_syms[s]) for s in S.SYMBOL_VALUES}, "empty_train": missing_train, "empty_val": missing_val},
        "template_policy": {
            "n_real_templates": len(real_templates),
            "real_template_symbols": template_syms,
            "missing_template_symbols": missing_template_symbols,
            "procedural_supplement_symbols": list(PROCEDURAL_SYMBOLS),
            "procedural_digits_glyph_assets": glyph_meta,
            "real_symbol2_train_animation_tiles": [
                {"image_id": t["image_id"], "round_id": t["round_id"], "color": t["color"], "size": [t["tile_width"], t["tile_height"]], "visible_box": t["visible_box"]}
                for t in real2_tiles
            ],
            "procedural_faces_cover_all_16_in_train": True,
            "narrow_strips_admitted": 0,
            "narrow_strips_total_points": 0,
        },
        "wild_train_audit": {
            "dropped_train_rows": dropped_audit,
            "kept_wild_train_ids": sorted(WILD_TRAIN_CLEAN),
            "kept_wild4_train_ids": sorted(WILD4_TRAIN_CLEAN),
            "val_rows_filtered": False,
            "reason": "train-only visual audit removed teacher-label noise; r03 val untouched",
        },
        "top_real_extract_meta": top_meta,
        "tile_extract_skipped": tile_skip,
        "synth_train_meta": synth_train_meta,
        "synth_val_meta": synth_val_meta,
        "leakage_guards": {"r02_used": False, "gold43_used": False, "templates_source_rounds": list(TRAIN_ROUNDS)},
        "flip_policy": "no horizontal/vertical flip anywhere; 0..360 rotation",
    }
    (out_dir / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    # Preview sheet for audit.
    try:
        _save_procedural_preview(out_dir / "procedural_preview.png", glyph_assets, seed=seed)
    except Exception:
        pass
    return summary


def _save_procedural_preview(path: Path, glyphs: dict[str, Image.Image], seed: int = 0) -> None:
    rng = random.Random(seed)
    cards = []
    for sym in PROCEDURAL_SYMBOLS:
        cols = ["WILD"] if sym in ("wild", "wild4") else list(STANDARD_COLORS)
        for col in cols:
            cards.append((f"{sym}/{col}", render_procedural_card(sym, col, glyphs, rng)))
    for sym in ("wild", "wild4"):
        for bg in (["R", "Y", "K", "B"] if sym == "wild4" else [None]):
            cards.append((f"{sym}/{bg}", render_procedural_card(sym, "WILD", glyphs, rng, wild4_bg=bg)))
    cols = 5
    cw, ch = 230, 340
    sheet = Image.new("RGB", (cols * cw, ((len(cards) + cols - 1) // cols) * ch), (240, 240, 240))
    d = ImageDraw.Draw(sheet)
    for i, (tag, im) in enumerate(cards):
        x, y = (i % cols) * cw + 5, (i // cols) * ch + 5
        sheet.paste(im, (x, y))
        d.text((x + 4, y + 316), tag, fill=(0, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--n-synth-train", type=int, default=2400)
    ap.add_argument("--n-synth-val", type=int, default=420)
    args = ap.parse_args()
    s = build_top_v3_dataset(args.out_dir, seed=args.seed, n_synth_train=args.n_synth_train, n_synth_val=args.n_synth_val)
    print(json.dumps({k: s[k] for k in ("train_real", "val_real", "train_synth", "val_synth", "train_all_symbols", "all_16_symbol_coverage", "template_policy")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
