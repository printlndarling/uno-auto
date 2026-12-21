"""Lightweight global table context for the fixed 1706x960 UNO Duo layout.

Perception blocks (all pure numpy/PIL/OpenCV, reuse existing classifiers via
an injected teammate callback):
  1. top-centre teammate open hand (small fan) -> count/cards/colors;
  2. left/right opponent card-back fan counts (danger zone 1-3 calibrated)
     + UNO alert heuristics;
  3. active seat from four avatar timer glow rings (self/right/top/left);
  4. top-left match countdown MM:SS -> countdown_s (multi-font template OCR).

Read-only perception: never touches the device.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Fixed layout coordinates (1706x960 canvas).
TEAMMATE_HAND_ROI = (760, 85, 1215, 315)  # x0, y0, x1, y1
SIDE_ROIS = {
    "left": (35, 340, 395, 690),
    "right": (1280, 325, 1545, 700),
}
FAN_AXES = {
    "left": np.array([0.91, -0.42], dtype=np.float32),
    "right": np.array([0.55, 0.835], dtype=np.float32),
}
ACTIVE_CENTERS = {
    "left": (145, 378),
    "top": (625, 128),
    "right": (1560, 380),
}
SELF_STRIP_ROI = (240, 668, 141, 31)
SELF_AVATAR_CENTER = (310, 790)
COUNTDOWN_ROI = (145, 20, 300, 90)
UNO_ALERT_ROIS = {
    "left": (120, 360, 220, 170),
    "right": (1366, 360, 220, 170),
}

def _font_candidates() -> tuple[str, ...]:
    """Font paths from UNO_COUNTDOWN_FONT_PATHS env plus system/user defaults."""
    env_paths = tuple(
        p for p in os.environ.get("UNO_COUNTDOWN_FONT_PATHS", "").split(os.pathsep) if p
    )
    inter_dir = Path.home() / ".local" / "share" / "fonts" / "Inter"
    return env_paths + (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        str(inter_dir / "Inter-ExtraBold.otf"),
        str(inter_dir / "Inter-Black.otf"),
        str(inter_dir / "Inter-Bold.otf"),
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
        "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf",
    )


_FONT_CANDIDATES = _font_candidates()


def _warm_mask(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Warm yellow + red timer-ring thresholds shared by all four seats."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    rmb = cv2.subtract(r, b)
    gmb = cv2.subtract(g, b)
    rmg = cv2.subtract(r, g)
    yellow = (
        (r > 165) & (g > 115) & (b < 125) & (rmb > 65)
        & (gmb > 25) & (cv2.subtract(g, r) <= 15)
    )
    red = (r > 150) & (g < 155) & (b < 105) & (rmb > 80) & (rmg > 35)
    return yellow, red


def _norm_glyph(arr: np.ndarray, h: int = 32, w: int = 32) -> np.ndarray:
    ys, xs = np.where(arr > 0)
    if len(xs) == 0:
        return np.zeros((h, w), dtype=np.float32)
    a = arr[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32) / 255.0
    hh, ww = a.shape
    nw = max(1, min(w, int(round(ww * h / max(1, hh)))))
    r = cv2.resize(a, (nw, h), interpolation=cv2.INTER_AREA)
    out = np.zeros((h, w), dtype=np.float32)
    x = (w - nw) // 2
    out[:, x:x + nw] = r
    out -= out.mean()
    n = float(np.linalg.norm(out))
    return out / (n + 1e-6)


@lru_cache(maxsize=1)
def _countdown_templates() -> dict[str, np.ndarray]:
    tpl: dict[str, list[np.ndarray]] = {}
    for path in _FONT_CANDIDATES:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, 48)
        except Exception:
            continue
        for ch in "0123456789":
            im = Image.new("L", (80, 80), 0)
            ImageDraw.Draw(im).text((10, 5), ch, font=font, fill=255)
            arr = np.asarray(im)
            ys, xs = np.where(arr > 32)
            if len(xs) == 0:
                continue
            tpl.setdefault(ch, []).append(
                _norm_glyph(arr[ys.min():ys.max() + 1, xs.min():xs.max() + 1])
            )
    return {k: np.stack(v) for k, v in tpl.items()}


def read_countdown(rgb: np.ndarray) -> tuple[Optional[int], Optional[str], dict[str, Any]]:
    """Template-match top-left MM:SS countdown; returns (seconds, text, debug)."""
    x, y, w, h = COUNTDOWN_ROI
    sub = rgb[y:y + h, x:x + w]
    r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
    mask = (
        (r > 150) & (g > 90) & (cv2.subtract(r, b) > 70)
        & (cv2.subtract(g, b) > 35) & (cv2.subtract(g, r) <= 20)
    ).astype(np.uint8)
    n, lab, st, _cen = cv2.connectedComponentsWithStats(mask, 8)
    comps: list[tuple[int, int, int, int]] = []
    for k in range(1, n):
        cx, cy, cw, ch, area = (int(v) for v in st[k])
        if area < 80 or ch < 20:
            continue
        if cx >= 170:  # exclude right-side icons / labels inside the wide ROI
            continue
        comps.append((cx, cy, cw, ch))
    comps.sort(key=lambda z: z[0])
    templates = _countdown_templates()
    digits: list[str] = []
    for cx, cy, cw, ch in comps:
        comp = (lab[cy:cy + ch, cx:cx + cw] > 0).astype(np.uint8) * 255
        ng = _norm_glyph(comp)
        best_ch, best_score = "?", -1.0
        for ch_key, ts in templates.items():
            score = float(np.max(np.sum(ts * ng, axis=(1, 2))))
            if score > best_score:
                best_ch, best_score = ch_key, score
        digits.append(best_ch)
    text = "".join(digits)
    dbg = {
        "text": text or None,
        "bbox": [x, y, w, h] if comps else None,
        "glyph_count": len(comps),
    }
    if len(digits) != 4 or any(d == "?" for d in digits):
        return None, (text or None), dbg
    mm, ss = int(text[:2]), int(text[2:])
    if ss >= 60 or mm >= 100:
        return None, text, dbg
    return mm * 60 + ss, f"{mm:02d}:{ss:02d}", dbg


@lru_cache(maxsize=8)
def _active_geom(seat: str, h: int, w: int) -> tuple[int, int, int, int, np.ndarray]:
    cx, cy = ACTIVE_CENTERS[seat]
    x0, x1 = max(0, cx - 130), min(w, cx + 130)
    y0, y1 = max(0, cy - 130), min(h, cy + 130)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx, dy = xx - cx, yy - cy
    d = np.maximum(np.abs(dx), np.abs(dy))
    mask = (d >= 92) & (d <= 126)
    mask &= ~((dx > 25) & (dy < -25))  # exclude upper-right trophy
    mask &= (dy < 80)                    # exclude bottom nameplate
    return x0, y0, x1, y1, np.ascontiguousarray(mask)


def read_active_seat(rgb: np.ndarray) -> tuple[str, dict[str, Any]]:
    """Active seat from avatar timer glow rings (warm yellow/red annulus)."""
    H, W = rgb.shape[:2]
    counts: dict[str, int] = {}
    for seat in ACTIVE_CENTERS:
        x0, y0, x1, y1, mask = _active_geom(seat, H, W)
        sub = rgb[y0:y1, x0:x1]
        yel, red = _warm_mask(sub)
        counts[seat] = int(((yel | red) & mask).sum())
    sx, sy, sw, sh = SELF_STRIP_ROI
    strip = rgb[sy:sy + sh, sx:sx + sw]
    syel, sred = _warm_mask(strip)
    self_strip = int((syel | sred).sum())
    counts["self_strip"] = self_strip
    best_seat, best_val = max(
        ((s, counts[s]) for s in ACTIVE_CENTERS), key=lambda kv: kv[1]
    )
    if best_val >= 4000:
        active = best_seat
    elif self_strip >= 200:
        active = "self"
    else:
        active = "unknown"
    dbg = {
        "counts": counts,
        "active_seat": active,
        "centers": {**ACTIVE_CENTERS, "self": SELF_AVATAR_CENTER},
        "ring_radius": [92, 126],
    }
    return active, dbg


@lru_cache(maxsize=4)
def _side_geom(side: str) -> tuple[int, int, int, int, np.ndarray, np.ndarray]:
    x0, y0, x1, y1 = SIDE_ROIS[side]
    h, w = y1 - y0, x1 - x0
    yy, xx = np.mgrid[y0:y1, x0:x1]
    if side == "right":
        region = ~((xx >= 1440) & (yy <= 528)) & ~((xx >= 1435) & (yy >= 665))
    else:
        region = ~((xx < 275) & (yy < 510)) & ~((xx < 170) & (yy > 650))
    axis = FAN_AXES[side]
    tgrid = (xx.astype(np.float32) * axis[0] + yy.astype(np.float32) * axis[1])
    return x0, y0, x1, y1, np.ascontiguousarray(region), tgrid


def read_side_count(rgb: np.ndarray, side: str) -> tuple[int, dict[str, Any]]:
    """Count side opponent card backs via red-oval density peaks along fan axis."""
    x0, y0, x1, y1, region, tgrid = _side_geom(side)
    sub = rgb[y0:y1, x0:x1]
    h, w = sub.shape[:2]
    r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
    red = (
        (r > 115) & (g < 115) & (b < 115)
        & (cv2.subtract(r, g) > 45) & (cv2.subtract(r, b) > 45) & region
    )
    axis = FAN_AXES[side]
    t = tgrid[red]
    dbg: dict[str, Any] = {
        "roi": [x0, y0, w, h],
        "axis": [float(axis[0]), float(axis[1])],
        "peaks": [],
    }
    if t.size < 30:
        return 0, dbg
    lo, hi = int(t.min()), int(t.max())
    hist, _ = np.histogram(t, bins=np.arange(lo, hi + 2))
    hist = hist.astype(np.float32)
    sigma = 12
    k = np.arange(-36, 37)
    ker = np.exp(-0.5 * (k / sigma) ** 2)
    ker /= ker.sum()
    sm = np.convolve(hist, ker, mode="same")
    thr = float(sm.max()) * 0.36
    peaks: list[int] = []
    for i in range(1, len(sm) - 1):
        if sm[i] >= thr and sm[i] >= sm[i - 1] and sm[i] > sm[i + 1]:
            if peaks and i - peaks[-1] < 28:
                if sm[i] > sm[peaks[-1]]:
                    peaks[-1] = i
            else:
                peaks.append(i)
    # Convert 1-D axis peaks back to an approximate pixel point for overlays.
    pts = []
    perp = (-float(axis[1]), float(axis[0]))
    for p in peaks:
        tp = lo + p
        # approximate using ROI centre perpendicular coordinate
        cx_roi, cy_roi = x0 + w / 2.0, y0 + h / 2.0
        s0 = cx_roi * perp[0] + cy_roi * perp[1]
        px = tp * axis[0] + s0 * perp[0]
        py = tp * axis[1] + s0 * perp[1]
        pts.append([int(round(px)), int(round(py))])
    dbg["peaks"] = pts
    return len(peaks), dbg


def read_uno_alert(rgb: np.ndarray, side: str) -> tuple[bool, dict[str, Any]]:
    """Heuristic bright-yellow UNO banner/glyph alert around side avatar."""
    x, y, w, h = UNO_ALERT_ROIS[side]
    sub = rgb[y:y + h, x:x + w]
    r, g, b = sub[..., 0], sub[..., 1], sub[..., 2]
    yel = (
        (r > 185) & (g > 140) & (b < 120)
        & (cv2.subtract(r, b) > 85) & (cv2.subtract(g, b) > 50)
        & (cv2.subtract(g, r) <= 18)
    ).astype(np.uint8)
    n, _lab, st, _cen = cv2.connectedComponentsWithStats(yel, 8)
    total = int(yel.sum())
    # Calibrated on live 100707 + g38/g09: the real yellow "UNO" text is three
    # separate glyph components (area ~350-1800, ~28-70px square, y 35-140).
    # The active-seat timer ring is one huge blob (area 4000+, 80-150px wide)
    # which previously satisfied the loose count rule and caused continuous
    # false UNO alerts while opponents held 3-5 cards.
    letter_areas: list[int] = []
    components: list[dict[str, int]] = []
    for k in range(1, n):
        xx, yy, ww, hh, area = (int(v) for v in st[k])
        if area < 60:
            continue
        components.append({
            "x": xx, "y": yy, "w": ww, "h": hh, "area": area,
        })
        if (350 <= area <= 1800 and 28 <= ww <= 70 and 28 <= hh <= 70
                and 35 <= yy <= 140):
            letter_areas.append(area)
    alert = bool(len(letter_areas) >= 3)
    return alert, {
        "roi": [x, y, w, h], "yellow_pixels": total,
        "components": len(components), "letter_components": len(letter_areas),
        "letter_areas": letter_areas, "alert": alert,
    }


class TableContextExtractor:
    """Extract lightweight global table context from one 1706x960 RGB frame."""

    def __init__(self) -> None:
        self.last_debug: dict[str, Any] = {}

    def extract(
        self,
        rgb: np.ndarray,
        *,
        teammate_classifier: Optional[Callable[[np.ndarray], dict[str, Any]]] = None,
        include_teammate: bool = True,
    ) -> dict[str, Any]:
        import time as _time

        t0 = _time.perf_counter()
        countdown_s, countdown_text, cd_dbg = read_countdown(rgb)
        t_cd = _time.perf_counter()
        active_seat, active_dbg = read_active_seat(rgb)
        t_act = _time.perf_counter()
        left_count, left_dbg = read_side_count(rgb, "left")
        right_count, right_dbg = read_side_count(rgb, "right")
        left_alert, left_alert_dbg = read_uno_alert(rgb, "left")
        right_alert, right_alert_dbg = read_uno_alert(rgb, "right")
        t_sides = _time.perf_counter()

        teammate_count = 0
        teammate_cards: list[str] = []
        teammate_colors: list[str] = []
        teammate_boxes: list[list[int]] = []
        teammate_dbg: dict[str, Any] = {"boxes": [], "labels": []}
        if include_teammate and teammate_classifier is not None:
            try:
                tm = teammate_classifier(rgb) or {}
                teammate_cards = list(tm.get("cards") or [])
                teammate_colors = list(tm.get("colors") or [])
                teammate_boxes = [list(b) for b in (tm.get("boxes") or [])]
                teammate_count = int(tm.get("count", len(teammate_cards)))
                if teammate_count == 0 and teammate_cards:
                    teammate_count = len(teammate_cards)
                teammate_dbg = {
                    "boxes": teammate_boxes,
                    "labels": teammate_cards,
                    "colors": teammate_colors,
                    **{k: v for k, v in tm.items() if k not in ("cards", "colors", "boxes")},
                }
            except Exception as exc:
                teammate_dbg = {"error": str(exc), "boxes": []}
        t_tm = _time.perf_counter()

        out: dict[str, Any] = {
            "teammate_count": int(teammate_count),
            "teammate_cards": teammate_cards,
            "teammate_colors": teammate_colors,
            "left_opponent_count": int(left_count),
            "right_opponent_count": int(right_count),
            "left_uno_alert": bool(left_alert),
            "right_uno_alert": bool(right_alert),
            "active_seat": active_seat,
            "countdown_s": countdown_s,
            "countdown_text": countdown_text,
            "debug": {
                "teammate": teammate_dbg,
                "left_count": left_dbg,
                "right_count": right_dbg,
                "left_alert": left_alert_dbg,
                "right_alert": right_alert_dbg,
                "active": active_dbg,
                "countdown": cd_dbg,
                "ms": {
                    "countdown": round((t_cd - t0) * 1000.0, 3),
                    "active_seat": round((t_act - t_cd) * 1000.0, 3),
                    "sides": round((t_sides - t_act) * 1000.0, 3),
                    "teammate": round((t_tm - t_sides) * 1000.0, 3),
                    "total": round((t_tm - t0) * 1000.0, 3),
                },
            },
        }
        self.last_debug = out
        return out


def extract_table_context(
    rgb: np.ndarray,
    *,
    teammate_classifier: Optional[Callable[[np.ndarray], dict[str, Any]]] = None,
    include_teammate: bool = True,
) -> dict[str, Any]:
    return TableContextExtractor().extract(
        rgb, teammate_classifier=teammate_classifier, include_teammate=include_teammate
    )


def format_battlefield_line(ctx: dict[str, Any]) -> str:
    """Format one-line Chinese battlefield summary for terminal/replay logs."""
    counts = ctx.get("opponent_counts") or {}
    if not counts:
        if ctx.get("left_opponent_count") is not None:
            counts = {"left": ctx.get("left_opponent_count"), "right": ctx.get("right_opponent_count")}
    tm_n = ctx.get("teammate_count", 0)
    tm_cols = ctx.get("teammate_colors") or []
    cols_txt = ""
    if tm_cols:
        from collections import Counter
        from uno_engine.cards import COLORS
        c = Counter(tm_cols)
        cn = {"R": "红", "Y": "黄", "G": "绿", "B": "蓝", "WILD": "万能"}
        cols_txt = "[" + ",".join(f"{cn.get(k, k)}{v}" for k, v in c.items()) + "]"
    secs = ctx.get("countdown_s")
    if secs is None:
        cd = "??:??"
    else:
        secs = max(0, int(secs))
        cd = f"{secs // 60:02d}:{secs % 60:02d}"
    tm_txt = f"{tm_n}张{cols_txt}" if tm_cols else f"{tm_n}张"
    direction_raw = str(
        ctx.get("play_direction_raw", ctx.get("play_direction", "ccw")) or ""
    ).lower()
    if (bool(ctx.get("direction_pending"))
            or str(ctx.get("direction_status") or "").lower() == "pending"
            or direction_raw in ("pending", "unknown")):
        left_n = counts.get("left")
        right_n = counts.get("right")
        return (
            f"[战场] 待确认 | 左:{left_n if left_n is not None else '?'}张 | "
            f"右:{right_n if right_n is not None else '?'}张 | 队友:{tm_txt} | 余:{cd}"
        )
    direction = "逆时针" if str(ctx.get("play_direction", "ccw")) == "ccw" else "顺时针"
    next_opp = ctx.get("next_opponent") or ("right" if direction == "逆时针" else "left")
    prev_opp = ctx.get("prev_opponent") or ("left" if direction == "逆时针" else "right")
    seat_cn = {"right": "右", "left": "左", "top": "队友", "self": "己"}
    next_cn = seat_cn.get(next_opp, next_opp)
    prev_cn = seat_cn.get(prev_opp, prev_opp)
    next_n = counts.get(next_opp)
    prev_n = counts.get(prev_opp)
    next_txt = f"{next_n}张!" if next_n is not None and int(next_n) <= 2 else (
        f"{next_n}张" if next_n is not None else "?"
    )
    prev_txt = f"{prev_n}张" if prev_n is not None else "?"
    return (
        f"[战场] {direction} | 下家({next_cn}):{next_txt} | 队友:{tm_txt} | "
        f"上家({prev_cn}):{prev_txt} | 余:{cd}"
    )
