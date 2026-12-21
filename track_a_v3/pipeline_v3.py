"""Track A v3 pipeline: 2-class YOLO (card_strip + top_card) + decoupled heads.

One YOLO11n forward produces both hand strips and the top-card box.  The top
crop can be:
  * ``yolo``  : scheme 1 - square crop expanded around detected top_card box
                (fallback to fixed central crop if detector finds nothing);
  * ``seg``   : scheme 2 - deterministic colour/white segmentation crop, no
                learned localization;
  * ``fixed`` : v2 fixed central crop [730,310,320,320] (A/B reference).
Hand/top classification heads are the decoupled color RGB + color-invariant
glyph-mask models; wild symbol -> WILD colour; non-wild colour constrained by
frozen vision_gate.effective_color.  No flips anywhere.
"""
from __future__ import annotations

import copy
import ctypes
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw

from phase1.protocol import Action, map_to_crop, parse_action
from track_a import schema_v1 as S
from track_a.models import preprocess_pil
from track_a.prototypes import hand_slot_cv_spike as HSV
from track_a_v2.features import (
    HAND_COLOR_INPUT,
    HAND_SYMBOL_INPUT,
    IMAGENET_MEAN,
    IMAGENET_STD,
    TOP_V2_CROP_BOX,
    TOP_V2_INPUT,
)
from track_a_v2.models_v2 import decode_color_single, decode_symbol_single, decode_top_v2
from track_a_v2.pipeline_v2 import (
    CANVAS_H,
    CANVAS_W,
    DEFAULT_YOLO_CONF,
    DEFAULT_YOLO_IOU,
    FENCE,
    TrackAV2Predictor,
    _preload_cuda_libs,
    decode_yolo_output,
    letterbox_yolo,
    make_slot_dict,
    nms_xyxy,
    preprocess_symbol_torch,
)
from track_a_v2.yolo_data_v2 import (
    ROI_H as V2_ROI_H,
    ROI_W as V2_ROI_W,
    ROI_X as V2_ROI_X,
    ROI_Y as V2_ROI_Y,
    _clip_box_to_roi,
)
from track_a_v3.yolo_data_v3 import (
    ROI_H,
    ROI_W,
    ROI_X,
    ROI_Y,
    SEARCH_REGION,
    segment_top_card_box,
)
from runtime.match_tracker import MatchTracker
from runtime.challenge_policy import evaluate_plus4_challenge
from runtime.ui_detectors import (
    detect_plus4_challenge_animation,
    detect_timeup_banner,
)
from table_context import TableContextExtractor, format_battlefield_line
from table_context.extractor import TEAMMATE_HAND_ROI
from uno_engine.engine import Decision, decide
from uno_engine.state import GameState
from vision_gate.gate import ColorHysteresis, GateConfig, analyze_rgb
from vision_gate.plus2 import Plus2StateTracker, is_draw2_label, is_unknown_label

CLASS_NAMES = ("card_strip", "top_card")
TOP_CROP_SIDE_RANGE = (280, 460)
TOP_CROP_SIDE_FACTOR = 1.25
# Scheme-1 refinement (selected on r03 val): centre is blended with the fixed
# crop centre and crop side is fixed 320 so the card scale matches training;
# pure YOLO box expansion let same-colour stack blobs inflate the crop.
TOP_CROP_FIXED_BLEND = 0.0
TOP_CROP_FIXED_SIDE = 272
MODAL_SCENES = ("challenge_prompt", "color_select", "draw_result")
HAND_HIGHLIGHT_Y_NORM_MAX = 845
CHALLENGE_POLICY_DEFAULT = "DO_NOT_CHALLENGE"
CHALLENGE_DECLINE_DEFAULT = (374, 719)
# Short real self +4 penalty animation hold after a challenge prompt or the
# visible self +4 badge: during this window wild4 + zero floated waits N.
PLUS4_PENALTY_HOLD_S = 6.0
# Auto-float geometry cross-check (norm 0..1000, center-y of card box).
# Real-device observations: fully floated playable cards center y ~795-826
# (height ~300-378 px); dropped/unplayable cards ~864-891 (height ~197-244).
HAND_FLOAT_ABS_CY_MAX = 850.0
HAND_FLOAT_ABS_H_MIN = 250.0
HAND_FLOAT_REL_RAISE_MIN = 25.0
HAND_FLOAT_REL_H_MIN = 200.0
HAND_BOX_MIN_HEIGHT_RATIO = 0.45
DRAWN_CARD_CROP = (945, 540, 440)  # center x/y, square side on 1706x960


@lru_cache(maxsize=1)
def _button_config() -> tuple[dict, str]:
    path = Path(__file__).resolve().parents[1] / "config" / "waydroid_buttons_1706x960.json"
    try:
        import json
        cfg = json.loads(path.read_text(encoding="utf-8"))
        return cfg, str(cfg.get("CHALLENGE_POLICY") or CHALLENGE_POLICY_DEFAULT)
    except Exception:
        return {}, CHALLENGE_POLICY_DEFAULT


def button_norm(name: str, default: tuple[int, int]) -> tuple[int, int]:
    cfg, _ = _button_config()
    b = (cfg.get("buttons") or {}).get(name)
    if isinstance(b, dict) and "x_norm" in b and "y_norm" in b:
        return int(b["x_norm"]), int(b["y_norm"])
    return default


def challenge_policy() -> str:
    _, pol = _button_config()
    return pol


def challenge_decline_norm() -> tuple[int, int]:
    return button_norm("plus4_decline_btn", CHALLENGE_DECLINE_DEFAULT)


def challenge_call_norm() -> tuple[int, int]:
    # Phase 13: pixel-measured on real m003 f891, crosshair-confirmed preview.
    return button_norm("plus4_challenge_btn", (627, 721))


def challenge_call_enabled() -> bool:
    cfg, _ = _button_config()
    return bool(
        cfg.get("CHALLENGE_CALL_ENABLED") is True
        and str(cfg.get("CHALLENGE_DECISION_MODE") or "").upper() == "CONSERVATIVE_EV"
    )


def _box_center_norm(box: list[int] | tuple[int, int, int, int]) -> tuple[int, int]:
    x, y, w, h = (int(v) for v in box[:4])
    cx = x + (w - 1) / 2.0
    cy = y + (h - 1) / 2.0
    return (
        max(0, min(1000, int(round(cx / (CANVAS_W - 1) * 1000.0)))),
        max(0, min(1000, int(round(cy / (CANVAS_H - 1) * 1000.0)))),
    )


def decode_yolo_output_multiclass(
    out: np.ndarray,
    r: float,
    left: int,
    top: int,
    *,
    conf: float = DEFAULT_YOLO_CONF,
    iou: float = DEFAULT_YOLO_IOU,
    min_w: tuple[float, ...] = (12.0, 30.0),
    min_h: tuple[float, ...] = (40.0, 40.0),
) -> list[dict]:
    """Decode YOLO11 multi-class output [1, 4+nc, N] -> ROI-relative boxes."""
    arr = np.asarray(out)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.ndim != 2:
        raise ValueError(f"unexpected YOLO output shape {arr.shape}")
    # Ultralytics exports (4+nc, N); transpose to N x (4+nc).
    if 5 <= arr.shape[0] <= 16:
        arr = arr.T
    if arr.shape[1] < 5:
        raise ValueError(f"unexpected YOLO output shape {arr.shape}")
    nc = arr.shape[1] - 4
    cls_scores = arr[:, 4 : 4 + nc]
    cls_ids = np.argmax(cls_scores, axis=1)
    scores = cls_scores[np.arange(cls_scores.shape[0]), cls_ids]
    mask = scores >= conf
    if not np.any(mask):
        return []
    b = arr[mask, :4]
    s = scores[mask]
    cid = cls_ids[mask]
    cx, cy, w, h = b[:, 0], b[:, 1], b[:, 2], b[:, 3]
    x1 = np.clip((cx - w / 2.0 - left) / r, 0, ROI_W)
    y1 = np.clip((cy - h / 2.0 - top) / r, 0, ROI_H)
    x2 = np.clip((cx + w / 2.0 - left) / r, 0, ROI_W)
    y2 = np.clip((cy + h / 2.0 - top) / r, 0, ROI_H)
    bw = x2 - x1
    bh = y2 - y1
    out_boxes: list[dict] = []
    for cls in range(nc):
        cm = cid == cls
        if not np.any(cm):
            continue
        mw = min_w[cls] if cls < len(min_w) else min_w[-1]
        mh = min_h[cls] if cls < len(min_h) else min_h[-1]
        valid = cm & (bw >= mw) & (bh >= mh)
        if not np.any(valid):
            continue
        xyxy = np.stack([x1, y1, x2, y2], axis=1)[valid]
        sc = s[valid]
        keep = nms_xyxy(xyxy, sc, iou)
        for k in keep:
            bx1, by1, bx2, by2 = xyxy[k]
            out_boxes.append(
                {
                    "class_id": int(cls),
                    "class_name": CLASS_NAMES[cls] if cls < len(CLASS_NAMES) else str(cls),
                    "roi_box": [float(bx1), float(by1), float(bx2 - bx1), float(by2 - by1)],
                    "score": float(sc[k]),
                }
            )
    return out_boxes


def _square_crop_box_from_abs(box_abs, rgb_w: int, rgb_h: int, *, blend_fixed: float = 0.0, fixed_side: int | None = None) -> list[int]:
    x, y, w, h = (float(v) for v in box_abs)
    cx, cy = x + w / 2.0, y + h / 2.0
    if blend_fixed > 0.0:
        fx, fy, fw, fh = TOP_V2_CROP_BOX
        fcx, fcy = fx + fw / 2.0, fy + fh / 2.0
        a = 1.0 - blend_fixed
        cx = a * cx + blend_fixed * fcx
        cy = a * cy + blend_fixed * fcy
    if fixed_side is not None:
        side = int(fixed_side)
    else:
        side = int(round(max(w, h) * TOP_CROP_SIDE_FACTOR))
        side = max(TOP_CROP_SIDE_RANGE[0], min(TOP_CROP_SIDE_RANGE[1], side))
    side = min(side, rgb_w, rgb_h)
    x0 = int(round(cx - side / 2.0))
    y0 = int(round(cy - side / 2.0))
    x0 = max(0, min(rgb_w - side, x0))
    y0 = max(0, min(rgb_h - side, y0))
    return [x0, y0, side, side]


def central_compact_top_box(rgb: np.ndarray, effective_color: str) -> list[int] | None:
    """Scheme 2 deterministic compact colour/white segmentation box (abs coords)."""
    ec = str(effective_color or "").upper()
    if ec in ("R", "Y", "G", "B"):
        return segment_top_card_box(rgb, ec, "0")
    # WILD / UNKNOWN: white+black card artwork mask
    return segment_top_card_box(rgb, "WILD", "wild")


