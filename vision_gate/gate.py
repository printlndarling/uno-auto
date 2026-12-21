"""Deterministic OpenCV/HSV-style front-end gate for 1706x960 UNO captures.

Outputs three things without any model inference:
  1. effective colour (R/B/G/Y) from the central arrow ring (HSV bands);
  2. UI scene + binary gate: whether the frame is a stable, operable self turn;
  3. stable ROI boxes for the central top-card area and the bottom hand strip.

Only numpy + Pillow are used; HSV follows OpenCV byte conventions (see hsv.py).
All thresholds are fixed constants calibrated on the 43-frame human-annotated
development set and documented in `vision_gate.GateConfig`.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .hsv import crop_rgb, rgb_to_hsv
from .rois import (
    BANNER_BOX, CANVAS_H, CANVAS_W, RING_AXES, RING_CENTER, RING_R_INNER,
    RING_R_OUTER, RING_UPPER_Y_MAX, ROIS, SHOUT_BOX,
)

COLOR_ORDER = ("R", "Y", "G", "B")


@dataclass(frozen=True)
class GateConfig:
    # Hue bands in OpenCV half-degree units.  The arena's lime background sits
    # at H~34..44 and is intentionally left out of every colour score.
    s_min: int = 115          # ~0.45 * 255
    v_min: int = 140          # ~0.55 * 255
    shout_v_min: int = 115    # ~0.45 * 255 (darker outlined shout text)
    # Blue turn-arrow ring pixels sit at H~75..105 / S~150..200 while bright
    # lime tablecloth bleed over the ring ROI lands at H~55..65 / S~120..145.
    # 115 let that bleed win G on blue frames (B<->G flicker); 140 rejects the
    # pale-green bleed while preserving every Gold-43 green ring (41/41).
    ring_s_min: int = 140
    ring_v_min: int = 140
    # Self-avatar timer-ring strip (hue <34 or >168, vivid yellow/orange/red).
    ring_strip_s_min: int = 140
    ring_strip_v_min: int = 140
    ring_strip_min_pixels: int = 200
    # White card border / panel thresholds.
    white_min: int = 196
    hand_empty_max_white: int = 8000
    center_occluded_max_white: int = 8000
    other_min_center_white: int = 27000
    other_min_wide_white: int = 40000
    # Blue dialog panel (mean RGB ~ 58,133,201).
    panel_r: int = 58
    panel_g: int = 133
    panel_b: int = 201
    panel_tol: tuple[int, int, int] = (28, 26, 30)
    panel_draw_result_min: int = 20000
    panel_challenge_min: int = 100000
    # Shout/flying-card animation colour evidence in the upper-centre banner.
    # 5500 also captures the 「绿啦」 wild colour-call overlay (shout G~6000)
    # which previously slipped through as normal turn (182914 f70).
    banner_green_min: int = 5500
    banner_red_min: int = 9000
    # +4 effect badge over the self avatar (large red prohibition/+4 disc)
    # overlaps the timer-ring strip and previously looked like an active self
    # turn (184158 f229, 184805 f257).  Count vivid red pixels in self portrait.
    self_effect_red_min: int = 9000
    self_effect_largest_min: int = 8500
    self_effect_largest_max: int = 16000
    # Match timer present (top-left clock is vivid and bright).
    timer_min_bright: int = 500
    # +2 effect badge over a non-self avatar (large vivid fluorescent-yellow
    # disc with dark glyphs).  Count only pixels inside the central disc of
    # each avatar (r<=58) so thin golden timer/UNO glow rings around the avatar
    # border and yellow hand cards never trigger it (real badge ~3.5k..6.2k vs
    # <=1.6k on normal frames incl. Gold-43 and r02).
    side_badge_yellow_min: int = 3000
    # Real draw_result 「保留/打出」popup template: two bright-green pill
    # buttons with white glyph text at fixed coordinates.  Blue animations /
    # card-effect UI can fill the popup area with matching panel blue, so the
    # blue pixel count alone is not sufficient for the real keep/play popup.
    draw_button_green_min: int = 4000
    draw_button_white_min: int = 500
    # Real 「接受加牌 / 质疑!」 challenge popup: two fixed green buttons at the
    # bottom of the modal plus live table context (timer / self timer ring /
    # hand cards).  A bare blue panel (lobby / settlement) must never qualify.
    challenge_button_green_min: int = 8000
    challenge_button_white_min: int = 500
    # Colour-select flat 4-colour wheel detector.  The +4/-animation cube
    # effect also contains four vivid colours, so colour pixel counts alone
    # cannot separate them.  The real wheel's red quadrant is a solid fan with
    # a stable silhouette (minAreaRect aspect / contour solidity); the cube's
    # red face is notably more elongated (aspect ~1.86..1.97).
    color_select_min_each: int = 6000
    color_select_red_s_min: int = 150
    color_select_red_v_min: int = 150
    color_select_red_area_min: int = 4000
    # Flat-wheel fan silhouette is aspect ~1.38..1.44 / solidity ~0.74..0.82
    # on clean wheel frames.  The +4 colour-select render can overlap the red
    # fan with card/effect artwork, so keep a wider band around the measured
    # positives while preserving a clear gap to every 3D cube effect
    # (aspect >= 1.86, or solidity <= 0.63 for the tilted caps) and to the
    # gold-medal card effect (aspect ~1.19).
    color_select_shape_aspect_min: float = 1.20
    color_select_shape_aspect_max: float = 1.65
    color_select_shape_solidity_min: float = 0.65
    color_select_shape_solidity_max: float = 0.93
    # Self-only 3D four-cube wild colour selector (213018 f144 timeout.png;
    # red face measured aspect 1.867 / solidity 0.783).  Kept as a separate
    # context-gated candidate: standalone offline evaluation keeps old cube
    # frames (r02 cap119/120 etc.) unchanged.
    color_select_cube_aspect_min: float = 1.75
    color_select_cube_aspect_max: float = 2.05
    color_select_cube_solidity_min: float = 0.70
    color_select_cube_solidity_max: float = 0.85
    color_select_cube_area_min: int = 20000
    color_select_merged_min_area: int = 45000
    # Backwards-compatible compatibility switch for historical capture runs
    # (m1_triage_20261218) that labelled blue card-effect animations as
    # draw_result.  Runtime (Track A pipeline / executor) disables this and
    # uses strict button-template detection only.  Diagnostic annotated
    # frames (Shadow logs) are also never accepted by the legacy path.
    legacy_animation_draw_result: bool = True


def _build_arena_masks():
    x0, y0, w, h = ROIS["ring_arena"]
    xs = np.arange(x0, x0 + w, dtype=np.float32)[None, :]
    ys = np.arange(y0, y0 + h, dtype=np.float32)[:, None]
    cx, cy = RING_CENTER
    rx, ry = RING_AXES
    e = np.sqrt(((xs - cx) / rx) ** 2 + ((ys - cy) / ry) ** 2)
    ring = (e > RING_R_INNER) & (e < RING_R_OUTER) & (ys < RING_UPPER_Y_MAX)
    bx0, by0, bx1, by1 = BANNER_BOX
    banner = (xs >= bx0) & (xs <= bx1) & (ys >= by0) & (ys <= by1)
    sx0, sy0, sx1, sy1 = SHOUT_BOX
    shout = (xs >= sx0) & (xs <= sx1) & (ys >= sy0) & (ys <= sy1)
    return ring, banner, shout


@lru_cache(maxsize=1)
def _arena_masks():
    return _build_arena_masks()


def _count_bands(h: np.ndarray, s: np.ndarray, v: np.ndarray, mask: np.ndarray,
                 s_min: int, v_min: int) -> dict[str, int]:
    m = mask & (s >= s_min) & (v >= v_min)
    hh = h[m]
    if hh.size == 0:
        return {"R": 0, "Y": 0, "G": 0, "C": 0, "B": 0}
    return {
        "R": int(((hh < 23) | (hh > 170)).sum()),
        "Y": int(((hh >= 24) & (hh < 33)).sum()),
        "G": int(((hh >= 46) & (hh < 72)).sum()),
        "C": int(((hh >= 72) & (hh < 95)).sum()),
        "B": int(((hh >= 95) & (hh < 130)).sum()),
    }


def _white_count(rgb: np.ndarray, roi: tuple[int, int, int, int], thr: int) -> int:
    sub = crop_rgb(rgb, roi)
    m = (sub[..., 0] > thr) & (sub[..., 1] > thr) & (sub[..., 2] > thr)
    return int(m.sum())


def extract_features(rgb: np.ndarray, cfg: GateConfig | None = None) -> dict[str, Any]:
    """Compute all gate features from an RGB uint8 1706x960 frame."""
    cfg = cfg or GateConfig()
    if rgb.shape[0] != CANVAS_H or rgb.shape[1] != CANVAS_W:
        raise ValueError(f"expected {CANVAS_W}x{CANVAS_H} frame, got {rgb.shape[1]}x{rgb.shape[0]}")

    ring_mask, banner_mask, shout_mask = _arena_masks()
    arena = crop_rgb(rgb, ROIS["ring_arena"])
    ah, as_, av = rgb_to_hsv(arena)
    ring_c = _count_bands(ah, as_, av, ring_mask, cfg.ring_s_min, cfg.ring_v_min)
    banner_c = _count_bands(ah, as_, av, banner_mask, cfg.s_min, cfg.v_min)
    shout_c = _count_bands(ah, as_, av, shout_mask, cfg.s_min, cfg.shout_v_min)

    # Self-avatar timer-ring top strip.
    strip = crop_rgb(rgb, ROIS["ring_top_strip"])
    sh, ss, sv = rgb_to_hsv(strip)
    strip_m = (ss >= cfg.ring_strip_s_min) & (sv >= cfg.ring_strip_v_min) & (
        (sh < 34) | (sh > 168)
    )
    ring_strip_count = int(strip_m.sum())

    # Large red +4 effect badge painted over the self portrait (only checked
    # when the ring strip claims self-activity, so normal frames pay nothing).
    self_effect_red = 0
    self_effect_largest = 0
    if ring_strip_count >= cfg.ring_strip_min_pixels:
        sub_self = rgb[700:890, 215:405]
        sr = sub_self[..., 0]
        sg = sub_self[..., 1]
        sb = sub_self[..., 2]
        red_mask = ((sr > 170) & (sg < 95) & (sb < 95))
        self_effect_red = int(red_mask.sum())
        if self_effect_red >= cfg.self_effect_red_min:
            # Distinguish the large red +4 effect badge from the even larger
            # red +2/prohibition badge on r02 cap75 (one dense component that
            # spans the whole ROI).  Connected-component analysis is only
            # paid on candidate frames.
            try:
                import cv2
                num, _labels, stats, _cent = cv2.connectedComponentsWithStats(
                    red_mask.astype(np.uint8), 8)
                if num > 1:
                    self_effect_largest = int(max(stats[1:, cv2.CC_STAT_AREA]))
            except Exception:
                self_effect_largest = 0

    # Blue dialog panel colour match in the popup ROI.
    pr = crop_rgb(rgb, ROIS["popup"]).astype(np.int16)
    tr, tg, tb = cfg.panel_tol
    panel_mask = (
        (np.abs(pr[..., 0] - cfg.panel_r) < tr)
        & (np.abs(pr[..., 1] - cfg.panel_g) < tg)
        & (np.abs(pr[..., 2] - cfg.panel_b) < tb)
    )
    panel_count = int(panel_mask.sum())

    # White card-border counts (hand / center / wide).
    hand_white = _white_count(rgb, ROIS["hand_gate_white"], cfg.white_min)
    center_white = _white_count(rgb, ROIS["center_card"], cfg.white_min)
    wide_white = _white_count(rgb, ROIS["wide_center"], cfg.white_min)

    # Top-left match clock brightness.
    timer = crop_rgb(rgb, ROIS["timer"])
    th, ts, tv = rgb_to_hsv(timer)
    timer_bright = int(((ts >= cfg.s_min) & (tv >= cfg.v_min)).sum())

    # Colour-select candidate: four large vivid colour swatches in centre.
    wheel = rgb_to_hsv(crop_rgb(rgb, ROIS["color_wheel"]))
    wh, ws, wv = wheel
    wheel_mask = (ws >= 150) & (wv >= 150)
    wheel_counts = _count_bands(wh, ws, wv, wheel_mask, 0, 0)
    wheel_rgb = {k: wheel_counts[k] for k in ("R", "Y", "G", "B")}
    # B band in the wheel excludes cyan overlay; accept blue+cyan as blue.
    wheel_rgb["B"] += wheel_counts["C"]
    color_select_pixels = wheel_rgb
    side_badge_yellow = _side_avatar_yellow_max(rgb)

    # Real draw_result popup button template + diagnostic overlay scan are
    # only relevant when the blue panel ROI is actually present; skipping
    # them on ordinary frames keeps per-frame latency unchanged.
    draw_btn = {"keep_green": 0, "keep_white": 0, "play_green": 0,
                "play_white": 0, "ok": False}
    challenge_btn = {"left_green": 0, "left_white": 0,
                     "right_green": 0, "right_white": 0, "ok": False}
    debug_overlay = 0
    if panel_count > cfg.panel_draw_result_min:
        draw_btn = _draw_result_button_features(rgb, cfg)
        if panel_count > cfg.panel_challenge_min:
            challenge_btn = _challenge_button_features(rgb, cfg)
        if cfg.legacy_animation_draw_result:
            debug_overlay = _debug_overlay_pixels(rgb)

    # Wheel silhouette check is only worth its cost on frames that already
    # carry all four vivid candy colours in the central wheel ROI.
    wheel_red_shape = {"area": 0, "aspect": 0.0, "solidity": 0.0,
                       "cx": 0.0, "cy": 0.0, "ok": False}
    if all(wheel_rgb[k] >= cfg.color_select_min_each for k in ("R", "Y", "G", "B")):
        wheel_red_shape = _color_select_wheel_shape(rgb, cfg)

    return {
        "ring_bands": ring_c,
        "banner_bands": banner_c,
        "shout_bands": shout_c,
        "ring_strip_count": ring_strip_count,
        "self_effect_red_pixels": self_effect_red,
        "self_effect_red_largest": self_effect_largest,
        "panel_count": panel_count,
        "hand_white": hand_white,
        "center_white": center_white,
        "wide_white": wide_white,
        "timer_bright": timer_bright,
        "wheel_color_pixels": color_select_pixels,
        "side_avatar_yellow_max": side_badge_yellow,
        "draw_keep_green": draw_btn["keep_green"],
        "draw_keep_white": draw_btn["keep_white"],
        "draw_play_green": draw_btn["play_green"],
        "draw_play_white": draw_btn["play_white"],
        "draw_popup_buttons_ok": bool(draw_btn["ok"]),
        "challenge_left_green": challenge_btn["left_green"],
        "challenge_left_white": challenge_btn["left_white"],
        "challenge_right_green": challenge_btn["right_green"],
        "challenge_right_white": challenge_btn["right_white"],
        "challenge_buttons_ok": bool(challenge_btn["ok"]),
        "wheel_red_area": wheel_red_shape["area"],
        "wheel_red_aspect": wheel_red_shape["aspect"],
        "wheel_red_solidity": wheel_red_shape["solidity"],
        "wheel_red_cx": wheel_red_shape["cx"],
        "wheel_red_cy": wheel_red_shape["cy"],
        "wheel_red_shape_ok": bool(wheel_red_shape["ok"]),
        "wheel_cube_shape_ok": bool(wheel_red_shape.get("cube_ok", False)),
        "debug_overlay_pixels": int(debug_overlay),
    }


# Central disc of the three non-self avatar portraits (1706x960 canvas).
_SIDE_AVATAR_CENTERS = (
    (145, 378),    # left avatar
    (625, 128),    # top avatar
    (1560, 380),   # right avatar
)
_SIDE_BADGE_RADIUS = 58


@lru_cache(maxsize=1)
def _side_badge_masks() -> tuple[tuple[int, int, np.ndarray], ...]:
    side = _SIDE_BADGE_RADIUS * 2 + 1
    ys = np.arange(side, dtype=np.float32)[:, None]
    xs = np.arange(side, dtype=np.float32)[None, :]
    d2 = (xs - _SIDE_BADGE_RADIUS) ** 2 + (ys - _SIDE_BADGE_RADIUS) ** 2
    mask = d2 <= _SIDE_BADGE_RADIUS * _SIDE_BADGE_RADIUS
    return tuple((cx - _SIDE_BADGE_RADIUS, cy - _SIDE_BADGE_RADIUS, mask) for cx, cy in _SIDE_AVATAR_CENTERS)


def _side_avatar_yellow_max(rgb: np.ndarray) -> int:
    """Largest vivid fluorescent-yellow pixel count inside a side avatar disc.

    The +2/+4 effect badge is a large filled fluorescent-yellow disc painted
    over the target avatar (H~29, S>=180, V>=180).  Golden timer/UNO glow
    rings live outside the central disc, while the right player's decorative
    frame is orange-gold and outside the narrow fluorescent band.  Only the
    three tiny 117x117 avatar patches are converted to HSV (fast path).
    """
    best = 0
    for x, y, mask in _side_badge_masks():
        sub = rgb[y : y + mask.shape[0], x : x + mask.shape[1]]
        hh, ss, vv = rgb_to_hsv(sub)
        yel = (hh >= 25) & (hh <= 33) & (ss >= 160) & (vv >= 160)
        count = int((yel & mask).sum())
        if count > best:
            best = count
    return best


_DRAW_BUTTON_ROIS = (
    ("keep", (688, 592, 112, 65)),
    ("play", (916, 590, 112, 67)),
)
_DEBUG_OVERLAY_COLORS = (
    (0, 210, 255),      # cyan visible box
    (0, 150, 90),       # green clickable box
    (255, 40, 40),      # top-card red box
    (255, 220, 0),      # yellow crop box
    (230, 30, 30),      # red crosshair
)


def _draw_result_button_features(rgb: np.ndarray, cfg: GateConfig) -> dict[str, Any]:
    """Count vivid green fill and white glyph pixels in the two popup buttons."""
    out: dict[str, Any] = {"keep_green": 0, "keep_white": 0,
                           "play_green": 0, "play_white": 0, "ok": False}
    for name, (x, y, w, h) in _DRAW_BUTTON_ROIS:
        sub = crop_rgb(rgb, (x, y, w, h))
        hh, ss, vv = rgb_to_hsv(sub)
        green = (hh >= 35) & (hh <= 68) & (ss >= 110) & (vv >= 110)
        white = (vv >= 180) & (ss <= 80)
        out[name + "_green"] = int(green.sum())
        out[name + "_white"] = int(white.sum())
    out["ok"] = bool(
        out["keep_green"] >= cfg.draw_button_green_min
        and out["play_green"] >= cfg.draw_button_green_min
        and out["keep_white"] >= cfg.draw_button_white_min
        and out["play_white"] >= cfg.draw_button_white_min
    )
    return out


_CHALLENGE_BUTTON_ROIS = (
    ("left", (508, 654, 259, 75)),
    ("right", (939, 654, 259, 75)),
)
_COLOR_SELECT_SHAPE_BOX = (580, 320, 540, 400)  # x, y, w, h on 1706x960 canvas
_COLOR_SELECT_SHAPE_KERNEL = None


def _challenge_button_features(rgb: np.ndarray, cfg: GateConfig) -> dict[str, Any]:
    """Detect the two fixed-green 「接受加牌 / 质疑!」 modal buttons."""
    out: dict[str, Any] = {"left_green": 0, "left_white": 0,
                           "right_green": 0, "right_white": 0, "ok": False}
    for name, (x, y, w, h) in _CHALLENGE_BUTTON_ROIS:
        sub = crop_rgb(rgb, (x, y, w, h))
        hh, ss, vv = rgb_to_hsv(sub)
        green = (hh >= 35) & (hh <= 68) & (ss >= 110) & (vv >= 110)
        white = (vv >= 180) & (ss <= 80)
        out[name + "_green"] = int(green.sum())
        out[name + "_white"] = int(white.sum())
    out["ok"] = bool(
        out["left_green"] >= cfg.challenge_button_green_min
        and out["right_green"] >= cfg.challenge_button_green_min
        and out["left_white"] >= cfg.challenge_button_white_min
        and out["right_white"] >= cfg.challenge_button_white_min
    )
    return out


def _color_select_wheel_shape(rgb: np.ndarray, cfg: GateConfig) -> dict[str, Any]:
    """Separate the flat colour-select wheel from 3D 4-colour cube effects.

    The wheel has a solid red fan at the bottom of the central disc whose
    min-area-rect aspect stays around 1.4 and whose contour is fairly solid.
    Cube/arrow effects produce an elongated red face (aspect ~1.9) and normal
    card frames produce only tiny/thin red pieces.  OpenCV is imported lazily
    so ordinary non-candidate frames pay nothing.
    """
    global _COLOR_SELECT_SHAPE_KERNEL
    import cv2
    x0, y0, w, h = _COLOR_SELECT_SHAPE_BOX
    sub = rgb[y0 : y0 + h, x0 : x0 + w]
    hh, ss, vv = rgb_to_hsv(sub)
    red = (
        (((hh < 23) | (hh > 170))
         & (ss >= cfg.color_select_red_s_min)
         & (vv >= cfg.color_select_red_v_min))
    ).astype(np.uint8)
    if _COLOR_SELECT_SHAPE_KERNEL is None:
        _COLOR_SELECT_SHAPE_KERNEL = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (9, 9))
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, _COLOR_SELECT_SHAPE_KERNEL)
    num, labels, stats, centroids = cv2.connectedComponentsWithStats(red, 8)
    best_i = -1
    best_area = 0
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < cfg.color_select_red_area_min or area <= best_area:
            continue
        cx = float(centroids[i, 0]) + x0
        cy = float(centroids[i, 1]) + y0
        if 600.0 <= cx <= 1100.0 and 380.0 <= cy <= 680.0:
            best_i, best_area = i, area
    if best_i < 0:
        return {"area": 0, "aspect": 0.0, "solidity": 0.0,
                "cx": 0.0, "cy": 0.0, "ok": False, "cube_ok": False}
    comp = (labels == best_i).astype(np.uint8)
    contours, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return {"area": 0, "aspect": 0.0, "solidity": 0.0,
                "cx": 0.0, "cy": 0.0, "ok": False, "cube_ok": False}
    cnt = max(contours, key=cv2.contourArea)
    (rw, rh) = cv2.minAreaRect(cnt)[1]
    aspect = max(rw, rh) / max(min(rw, rh), 1e-6)
    hull = cv2.convexHull(cnt)
    solidity = cv2.contourArea(cnt) / max(cv2.contourArea(hull), 1e-6)
    fan_ok = (
        cfg.color_select_shape_aspect_min <= aspect <= cfg.color_select_shape_aspect_max
        and cfg.color_select_shape_solidity_min <= solidity <= cfg.color_select_shape_solidity_max
    )
    cx = float(centroids[best_i, 0]) + x0
    cy = float(centroids[best_i, 1]) + y0
    cube_ok = bool(
        int(best_area) >= cfg.color_select_cube_area_min
        and cfg.color_select_cube_aspect_min <= aspect <= cfg.color_select_cube_aspect_max
        and cfg.color_select_cube_solidity_min <= solidity <= cfg.color_select_cube_solidity_max
        and 840.0 <= cx <= 905.0 and 540.0 <= cy <= 610.0
    )
    return {
        "area": int(best_area),
        "aspect": round(float(aspect), 3),
        "solidity": round(float(solidity), 3),
        "cx": round(cx, 1),
        "cy": round(cy, 1),
        "ok": bool(fan_ok),
        "cube_ok": bool(cube_ok),
    }


def _debug_overlay_pixels(rgb: np.ndarray) -> int:
    """Count exact Shadow diagnostic overlay pixels (annotated saved frames)."""
    total = 0
    for r, g, b in _DEBUG_OVERLAY_COLORS:
        total += int(((rgb[..., 0] == r) & (rgb[..., 1] == g) & (rgb[..., 2] == b)).sum())
    return total


def classify_effective_color(features: dict[str, Any]) -> dict[str, Any]:
    c = features["ring_bands"]
    b = features["banner_bands"]
    scores: dict[str, float] = {"R": float(c["R"]), "Y": float(c["Y"]), "G": float(c["G"])}
    b_score = float(c["B"])
    if (c["C"] > 3000 and c["C"] > 1.2 * c["G"]) or c["B"] > 300:
        b_score += 0.7 * c["C"]
    scores["B"] = b_score
    # Shout / animation colour cues in the upper-centre banner (small weight).
    bb = float(b["B"])
    if (b["B"] + b["C"]) > 1.5 * b["G"]:
        bb += 0.5 * b["C"]
    scores["R"] += 0.2 * b["R"]
    scores["Y"] += 0.2 * b["Y"]
    scores["G"] += 0.2 * b["G"]
    scores["B"] += 0.2 * bb
    ordered = sorted(COLOR_ORDER, key=lambda k: (-scores[k], COLOR_ORDER.index(k)))
    best = ordered[0]
    second = scores[ordered[1]]
    margin = scores[best] - second
    ratio = (scores[best] + 1e-6) / (second + 1e-6)
    return {
        "color": best,
        "scores": {k: round(scores[k], 2) for k in COLOR_ORDER},
        "margin": round(margin, 2),
        "margin_ratio": round(ratio, 3),
    }


def classify_scene(features: dict[str, Any], cfg: GateConfig | None = None) -> dict[str, Any]:
    cfg = cfg or GateConfig()
    ring_self = features["ring_strip_count"] >= cfg.ring_strip_min_pixels
    panel_over = features["panel_count"] > cfg.panel_draw_result_min
    # Synthetic feature dicts without template keys retain legacy behaviour.
    buttons_ok = features.get("draw_popup_buttons_ok")
    if buttons_ok is None:
        buttons_ok = True
    strict_popup = bool(panel_over and buttons_ok)
    legacy_anim = bool(
        panel_over and features["panel_count"] < cfg.panel_challenge_min
        and not buttons_ok and cfg.legacy_animation_draw_result
        and int(features.get("debug_overlay_pixels", 0)) == 0
    )
    popup = bool(strict_popup or legacy_anim)
    round_end = features["timer_bright"] < cfg.timer_min_bright
    hand_empty = features["hand_white"] < cfg.hand_empty_max_white
    center_occluded = features["center_white"] < cfg.center_occluded_max_white
    shout = features.get("shout_bands", features["banner_bands"])
    banner_green = shout["G"] > cfg.banner_green_min
    banner_red = shout["R"] > cfg.banner_red_min
    other = (not ring_self) and (
        features["center_white"] > cfg.other_min_center_white
        and features["wide_white"] > cfg.other_min_wide_white
    )
    wheel = features["wheel_color_pixels"]
    # Real colour-select wheel: four vivid quadrants plus the flat fan
    # silhouette check.  The former banner/center_white guards rejected real
    # wheel frames (green wheel tip / UNO shout in SHOUT_BOX) while accepting
    # 3D cube effects (cap312 / g14); shape + popup guards replace them.
    color_select = (
        all(wheel[k] >= cfg.color_select_min_each for k in ("R", "Y", "G", "B"))
        and bool(features.get("wheel_red_shape_ok", False))
        and not popup
        and features["panel_count"] < cfg.panel_draw_result_min
    )
    challenge_buttons_ok = bool(features.get("challenge_buttons_ok", False))
    challenge_table_ctx = bool(
        features["timer_bright"] >= cfg.timer_min_bright
        and features["ring_strip_count"] >= cfg.ring_strip_min_pixels
        and features["hand_white"] >= cfg.hand_empty_max_white
    )
    challenge_prompt = bool(
        features["panel_count"] > cfg.panel_challenge_min
        and challenge_buttons_ok
        and challenge_table_ctx
    )
    largest_red = int(features.get("self_effect_red_largest", 0))
    self_plus4_effect = bool(
        ring_self
        and features.get("self_effect_red_pixels", 0) >= cfg.self_effect_red_min
        and largest_red >= cfg.self_effect_largest_min
        and largest_red <= cfg.self_effect_largest_max
    )
    animation = (hand_empty or center_occluded or banner_green or banner_red
                 or self_plus4_effect)

    if round_end:
        scene = "round_end"
    elif color_select:
        scene = "color_select"
    elif challenge_prompt:
        scene = "challenge_prompt"
    elif popup:
        scene = "draw_result"
    elif other:
        scene = "other"
    elif animation:
        scene = "animation"
    else:
        scene = "normal"

    # Color-select covers the centre card area (center_white low), which would
    # otherwise trip the animation flag; an explicit color_select scene is
    # actionable in its own right (unless overridden by round_end/other).
    operable = bool(
        (scene == "color_select")
        or (ring_self and not (popup or round_end or animation or other
                               or challenge_prompt))
    )
    return {
        "scene": scene,
        "operable": bool(operable),
        "flags": {
            "ring_self": bool(ring_self),
            "popup": bool(popup),
            "draw_popup_buttons_ok": bool(buttons_ok),
            "draw_popup_strict": bool(strict_popup),
            "legacy_animation_draw_result": bool(legacy_anim),
            "challenge_prompt": bool(challenge_prompt),
            "challenge_buttons_ok": bool(challenge_buttons_ok),
            "challenge_table_context": bool(challenge_table_ctx),
            "wheel_red_shape_ok": bool(features.get("wheel_red_shape_ok", False)),
            "draw_result": bool(popup and features["panel_count"] <= cfg.panel_challenge_min),
            "round_end": bool(round_end),
            "hand_empty": bool(hand_empty),
            "center_occluded": bool(center_occluded),
            "banner_animation": bool(banner_green or banner_red),
            "other_multi_card": bool(other),
            "color_select": bool(color_select),
            "plus2_effect_badge": bool(features.get("side_avatar_yellow_max", 0) >= cfg.side_badge_yellow_min),
            "self_plus4_effect": bool(self_plus4_effect),
        },
    }


def is_cube_color_selector_candidate(features: dict[str, Any],
                                     cfg: GateConfig | None = None) -> bool:
    """True for the 3D 4-cube wild colour selector while self is active.

    This is intentionally a context-gated candidate (not a scene override):
    executor inline polling after our own PC/UPC and predictor armed after a
    real wild play promote it to ``color_select``; offline single-frame
    evaluation keeps historical cube frames unchanged (r02 cap119/120).
    """
    cfg = cfg or GateConfig()
    wheel = features.get("wheel_color_pixels") or {}
    if not all(wheel.get(k, 0) >= cfg.color_select_min_each for k in ("R", "Y", "G", "B")):
        return False
    if not bool(features.get("wheel_cube_shape_ok", False)):
        return False
    if features.get("ring_strip_count", 0) < cfg.ring_strip_min_pixels:
        return False
    if features.get("panel_count", 0) >= cfg.panel_draw_result_min:
        return False
    if features.get("timer_bright", 0) < cfg.timer_min_bright:
        return False
    return True


def analyze_rgb(rgb: np.ndarray, cfg: GateConfig | None = None) -> dict[str, Any]:
    features = extract_features(rgb, cfg)
    color_res = classify_effective_color(features)
    scene_res = classify_scene(features, cfg)
    cube_candidate = is_cube_color_selector_candidate(features, cfg)
    return {
        "effective_color": color_res["color"],
        "effective_color_scores": color_res["scores"],
        "effective_color_margin": color_res["margin"],
        "effective_color_margin_ratio": color_res["margin_ratio"],
        "scene": scene_res["scene"],
        "gate_operable": scene_res["operable"],
        "cube_color_select_candidate": bool(cube_candidate),
        "flags": scene_res["flags"],
        "features": features,
        "rois": {k: list(v) for k, v in ROIS.items()},
    }


def load_rgb(path: str | Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def analyze_path(path: str | Path, cfg: GateConfig | None = None) -> dict[str, Any]:
    import time
    t0 = time.perf_counter()
    rgb = load_rgb(path)
    t1 = time.perf_counter()
    res = analyze_rgb(rgb, cfg)
    t2 = time.perf_counter()
    res["decode_ms"] = round((t1 - t0) * 1000.0, 3)
    res["compute_ms"] = round((t2 - t1) * 1000.0, 3)
    res["total_ms"] = round((t2 - t0) * 1000.0, 3)
    return res


class ColorHysteresis:
    """Short-window runtime stabiliser for effective-colour flicker.

    A new colour must persist for ``switch_streak`` consecutive frames before
    it replaces the current colour; single-frame swatches (e.g. pale-green
    table bleed on blue rings) are absorbed.
    """

    VALID = ("R", "Y", "G", "B")

    def __init__(self, switch_streak: int = 2, window: int = 5) -> None:
        self.switch_streak = max(1, int(switch_streak))
        self.window = max(1, int(window))
        self.current: str | None = None
        self.candidate: str | None = None
        self.candidate_streak = 0
        self.history: list[str] = []
        self.blocked_count = 0

    def reset(self) -> None:
        self.current = None
        self.candidate = None
        self.candidate_streak = 0
        self.history.clear()

    def update(self, raw_color: str) -> str:
        raw = str(raw_color or "UNKNOWN").upper()
        if raw not in self.VALID:
            return self.current if self.current in self.VALID else raw
        self.history.append(raw)
        if len(self.history) > self.window:
            self.history = self.history[-self.window :]
        if self.current is None or raw == self.current:
            self.current = raw if self.current is None else self.current
            if raw == self.current:
                self.candidate = None
                self.candidate_streak = 0
            return self.current
        if raw == self.candidate:
            self.candidate_streak += 1
        else:
            self.candidate = raw
            self.candidate_streak = 1
        if self.candidate_streak >= self.switch_streak:
            self.current = raw
            self.candidate = None
            self.candidate_streak = 0
            return self.current
        self.blocked_count += 1
        return self.current
