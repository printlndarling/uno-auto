"""Calibrated real-screenshot UI detectors for Phase 6 lobby/result loop.

All thresholds are measured on real 1706x960 UNO Duo screenshots:
  * lobby room: data/screenshots/ui/uno_duo_u02_lobby_classic_duo.png
    (negative: uno_duo_u01_lobby_select.png and all game frames)
  * result/leaderboard WIN: data/screenshots/ui/uno_duo_u08_result_duo.png,
    uno_duo_u09_result_duo_stable.png + live 100707 victory splash
    (victory ribbon / splash templates calibrated on real WIN screenshots)
  * result/leaderboard LOSS: runs/agent_auto_20261220_123002/matches/
    match_002/frame_result.png (real 2nd-place grey ribbon 再试一次吧!)

Unseen DRAW / coin-insufficient popup samples deliberately remain UNKNOWN/null
rather than guessed.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WIN_RIBBON_TEMPLATE = ROOT / "data/templates/result_win_ribbon_1706x960.png"
# Calibrated on live run agent_auto_20261220_100707/frame_result.png (victory
# splash 胜利/170/点击跳过, 1706x960) and cross-checked on u06/u07 victory anim.
WIN_SPLASH_TEMPLATE = ROOT / "data/templates/result_win_splash_1706x960.png"
# Calibrated on live m002 REAL LOSS settlement frame (grey ribbon 再试一次吧!).
LOSS_RIBBON_TEMPLATE = ROOT / "data/templates/result_loss_ribbon_1706x960.png"
# Bottom-row ready-state buttons (green 再来一局 + yellow 和队友再来一局),
# cropped from live 130012 LOSS ready frame; strictly decoupled from outcome:
# cards/loading pages never match these, only real ready leaderboard does.
READY_GREEN_BTN_TEMPLATE = ROOT / "data/templates/result_ready_green_btn_1706x960.png"
READY_YELLOW_BTN_TEMPLATE = ROOT / "data/templates/result_ready_yellow_btn_1706x960.png"
# Phase 11: bottom-center 点击跳过 text on the 4-person LOSS card page
# (runs/agent_auto_20261220_135006/matches/match_002/frame_result.png).
RESULT_SKIP_TEMPLATE = ROOT / "data/templates/result_skip_text_1706x960.png"
# Phase 11 runtime animation guards: 时间到 banner without any 0-card seat
# (f475) and opponent +4 challenge/fail overlay after self 万能+4 (f453).
TIMEUP_BANNER_TEMPLATE = ROOT / "data/templates/timeup_banner_1706x960.png"
CHALLENGE_ANIM_TEMPLATE = ROOT / "data/templates/plus4_challenge_fail_1706x960.png"
_READY_BTN_ROI = (400, 830, 1250, 945)
_SKIP_TEXT_ROI = (700, 840, 1010, 935)
_TIMEUP_BANNER_ROI = (600, 300, 1100, 500)
_CANVAS_W, _CANVAS_H = 1706, 960


def _as_canvas(rgb: np.ndarray) -> np.ndarray:
    if rgb.ndim != 3 or rgb.shape[2] < 3:
        raise ValueError("rgb must be HxWx3")
    arr = rgb[..., :3]
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    if arr.shape[0] != _CANVAS_H or arr.shape[1] != _CANVAS_W:
        arr = cv2.resize(arr, (_CANVAS_W, _CANVAS_H), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(arr)


def _color_masks(arr: np.ndarray) -> dict[str, np.ndarray]:
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return {
        "blue": (h >= 95) & (h <= 125) & (s > 100) & (v > 90),
        "green": (h >= 40) & (h <= 85) & (s > 80) & (v > 70),
        "green_btn": (h >= 45) & (h <= 80) & (s > 90) & (v > 90),
        "yellow": (h >= 15) & (h <= 38) & (s > 90) & (v > 90),
        "red": ((h <= 10) | (h >= 170)) & (s > 120) & (v > 90),
        "dark": v < 70,
        "white": (s < 45) & (v > 180),
        "bright": v > 190,
    }


def _frac(mask: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
    sub = mask[max(0, y0):min(_CANVAS_H, y1), max(0, x0):min(_CANVAS_W, x1)]
    if sub.size == 0:
        return 0.0
    return float(sub.mean())


@lru_cache(maxsize=16)
def _load_gray_template(path_str: str, scale: float = 1.0) -> np.ndarray | None:
    p = Path(path_str)
    if not p.exists():
        return None
    try:
        img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return None
        if scale != 1.0:
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return img
    except Exception:
        return None


@lru_cache(maxsize=16)
def _load_bgr_template(path_str: str) -> np.ndarray | None:
    """Load and cache a BGR template once in memory for hot-path matching."""
    p = Path(path_str)
    if not p.exists():
        return None
    try:
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        return img if img is not None else None
    except Exception:
        return None


def _match_gray_template(
    path: Path,
    gray: np.ndarray,
    *,
    roi: tuple[int, int, int, int] | None = None,
    scale: float = 1.0,
) -> float:
    tpl = _load_gray_template(str(path), float(scale))
    if tpl is None:
        return 0.0
    src = gray
    if roi is not None:
        x0, y0, x1, y1 = roi
        src = gray[max(0, y0):min(_CANVAS_H, y1), max(0, x0):min(_CANVAS_W, x1)]
    if scale != 1.0:
        src = cv2.resize(src, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if src.size == 0 or tpl.shape[0] > src.shape[0] or tpl.shape[1] > src.shape[1]:
        return 0.0
    try:
        return float(cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED).max())
    except Exception:
        return 0.0


def detect_timeup_banner(rgb: np.ndarray) -> dict[str, Any]:
    """Detect the central 时间到 banner (Phase 11 f475 guard).

    Calibrated on live frame_000475_rec.png and cross-checked on 130012
    frame_001091_rec.png; normal game/lobby/result frames score <=0.32.
    """
    arr = _as_canvas(rgb)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    score = _match_gray_template(
        TIMEUP_BANNER_TEMPLATE, gray, roi=_TIMEUP_BANNER_ROI, scale=0.5
    )
    return {
        "is_timeup_banner": bool(score >= 0.60),
        "timeup_banner_score": round(score, 4),
        "roi": list(_TIMEUP_BANNER_ROI),
        "source": "runs/agent_auto_20261220_135006/frame_000475_rec.png",
    }


def detect_plus4_challenge_animation(rgb: np.ndarray) -> dict[str, Any]:
    """Detect opponent +4 challenge/fail overlay (red X + 质疑!, f453).

    Used only during runtime table context when top is 万能+4 / +4 penalty
    window; f453 scores ~0.95 while non-challenge frames stay <=0.59.
    """
    arr = _as_canvas(rgb)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    score = _match_gray_template(CHALLENGE_ANIM_TEMPLATE, gray, scale=0.5)
    return {
        "is_challenge_animation": bool(score >= 0.72),
        "challenge_animation_score": round(score, 4),
        "source": "runs/agent_auto_20261220_135006/frame_000453_rec.png",
    }


def validate_lobby_room(rgb: np.ndarray) -> dict[str, Any]:
    """Multi-feature legal 2v2 classic-duo room validation.

    Requires blue room background, green '开始' button in the calibrated
    bottom-center ROI, blue match-cost panel at bottom-right ('匹配消耗: 30金币')
    and non-popup centre.  Mode-select / popup / mall / solo / game frames fail
    at least two independent features and are rejected.
    """
    arr = _as_canvas(rgb)
    m = _color_masks(arr)
    checks = {
        "blue_background": _frac(m["blue"], 0, 0, _CANVAS_W, _CANVAS_H),
        "start_button_green": _frac(m["green"], 687, 829, 1020, 922),
        "cost_panel_blue": _frac(m["blue"], 1460, 800, 1706, 940),
        "center_blue": _frac(m["blue"], 300, 250, 1400, 450),
        "dark_overlay": _frac(m["dark"], 0, 0, _CANVAS_W, _CANVAS_H),
        "center_white": _frac(m["white"], 450, 260, 1250, 650),
    }
    reasons: list[str] = []
    if checks["blue_background"] < 0.55:
        reasons.append("blue_background<0.55")
    if checks["start_button_green"] < 0.45:
        reasons.append("start_button_green<0.45")
    if checks["cost_panel_blue"] < 0.85:
        reasons.append("cost_panel_blue<0.85")
    if checks["center_blue"] < 0.40:
        reasons.append("center_blue<0.40")
    if checks["dark_overlay"] > 0.25:
        reasons.append("dark_overlay>0.25")
    if checks["center_white"] > 0.18:
        reasons.append("center_white>0.18_popup_or_select")
    ok = not reasons
    conf = 0.0 if not ok else round(min(
        1.0,
        0.4 + 0.15 * (checks["blue_background"] >= 0.65)
        + 0.15 * (checks["start_button_green"] >= 0.60)
        + 0.15 * (checks["cost_panel_blue"] >= 0.95)
        + 0.15 * (checks["center_blue"] >= 0.55),
    ), 3)
    return {
        "is_lobby_room": bool(ok),
        "is_legal_room": bool(ok),
        "confidence": conf,
        "checks": {k: round(v, 4) for k, v in checks.items()},
        "reasons": reasons,
        "source": "data/screenshots/ui/uno_duo_u02_lobby_classic_duo.png",
    }


def detect_blocker_popup(rgb: np.ndarray) -> dict[str, Any]:
    """Detect an unexpected modal/recharge/coin popup over lobby or result.

    No real coin-insufficient popup screenshot exists, so never pretend to
    classify the exact text; returns kind='unknown_popup' and safe stop signal.
    """
    arr = _as_canvas(rgb)
    m = _color_masks(arr)
    checks = {
        "center_white": _frac(m["white"], 420, 230, 1290, 700),
        "center_bright": _frac(m["bright"], 420, 230, 1290, 700),
        "center_red": _frac(m["red"], 420, 180, 1290, 420),
        "dark_overlay": _frac(m["dark"], 0, 0, _CANVAS_W, _CANVAS_H),
        "edge_dark": _frac(m["dark"], 0, 0, 260, _CANVAS_H),
    }
    # A modal popup must show a real bright-white central panel over a dimmed
    # backdrop.  Normal gameplay frames have low center_white and low
    # dark_overlay; victory animations have almost no center_white (0.002) and
    # are handled by the result/leaderboard detector.  This keeps auto
    # matchmaking/result states from misclassifying normal game frames.
    popup = bool(
        checks["center_white"] >= 0.16
        and checks["dark_overlay"] >= 0.08
        and (checks["center_red"] >= 0.04 or checks["center_white"] >= 0.22)
        and not validate_lobby_room(arr)["is_lobby_room"]
        and not validate_result_leaderboard(arr)["is_leaderboard"]
    )
    return {
        "is_popup": popup,
        "kind": "unknown_popup" if popup else None,
        "coin_insufficient": None,  # no calibrated real screenshot: never guess
        "confidence": 0.75 if popup else 0.0,
        "checks": {k: round(v, 4) for k, v in checks.items()},
        "note": "coin-insufficient/recharge exact template not available; safe-stop only",
    }


def validate_result_leaderboard(rgb: np.ndarray) -> dict[str, Any]:
    """Detect the real DUO settlement/leaderboard page and outcome.

    Outcome judgment (WIN/LOSS) is strictly decoupled from whether the bottom
    green ``再来一局`` button is actually visible and clickable:

    * WIN outcome: calibrated victory splash template OR red ``恭喜!`` leaderboard
      ribbon template (works on loading ``点击跳过...`` and ready pages even
      when coin/task-bubble overlays differ from older u08/u09 screenshots).
    * LOSS outcome: calibrated grey ``再试一次吧!`` ribbon template on the
      4-person card page, loading page or ready page, independent of green
      buttons (the loading/ready pages contain green UI, the card page does
      not).
    * Ready-button clickability: real local templates of BOTH bottom buttons
      (green ``再来一局`` and adjacent yellow ``和队友再来一局``) must match in
      the bottom ROI, and the page must not be the 4-person card page.  The
      loading ``点击跳过...`` page, card page and splash page are never ready.

    Unseen DRAW remains UNKNOWN.  Numeric score/rank/coin fields stay null.
    """
    arr = _as_canvas(rgb)
    m = _color_masks(arr)
    mx = arr.max(axis=2).astype(np.int16)
    mn = arr.min(axis=2).astype(np.int16)
    grey_ribbon_mask = (mx > 150) & ((mx - mn) < 30)
    checks = {
        "dark_overlay": _frac(m["dark"], 0, 0, _CANVAS_W, _CANVAS_H),
        "red_top_center": _frac(m["red"], 500, 80, 1200, 300),
        "red_ribbon": _frac(m["red"], 600, 100, 1100, 280),
        "green_button": _frac(m["green"], 420, 830, 690, 940),
        "yellow_button": _frac(m["yellow"], 820, 830, 1160, 940),
        "green_all": _frac(m["green"], 0, 0, _CANVAS_W, _CANVAS_H),
        "yellow_all": _frac(m["yellow"], 0, 0, _CANVAS_W, _CANVAS_H),
        "white_center": _frac(m["white"], 400, 250, 1300, 650),
        # Victory splash feature ROIs (live 100707 frame_result calibration).
        "yellow_logo": _frac(m["yellow"], 680, 340, 1130, 600),
        "green_logo": _frac(m["green"], 500, 330, 1300, 720),
        # LOSS settlement grey ribbon ROI (live m002 frame_result calibration).
        "grey_top_center": _frac(grey_ribbon_mask, 450, 40, 1250, 180),
    }
    reasons: list[str] = []
    if checks["dark_overlay"] < 0.35:
        reasons.append("dark_overlay<0.35")
    if checks["red_top_center"] < 0.06:
        reasons.append("red_top_center<0.06")
    if checks["green_button"] < 0.45:
        reasons.append("green_button<0.45")
    if not (0.25 <= checks["yellow_button"] <= 0.70):
        reasons.append("yellow_button_out_of_range")
    if checks["green_all"] < 0.04:
        reasons.append("green_all<0.04")
    if checks["yellow_all"] < 0.07:
        reasons.append("yellow_all<0.07")
    # Kept for legacy diagnostics/tests; outcome/readiness no longer depend on
    # this single all-in-one gate.
    is_lb = not reasons

    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)

    def _match_tpl(path: Path, roi: tuple[int, int, int, int] | None = None) -> float:
        tpl_bgr = _load_bgr_template(str(path))
        if tpl_bgr is None:
            return 0.0
        src = bgr
        if roi is not None:
            x0, y0, x1, y1 = roi
            src = bgr[y0:y1, x0:x1]
        if src.size == 0 or tpl_bgr.shape[0] > src.shape[0] or tpl_bgr.shape[1] > src.shape[1]:
            return 0.0
        try:
            return float(cv2.matchTemplate(src, tpl_bgr, cv2.TM_CCOEFF_NORMED).max())
        except Exception:
            return 0.0

    # Victory splash (胜利 + 170 ribbon + 点击跳过): dark full-screen overlay,
    # yellow logo text and green ribbon/button region.  Short-circuit template
    # matching on unmistakable non-splash frames to keep per-frame cost low.
    splash_template_score = 0.0
    if (checks["dark_overlay"] >= 0.65 and checks["yellow_logo"] >= 0.25
            and checks["green_logo"] >= 0.20):
        splash_template_score = _match_tpl(WIN_SPLASH_TEMPLATE)
    splash_reasons: list[str] = []
    if checks["dark_overlay"] < 0.70:
        splash_reasons.append("dark_overlay<0.70")
    if checks["yellow_logo"] < 0.28:
        splash_reasons.append("yellow_logo<0.28")
    if checks["green_logo"] < 0.22:
        splash_reasons.append("green_logo<0.22")
    if splash_template_score < 0.72:
        splash_reasons.append("splash_template<0.72")
    is_splash = not splash_reasons

    # LOSS outcome: grey ribbon template on card/loading/ready pages.  No
    # green_all/green_button prefilter because loading/ready pages have green
    # chrome; the local ribbon template discriminates real LOSS pages.
    loss_candidate = bool(
        checks["dark_overlay"] >= 0.35
        and checks["grey_top_center"] >= 0.15
    )
    loss_template_score = 0.0
    if loss_candidate and LOSS_RIBBON_TEMPLATE.exists():
        loss_template_score = _match_tpl(LOSS_RIBBON_TEMPLATE)
    is_loss_lb = bool(loss_candidate and loss_template_score >= 0.80)

    # WIN outcome: red 恭喜! ribbon template on loading or ready leaderboard.
    # Independent of green_button so the loading page (点击跳过..., no buttons)
    # is still recognized as WIN.
    win_ribbon_candidate = bool(
        not is_splash
        and checks["dark_overlay"] >= 0.35
        and checks["red_top_center"] >= 0.06
        and checks["grey_top_center"] < 0.08
    )
    win_template_score = 0.0
    if win_ribbon_candidate and WIN_RIBBON_TEMPLATE.exists():
        win_template_score = _match_tpl(WIN_RIBBON_TEMPLATE)
    is_win_lb = bool(win_ribbon_candidate and win_template_score >= 0.80)

    # Ready-state buttons: BOTH real bottom buttons must be present.  This is
    # the ONLY gate for clicking 再来一局; card page and 点击跳过... loading page
    # have no such buttons (scores <=0.25).
    ready_green_score = 0.0
    ready_yellow_score = 0.0
    if (is_win_lb or is_loss_lb) and not is_splash:
        ready_green_score = _match_tpl(READY_GREEN_BTN_TEMPLATE, _READY_BTN_ROI)
        ready_yellow_score = _match_tpl(READY_YELLOW_BTN_TEMPLATE, _READY_BTN_ROI)
    # LOSS 4-person card page has no bottom green 手牌分 chrome (green_all<0.03).
    is_loss_cards = bool(is_loss_lb and checks["green_all"] < 0.03)
    # Phase 11 QoL: detect visible bottom 点击跳过 on the 4-person card page.
    # Only evaluated on a confirmed LOSS card page (cheap conditional match).
    skip_score = 0.0
    if is_loss_cards and RESULT_SKIP_TEMPLATE.exists():
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        skip_score = _match_gray_template(
            RESULT_SKIP_TEMPLATE, gray, roi=_SKIP_TEXT_ROI, scale=1.0
        )
    settlement_skip_visible = bool(is_loss_cards and skip_score >= 0.75)
    is_settlement_card_page = bool(is_loss_cards)
    continue_button_ready = bool(
        (is_win_lb or (is_loss_lb and not is_loss_cards))
        and ready_green_score >= 0.80
        and ready_yellow_score >= 0.80
        and checks["green_button"] >= 0.45
        and 0.25 <= checks["yellow_button"] <= 0.70
    )

    template_score = 0.0
    if is_splash:
        template_score = splash_template_score
    elif is_loss_lb:
        template_score = loss_template_score
    elif is_win_lb:
        template_score = win_template_score
    elif is_lb:
        template_score = win_template_score
    outcome = "UNKNOWN"
    if is_splash or is_win_lb:
        outcome = "WIN"
    elif is_loss_lb:
        outcome = "LOSS"
    is_result_page = bool(is_win_lb or is_lb or is_splash or is_loss_lb)
    is_leaderboard = bool(is_win_lb or is_loss_lb or is_lb)
    if is_splash:
        leaderboard_phase = "splash"
    elif is_loss_cards:
        leaderboard_phase = "cards"
    elif (is_win_lb or is_loss_lb) and continue_button_ready:
        leaderboard_phase = "ready"
    elif is_win_lb or is_loss_lb:
        leaderboard_phase = "loading"
    else:
        leaderboard_phase = "unknown"
    is_loading = bool(is_leaderboard and leaderboard_phase == "loading")
    confidence = (
        round(max(0.0, min(1.0, template_score)), 4)
        if is_result_page else 0.0
    )
    settlement = {
        "outcome": outcome,
        "own_final_score": None,
        "teammate_final_score": None,
        "opponent_final_scores": None,
        "own_score": None,
        "teammate_score": None,
        "opponent_scores": None,
        "team_rank": None,
        "own_rank": None,
        "rank": None,
        "coin_delta": None,
        "own_coin_delta": None,
        "teammate_coin_delta": None,
        "players": None,
        "extraction_source": "uncalibrated_no_ocr",
        "uncertain_fields": [
            "own_final_score", "teammate_final_score", "opponent_final_scores",
            "rank", "coin_delta",
        ],
    }
    if outcome == "LOSS":
        template_used = LOSS_RIBBON_TEMPLATE
    elif is_splash:
        template_used = WIN_SPLASH_TEMPLATE
    else:
        template_used = WIN_RIBBON_TEMPLATE
    sources = [
        "data/screenshots/ui/uno_duo_u08_result_duo.png",
        "data/screenshots/ui/uno_duo_u09_result_duo_stable.png",
        "runs/agent_auto_20261220_100707/frame_result.png",
        "data/screenshots/ui/uno_duo_u06_victory_anim30.png",
        "data/screenshots/ui/uno_duo_u07_victory_anim40.png",
    ]
    if outcome == "LOSS":
        sources.append(
            "runs/agent_auto_20261220_123002/matches/match_002/frame_result.png"
        )
        sources.append(
            "runs/agent_auto_20261220_130012/matches/match_001/frame_result.png"
        )
    if continue_button_ready:
        sources.append(
            "runs/agent_auto_20261220_130012/frames/loss_m001_f135_ready.png"
        )
    if settlement_skip_visible:
        sources.append(
            "runs/agent_auto_20261220_135006/matches/match_002/frame_result.png"
        )
    return {
        "is_leaderboard": is_leaderboard,
        "is_result_page": is_result_page,
        "is_victory_splash": bool(is_splash),
        # Strictly separate outcome from ready-button clickability.
        "continue_button_ready": continue_button_ready,
        "leaderboard_ready": continue_button_ready,
        "is_leaderboard_ready": continue_button_ready,
        "is_leaderboard_loading": is_loading,
        "is_loss_cards": is_loss_cards,
        "is_settlement_card_page": is_settlement_card_page,
        "settlement_skip_visible": settlement_skip_visible,
        "settlement_skip_score": round(skip_score, 4),
        "leaderboard_phase": leaderboard_phase,
        "outcome": outcome,
        "confidence": confidence,
        "template_score": round(template_score, 4),
        "win_template_score": round(win_template_score, 4),
        "loss_template_score": round(loss_template_score, 4),
        "splash_template_score": round(splash_template_score, 4),
        "ready_green_btn_score": round(ready_green_score, 4),
        "ready_yellow_btn_score": round(ready_yellow_score, 4),
        "loss_candidate": loss_candidate,
        "settlement": settlement,
        "checks": {k: round(v, 4) for k, v in checks.items()},
        "reasons": reasons,
        "splash_reasons": splash_reasons,
        "sources": sources,
        "template": str(template_used.relative_to(ROOT)),
        # Legacy key kept for compatibility: both LOSS and DRAW templates are
        # not both available (DRAW remains uncalibrated -> UNKNOWN).
        "loss_draw_template_available": False,
        "loss_template_available": bool(LOSS_RIBBON_TEMPLATE.exists()),
        "draw_template_available": False,
        "note": "WIN/LOSS outcome templates decoupled from ready-button templates; loading/card/splash never clickable until green 再来一局 + yellow 和队友再来一局 detected; unseen DRAW -> UNKNOWN, numeric fields null (no OCR)",
    }