def filter_duplicate_hand_boxes(hand_boxes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop tiny duplicate/reflection hand boxes (e.g. Hand(9) transient).

    Keeps boxes whose height is at least 45% of the tallest detected card
    (floated ~330-378, unfloated ~197-244; reflection/duplicate strips are
    ~61-148) and removes shorter nested/overlapping duplicates.
    """
    if len(hand_boxes) <= 1:
        return hand_boxes
    max_h = max(int(b["box"][3]) for b in hand_boxes)
    kept = [
        b for b in hand_boxes
        if max_h <= 0 or int(b["box"][3]) >= HAND_BOX_MIN_HEIGHT_RATIO * max_h
    ]
    # Narrow edge-sliver suppression: a mostly occluded false strip (~22px)
    # beside a real card carries no rank glyph and must not become an extra slot.
    if len(kept) > 2:
        widths = sorted(int(b["box"][2]) for b in kept)
        n_w = len(widths)
        med_w = (widths[(n_w - 1) // 2] + widths[n_w // 2]) / 2.0
        if med_w > 0:
            kept = [b for b in kept if int(b["box"][2]) >= 0.4 * med_w]
    # Nested/adjacent duplicate removal: sort taller first.
    ordered = sorted(kept, key=lambda b: (-int(b["box"][3]), int(b["box"][0])))
    out: list[dict[str, Any]] = []
    for b in ordered:
        x, y, w, h = (int(v) for v in b["box"])
        dup = False
        for k in out:
            kx, ky, kw, kh = (int(v) for v in k["box"])
            ix = min(x + w, kx + kw) - max(x, kx)
            if ix < 0.6 * max(1, min(w, kw)):
                continue
            # vertically overlapping or almost adjacent
            gap = max(y, ky) - min(y + h, ky + kh)
            if gap <= 12 and h <= 0.8 * kh:
                dup = True
                break
        if not dup:
            out.append(b)
    out.sort(key=lambda b: int(b["box"][0]))
    return out


def dedupe_same_label_nested_hand_slots(
    slots: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Drop nested duplicate hand slots that share the same classified label.

    The pre-classification box filter cannot see labels and only removes
    duplicates that are clearly shorter (``h <= 0.8 * kh``).  A false inner
    box with nearly the same height as the real card (live m003 f902: a 76px
    wide 万能+4 strip fully contained inside the real 215px wide 万能+4 card,
    same y/height) slips through and inflates hand_count from 2 to 3, which in
    turn skips the UNO call.  Once labels are known we can safely remove a
    contained same-label box only when geometry proves containment/overlap.

    Guard rails:
      * labels must be identical and known;
      * wild4 (万能+4) containment dedup is unconditional for the P0 bug;
      * other labels need both confidences >= 0.25 so low-confidence Gold g39
        wild mislabels are never altered (Gold-43 / r02 zero-regression).
    """
    n = len(slots)
    if n < 2:
        return slots
    drop: set[int] = set()

    def _conf(s: dict[str, Any]) -> float:
        try:
            return float(s.get("confidence", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    for i in range(n):
        if i in drop:
            continue
        a = slots[i]
        la = str(a.get("label") or "").strip()
        if not la or la.lower().startswith("unknown"):
            continue
        va = a.get("visible_box") or a.get("clickable_box") or []
        if not isinstance(va, (list, tuple)) or len(va) < 4:
            continue
        ax, ay, aw, ah = (int(v) for v in va[:4])
        if aw <= 0 or ah <= 0:
            continue
        ca = _conf(a)
        for j in range(i + 1, n):
            if j in drop:
                continue
            b = slots[j]
            lb = str(b.get("label") or "").strip()
            if lb != la:
                continue
            vb = b.get("visible_box") or b.get("clickable_box") or []
            if not isinstance(vb, (list, tuple)) or len(vb) < 4:
                continue
            bx, by, bw, bh = (int(v) for v in vb[:4])
            if bw <= 0 or bh <= 0:
                continue
            cb = _conf(b)
            if la != "万能+4" and min(ca, cb) < 0.25:
                continue
            ix1 = max(ax, bx)
            iy1 = max(ay, by)
            ix2 = min(ax + aw, bx + bw)
            iy2 = min(ay + ah, by + bh)
            iw = max(0, ix2 - ix1)
            ih = max(0, iy2 - iy1)
            if iw <= 0 or ih <= 0:
                continue
            inter = float(iw * ih)
            area_a = float(aw * ah)
            area_b = float(bw * bh)
            min_area = min(area_a, area_b)
            if min_area <= 0:
                continue
            union = area_a + area_b - inter
            iou = inter / union if union > 0 else 0.0
            overlap_x = iw >= 0.75 * min(aw, bw)
            overlap_y = ih >= 0.70 * min(ah, bh)
            contained = inter >= 0.80 * min_area
            narrow = min(aw, bw) <= 0.75 * max(aw, bw)
            if not (
                iou >= 0.75
                or (overlap_x and overlap_y and contained and narrow)
            ):
                continue
            # Keep the wider/fuller card; drop the nested narrow duplicate.
            if aw < bw:
                drop.add(i)
                break
            if bw < aw:
                drop.add(j)
                continue
            if ca < cb - 1e-9:
                drop.add(i)
                break
            if cb < ca - 1e-9:
                drop.add(j)
                continue
            drop.add(j)
    if not drop:
        return slots
    out: list[dict[str, Any]] = []
    for idx, s in enumerate(slots):
        if idx in drop:
            continue
        ns = dict(s)
        ns["slot"] = len(out)
        out.append(ns)
    return out


def annotate_hand_floats(slots: list[dict[str, Any]]) -> int:
    """Set ``is_floated`` on hand slots using absolute + relative geometry.

    Absolute criterion handles 1-2 card hands where all cards float together.
    Relative criterion (raised >= 25 norm above the lowest card) handles mixed
    floated/unfloated hands and mid-rise frames.  Returns floated count.
    """
    if not slots:
        return 0
    geoms: list[tuple[float, float]] = []
    for s in slots:
        vb = s.get("visible_box") or s.get("clickable_box") or [0, 0, 0, 0]
        x, y, w, h = (float(v) for v in vb[:4])
        cy = (y + (h - 1.0) / 2.0) / CANVAS_H * 1000.0
        geoms.append((cy, h))
    baseline_cy = max(cy for cy, _h in geoms)
    floated = 0
    for s, (cy, h) in zip(slots, geoms):
        abs_float = bool(cy <= HAND_FLOAT_ABS_CY_MAX and h >= HAND_FLOAT_ABS_H_MIN)
        rel_float = bool(
            baseline_cy - cy >= HAND_FLOAT_REL_RAISE_MIN
            and h >= HAND_FLOAT_REL_H_MIN
        )
        s["is_floated"] = bool(abs_float or rel_float)
        s["float_cy_norm"] = round(cy, 1)
        if s["is_floated"]:
            floated += 1
    return floated


def resolve_plus2_by_float_truth(
    plus2_active: bool | None,
    top_label: Any,
    top_symbol: Any,
    *,
    gate_operable: bool,
    gate_scene: str,
    floated_count: int,
    slots: list[dict[str, Any]],
    badge_visible: bool = False,
) -> tuple[bool | None, bool]:
    """Resolve an active-looking +2 top when UI floats only legal non-+2 cards.

    In 212805 f229-f260 the top was 红+2 while the game floated 红1/红4/
    红Reverse for 32 self-turn frames.  Official float truth proves the +2
    penalty was already consumed before our turn; strictly waiting for a
    +2-only stack response caused a 12s stall until the tracker timed out.
    Phase 17 adds the same proof for a multi-card hand whose only floated
    cards are wilds (195833 m001 f141: 红+2 top, no red cards, only 万能
    raised, 12s silent timeout).
    Phase 16 (203428) extends the proof to:
      * any hand size when every floated card is a recognised non-wild,
        non-+2 card (m004 2-card 红8, m005 3-card 绿禁止, m001 G2 3-card
        蓝0/蓝3/蓝3);
      * a 5+ card hand mixing a floated wild with a floated ordinary/action
        card (m001 G1 f154: 万能+4 + 绿Reverse on 绿+2).
    Small-hand layouts can raise cards geometrically (Gold g19 3-card
    wild+红4), so mixed wild floats require >=5 cards and wild-only floats
    still require >=4 cards; a floated +2 or visible +2 badge always keeps
    the strict pending wait.
    """
    if not (plus2_active is True and is_draw2_label(top_label, top_symbol)
            and gate_operable and gate_scene in ("normal", "plus2_stack", "uno_two_cards")
            and not badge_visible
            and int(floated_count or 0) > 0):
        return plus2_active, False
    floated_labels = [
        str(sl.get("label") or "") for sl in slots
        if sl.get("is_floated")
    ]
    known_floated = [
        lb for lb in floated_labels
        if lb and not lb.lower().startswith("unknown")
    ]
    def _is_wild_label(lb: str) -> bool:
        u = lb.upper()
        return "万能" in lb or u.startswith("WILD")
    wild_flags = [_is_wild_label(lb) for lb in known_floated]
    wild_only = bool(known_floated) and all(wild_flags)
    # Gold g19 (3-card hand, wild+红4 raised by small-hand layout) and the
    # 4-card mixed wild+numbered safeguard must stay strict active +2.
    # Override only when every floated card is recognised and none is +2:
    #   * all non-wild ordinary/action floats -> any hand size (203428 m004
    #     2-card, m005/m001-G2 3-card, 212805 7-card);
    #   * wild-only floats -> >=4 cards (195833 m001 f141);
    #   * mixed wild + ordinary/action floats -> >=5 cards (203428 m001 G1).
    if (known_floated and len(known_floated) == len(floated_labels)
            and not any(is_draw2_label(lb) for lb in known_floated)):
        if not any(wild_flags):
            return False, True
        if wild_only and len(slots) >= 4:
            return False, True
        if len(slots) >= 5:
            return False, True
    return plus2_active, False


def update_plus4_challenge_history(
    *,
    scene: str,
    top_label: Any,
    top_symbol: Any,
    effective_color: Any,
    active_seat: Any,
    query_color: str | None,
    player_seat: str | None,
) -> tuple[str | None, str | None]:
    """Persist (queried colour, challenger seat) across +4 prompt frames.

    * challenge_prompt frames are frozen: noisy underlying-card OCR (m003
      f890 '绿Reverse' during the popup) must not overwrite the saved blue
      queried colour from f880 or the left challenger seat.
    * a wild4 top remembers the last active opponent seat;
    * a known non-wild4 top updates the queried colour to its effective
      colour and closes any previous wild4 seat episode on ordinary frames.
    """
    if str(scene or "") == "challenge_prompt":
        return query_color, player_seat
    top_s = str(top_label or "")
    top_is_wild4 = bool(
        top_symbol == "wild4" or top_s == "万能+4" or "万能+4" in top_s
    )
    if top_is_wild4:
        merged = str(active_seat or "").lower()
        if merged in ("left", "right", "top"):
            player_seat = merged
        return query_color, player_seat
    if top_s and not is_unknown_label(top_label):
        if effective_color in ("R", "B", "G", "Y"):
            query_color = effective_color
        if scene in ("normal", "uno_two_cards", "plus2_stack", "animation"):
            player_seat = None
    return query_color, player_seat


def resolve_plus2_penalty_window(
    *,
    streak: int,
    last_window: bool | None,
    top_label: Any,
    top_symbol: Any = None,
    scene: str,
    gate_operable: bool,
    active_seat: Any,
    floated_count: int,
    badge_visible: bool,
    float_truth_resolved: bool = False,
) -> tuple[int, bool | None, bool | None]:
    """Pure tri-state +2 penalty-window update (Phase 13/16).

    Returns ``(new_streak, new_last, plus2_penalty_window)``:
      * True  : real self +2 penalty animation/badge visible;
      * False : >=2 consecutive stable operable ordinary self-turn frames with
                no +2 badge and either zero floated cards or a confirmed
                non-+2 float-truth resolution (settled ordinary turn);
      * None  : offline / single-frame / ambiguous legacy conservative N.

    ``float_truth_resolved`` lets the 203428 teammates'+2 settled turns flip
    the window to False on the second stable self frame instead of staying
    None because floated_count > 0 while the stack tracker waits for the
    countdown timeout.
    """
    top_is_draw2 = is_draw2_label(top_label, top_symbol)
    if top_is_draw2:
        if badge_visible:
            return 0, True, True
        if (
            str(scene or "") in ("normal", "plus2_stack", "uno_two_cards")
            and bool(gate_operable)
            and str(active_seat or "").lower() == "self"
            and (int(floated_count or 0) == 0 or bool(float_truth_resolved))
        ):
            new_streak = int(streak) + 1
            if new_streak >= 2:
                return new_streak, False, False
            return new_streak, None, None
        if str(scene or "") == "animation":
            return 0, True, True
        return 0, None, None
    if is_unknown_label(top_label):
        return 0, last_window, last_window
    return 0, None, None


class TrackAV3Predictor(TrackAV2Predictor):
    """Track A v3 / v3.1 pipeline.

    v3   : one 2-class YOLO11n (card_strip + top_card) -> v3 top crop/heads.
    v3.1 : hybrid = dedicated v2 single-class hand_strip_yolo for hand boxes +
           v3 2-class YOLO top_card localisation + v3 top heads.  This keeps
           v2's wide-hand (7+) detection accuracy while retaining v3's top
           card fix.  Runtime-only stabilisers (colour hysteresis, modal hand
           cache, hand-label jitter filter, +2 temporal tracker) are opt-in so
           offline Gold/r02 evaluation remains per-frame and unchanged.
    """

    def __init__(
        self,
        *,
        hand_color_ckpt: str | Path,
        hand_symbol_ckpt: str | Path,
        top_color_ckpt: str | Path,
        top_symbol_ckpt: str | Path,
        yolo_onnx: str | Path | None = None,
        hand_yolo_onnx: str | Path | None = None,
        device: str | None = None,
        route: str = "B",
        yolo_conf: float = DEFAULT_YOLO_CONF,
        yolo_iou: float = DEFAULT_YOLO_IOU,
        top_unknown_threshold: float = 0.5,
        top_crop_mode: str = "yolo",
        enable_color_hysteresis: bool = False,
        enable_plus2_tracker: bool = False,
        enable_modal_hand_cache: bool = False,
        enable_hand_label_stabilizer: bool = False,
        hand_label_switch_streak: int = 3,
        hand_label_switch_min_conf: float = 0.55,
        plus2_other_turn_min_frames: int = 2,
        auto_penalty_on_plus2: bool = True,
        strict_gate_popup: bool = True,
        enable_float_constraint: bool = True,
        enable_table_context: bool = False,
    ) -> None:
        if top_crop_mode not in ("yolo", "seg", "fixed"):
            raise ValueError(f"unknown top_crop_mode {top_crop_mode}")
        super().__init__(
            hand_color_ckpt=hand_color_ckpt,
            hand_symbol_ckpt=hand_symbol_ckpt,
            top_color_ckpt=top_color_ckpt,
            top_symbol_ckpt=top_symbol_ckpt,
            yolo_onnx=yolo_onnx,
            device=device,
            route=route,
            yolo_conf=yolo_conf,
            yolo_iou=yolo_iou,
            top_unknown_threshold=top_unknown_threshold,
        )
        self.top_crop_mode = top_crop_mode
        self.last_top_det: dict[str, Any] | None = None
        # Optional second dedicated hand detector (Track A v3.1 hybrid).
        self.hand_yolo_onnx = Path(hand_yolo_onnx) if hand_yolo_onnx else None
        self._hand_yolo_session = None
        self._hand_yolo_input = "images"
        self._hand_yolo_size = 960
        if self.hand_yolo_onnx is not None:
            if not self.hand_yolo_onnx.exists():
                raise FileNotFoundError(f"hand YOLO ONNX not found: {self.hand_yolo_onnx}")
            self._init_hand_yolo(self.hand_yolo_onnx)
        # Runtime-only stabilisers (off for offline Gold/r02 evaluation).
        self.enable_color_hysteresis = bool(enable_color_hysteresis)
        self._color_hysteresis = ColorHysteresis(switch_streak=2) if enable_color_hysteresis else None
        self.enable_plus2_tracker = bool(enable_plus2_tracker)
        self._plus2_tracker = (
            Plus2StateTracker(other_turn_min_frames=plus2_other_turn_min_frames)
            if enable_plus2_tracker else None
        )
        self.enable_modal_hand_cache = bool(enable_modal_hand_cache)
        self.enable_hand_label_stabilizer = bool(enable_hand_label_stabilizer)
        self.hand_label_switch_streak = max(1, int(hand_label_switch_streak))
        self.hand_label_switch_min_conf = float(hand_label_switch_min_conf)
        self.auto_penalty_on_plus2 = bool(auto_penalty_on_plus2)
        self.strict_gate_popup = bool(strict_gate_popup)
        self.enable_float_constraint = bool(enable_float_constraint)
        self._gate_config = GateConfig(
            legacy_animation_draw_result=not self.strict_gate_popup,
        )
        self.drawn_card_min_conf = 0.5
        # Phase 3 global table context + match tracker (opt-in runtime-only;
        # offline Gold/r02 calls keep enable_table_context=False).
        self.enable_table_context = bool(enable_table_context)
        self._table_extractor = TableContextExtractor() if self.enable_table_context else None
        self._match_tracker = MatchTracker() if self.enable_table_context else None
        self._tc_frame_counter = 0
        self._tc_teammate_cache: dict[str, Any] | None = None
        self._modal_hand_cache: dict[str, Any] | None = None
        self._hand_label_state: dict[int, dict[str, Any]] = {}
        self._hand_label_count: int | None = None
        self._expect_color_select_frames = 0
        self._lifecycle_state: str | None = None
        self._pipeline_frame_idx = 0
        self._last_tracker_event_id = 0
        self._last_tracker_events: list[dict[str, Any]] = []
        self._plus4_penalty_until: float = 0.0
        # Phase 13: tri-state +2 penalty window (True real penalty anim/badge,
        # False stably confirmed ordinary self turn, None offline/legacy).
        self._plus2_penalty_streak: int = 0
        self._plus2_penalty_window_last: bool | None = None
        # Phase 13: +4 challenge prompt runtime history (queried colour =
        # last known non-wild4 effective colour before wild4; challenger seat
        # saved while wild4 top is visible on ordinary table frames).
        self._plus4_query_color: str | None = None
        self._plus4_player_seat: str | None = None
        self.last_runtime_flags: dict[str, Any] = {}

    def set_lifecycle_state(self, state: str | None) -> None:
        """Runtime-only lifecycle gate for strict MatchTracker mode.

        Runner calls this before predict_rgb with WAITING_FOR_MATCH / IN_MATCH /
        MATCH_ENDED (or Phase 6 lobby/matchmaking/post-match states).  When set,
        MatchTracker resets on entering IN_MATCH and suppresses all pre-match /
        opening deal artifacts (234748 f62 fake lack-green)."""
        self._lifecycle_state = str(state) if state is not None else None

    def set_frame_idx(self, idx: int | None) -> None:
        if idx is None:
            self._pipeline_frame_idx += 1
        else:
            try:
                self._pipeline_frame_idx = max(0, int(idx))
            except (TypeError, ValueError):
                self._pipeline_frame_idx += 1

    def arm_color_select_expectation(self, frames: int = 8) -> None:
        """Runtime-only: after our own real PC/UPC play, allow the next cube
        selector frames to be promoted to color_select (offline eval never arms)."""
        self._expect_color_select_frames = max(0, int(frames))

    def reset_stream_state(self) -> None:
        if self._color_hysteresis is not None:
            self._color_hysteresis.reset()
        if self._plus2_tracker is not None:
            self._plus2_tracker.reset()
        self._modal_hand_cache = None
        self._hand_label_state.clear()
        self._hand_label_count = None
        self.last_runtime_flags = {}
        if self._match_tracker is not None:
            self._match_tracker.reset()
        self._tc_frame_counter = 0
        self._tc_teammate_cache = None
        self._expect_color_select_frames = 0
        self._pipeline_frame_idx = 0
        self._last_tracker_event_id = 0
        self._last_tracker_events = []
        self._plus4_penalty_until = 0.0
        self._plus2_penalty_streak = 0
        self._plus2_penalty_window_last = None
        self._plus4_query_color = None
        self._plus4_player_seat = None

    def _init_hand_yolo(self, path: Path) -> None:
        _preload_cuda_libs()
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.log_severity_level = 3
        providers = (
            ["CUDAExecutionProvider", "CPUExecutionProvider"]
            if self.device.type == "cuda" else ["CPUExecutionProvider"]
        )
        self._hand_yolo_session = ort.InferenceSession(str(path), so, providers=providers)
        self._hand_yolo_input = self._hand_yolo_session.get_inputs()[0].name
        shape = self._hand_yolo_session.get_inputs()[0].shape
        if isinstance(shape, (list, tuple)) and len(shape) == 4 and isinstance(shape[2], int):
            self._hand_yolo_size = int(shape[2])
        dummy = np.zeros((1, 3, self._hand_yolo_size, self._hand_yolo_size), dtype=np.float32)
        self._hand_yolo_session.run(None, {self._hand_yolo_input: dummy})

    def _detect_yolo_multi(self, roi_rgb: np.ndarray) -> tuple[list[dict], float]:
        if self._yolo_session is None:
            raise RuntimeError("YOLO detector not loaded")
        t0 = time.perf_counter()
        x, r, left, top = letterbox_yolo(roi_rgb, self._yolo_size)
        out = self._yolo_session.run(None, {self._yolo_input: x})[0]
        dets = decode_yolo_output_multiclass(out, r, left, top, conf=self.yolo_conf, iou=self.yolo_iou)
        return dets, (time.perf_counter() - t0) * 1000.0

    def _detect_hand_yolo(self, roi_rgb: np.ndarray, *, conf: float | None = None,
                          iou: float | None = None) -> tuple[list[dict], float]:
        if self._hand_yolo_session is None:
            raise RuntimeError("hand YOLO detector not loaded")
        t0 = time.perf_counter()
        x, r, left, top = letterbox_yolo(roi_rgb, self._hand_yolo_size)
        out = self._hand_yolo_session.run(None, {self._hand_yolo_input: x})[0]
        dets = decode_yolo_output(
            out, r, left, top,
            conf=self.yolo_conf if conf is None else float(conf),
            iou=self.yolo_iou if iou is None else float(iou),
        )
        return dets, (time.perf_counter() - t0) * 1000.0

    def _stabilize_hand_preds(self, hand_preds: list[dict], slots: list[dict]) -> tuple[list[dict], bool]:
        """Suppress single/few-frame raised-card glyph jitter (e.g. 蓝7->蓝4).

        A changed label must persist ``hand_label_switch_streak`` consecutive
        frames before replacing the stable label.  Resets when slot count
        changes (real play/draw shifts hand count).
        """
        if not self.enable_hand_label_stabilizer or not hand_preds:
            return hand_preds, False
        if self._hand_label_count != len(hand_preds):
            self._hand_label_count = len(hand_preds)
            self._hand_label_state.clear()
        out: list[dict] = []
        blocked = False
        for i, pred in enumerate(hand_preds):
            color, symbol = pred["color"], pred["symbol"]
            label = S.format_card_label(color, symbol)
            st = self._hand_label_state.get(i)
            if st is None:
                self._hand_label_state[i] = {
                    "stable": label, "candidate": None, "streak": 0,
                    "stable_pred": dict(pred),
                }
                out.append(pred)
                continue
            if label == st["stable"]:
                st["candidate"] = None
                st["streak"] = 0
                st["stable_pred"] = dict(pred)
                out.append(pred)
                continue
            min_conf = float(getattr(self, "hand_label_switch_min_conf", 0.55))
            conf = float(pred.get("confidence", 1.0))
            # Phase 14 P0 (m002 f671-f699 黄禁止 locked at 红0/unknown):
            # a real card whose glyph confidence stays below min_conf (e.g.
            # 黄禁止 at 0.38-0.52 after the hand count changes 3->2) must
            # still be able to replace a stale/transitional stable label once
            # it persists.  Low-confidence candidates therefore still
            # accumulate a streak; single-frame low-conf jitter remains
            # blocked because it resets before reaching switch_streak.
            low_conf = conf < min_conf
            if label == st.get("candidate"):
                st["streak"] = int(st.get("streak", 0)) + 1
            else:
                st["candidate"] = label
                st["streak"] = 1
            required_streak = self.hand_label_switch_streak
            if low_conf:
                # Require one extra consecutive frame for low-confidence
                # switches to avoid locking onto transient animation frames.
                required_streak = self.hand_label_switch_streak + 1
            if st["streak"] >= required_streak:
                st["stable"] = label
                st["stable_pred"] = dict(pred)
                st["candidate"] = None
                st["streak"] = 0
                out.append(pred)
            else:
                blocked = True
                out.append(dict(st["stable_pred"]))
        return out, blocked

    @staticmethod
    def _fallback_card_color(crop_rgb: np.ndarray) -> str | None:
        """Dominant-colour fallback so teammate colour survives symbol uncertainty."""
        if crop_rgb.size == 0:
            return None
        a = crop_rgb.astype(np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        masks = {
            "R": (r > 130) & (r - g > 45) & (r - b > 45),
            "Y": (r > 155) & (g > 115) & (b < 125) & (r - b > 65) & (g - b > 30),
            "G": (g > 105) & (g - r > 22) & (g - b > 28),
            "B": (b > 105) & (b - r > 32) & (b - g > 12),
        }
        counts = {k: int(m.sum()) for k, m in masks.items()}
        best = max(counts, key=lambda k: counts[k])
        total = int(crop_rgb.shape[0] * crop_rgb.shape[1])
        if counts[best] < max(60, int(total * 0.08)):
            return None
        return best

    @staticmethod
    def _dedupe_teammate_boxes(items: list[tuple[list[int], float]]) -> list[list[int]]:
        """Score-ordered NMS for wide-hand duplicate/bridge boxes.

        Dense real fans have adjacent IoU ~0.07-0.20 (even at 18 cards);
        duplicate/bridging detections in 213018 f144 measured 0.49-0.51.
        """
        if len(items) <= 1:
            return [b for b, _s in items]
        ordered = sorted(items, key=lambda it: (-float(it[1]), int(it[0][0])))
        kept: list[tuple[list[int], float]] = []
        for box, score in ordered:
            bx, by, bw, bh = box
            duplicate = False
            for kb, _ks in kept:
                kx, ky, kw, kh = kb
                ix1 = max(bx, kx); iy1 = max(by, ky)
                ix2 = min(bx + bw, kx + kw); iy2 = min(by + bh, ky + kh)
                if ix2 <= ix1 or iy2 <= iy1:
                    continue
                inter = float((ix2 - ix1) * (iy2 - iy1))
                union = float(bw * bh + kw * kh) - inter
                if union > 0 and inter / union >= 0.45:
                    duplicate = True
                    break
            if not duplicate:
                kept.append((box, score))
        kept.sort(key=lambda it: int(it[0][0]))
        return [b for b, _s in kept]

    def _classify_teammate_hand(self, rgb: np.ndarray) -> dict[str, Any]:
        """Detect + classify the top-centre teammate open hand reusing heads."""
        if self._hand_yolo_session is None:
            return {"cards": [], "colors": [], "boxes": [], "count": 0}
        x0, y0, x1, y1 = TEAMMATE_HAND_ROI
        roi = np.ascontiguousarray(rgb[y0:y1, x0:x1])
        # Teammate fan is smaller/overlapped; lower conf (0.15, iou 0.5)
        # recovers the leftmost overlapped card (Gold g42: 8/8).
        dets, _ms = self._detect_hand_yolo(roi, conf=0.15, iou=0.5)
        items: list[tuple[list[int], float]] = []
        for d in dets:
            rx, ry, rw, rh = d["roi_box"]
            if rw < 10 or rh < 12:
                continue
            items.append((
                [
                    int(round(rx)) + x0, int(round(ry)) + y0,
                    int(round(rw)), int(round(rh)),
                ],
                float(d.get("score", 0.0)),
            ))
        boxes = self._dedupe_teammate_boxes(items)
        if not boxes:
            return {"cards": [], "colors": [], "boxes": [], "count": 0}
        from track_a.crops import hand_slot_crop_box

        crop_arrays: list[np.ndarray] = []
        h_rgb, w_rgb = rgb.shape[:2]
        for vb in boxes:
            hx, hy, hw, hh = hand_slot_crop_box(vb)
            hx = max(0, min(w_rgb - 1, hx)); hy = max(0, min(h_rgb - 1, hy))
            hw = max(1, min(hw, w_rgb - hx)); hh = max(1, min(hh, h_rgb - hy))
            crop_arrays.append(rgb[hy:hy + hh, hx:hx + hw])
        crops = [Image.fromarray(arr) for arr in crop_arrays]
        # Fast numpy/cv2 colour-input path (same math as preprocess_pil).
        cw, ch = int(HAND_COLOR_INPUT[0]), int(HAND_COLOR_INPUT[1])
        mean_a = np.asarray(IMAGENET_MEAN, dtype=np.float32).reshape(3, 1, 1)
        std_a = np.asarray(IMAGENET_STD, dtype=np.float32).reshape(3, 1, 1)
        carrs = []
        for arr in crop_arrays:
            rz = cv2.resize(arr, (cw, ch), interpolation=cv2.INTER_LINEAR)
            fz = rz.astype(np.float32) / 255.0
            carrs.append((np.transpose(fz, (2, 0, 1)) - mean_a) / std_a)
        hx_in = torch.from_numpy(np.stack(carrs, axis=0)).to(self.device)
        hs_in = preprocess_symbol_torch(crops, HAND_SYMBOL_INPUT, self.device)
        with torch.inference_mode():
            hc_logits = self.hand_color(hx_in)
            hs_logits = self.hand_symbol(hs_in)
            cp = decode_color_single(hc_logits)
            sp = decode_symbol_single(hs_logits)
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        cards: list[str] = []
        colors: list[str] = []
        for c, sym, arr in zip(cp, sp, crop_arrays):
            color, symbol = c["color"], sym["symbol"]
            if symbol in S.WILD_SYMBOLS:
                color = "WILD"
            if color not in ("R", "Y", "G", "B", "WILD"):
                fb = self._fallback_card_color(arr)
                if fb:
                    color = fb
            if color == "UNKNOWN":
                fb = self._fallback_card_color(arr)
                if fb:
                    color = fb
            if not S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=True):
                if color in ("R", "Y", "G", "B", "WILD"):
                    symbol = "UNKNOWN"
                else:
                    color, symbol = "UNKNOWN", "UNKNOWN"
            if color in ("R", "Y", "G", "B", "WILD"):
                colors.append(color)
            if color != "UNKNOWN" and symbol != "UNKNOWN":
                cards.append(S.format_card_label(color, symbol))
            elif color != "UNKNOWN":
                cards.append(f"{color}?")
            else:
                cards.append("unknown")
        return {
            "cards": cards,
            "colors": colors,
            "boxes": boxes,
            "count": len(boxes),
        }

    def _teammate_for_context(self, rgb: np.ndarray) -> dict[str, Any]:
        """Teammate classifier with 2-frame cadence + always-refresh danger zone."""
        if self._tc_teammate_cache is None:
            fresh = self._classify_teammate_hand(rgb)
            self._tc_teammate_cache = fresh
            return fresh
        # Danger zone (0-2 remaining) refreshes every frame; otherwise reuse
        # the previous frame result on even ticks to bound context latency.
        if int(self._tc_teammate_cache.get("count", 0)) <= 2:
            fresh = self._classify_teammate_hand(rgb)
            self._tc_teammate_cache = fresh
            return fresh
        self._tc_frame_counter += 1
        if self._tc_frame_counter % 2 == 1:
            fresh = self._classify_teammate_hand(rgb)
            self._tc_teammate_cache = fresh
            return fresh
        return self._tc_teammate_cache

    def _synthetic_drawn_card(self, rgb: np.ndarray, color: str) -> tuple[Image.Image | None, dict[str, Any]]:
        """Reconstruct a card face from the tight drawn-card crop + corner glyph."""
        tx0, ty0, tx1, ty1 = 825, 385, 1065, 562
        tight = rgb[ty0:ty1, tx0:tx1]
        if tight.size == 0:
            return None, {"mode": "tight_empty"}
        gx0, gy0, gx1, gy1 = 835, 390, 920, 490
        roi = rgb[gy0:gy1, gx0:gx1]
        if roi.size == 0:
            return None, {"mode": "glyph_empty"}
        mx = roi.max(axis=2).astype(np.int16)
        mn = roi.min(axis=2).astype(np.int16)
        sat = (mx - mn) / np.maximum(mx, 1)
        white = ((mx > 185) & (sat < 0.28)).astype(np.uint8)
        n, lab, stats, _cent = cv2.connectedComponentsWithStats(white, 8)
        best = None
        rh, rw = roi.shape[:2]
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            if area < 150 or x <= 0 or y <= 0 or x + w >= rw or y + h >= rh:
                continue
            if best is None or area > best[0]:
                best = (area, i)
        if best is None:
            return None, {"mode": "glyph_missing"}
        wm = (lab == best[1]).astype(np.uint8)
        dark = (mx < 96).astype(np.uint8)
        wd = cv2.dilate(wm, np.ones((7, 7), np.uint8), iterations=1)
        alpha = ((wm > 0) | ((dark > 0) & (wd > 0))).astype(np.uint8) * 255
        ys, xs = np.where(alpha > 0)
        if len(xs) == 0:
            return None, {"mode": "glyph_no_alpha"}
        y0g, y1g = int(ys.min()), int(ys.max()) + 1
        x0g, x1g = int(xs.min()), int(xs.max()) + 1
        alpha = alpha[y0g:y1g, x0g:x1g]
        wm = wm[y0g:y1g, x0g:x1g]
        gh, gw = alpha.shape
        # Closed-counter topology of the white digit shape: 8 has two holes,
        # 9 has one upper hole, 6 has one lower hole, 7/1 have none.  The
        # downsized synthetic card loses small counters, so keep the raw
        # topology to correct 8<->9/6 confusions (200804 f454 红9, 184805
        # f577 红6 were both read as 红8 by the symbol head).
        glyph_holes: list[dict[str, float]] = []
        try:
            inv = (1 - wm).astype(np.uint8)
            hn, _hl, hstats, hcent = cv2.connectedComponentsWithStats(inv, 4)
            for j in range(1, hn):
                hx, hy, hw, hh, ha = (int(v) for v in hstats[j])
                if ha < 10:
                    continue
                if hx == 0 or hy == 0 or hx + hw >= gw or hy + hh >= gh:
                    continue
                glyph_holes.append({
                    "area": int(ha),
                    "cx": round(float(hcent[j][0]) / max(1, gw), 3),
                    "cy": round(float(hcent[j][1]) / max(1, gh), 3),
                })
        except Exception:
            glyph_holes = []
        rgba = np.zeros((gh, gw, 4), dtype=np.uint8)
        rgba[..., 3] = alpha
        rgba[..., :3] = 255
        rgba[(alpha > 0) & (wm == 0), :3] = 20
        glyph = Image.fromarray(rgba, "RGBA")
        palette = {
            "R": (206, 34, 40), "Y": (236, 194, 28),
            "G": (36, 150, 68), "B": (30, 92, 186),
        }
        if color not in palette:
            return None, {"mode": "color_unknown"}
        canvas = Image.new("RGBA", (320, 320), (248, 248, 248, 255))
        dr = ImageDraw.Draw(canvas)
        dr.rounded_rectangle([40, 0, 280, 320], radius=20, fill=(250, 250, 250, 255))
        dr.rounded_rectangle([48, 8, 272, 312], radius=14, fill=palette[color] + (255,))
        dr.ellipse([54, 58, 266, 278], outline=(248, 248, 248, 255), width=8)

        def _paste(cx: int, cy: int, h: int, rot: int = 0) -> None:
            ww = max(1, int(round(glyph.width * h / max(1, glyph.height))))
            gg = glyph.resize((ww, h))
            if rot == 180:
                gg = gg.rotate(180)
            canvas.alpha_composite(gg, (int(cx - ww / 2), int(cy - h / 2)))

        _paste(83, 58, 40)
        _paste(237, 262, 40, 180)
        _paste(160, 165, 132)
        out = canvas.convert("RGB")
        return out, {
            "mode": "synthetic_glyph", "glyph_box": [gx0, gy0, gx1, gy1],
            "glyph_size": [gw, gh], "tight_box": [tx0, ty0, tx1, ty1],
            "glyph_holes": len(glyph_holes),
            "glyph_hole_centroids": glyph_holes,
        }

    @staticmethod
    def _correct_drawn_symbol_topology(symbol: str, syn_info: dict[str, Any]) -> str:
        """Correct 8 vs 9/6 confusion using closed-counter topology."""
        holes = syn_info.get("glyph_hole_centroids") if isinstance(syn_info, dict) else None
        if not isinstance(holes, list):
            return symbol
        n = len(holes)
        sym = str(symbol or "")
        if sym == "8" and n == 1:
            cy = float(holes[0].get("cy", 0.5))
            if cy <= 0.45:
                return "9"
            if cy >= 0.55:
                return "6"
        elif sym in ("6", "9") and n >= 2:
            return "8"
        return symbol

    @staticmethod
    def _dominant_drawn_pixel_color(rgb: np.ndarray) -> tuple[str | None, dict[str, float]]:
        """Pixel colour dominance on the tight drawn-card face crop.

        The popup occludes part of the drawn card; tiny resized colour heads
        can return UNKNOWN/low confidence (234748 f565 red4 was UNKNOWN,
        f538 yellow6 conf 0.19).  The large flat face fill is unambiguous in
        RGB space, so use it as a calibration fallback (also corrects
        212333 f291 green7 which the model called blue)."""
        tx0, ty0, tx1, ty1 = 825, 385, 1065, 562
        h, w = rgb.shape[:2]
        tx0, ty0 = max(0, min(w - 1, tx0)), max(0, min(h - 1, ty0))
        tx1, ty1 = max(tx0 + 1, min(w, tx1)), max(ty0 + 1, min(h, ty1))
        t = rgb[ty0:ty1, tx0:tx1].astype(np.int16)
        if t.size == 0:
            return None, {}
        r, g, b = t[..., 0], t[..., 1], t[..., 2]
        mx = t.max(axis=2)
        mn = t.min(axis=2)
        light = (mx > 100) & ((mx - mn) > 50)
        masks = {
            "R": (r > g * 1.35) & (r > b * 1.35),
            "Y": ((r > 110) & (g > 90) & (b < 0.72 * np.minimum(r, g))
                  & (r > 0.72 * g) & (g > 0.72 * r)),
            "G": (g > r * 1.22) & (g > b * 1.18),
            "B": (b > r * 1.25) & (b > g * 1.12),
        }
        total = max(1, int(light.size))
        fr = {c: round(float((masks[c] & light).sum()) / total, 4) for c in "RYGB"}
        ordered = sorted(fr.items(), key=lambda kv: -kv[1])
        best_c, best_f = ordered[0]
        second_f = ordered[1][1] if len(ordered) > 1 else 0.0
        if best_f >= 0.20 and (best_f - second_f) >= 0.10:
            return best_c, fr
        return None, fr

    @staticmethod
    def _detect_occluded_reverse(rgb: np.ndarray) -> dict[str, Any]:
        """Detect a half-occluded Reverse card from its paired white arrows.

        Live 100707 frame455: the draw_result popup occludes the bottom half of
        a 蓝Reverse; the synthetic corner-glyph path only finds one arrow piece
        and the symbol head degrades.  A Reverse exposes TWO isolated white
        arrow components in the corner-glyph ROI (diagonally stacked, similar
        area ~350-500px, 27-30px square), whereas numeric cards expose a single
        taller digit component (~700-950px, h 42-49).  This fallback runs only
        when the runtime tight/synthetic paths still returned unknown.
        """
        roi = rgb[390:490, 835:920]
        if roi.size == 0:
            return {"detected": False, "reason": "empty_roi"}
        mx = roi.max(axis=2).astype(np.int16)
        mn = roi.min(axis=2).astype(np.int16)
        sat = (mx - mn) / np.maximum(mx, 1)
        white = ((mx > 185) & (sat < 0.28)).astype(np.uint8)
        n, _lab, stats, cent = cv2.connectedComponentsWithStats(white, 8)
        rh, rw = roi.shape[:2]
        arrow_comps: list[dict[str, Any]] = []
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats[i])
            if area < 250 or area > 600:
                continue
            if w < 22 or w > 36 or h < 22 or h > 36:
                continue
            if x <= 0 or y <= 0 or x + w >= rw or y + h >= rh:
                continue
            arrow_comps.append({
                "area": area, "x": x, "y": y, "w": w, "h": h,
                "cx": round(float(cent[i][0]), 1), "cy": round(float(cent[i][1]), 1),
            })
        arrow_comps.sort(key=lambda c: c["y"])
        detected = False
        if len(arrow_comps) >= 2:
            a, b = arrow_comps[0], arrow_comps[1]
            areas_ok = max(a["area"], b["area"]) <= 1.6 * min(a["area"], b["area"])
            stacked = 12 <= (b["cy"] - a["cy"]) <= 40
            diagonal = 3 <= (a["cx"] - b["cx"]) <= 24
            detected = bool(areas_ok and stacked and diagonal)
        return {
            "detected": detected,
            "components": arrow_comps[:4],
            "count": len(arrow_comps),
        }

    def _recognize_drawn_card(self, rgb: np.ndarray) -> tuple[str, dict[str, Any]]:
        """Classify the large drawn card shown behind the draw_result popup.

        Reuses the existing v3 top color/symbol heads on a 440px square crop
        centred at (945, 540), resized to the 320px crop scale so the drawn
        card occupies the same relative area as a normal top-card crop.
        Low-confidence/unknown results degrade to "unknown" -> safe KEEP.
        """
        import time as _time

        t0 = _time.perf_counter()
        cx, cy, side = DRAWN_CARD_CROP
        rgb_h, rgb_w = rgb.shape[:2]
        x0 = max(0, min(rgb_w - side, cx - side // 2))
        y0 = max(0, min(rgb_h - side, cy - side // 2))
        im = Image.fromarray(rgb).crop((x0, y0, x0 + side, y0 + side)).resize((320, 320), Image.BILINEAR)
        tc_in = preprocess_pil(im, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD).unsqueeze(0).to(self.device)
        ts_in = preprocess_symbol_torch([im], TOP_V2_INPUT, self.device)
        with torch.inference_mode():
            tc_logits = self.top_color(tc_in)
            ts_logits = self.top_symbol(ts_in)
            dec = decode_top_v2(
                tc_logits, ts_logits, effective_color=None,
                unknown_threshold=self.top_unknown_threshold,
            )
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        ms = (_time.perf_counter() - t0) * 1000.0
        color, symbol = dec["color"], dec["symbol"]
        min_conf = float(getattr(self, "drawn_card_min_conf", 0.5))
        mode = "legacy_wide_crop"
        extra: dict[str, Any] = {}
        legacy_conf = float(dec.get("confidence", 0.0))
        legacy_accept = not (
            color == "UNKNOWN" or symbol == "UNKNOWN"
            or legacy_conf < min_conf
            or not S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=True)
        )
        legacy_label = S.format_card_label(color, symbol) if legacy_accept else "unknown"
        runtime_tc = bool(getattr(self, "enable_table_context", False))
        # Runtime-only safeguard: the legacy 440px crop can pass at a marginal
        # confidence on popup/annotation clutter (100707 frame381 rec saw a
        # background 蓝2 at 0.558 while the true face was 蓝0 at 0.666 via the
        # tight synthetic glyph).  Re-check marginal non-wild legacy hits with
        # the tight path, falling back to the legacy label if tight is unsure.
        weak_legacy = bool(
            runtime_tc and legacy_accept and legacy_conf < 0.60
            and not (color == "WILD" or symbol in S.WILD_SYMBOLS)
        )
        if legacy_accept and not weak_legacy:
            label = legacy_label
        else:
            label = "unknown"
            # Runtime Phase 3 fallback: old 440px crop sees the popup panel and
            # misclassifies the small off-centre drawn face.  Re-run on the
            # tight face crop for colour + synthetic corner-glyph card for the
            # desaturated symbol head.  Offline Gold/r02 keep legacy behavior.
            if runtime_tc:
                tx0, ty0, tx1, ty1 = 825, 385, 1065, 562
                tight = rgb[ty0:ty1, tx0:tx1]
                if tight.size > 0:
                    tight_im = Image.fromarray(tight).resize((160, 160), Image.BILINEAR)
                    tc_in2 = preprocess_pil(
                        tight_im, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD,
                    ).unsqueeze(0).to(self.device)
                    ts_in2 = preprocess_symbol_torch([tight_im], TOP_V2_INPUT, self.device)
                    import torch as _torch
                    with _torch.inference_mode():
                        dec_tight = decode_top_v2(
                            self.top_color(tc_in2), self.top_symbol(ts_in2),
                            effective_color=None,
                            unknown_threshold=self.top_unknown_threshold,
                        )
                    if self.device.type == "cuda":
                        _torch.cuda.synchronize()
                    color_t = str(dec_tight.get("color") or "UNKNOWN")
                    tight_conf = float(dec_tight.get("confidence", 0.0))
                    extra["tight_color"] = color_t
                    extra["tight_conf"] = round(tight_conf, 4)
                    pix_color, pix_fr = self._dominant_drawn_pixel_color(rgb)
                    extra["pixel_color"] = pix_color
                    extra["pixel_color_fractions"] = pix_fr
                    if (pix_color in ("R", "Y", "G", "B")
                            and (color_t not in ("R", "Y", "G", "B")
                                 or tight_conf < min_conf
                                 or color_t != pix_color)):
                        if color_t != pix_color:
                            extra["tight_color_model_raw"] = color_t
                            extra["tight_color_source"] = "pixel_dominant"
                        color_t = pix_color
                    if color_t in ("R", "Y", "G", "B"):
                        syn, syn_info = self._synthetic_drawn_card(rgb, color_t)
                        extra.update(syn_info)
                        if syn is not None:
                            syn_im = syn.resize((160, 160), Image.BILINEAR)
                            tc_in3 = preprocess_pil(
                                syn_im, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD,
                            ).unsqueeze(0).to(self.device)
                            ts_in3 = preprocess_symbol_torch([syn_im], TOP_V2_INPUT, self.device)
                            with _torch.inference_mode():
                                dec_syn = decode_top_v2(
                                    self.top_color(tc_in3), self.top_symbol(ts_in3),
                                    effective_color=None,
                                    unknown_threshold=self.top_unknown_threshold,
                                )
                            if self.device.type == "cuda":
                                _torch.cuda.synchronize()
                            c2 = str(dec_syn.get("color") or "UNKNOWN")
                            s2 = str(dec_syn.get("symbol") or "UNKNOWN")
                            conf2 = float(dec_syn.get("confidence", 0.0))
                            if (
                                c2 in ("R", "Y", "G", "B")
                                and s2 not in ("UNKNOWN", "")
                                and conf2 >= min_conf
                                and S.valid_color_symbol_combo(c2, s2, allow_partial_unknown=True)
                            ):
                                s2_corr = self._correct_drawn_symbol_topology(s2, syn_info)
                                if s2_corr != s2:
                                    extra["glyph_symbol_raw"] = s2
                                    extra["glyph_topo_corrected"] = f"{s2}->{s2_corr}"
                                    s2 = s2_corr
                                dec = dict(dec_syn)
                                dec["color"] = c2
                                dec["symbol"] = s2
                                color, symbol = c2, s2
                                label = S.format_card_label(color, symbol)
                                mode = "tight_synthetic_glyph"
                            else:
                                extra["synth_color"] = c2
                                extra["synth_symbol"] = s2
                                extra["synth_conf"] = round(conf2, 4)
                    # P2-7: half-occluded action card fallback (live 100707
                    # frame455 蓝Reverse bottom half hidden by popup buttons).
                    if label == "unknown" and color_t in ("R", "Y", "G", "B"):
                        rev = self._detect_occluded_reverse(rgb)
                        extra["occluded_reverse"] = rev
                        if rev.get("detected"):
                            label = S.format_card_label(color_t, "reverse")
                            color, symbol = color_t, "reverse"
                            mode = "occluded_reverse_fallback"
                            extra["mode"] = "occluded_reverse_fallback"
                            dec = dict(dec)
                            dec["confidence"] = max(
                                float(dec.get("confidence", 0.0)), 0.55
                            )
            if label == "unknown" and legacy_accept:
                label = legacy_label
                color, symbol = dec["color"], dec["symbol"]
                mode = "legacy_wide_crop_weak_fallback"
        ms = (_time.perf_counter() - t0) * 1000.0
        info = {
            "label": label,
            "color": color if label != "unknown" else "UNKNOWN",
            "symbol": symbol if label != "unknown" else "UNKNOWN",
            "confidence": round(float(dec.get("confidence", 0.0)), 4),
            "unknown_conf": round(float(dec.get("unknown_conf", 1.0)), 4),
            "raw_color": dec.get("raw_color"),
            "raw_symbol": dec.get("raw_symbol"),
            "crop_box": [int(x0), int(y0), int(side), int(side)],
            "mode": mode,
            "ms": round(ms, 2),
            **extra,
        }
        return label, info

    def predict_rgb(self, rgb: np.ndarray, *, route: str | None = None, timings: bool = False) -> dict:
        assert rgb.ndim == 3 and rgb.shape[2] == 3 and rgb.dtype == np.uint8
        route = (route or self.route or "B").upper()
        if route != "B":
            raise ValueError("track_a_v3 only supports route B (2-class YOLO)")
        stage_ms: dict[str, float] = {}
        rgb_h, rgb_w = rgb.shape[:2]
        runtime_flags: dict[str, Any] = {
            "color_jitter_blocked": False,
            "hand_jitter_blocked": False,
            "modal_occluded": False,
            "ghost_filtered": False,
        }

        # 1) frozen vision gate (+ optional runtime colour hysteresis)
        t0 = time.perf_counter()
        gate = analyze_rgb(rgb, getattr(self, "_gate_config", None))
        stage_ms["vision_gate"] = (time.perf_counter() - t0) * 1000.0
        raw_effective_color = str(gate.get("effective_color") or "UNKNOWN")
        color_jitter_blocked = False
        if self._color_hysteresis is not None:
            before_blocked = self._color_hysteresis.blocked_count
            stable_color = self._color_hysteresis.update(raw_effective_color)
            color_jitter_blocked = self._color_hysteresis.blocked_count > before_blocked
            gate = dict(gate)
            gate["effective_color_raw"] = raw_effective_color
            gate["effective_color"] = stable_color
        runtime_flags["color_jitter_blocked"] = bool(color_jitter_blocked)
        effective_color = str(gate.get("effective_color") or "UNKNOWN")
        if effective_color not in S.EFFECTIVE_COLOR_VALUES:
            effective_color = "UNKNOWN"
        gate_scene = str(gate.get("scene") or "other")
        gate_operable = bool(gate.get("gate_operable"))
        gate_flags = dict(gate.get("flags") or {})
        badge_visible = bool(gate_flags.get("plus2_effect_badge"))
        now_pf = time.perf_counter()
        if gate_scene == "challenge_prompt" or gate_flags.get("self_plus4_effect"):
            self._plus4_penalty_until = now_pf + PLUS4_PENALTY_HOLD_S
        plus4_penalty_window = bool(
            gate_scene == "challenge_prompt"
            or gate_flags.get("self_plus4_effect")
            or now_pf < self._plus4_penalty_until
        )
        cube_color_override = False
        if self._expect_color_select_frames > 0:
            self._expect_color_select_frames -= 1
            if (gate_scene != "color_select"
                    and bool(gate.get("cube_color_select_candidate", False))):
                cube_color_override = True
        modal_scene = gate_scene in MODAL_SCENES
        modal_occluded = False
        ghost_filtered = False

        # 2) detections: top-card localisation first so the runtime modal
        #    hand-cache decision can use the recognised top card (Phase 14 P0:
        #    a false color_select gate is rejected when top is a known
        #    coloured non-wild card, e.g. m003 f1013-f1039 绿5).
        #    hybrid (self._hand_yolo_session): v2 single-class hand YOLO on v2 ROI
        #    + v3 2-class YOLO on v3 ROI for top_card localisation.
        #    non-hybrid: one v3 2-class YOLO forward (original v3 baseline).
        roi_v3 = rgb[ROI_Y : ROI_Y + ROI_H, ROI_X : ROI_X + ROI_W]
        top_dets: list[dict] = []
        hand_detector = "v2_hand_strip_yolo" if self._hand_yolo_session is not None else "v3_2class_yolo"
        dets_v3_all: list[dict] = []
        if self._hand_yolo_session is not None:
            dets_v3, top_ms = self._detect_yolo_multi(roi_v3)
            stage_ms["top_card_yolo"] = top_ms
            top_dets = sorted([d for d in dets_v3 if d["class_id"] == 1], key=lambda d: -d["score"])
        else:
            t0 = time.perf_counter()
            dets_v3_all, det_ms = self._detect_yolo_multi(roi_v3)
            stage_ms["hand_strip_yolo"] = det_ms
            top_dets = sorted([d for d in dets_v3_all if d["class_id"] == 1], key=lambda d: -d["score"])

        # 3) top-card v3 classifiers on selected crop scheme
        t0 = time.perf_counter()
        top_crop_box: list[int]
        top_det_info: dict[str, Any] = {
            "mode": self.top_crop_mode,
            "found": False,
            "score": None,
            "box_abs": None,
        }
        if self.top_crop_mode == "yolo":
            if top_dets:
                d0 = top_dets[0]
                rx, ry, rw, rh = d0["roi_box"]
                box_abs = [rx + ROI_X, ry + ROI_Y, rw, rh]
                top_crop_box = _square_crop_box_from_abs(
                    box_abs, rgb_w, rgb_h,
                    blend_fixed=TOP_CROP_FIXED_BLEND, fixed_side=TOP_CROP_FIXED_SIDE,
                )
                top_det_info.update({
                    "found": True,
                    "score": round(float(d0["score"]), 4),
                    "box_abs": [round(float(v), 2) for v in box_abs],
                })
            else:
                tx, ty, tw, th = TOP_V2_CROP_BOX
                top_crop_box = [int(tx), int(ty), int(tw), int(th)]
        elif self.top_crop_mode == "seg":
            seg_box = central_compact_top_box(rgb, effective_color)
            if seg_box is not None:
                top_crop_box = _square_crop_box_from_abs(seg_box, rgb_w, rgb_h)
                top_det_info.update({
                    "found": True,
                    "score": None,
                    "box_abs": [round(float(v), 2) for v in seg_box],
                })
            else:
                tx, ty, tw, th = TOP_V2_CROP_BOX
                top_crop_box = [int(tx), int(ty), int(tw), int(th)]
        else:
            tx, ty, tw, th = TOP_V2_CROP_BOX
            top_crop_box = [int(tx), int(ty), int(tw), int(th)]
        top_det_info["crop_box"] = [int(v) for v in top_crop_box]
        self.last_top_det = top_det_info

        img = Image.fromarray(rgb)
        cx, cy, cw, ch = top_crop_box
        top_crop = img.crop((cx, cy, cx + cw, cy + ch))
        tc_in = preprocess_pil(top_crop, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD).unsqueeze(0).to(self.device)
        ts_in = preprocess_symbol_torch([top_crop], TOP_V2_INPUT, self.device)
        with torch.inference_mode():
            tc_logits = self.top_color(tc_in)
            ts_logits = self.top_symbol(ts_in)
            top_dec = decode_top_v2(
                tc_logits,
                ts_logits,
                effective_color=effective_color,
                unknown_threshold=self.top_unknown_threshold,
            )
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        stage_ms["top_card_cls"] = (time.perf_counter() - t0) * 1000.0
        top_color, top_symbol = top_dec["color"], top_dec["symbol"]
        if not (
            top_color == "UNKNOWN"
            or top_symbol == "UNKNOWN"
            or S.valid_color_symbol_combo(top_color, top_symbol, allow_partial_unknown=True)
        ):
            top_color, top_symbol = "UNKNOWN", "UNKNOWN"
        top_label = S.format_card_label(top_color, top_symbol)

        # Phase 14 P0 (runtime modal-cache mode only; offline eval keeps
        # enable_modal_hand_cache=False so Gold-43 / r02 semantics are
        # untouched): the color wheel ROI also overlaps floated multi-colour
        # hand cards (m003 f1013-f1039: top 绿5/绿3 known non-wild, fl=6,
        # active self).  A genuine colour picker only appears right after a
        # wild card, when the top card is unknown/wild.  Reclassify such
        # frames to normal and use ring_self for operability.
        false_color_select_reclassified = False
        if (
            self.enable_modal_hand_cache
            and gate_scene == "color_select"
            and top_color in ("R", "Y", "G", "B")
            and top_symbol not in S.WILD_SYMBOLS
            and top_symbol != "UNKNOWN"
        ):
            false_color_select_reclassified = True
            gate_scene = "normal"
            modal_scene = False
            gate_operable = bool(gate_flags.get("ring_self", gate_operable))
            gate_flags["color_select"] = False
            gate_flags["false_color_select_reclassified"] = True
            gate = dict(gate)
            gate["scene"] = gate_scene
            gate["gate_operable"] = gate_operable
            gate["flags"] = dict(gate_flags)
            runtime_flags["false_color_select_reclassified"] = True

        # 2b) hand detector + localisation (skipped only on true modal frames)
        hand_boxes_abs: list[dict[str, Any]] = []
        if self._hand_yolo_session is not None:
            if self.enable_modal_hand_cache and modal_scene:
                stage_ms["hand_strip_yolo"] = 0.0
                modal_occluded = True
            else:
                roi_v2 = rgb[V2_ROI_Y : V2_ROI_Y + V2_ROI_H, V2_ROI_X : V2_ROI_X + V2_ROI_W]
                hdets, hand_ms = self._detect_hand_yolo(roi_v2)
                stage_ms["hand_strip_yolo"] = hand_ms
                for d in sorted(hdets, key=lambda d: d["roi_box"][0]):
                    rx, ry, rw, rh = d["roi_box"]
                    hand_boxes_abs.append({
                        "box": [
                            int(round(rx)) + V2_ROI_X,
                            int(round(ry)) + V2_ROI_Y,
                            int(round(rw)),
                            int(round(rh)),
                        ],
                        "score": float(d["score"]),
                    })
        else:
            if self.enable_modal_hand_cache and modal_scene:
                modal_occluded = True
            else:
                for d in sorted(
                    [
                        d for d in dets_v3_all
                        if d["class_id"] == 0 and (d["roi_box"][1] + ROI_Y) >= 550.0
                    ],
                    key=lambda d: d["roi_box"][0],
                ):
                    rx, ry, rw, rh = d["roi_box"]
                    hand_boxes_abs.append({
                        "box": [
                            int(round(rx)) + ROI_X,
                            int(round(ry)) + ROI_Y,
                            int(round(rw)),
                            int(round(rh)),
                        ],
                        "score": float(d["score"]),
                    })
        hand_boxes_abs = filter_duplicate_hand_boxes(hand_boxes_abs)
        raw_slots: list[dict] = []
        for i, hd in enumerate(hand_boxes_abs):
            vb = [int(v) for v in hd["box"]]
            sl = make_slot_dict(i, vb)
            sl["det_score"] = round(float(hd["score"]), 4)
            raw_slots.append(sl)

        # 4) hand_slot_cls_v2 batch (reused v2 decoupled hand heads)
        t0 = time.perf_counter()
        hand_preds: list[dict] = []
        hand_jitter_blocked = False
        slots_out: list[dict] = []
        hand_cards: list[dict] = []
        if self.enable_modal_hand_cache and modal_scene:
            modal_occluded = True
            stage_ms["hand_slot_cls"] = 0.0
            if self._modal_hand_cache is not None:
                slots_out = copy.deepcopy(self._modal_hand_cache["slots_out"])
                hand_cards = copy.deepcopy(self._modal_hand_cache["hand_cards"])
        else:
            if raw_slots:
                from track_a.crops import hand_slot_crop_box

                crops = []
                for sl in raw_slots:
                    hx, hy, hw, hh = hand_slot_crop_box(sl["visible_box"])
                    crops.append(img.crop((hx, hy, hx + hw, hy + hh)))
                hx_in = preprocess_pil(
                    crops, HAND_COLOR_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD,
                ).to(self.device)
                hs_in = preprocess_symbol_torch(crops, HAND_SYMBOL_INPUT, self.device)
                with torch.inference_mode():
                    hc_logits = self.hand_color(hx_in)
                    hs_logits = self.hand_symbol(hs_in)
                    cp = decode_color_single(hc_logits)
                    sp = decode_symbol_single(hs_logits)
                for c, sym in zip(cp, sp):
                    color, symbol = c["color"], sym["symbol"]
                    if symbol in S.WILD_SYMBOLS:
                        color = "WILD"
                    valid = S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=True)
                    if not valid:
                        color, symbol = "UNKNOWN", "UNKNOWN"
                    hand_preds.append(
                        {
                            "color": color,
                            "symbol": symbol,
                            "color_conf": c["probability"],
                            "symbol_conf": sym["probability"],
                            "confidence": (c["probability"] * sym["probability"]) if (color != "UNKNOWN" and symbol != "UNKNOWN") else 0.0,
                            "invalid_combo": not valid,
                        }
                    )
                hand_preds, hand_jitter_blocked = self._stabilize_hand_preds(hand_preds, raw_slots)
            if self.device.type == "cuda":
                torch.cuda.synchronize()
            stage_ms["hand_slot_cls"] = (time.perf_counter() - t0) * 1000.0
            for i, (sl, pred) in enumerate(zip(raw_slots, hand_preds)):
                color, symbol = pred["color"], pred["symbol"]
                label = S.format_card_label(color, symbol)
                vb = [int(v) for v in sl["visible_box"]]
                cb = [int(v) for v in sl["clickable_box"]]
                _, ycenter_norm = _box_center_norm(vb)
                _, clickable_y = _box_center_norm(cb)
                entry = {
                    "slot": int(i),
                    "visible_box": vb,
                    "clickable_box": cb,
                    "visible_width_px": int(sl.get("visible_width_px", vb[2])),
                    "color": color,
                    "symbol": symbol,
                    "label": label,
                    "confidence": float(pred["confidence"]),
                    "color_conf": float(pred["color_conf"]),
                    "symbol_conf": float(pred["symbol_conf"]),
                    "invalid_combo": bool(pred["invalid_combo"]),
                    "ycenter_norm": int(ycenter_norm),
                    "clickable_ycenter_norm": int(clickable_y),
                    "highlighted": bool(clickable_y <= HAND_HIGHLIGHT_Y_NORM_MAX),
                }
                if "det_score" in sl:
                    entry["det_score"] = sl["det_score"]
                slots_out.append(entry)
                hand_cards.append({"card": label, "box": cb})
            runtime_flags["hand_jitter_blocked"] = bool(hand_jitter_blocked)
            if self.enable_modal_hand_cache:
                all_unknown = bool(slots_out) and all(
                    str(s.get("label") or "").lower().startswith("unknown") for s in slots_out
                )
                if (
                    all_unknown
                    and self._modal_hand_cache is not None
                    and gate_scene in ("normal", "uno_two_cards", "plus2_stack")
                ):
                    slots_out = copy.deepcopy(self._modal_hand_cache["slots_out"])
                    hand_cards = copy.deepcopy(self._modal_hand_cache["hand_cards"])
                    ghost_filtered = True
                elif slots_out and not all_unknown:
                    self._modal_hand_cache = {
                        "slots_out": copy.deepcopy(slots_out),
                        "hand_cards": copy.deepcopy(hand_cards),
                    }
        # Phase 12 P0: post-classification same-label nested duplicate dedup.
        # m003 f902 had 2 real 万能+4 cards but 3 boxes (inner narrow box fully
        # contained in the right card, same height) -> hand_count 3 -> missed
        # UNO (PC instead of UPC).  Only identical-label nested duplicates are
        # removed; Gold-43 / r02 predictions stay byte-identical.
        if slots_out:
            _deduped_slots = dedupe_same_label_nested_hand_slots(slots_out)
            if len(_deduped_slots) != len(slots_out):
                runtime_flags["hand_nested_duplicate_dropped"] = int(
                    len(slots_out) - len(_deduped_slots)
                )
                slots_out = _deduped_slots
                hand_cards = [
                    {
                        "card": str(s.get("label") or "unknown"),
                        "box": list(s.get("clickable_box") or [0, 0, 0, 0]),
                    }
                    for s in slots_out
                ]
        # Cache entries also carry float flags so modal hand cache remains
        # complete; compute float geometry for current visible hand.
        floated_count = annotate_hand_floats(slots_out)
        # Propagate runtime float cross-check into engine hand entries.
        if self.enable_float_constraint:
            for hc_entry, slot_entry in zip(hand_cards, slots_out):
                hc_entry["is_floated"] = bool(slot_entry.get("is_floated"))
        any_floated = floated_count > 0
        raw_gate_operable = bool(gate_operable)
        # Informational only before the engine runs: auto-float cross-check is
        # enforced inside uno_engine (never click an unfloated legal card),
        # while a self turn with zero legal playable cards legitimately has no
        # floated card and must still be allowed to draw.  Once the engine
        # reports a float-blocked decision we surface WAIT (gate_operable False).
        float_gate_blocked = bool(
            self.enable_float_constraint
            and gate_scene in ("normal", "uno_two_cards", "plus2_stack")
            and gate_operable
            and slots_out
            and not any_floated
        )
        runtime_flags["ghost_filtered"] = bool(ghost_filtered)
        runtime_flags["modal_occluded"] = bool(modal_occluded)
        runtime_flags["float_gate_blocked"] = bool(float_gate_blocked)
        runtime_flags["any_floated"] = bool(any_floated)
        runtime_flags["floated_count"] = int(floated_count)
        if self.enable_modal_hand_cache and self._modal_hand_cache is not None and not modal_scene:
            # Keep cache fresh with float flags for restored modal frames.
            if slots_out and not ghost_filtered:
                self._modal_hand_cache["slots_out"] = copy.deepcopy(slots_out)
                self._modal_hand_cache["hand_cards"] = copy.deepcopy(hand_cards)

        # 4b) +2 active/settled resolution (visual badge + temporal tracker)
        plus2_active: bool | None = None
        if is_draw2_label(top_label, top_symbol):
            if self._plus2_tracker is not None:
                plus2_active = self._plus2_tracker.update(
                    top_label,
                    top_symbol=top_symbol,
                    scene=gate_scene,
                    gate_operable=gate_operable,
                    badge_visible=badge_visible,
                )
            elif badge_visible:
                plus2_active = False

        # Runtime float truth: when a +2 top is still tracked as active but
        # the game already floats only non-draw2 cards on our operable turn,
        # the +2 penalty was consumed before our turn (212805 f229-f260:
        # top 红+2, game floated 红1/红4/红Reverse for 32 frames while engine
        # waited in plus2_auto_penalty_wait).  Such floats prove base matching.
        plus2_active, plus2_resolved_by_float_truth = resolve_plus2_by_float_truth(
            plus2_active, top_label, top_symbol,
            gate_operable=gate_operable, gate_scene=gate_scene,
            floated_count=floated_count, slots=slots_out,
            badge_visible=badge_visible,
        )
        if plus2_resolved_by_float_truth:
            runtime_flags["plus2_resolved_by_float_truth"] = True

        # 4c) draw_result popup: classify the newly drawn card face.
        drawn_card_label = None
        drawn_card_info: dict[str, Any] | None = None
        if gate_scene == "draw_result":
            drawn_card_label, drawn_card_info = self._recognize_drawn_card(rgb)
            stage_ms["drawn_card_cls"] = float(drawn_card_info["ms"])

        # 4d) Phase 3 global table context + match tracker (runtime opt-in).
        table_ctx: dict[str, Any] | None = None
        match_snap: dict[str, Any] | None = None
        battlefield_line: str | None = None
        endgame_timeup_guard = False
        plus4_challenge_guard = False
        plus2_penalty_window: bool | None = None
        challenge_evaluation: dict[str, Any] | None = None
        if self._table_extractor is not None:
            t_ctx = time.perf_counter()
            raw_ctx = self._table_extractor.extract(
                rgb, teammate_classifier=self._teammate_for_context,
            )
            stage_ms["table_context"] = (time.perf_counter() - t_ctx) * 1000.0
            # Endgame countdown boundary guard (G3 f1091): when the countdown
            # is confirmed gone (--:-- / ??:??) and any seat shows 0 cards,
            # the table is in the time-up / settlement transition.  Suppress
            # play/draw taps and fake UNO alerts for this frame.
            cd_text = str(raw_ctx.get("countdown_text") or "")
            cd_explicit_placeholder = bool(
                cd_text.strip() and any(ch in cd_text for ch in ("?", "-"))
            )
            countdown_absent = bool(
                raw_ctx.get("countdown_s") is None
                and (
                    cd_text.strip() == ""
                    or cd_explicit_placeholder
                )
            )
            seat_counts = (
                raw_ctx.get("left_opponent_count"),
                raw_ctx.get("right_opponent_count"),
                raw_ctx.get("teammate_count"),
            )
            has_zero_seat = any(
                v is not None and int(v) == 0 for v in seat_counts
            )
            # Phase 11: visual 时间到 banner catches time-up frames even when
            # no seat is extracted as 0 cards (f475).  Explicit --:--/??:??
            # placeholder text is also strong evidence independent of seats.
            timeup_banner = False
            timeup_banner_score = 0.0
            if countdown_absent:
                tb_res = detect_timeup_banner(rgb)
                timeup_banner = bool(tb_res.get("is_timeup_banner"))
                timeup_banner_score = float(tb_res.get("timeup_banner_score", 0.0))
            if countdown_absent and (
                has_zero_seat or timeup_banner or cd_explicit_placeholder
            ):
                endgame_timeup_guard = True
            raw_ctx["endgame_timeup_guard"] = endgame_timeup_guard
            raw_ctx["timeup_banner"] = bool(timeup_banner)
            raw_ctx["timeup_banner_score"] = round(timeup_banner_score, 4)
            if endgame_timeup_guard:
                runtime_flags["endgame_timeup_guard"] = True
            # Phase 11: opponent +4 challenge/fail animation after self 万能+4
            # (f453).  Only checked when top is wild4 / +4 penalty window.
            plus4_challenge_animation = False
            plus4_challenge_score = 0.0
            if (gate_scene in ("normal", "uno_two_cards", "plus2_stack")
                    and (top_label == "万能+4" or top_symbol == "wild4"
                         or plus4_penalty_window)):
                ca_res = detect_plus4_challenge_animation(rgb)
                plus4_challenge_animation = bool(ca_res.get("is_challenge_animation"))
                plus4_challenge_score = float(ca_res.get("challenge_animation_score", 0.0))
            plus4_challenge_guard = bool(plus4_challenge_animation)
            raw_ctx["plus4_challenge_animation"] = bool(plus4_challenge_animation)
            raw_ctx["plus4_challenge_guard"] = bool(plus4_challenge_guard)
            raw_ctx["plus4_challenge_score"] = round(plus4_challenge_score, 4)
            if plus4_challenge_guard:
                runtime_flags["plus4_challenge_guard"] = True
            obs_tracker = {
                "scene": gate_scene,
                "active_seat": raw_ctx.get("active_seat"),
                "left_opponent_count": raw_ctx.get("left_opponent_count"),
                "right_opponent_count": raw_ctx.get("right_opponent_count"),
                "teammate_count": raw_ctx.get("teammate_count"),
                "self_count": len(hand_cards),
                "effective_color": effective_color,
                "top_card_label": top_label,
                "countdown_s": raw_ctx.get("countdown_s"),
                "endgame_timeup_guard": bool(endgame_timeup_guard),
                "left_uno_alert": raw_ctx.get("left_uno_alert"),
                "right_uno_alert": raw_ctx.get("right_uno_alert"),
                "teammate_cards": list(raw_ctx.get("teammate_cards") or []),
                "teammate_colors": list(raw_ctx.get("teammate_colors") or []),
                "plus4_penalty_window": bool(plus4_penalty_window),
                "frame_idx": int(self._pipeline_frame_idx),
            }
            if self._lifecycle_state is not None:
                obs_tracker["lifecycle_state"] = self._lifecycle_state
            if drawn_card_label is not None:
                obs_tracker["drawn_card"] = drawn_card_label
            match_snap = self._match_tracker.update(obs_tracker)
            # Phase 12 P1 (m001 f203): any seat *stably* confirmed at 0 cards
            # means the round is already in closing/settlement transition even
            # when the countdown still reads e.g. 01:56 (teammate 0 cards at
            # 14:31:57 previously slipped through the --:-- gate and emitted a
            # false D draw).  Extend endgame_timeup_guard to that condition:
            # freeze D / normal play / UNO alerts regardless of countdown.
            raw_zero_counts = {
                "left": raw_ctx.get("left_opponent_count"),
                "right": raw_ctx.get("right_opponent_count"),
                "top": raw_ctx.get("teammate_count"),
                "self": len(hand_cards),
            }
            snap_opps = match_snap.get("opponent_counts") or {}
            snap_zero_counts = {
                "left": snap_opps.get("left", match_snap.get("left_count")),
                "right": snap_opps.get("right", match_snap.get("right_count")),
                "top": match_snap.get("teammate_count"),
                "self": match_snap.get("self_count"),
            }
            stable_zero_seat = False
            if not bool(match_snap.get("opening")):
                # Modal frames (color_select / challenge_prompt / draw_result)
                # hide the bottom hand (self_count==0 is occlusion, not empty),
                # so self only participates on ordinary play scenes.
                _zero_seats = ("left", "right", "top")
                if gate_scene in ("normal", "uno_two_cards", "plus2_stack"):
                    _zero_seats = ("left", "right", "top", "self")
                for _seat in _zero_seats:
                    _sv = snap_zero_counts.get(_seat)
                    _rv = raw_zero_counts.get(_seat)
                    if (
                        _sv is not None and int(_sv) == 0
                        and _rv is not None and int(_rv) == 0
                    ):
                        stable_zero_seat = True
                        break
            raw_ctx["stable_zero_seat"] = bool(stable_zero_seat)
            if stable_zero_seat:
                endgame_timeup_guard = True
                raw_ctx["endgame_timeup_guard"] = True
                runtime_flags["endgame_timeup_guard"] = True
                runtime_flags["stable_zero_seat"] = True
            table_ctx = dict(raw_ctx)
            tracker_active = match_snap.get("active_seat")
            if tracker_active in (None, "unknown"):
                tracker_active = raw_ctx.get("active_seat")
            snap_direction = str(match_snap.get("play_direction") or "ccw")
            # Pending opening direction keeps the default ccw map so the
            # deterministic engine never blocks a self-first opening turn;
            # the raw pending state remains in tracker_snapshot.
            if snap_direction not in ("ccw", "cw"):
                snap_direction = "ccw"
            table_ctx.update({
                "active_seat": tracker_active,
                "play_direction": snap_direction,
                "play_direction_raw": match_snap.get("play_direction"),
                "direction_status": match_snap.get("direction_status"),
                "direction_pending": bool(match_snap.get("direction_pending")),
                "next_opponent": match_snap.get("next_opponent"),
                "prev_opponent": match_snap.get("prev_opponent"),
                "opponent_counts": match_snap.get("opponent_counts")
                or {
                    "left": raw_ctx.get("left_opponent_count"),
                    "right": raw_ctx.get("right_opponent_count"),
                },
                "lacks_color": match_snap.get("lacks_color") or {},
                "next_lacks_color": match_snap.get("next_lacks_color") or [],
                "prev_lacks_color": match_snap.get("prev_lacks_color") or [],
                "teammate_lacks_color": match_snap.get("teammate_lacks_color") or [],
                "prev_played_card": match_snap.get("prev_played_card"),
                "draw_events": match_snap.get("draw_events") or [],
                "turn_seq": match_snap.get("turn_seq", 0),
                "lacks_beliefs": match_snap.get("lacks_beliefs") or {},
                "beliefs": match_snap.get("beliefs") or {},
                "played_counts": match_snap.get("played_counts") or {},
                "card_counter": match_snap.get("card_counter") or {},
                "tracker_events": list(match_snap.get("events") or []),
                "last_event_id": match_snap.get("last_event_id", 0),
                "opening": bool(match_snap.get("opening")),
                "strict_tracker": bool(match_snap.get("strict")),
            })
            # Phase 13 P1: persist +4 challenge prompt context (frozen during
            # challenge_prompt frames; saved from f880/f887-889 runtime).
            self._plus4_query_color, self._plus4_player_seat = (
                update_plus4_challenge_history(
                    scene=gate_scene,
                    top_label=top_label,
                    top_symbol=top_symbol,
                    effective_color=effective_color,
                    active_seat=table_ctx.get("active_seat"),
                    query_color=self._plus4_query_color,
                    player_seat=self._plus4_player_seat,
                )
            )
            # Phase 13 P0 (m003 f852-f866): tri-state +2 penalty window.
            _new_streak, _new_last, plus2_penalty_window = resolve_plus2_penalty_window(
                streak=self._plus2_penalty_streak,
                last_window=self._plus2_penalty_window_last,
                top_label=top_label,
                top_symbol=top_symbol,
                scene=gate_scene,
                gate_operable=gate_operable,
                active_seat=table_ctx.get("active_seat"),
                floated_count=floated_count,
                badge_visible=badge_visible,
                float_truth_resolved=bool(plus2_resolved_by_float_truth),
            )
            self._plus2_penalty_streak = _new_streak
            self._plus2_penalty_window_last = _new_last
            table_ctx["plus2_penalty_window"] = plus2_penalty_window
            obs_tracker["plus2_penalty_window"] = plus2_penalty_window
            if match_snap.get("teammate_cards"):
                table_ctx["teammate_cards"] = list(match_snap.get("teammate_cards") or [])
                table_ctx["teammate_concrete_cards"] = list(
                    match_snap.get("teammate_concrete_cards") or match_snap.get("teammate_cards") or []
                )
            if match_snap.get("teammate_colors"):
                table_ctx["teammate_colors"] = list(match_snap.get("teammate_colors") or [])
            # Tracker event delta for realtime event-driven logging (no rescan).
            prev_eid = int(getattr(self, "_last_tracker_event_id", 0) or 0)
            last_eid = int(match_snap.get("last_event_id", prev_eid) or 0)
            # A new match resets the tracker event sequence to 0/1; drop the
            # stale previous-match cursor so opening/first events are emitted.
            if last_eid < prev_eid:
                prev_eid = 0
            all_ev = match_snap.get("events") or []
            new_ev = [e for e in all_ev if int(e.get("event_id", 0)) > prev_eid]
            self._last_tracker_event_id = max(prev_eid, last_eid)
            self._last_tracker_events = new_ev
            battlefield_line = format_battlefield_line(table_ctx)
            runtime_flags["battlefield_line"] = battlefield_line

        if cube_color_override:
            gate_scene = "color_select"
            gate_operable = True
            gate_flags["cube_color_selector_override"] = True
            runtime_flags["cube_color_selector_override"] = True

        # 5) deterministic engine + protocol parser
        turn_owner = "self" if gate_operable else "unknown"
        t0 = time.perf_counter()
        draw_result_top_occluded = False
        if gate_scene == "draw_result":
            try:
                det_score = top_det_info.get("score")
                det_found = bool(top_det_info.get("found"))
            except Exception:
                det_score, det_found = None, False
            # Top card sits behind the center popup; low-score / missing
            # detection or an implausible label means trust the popup.
            draw_result_top_occluded = bool(
                (not det_found)
                or (det_score is not None and float(det_score) < 0.55)
                or top_label in (None, "", "unknown", "UNKNOWN")
            )
        if table_ctx is not None and match_snap is not None:
            opp_counts = match_snap.get("opponent_counts") or {}
            state_kwargs = dict(
                ui_state=gate_scene,
                top_card=top_label,
                active_color=effective_color,
                hand_cards=hand_cards,
                teammate_cards=list(
                    table_ctx.get("teammate_cards")
                    or table_ctx.get("teammate_concrete_cards") or []
                ),
                opponent_counts=[
                    int(opp_counts["right"]) for k in ("right",)
                    if opp_counts.get(k) is not None
                ] + (
                    [int(opp_counts["left"])] if opp_counts.get("left") is not None else []
                ),
                countdown_s=table_ctx.get("countdown_s"),
                game_mode="duo",
                same_color_all_out=False,
                turn_owner=turn_owner,
                hand_cards_complete=True,
                plus2_stack_active=plus2_active,
                auto_penalty_on_plus2=bool(getattr(self, "auto_penalty_on_plus2", True)),
                drawn_card=drawn_card_label,
                table_context_present=True,
                active_seat=table_ctx.get("active_seat"),
                play_direction=table_ctx.get("play_direction", "ccw"),
                next_opponent=table_ctx.get("next_opponent"),
                prev_opponent=table_ctx.get("prev_opponent"),
                plus4_penalty_window=plus4_penalty_window,
                plus2_penalty_window=plus2_penalty_window,
                opponent_counts_by_seat={
                    k: int(v) for k, v in opp_counts.items() if v is not None
                },
                opponent_lacks_color={
                    k: list(v) for k, v in (match_snap.get("lacks_color") or {}).items()
                    if k != "top"
                },
                teammate_lacks_color=list(match_snap.get("teammate_lacks_color") or []),
                teammate_colors=list(table_ctx.get("teammate_colors") or []),
                prev_played_card=table_ctx.get("prev_played_card"),
                table_context=table_ctx,
                draw_result_popup_hint=bool(
                    gate_scene == "draw_result"
                    and drawn_card_label not in (None, "", "unknown")
                    and bool(self.enable_table_context)
                ),
                draw_result_top_occluded=draw_result_top_occluded,
            )
            state = GameState(**state_kwargs)
        else:
            state = GameState(
                ui_state=gate_scene,
                top_card=top_label,
                active_color=effective_color,
                hand_cards=hand_cards,
                teammate_cards=[],
                opponent_counts=[],
                countdown_s=None,
                game_mode="duo",
                same_color_all_out=False,
                turn_owner=turn_owner,
                hand_cards_complete=True,
                plus2_stack_active=plus2_active,
                auto_penalty_on_plus2=bool(getattr(self, "auto_penalty_on_plus2", True)),
                drawn_card=drawn_card_label,
            )
        decision = decide(
            state,
            auto_penalty_on_plus2=bool(getattr(self, "auto_penalty_on_plus2", True)),
        )
        if decision.reason in ("no_floated_legal_card", "plus2_stack_no_floated_draw2"):
            gate_operable = False
            float_gate_blocked = True
            runtime_flags["float_gate_blocked"] = True
        else:
            float_gate_blocked = False
            runtime_flags["float_gate_blocked"] = False
        if gate_scene == "challenge_prompt" and challenge_policy() == CHALLENGE_POLICY_DEFAULT:
            # Phase 13 P1: conservative EV/belief challenge decision.  Legacy
            # fallback (no tracked wild4 context / unreadable fields / parse
            # error) keeps the exact old accept + challenge_prompt_auto_decline.
            if challenge_call_enabled() and table_ctx is not None:
                challenger = self._plus4_player_seat
                if challenger not in ("left", "right", "top") and match_snap:
                    # Fallback from MatchTracker's last wild4 play event.
                    for _seat, _card in reversed(list(
                        (match_snap.get("last_played_by_seat") or {}).items()
                    )):
                        if "万能+4" in str(_card) or "wild4" in str(_card).lower():
                            if _seat in ("left", "right", "top"):
                                challenger = _seat
                            break
                    if challenger not in ("left", "right", "top"):
                        for _ev in reversed(list(match_snap.get("events") or [])):
                            if (_ev.get("type") == "CARD_PLAYED"
                                    and ("万能+4" in str(_ev.get("card") or "")
                                         or "wild4" in str(_ev.get("card") or "").lower())):
                                _s = str(_ev.get("seat") or "").lower()
                                if _s in ("left", "right", "top"):
                                    challenger = _s
                                break
                queried_color = (
                    self._plus4_query_color
                    if self._plus4_query_color in ("R", "B", "G", "Y") else None
                )
                self_visible_labels = [
                    str(s.get("label") or "") for s in (slots_out or [])
                ]
                teammate_visible = list(
                    (table_ctx or {}).get("teammate_cards")
                    or (match_snap or {}).get("teammate_cards")
                    or []
                )
                try:
                    challenge_evaluation = evaluate_plus4_challenge(
                        match_snap or table_ctx,
                        challenger,
                        queried_color,
                        (match_snap or table_ctx or {}).get("played_counts") or {},
                        self_hand_cards=self_visible_labels,
                        teammate_cards=teammate_visible,
                    )
                except Exception:
                    try:
                        challenge_evaluation = evaluate_plus4_challenge(
                            {}, challenger, queried_color, {}, parse_error=True
                        )
                    except Exception:
                        challenge_evaluation = {
                            "action": "CHALLENGE_DECLINE",
                            "decision": "ACCEPT",
                            "should_challenge": False,
                            "challenge": False,
                            "action_cn": "接受加牌",
                            "selected_card": "接受加牌",
                            "button": "plus4_decline_btn",
                            "reason": "parse_error",
                            "challenger_seat": challenger,
                            "queried_color": queried_color,
                            "hand_count": None,
                            "safe_fallback": True,
                            "explanation": "质疑评估异常，安全回退接受加牌(+4)",
                        }
            dec_flags = dict(decision.flags)
            dec_flags["challenge_prompt"] = True
            if challenge_evaluation and challenge_evaluation.get("action") == "CHALLENGE_CALL":
                xn, yn = challenge_call_norm()
                dec_flags.update({
                    "challenge_policy": "CONSERVATIVE_EV_CHALLENGE_CALL",
                    "challenge_call": True,
                    "challenge_authorized": True,
                    "button": "plus4_challenge_btn",
                    "challenge_evaluation": challenge_evaluation,
                })
                decision = Decision(
                    kind="CHALLENGE_CALL",
                    x_norm=xn,
                    y_norm=yn,
                    color=None,
                    line=f"P {xn} {yn}",
                    reason="challenge_prompt_ev_call",
                    selected_card="质疑!",
                    legal_cards=[],
                    flags=dec_flags,
                    strategy_reason=str(challenge_evaluation.get("explanation") or ""),
                )
            else:
                xn, yn = challenge_decline_norm()
                dec_flags.update({
                    "challenge_policy": (
                        "CONSERVATIVE_EV_DECLINE"
                        if challenge_evaluation is not None
                        else CHALLENGE_POLICY_DEFAULT
                    ),
                    "challenge_call": False,
                    "button": "plus4_decline_btn",
                })
                if challenge_evaluation is not None:
                    dec_flags["challenge_evaluation"] = challenge_evaluation
                decision = Decision(
                    kind="P",
                    x_norm=xn,
                    y_norm=yn,
                    color=None,
                    line=f"P {xn} {yn}",
                    reason="challenge_prompt_auto_decline",
                    selected_card="接受加牌",
                    legal_cards=[],
                    flags=dec_flags,
                    strategy_reason=(
                        str(challenge_evaluation.get("explanation") or "")
                        if challenge_evaluation is not None else ""
                    ),
                )
        if plus4_challenge_guard:
            gate_operable = False
            float_gate_blocked = True
            runtime_flags["plus4_challenge_guard"] = True
            runtime_flags["float_gate_blocked"] = True
            decision = Decision(
                kind="N",
                x_norm=None,
                y_norm=None,
                color=None,
                line="N",
                reason="plus4_challenge_guard",
                selected_card=None,
                legal_cards=[],
                flags={
                    **dict(decision.flags),
                    "plus4_challenge_guard": True,
                },
                strategy_reason=(
                    "己方刚打出万能+4后检测到对手质疑/吃+6动画，抑制出牌/摸牌点击"
                ),
            )
        if endgame_timeup_guard:
            gate_operable = False
            float_gate_blocked = True
            runtime_flags["endgame_timeup_guard"] = True
            runtime_flags["float_gate_blocked"] = True
            decision = Decision(
                kind="N",
                x_norm=None,
                y_norm=None,
                color=None,
                line="N",
                reason="endgame_timeup_guard",
                selected_card=None,
                legal_cards=[],
                flags={
                    **dict(decision.flags),
                    "endgame_timeup_guard": True,
                },
                strategy_reason=(
                    "倒计时已到点/显示--:--/检测到时间到横幅或任意座位稳定0张，判定结算过渡帧，抑制出牌/摸牌点击与UNO警报"
                ),
            )
        decision.flags = dict(decision.flags)
        decision.flags.update({
            "plus2_stack_active": plus2_active,
            "modal_occluded": bool(modal_occluded),
            "ghost_filtered": bool(ghost_filtered),
            "color_jitter_blocked": bool(color_jitter_blocked),
            "hand_jitter_blocked": bool(hand_jitter_blocked),
            "float_gate_blocked": bool(float_gate_blocked),
            "any_floated": bool(any_floated),
            "floated_count": int(floated_count),
            "auto_penalty_on_plus2": bool(getattr(self, "auto_penalty_on_plus2", True)),
            "plus2_resolved_by_float_truth": bool(plus2_resolved_by_float_truth),
            "cube_color_selector_override": bool(cube_color_override),
        })
        if table_ctx is not None:
            decision.flags["plus4_penalty_window"] = bool(plus4_penalty_window)
            decision.flags["plus2_penalty_window"] = plus2_penalty_window
            decision.flags["endgame_timeup_guard"] = bool(endgame_timeup_guard)
            decision.flags["plus4_challenge_guard"] = bool(plus4_challenge_guard)
        if drawn_card_info is not None:
            decision.flags["drawn_card_info"] = drawn_card_info
        if decision.kind in ("DRAW_PLAY", "DRAW_KEEP", "CHALLENGE_CALL"):
            # Internal response action for the off-protocol draw_result popup;
            # frozen v1.50 protocol grammar itself is untouched.
            parsed = Action(
                decision.kind, decision.x_norm, decision.y_norm,
                color=decision.color, raw=decision.line,
                note=("internal_challenge_call_extension"
                      if decision.kind == "CHALLENGE_CALL"
                      else "internal_draw_result_extension"),
            )
            protocol_ok = True
        else:
            parsed = parse_action(decision.line, fence=FENCE)
            protocol_ok = bool(
                parsed.kind == decision.kind
                and parsed.x_norm == decision.x_norm
                and parsed.y_norm == decision.y_norm
                and parsed.color == decision.color
                and not (parsed.kind == "N" and parsed.note)
            )
        x_crop = y_crop = None
        if parsed.x_norm is not None and parsed.y_norm is not None:
            x_crop, y_crop = map_to_crop(parsed.x_norm, parsed.y_norm, CANVAS_W, CANVAS_H)
        stage_ms["uno_engine"] = (time.perf_counter() - t0) * 1000.0

        display_action = decision.line
        if decision.kind in ("PC", "UPC"):
            display_action = f"{decision.kind} {decision.selected_card or '-'} -> {decision.color or '?'}"
        elif decision.kind == "C":
            display_action = f"C -> {decision.color or '?'}"
        elif decision.kind in ("DRAW_PLAY", "DRAW_KEEP"):
            verb = "打出" if decision.kind == "DRAW_PLAY" else "保留"
            display_action = f"{decision.kind} {verb} {decision.selected_card or '?'}"
        elif decision.kind == "CHALLENGE_CALL":
            display_action = "CHALLENGE_CALL 质疑!"
        elif decision.flags.get("button") == "plus4_decline_btn":
            display_action = "CHALLENGE_DECLINE 接受加牌"
        decision_dict = {
            "kind": decision.kind,
            "x_norm": decision.x_norm,
            "y_norm": decision.y_norm,
            "color": decision.color,
            "line": decision.line,
            "display": display_action,
            "reason": decision.reason,
            "strategy_reason": decision.strategy_reason,
            "selected_card": decision.selected_card,
            "legal_cards": decision.legal_cards,
            "flags": decision.flags,
        }
        if timings:
            stage_ms["compute_total"] = float(sum(
                v for k, v in stage_ms.items()
                if k in (
                    "vision_gate", "hand_strip_yolo", "top_card_yolo",
                    "top_card_cls", "hand_slot_cls", "drawn_card_cls",
                    "table_context", "uno_engine",
                )
            ))
            stage_ms["hand_total"] = float(stage_ms.get("hand_strip_yolo", 0.0) + stage_ms.get("hand_slot_cls", 0.0))
        self.last_runtime_flags = {
            **runtime_flags,
            "effective_color_raw": raw_effective_color,
            "plus2_stack_active": plus2_active,
            "plus2_penalty_window": plus2_penalty_window,
            "plus4_penalty_window": bool(plus4_penalty_window),
        }
        state_out = {
            "ui_state": gate_scene,
            "top_card": top_label,
            "active_color": effective_color,
            "hand_cards": [s["label"] for s in slots_out],
            "hand_count": len(slots_out),
            "turn_owner": turn_owner,
            "plus2_stack_active": plus2_active,
            "plus2_penalty_window": plus2_penalty_window,
            "floated_count": int(floated_count),
            "drawn_card": drawn_card_label,
            "countdown_s": (table_ctx or {}).get("countdown_s") if table_ctx else None,
            "active_seat": (table_ctx or {}).get("active_seat") if table_ctx else None,
            "play_direction": (table_ctx or {}).get("play_direction") if table_ctx else None,
            "next_opponent": (table_ctx or {}).get("next_opponent") if table_ctx else None,
            "prev_opponent": (table_ctx or {}).get("prev_opponent") if table_ctx else None,
            "opponent_counts": (table_ctx or {}).get("opponent_counts") if table_ctx else None,
            "teammate_count": (table_ctx or {}).get("teammate_count") if table_ctx else None,
            "teammate_colors": (table_ctx or {}).get("teammate_colors") if table_ctx else None,
            "table_context_present": table_ctx is not None,
        }
        if table_ctx is not None:
            state_out.update({
                "play_direction_raw": table_ctx.get("play_direction_raw"),
                "direction_pending": bool(table_ctx.get("direction_pending")),
                "plus4_penalty_window": bool(plus4_penalty_window),
                "plus2_penalty_window": plus2_penalty_window,
                "challenge_evaluation": challenge_evaluation,
            })
        return {
            "route": route,
            "top_crop_mode": self.top_crop_mode,
            "hand_detector": hand_detector,
            "scene": gate_scene,
            "ui_state": gate_scene,
            "effective_color": effective_color,
            "effective_color_raw": raw_effective_color,
            "color_jitter_blocked": bool(color_jitter_blocked),
            "hand_jitter_blocked": bool(hand_jitter_blocked),
            "modal_occluded": bool(modal_occluded),
            "ghost_filtered": bool(ghost_filtered),
            "plus2_stack_active": plus2_active,
            "plus2_penalty_window": plus2_penalty_window,
            "challenge_evaluation": challenge_evaluation,
            "float_gate_blocked": bool(float_gate_blocked),
            "any_floated": bool(any_floated),
            "floated_count": int(floated_count),
            "drawn_card": drawn_card_label,
            "drawn_card_info": drawn_card_info,
            "table_context": table_ctx,
            "tracker_events": list(getattr(self, "_last_tracker_events", []) or []),
            "tracker_snapshot": match_snap,
            "draw_result_popup_hint": bool(
                gate_scene == "draw_result"
                and drawn_card_label not in (None, "", "unknown")
                and bool(self.enable_table_context)
            ),
            "draw_result_top_occluded": bool(draw_result_top_occluded),
            "battlefield_line": battlefield_line,
            "strategy_reason": decision.strategy_reason,
            "gate": {
                "scene": gate_scene,
                "gate_operable": gate_operable,
                "gate_operable_raw": raw_gate_operable,
                "effective_color": effective_color,
                "effective_color_raw": raw_effective_color,
                "flags": gate_flags,
                "float_gate_blocked": bool(float_gate_blocked),
            },
            "top_det": top_det_info,
            "top_card": {
                "color": top_color,
                "symbol": top_symbol,
                "label": top_label,
                "unknown_conf": top_dec["unknown_conf"],
                "confidence": top_dec["confidence"],
                "raw_color": top_dec.get("raw_color"),
                "raw_symbol": top_dec.get("raw_symbol"),
                "wild_color_prob": top_dec.get("wild_color_prob"),
                "color_conf": top_dec.get("color_conf"),
                "symbol_conf": top_dec.get("symbol_conf"),
            },
            "top_card_label": top_label,
            "hand_slots": slots_out,
            "hand_cards": [s["label"] for s in slots_out],
            "hand_count": len(slots_out),
            "hand_cards_complete": True,
            "turn_owner": turn_owner,
            "state": state_out,
            "decision": decision_dict,
            "action_kind": parsed.kind,
            "action_line": decision.line,
            "recommendation_display": display_action,
            "x_norm": parsed.x_norm,
            "y_norm": parsed.y_norm,
            "color": parsed.color,
            "x_crop": x_crop,
            "y_crop": y_crop,
            "protocol_ok": protocol_ok,
            "parse_note": parsed.note,
            "runtime_flags": runtime_flags,
            "timings_ms": stage_ms if timings else None,
        }
