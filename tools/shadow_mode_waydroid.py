#!/usr/bin/env python3
"""100% READ-ONLY Shadow Mode observer for Waydroid UNO (Track A v3.1 Hybrid).

This program NEVER sends touches, key events, swipes or any device-mutating
command.  Its capture backend only performs read-only ``exec-out screencap``.
It outputs recommendations to the terminal for a human operator only.

Loop per frame:
  capture -> Track A v3.1 Hybrid (v2 dedicated hand_strip_yolo + v3 top-card
  localisation/heads + v2 hand heads) -> stabilisers -> uno_engine -> fence.
Default terminal output is compact 1-line status on substantive changes /
actionable recommendations; full debug output is available with --verbose.
Lock rules: only unlock a single recommendation on operable self turns (or an
explicit response popup) after N consecutive stable frames; unlock immediately
on operable=False / scene switch / hand-count change.  Modal scenes skip hand
recognition and reuse the last cached hand ([modal_occluded]).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw

from runtime.waydroid_capture import CaptureError, DEFAULT_SERIAL, capture_rgb, is_device_online, resolve_serial

V2_TRAIN = ROOT / "runs/track_a_v2_train_20261218"
V3_TRAIN = ROOT / "runs/track_a_v3_train_20261218/top_v3"
DEFAULT_CKPTS = {
    "hand_color_ckpt": V2_TRAIN / "hand_v2/checkpoints/hand_color_best.pt",
    "hand_symbol_ckpt": V2_TRAIN / "hand_v2/checkpoints/hand_symbol_best.pt",
    "top_color_ckpt": V3_TRAIN / "checkpoints/top_color_best.pt",
    "top_symbol_ckpt": V3_TRAIN / "checkpoints/top_symbol_best.pt",
    "yolo_onnx": ROOT / "runs/track_a_v3_train_20261218/yolo/card_top_yolo.onnx",
    "hand_yolo_onnx": V2_TRAIN / "yolo/hand_strip_yolo.onnx",
}
FENCE_Y_MIN_NORM = 550
MODAL_SCENES = {"challenge_prompt", "color_select", "draw_result"}
NON_ACTIONABLE_SCENES = {"animation", "other", "round_end", "unknown", "partial"}


class StabilityDebouncer:
    """Stability debounce + single-decision turn lock with strict unlock rules.

    * Recommend only after ``needed`` consecutive frames with identical
      (operable, scene, effective_color, hand_count).
    * Only actionable self turns (operable=True, normal/plus2/uno) or explicit
      response popups (challenge_prompt/color_select/draw_result) may lock.
    * Unlock immediately when operable becomes False, scene switches, or hand
      count changes; all-unknown ghost frames are ignored entirely.
    """

    def __init__(self, needed: int = 2, clock=None,
                 post_play_draw_guard_ms: float = 4500.0) -> None:
        self.needed = int(needed)
        self._clock = clock if clock is not None else time.monotonic
        self.post_play_draw_guard_ms = float(post_play_draw_guard_ms)
        self.prev_key: tuple | None = None
        self.streak = 0
        self.last_turn_key: tuple | None = None
        self.last_emitted_action: str | None = None
        self.last_scene: str | None = None
        self.last_hand_count: int | None = None
        self.last_operable: bool | None = None
        self.unlock_count = 0
        self.lock_count = 0
        self._last_play_card: str | None = None
        self._last_play_kind: str | None = None
        self._last_play_ts: float | None = None

    @property
    def locked_turn(self) -> bool:
        return self.last_turn_key is not None

    def unlock(self, _reason: str = "") -> None:
        if self.last_turn_key is not None:
            self.last_turn_key = None
            self.unlock_count += 1

    @staticmethod
    def stability_key(res: dict) -> tuple:
        return (
            bool((res.get("gate") or {}).get("gate_operable", False)),
            str(res.get("scene") or "other"),
            str(res.get("effective_color") or ""),
            int(res.get("hand_count", 0)),
        )

    @staticmethod
    def _zero_floated_draw_eligible(res: dict) -> bool:
        """True for a confirmed ordinary self-turn zero-floated-card draw.

        For action D the official UI fact that 0 hand cards are floated is
        sufficient (engine already checked no +2/+4 auto-penalty).  Such a
        frame must not be held hostage by effective_colour flicker or an
        all-unknown hand label during a long no-playable-card turn
        (200804 f366-387 / f429-451).  Guards keep all ghost/penalty frames
        out: normal scene, operable self turn, known top card, not +2/+4
        auto-penalty, exactly 0 floated cards, no ghost/modal flag, action D.
        """
        scene = str(res.get("scene") or "").lower()
        gate = res.get("gate") or {}
        if scene != "normal" or not bool(gate.get("gate_operable", False)):
            return False
        decision = res.get("decision") or {}
        flags = decision.get("flags") or {}
        kind = str(res.get("action_kind") or decision.get("kind") or "N")
        if kind != "D":
            return False
        reason = str(decision.get("reason") or "").lower()
        if (flags.get("auto_penalty_wait") or flags.get("plus4_effect_wait")
                or "plus2" in reason or "plus4" in reason or "auto_penalty" in reason):
            return False
        if (res.get("ghost_filtered") or flags.get("ghost_filtered")
                or res.get("modal_occluded") or flags.get("modal_occluded")):
            return False
        try:
            if int(res.get("hand_count", 0) or 0) < 1:
                return False
        except (TypeError, ValueError):
            return False
        top = str(res.get("top_card_label")
                  or (res.get("top_card") or {}).get("label") or "")
        if not top or top.lower() in ("unknown", "none", "null"):
            return False
        if "+4" in top:
            return False
        plus2 = res.get("plus2_stack_active")
        if plus2 is None:
            plus2 = flags.get("plus2_stack_active")
        if plus2 is True:
            return False
        if "+2" in top and plus2 is not False:
            return False
        floated = res.get("floated_count")
        if floated is None:
            floated = flags.get("floated_count")
        if floated is None:
            return False
        try:
            if int(floated) != 0:
                return False
        except (TypeError, ValueError):
            return False
        if res.get("any_floated") is True or flags.get("any_floated") is True:
            return False
        return True

    @staticmethod
    def _zero_floated_draw_key(res: dict) -> tuple:
        """Stability/turn key for D deliberately excludes effective_colour
        (and jittering hand labels); consecutive confirmed D frames with a
        stable scene/hand-count/top card are one turn."""
        top = str(res.get("top_card_label")
                  or (res.get("top_card") or {}).get("label") or "")
        return (
            True,
            "normal",
            "__zero_floated_D__",
            int(res.get("hand_count", 0) or 0),
            top,
        )

    @staticmethod
    def turn_key(res: dict) -> tuple:
        """Coordinate-jitter-insensitive turn/action identity.

        Same action kind + target slot/target card + colour in the same turn
        maps to the same key, so 1-2px coordinate jitter never re-emits the
        recommendation.  Explicit coordinates/action_line are deliberately
        excluded.
        """
        decision = res.get("decision") or {}
        flags = decision.get("flags") or {}
        selected = decision.get("selected_card") or ""
        kind = str(res.get("action_kind") or decision.get("kind") or "N")
        color = res.get("color") or decision.get("color") or ""
        target_slot = flags.get("target_slot")
        if target_slot is None:
            # Fallback for legacy result dicts without target_slot: pick the
            # nearest hand slot to the normalized click point.
            xn, yn = res.get("x_norm"), res.get("y_norm")
            slots = res.get("hand_slots") or []
            if xn is not None and yn is not None and slots:
                best = None
                for sl in slots:
                    vb = sl.get("clickable_box") or sl.get("visible_box")
                    if not vb:
                        continue
                    x, y, w, h = (float(v) for v in vb[:4])
                    cx = (x + (w - 1) / 2.0) / 1705.0 * 1000.0
                    cy = (y + (h - 1) / 2.0) / 959.0 * 1000.0
                    dist = abs(cx - float(xn)) + abs(cy - float(yn))
                    if best is None or dist < best[0]:
                        best = (dist, sl.get("slot"))
                if best is not None and best[0] <= 80:
                    target_slot = best[1]
        return (
            bool((res.get("gate") or {}).get("gate_operable", False)),
            str(res.get("scene") or "other"),
            str(res.get("effective_color") or ""),
            int(res.get("hand_count", 0)),
            str(res.get("top_card_label", "")),
            tuple(res.get("hand_cards") or []),
            kind,
            str(color),
            str(selected),
            target_slot,
            str(flags.get("button") or ""),
        )

    @staticmethod
    def _play_kind_and_card(res: dict) -> tuple[str, str]:
        decision = res.get("decision") or {}
        kind = str(res.get("action_kind") or decision.get("kind") or "N")
        card = str(decision.get("selected_card") or res.get("selected_card")
                   or res.get("target_card") or "").strip()
        return kind, card

    @staticmethod
    def _same_card_label(played: str, top: str) -> bool:
        p, t = str(played or "").strip(), str(top or "").strip()
        if not p or not t:
            return False
        if p == t:
            return True
        wilds = ("万能", "万能+4")
        return p in wilds and t in wilds

    def _remember_play(self, res: dict) -> None:
        kind, card = self._play_kind_and_card(res)
        if kind in ("P", "UP", "PC", "UPC", "DRAW_PLAY"):
            self._last_play_kind = kind
            self._last_play_card = card or None
            self._last_play_ts = float(self._clock())

    def note_play_completed(self, res: dict | None = None) -> None:
        """Refresh the post-play guard clock after the executor's real taps."""
        if res is not None:
            kind, card = self._play_kind_and_card(res)
            if kind in ("P", "UP", "PC", "UPC", "DRAW_PLAY"):
                self._last_play_kind = kind
                if card:
                    self._last_play_card = card
        if self._last_play_kind is not None:
            self._last_play_ts = float(self._clock())

    def clear_post_play_guard(self) -> None:
        self._last_play_card = None
        self._last_play_kind = None
        self._last_play_ts = None

    def _post_play_draw_guard_blocks(self, res: dict) -> bool:
        if self._last_play_ts is None:
            return False
        elapsed_ms = (float(self._clock()) - self._last_play_ts) * 1000.0
        if elapsed_ms < 0:
            elapsed_ms = 0.0
        top = str(res.get("top_card_label")
                  or (res.get("top_card") or {}).get("label") or "").strip()
        top_known = bool(top) and top.lower() not in ("unknown", "none", "null")
        played = self._last_play_card or ""
        if top_known and played and not self._same_card_label(played, top):
            # Another card is now visible on the discard pile: the immediate
            # post-play tail is over, so a true self-turn no-legal D is allowed.
            self.clear_post_play_guard()
            return False
        if elapsed_ms > self.post_play_draw_guard_ms:
            return False
        return True

    def update(self, res: dict) -> tuple[bool, bool]:
        """Return (stable, should_recommend)."""
        scene = str(res.get("scene") or "other")
        gate = res.get("gate") or {}
        operable = bool(gate.get("gate_operable", False))
        hand_count = int(res.get("hand_count", 0))
        cards = list(res.get("hand_cards") or [])
        flags = (res.get("decision") or {}).get("flags") or {}
        modal_occluded = bool(res.get("modal_occluded") or flags.get("modal_occluded"))
        all_unknown = bool(cards) and all(str(c).lower().startswith("unknown") for c in cards)
        d_destuck = self._zero_floated_draw_eligible(res)
        if all_unknown and not modal_occluded and scene not in MODAL_SCENES and not d_destuck:
            # post-popup ghost frame: do not update streak or lock state
            return False, False

        if self.prev_key is not None:
            if self.last_scene is not None and scene != self.last_scene:
                self.unlock("scene_switch")
            elif self.last_hand_count is not None and hand_count != self.last_hand_count:
                self.unlock("hand_count_change")
            if (not operable) and scene not in MODAL_SCENES:
                self.unlock("not_operable")
        self.last_scene = scene
        self.last_hand_count = hand_count
        self.last_operable = operable

        key = (self._zero_floated_draw_key(res) if d_destuck
               else self.stability_key(res))
        if key == self.prev_key:
            self.streak += 1
        else:
            self.prev_key = key
            self.streak = 1
        stable = self.streak >= self.needed
        if not stable:
            return False, False

        decision = res.get("decision") or {}
        kind = str(res.get("action_kind") or decision.get("kind") or "N")
        # Post-play tail guard: do not fire a blind D while the card just
        # played is still on top / before another visible card replaces it
        # (six 7-10 frame false-D windows in 212333/212805/213018).
        if kind == "D" and self._post_play_draw_guard_blocks(res):
            return True, False

        actionable_self = operable and scene not in NON_ACTIONABLE_SCENES
        explicit_popup = scene in MODAL_SCENES
        if not (actionable_self or explicit_popup):
            return True, False
        # Non-actionable N/WAIT self-turn frames (top/hand unparsed, effect
        # wait) must not claim the turn lock or emit a fake recommendation.
        if kind in ("N", "WAIT", ""):
            return True, False

        tkey = (self._zero_floated_draw_key(res) if d_destuck
                else self.turn_key(res))
        if tkey == self.last_turn_key:
            return True, False  # decision already locked for this turn
        self.last_turn_key = tkey
        self.lock_count += 1
        self.last_emitted_action = str(res.get("recommended_action") or res.get("action_line") or "N")
        self._remember_play(res)
        return True, True


def _stage_timings(res: dict, capture_ms: float) -> dict:
    tm = res.get("timings_ms") or {}
    gate_ms = float(tm.get("vision_gate", 0.0))
    vision_ms = (
        float(tm.get("hand_strip_yolo", 0.0))
        + float(tm.get("top_card_yolo", 0.0))
        + float(tm.get("top_card_cls", 0.0))
        + float(tm.get("hand_slot_cls", 0.0))
    )
    engine_ms = float(tm.get("uno_engine", 0.0))
    table_context_ms = float(tm.get("table_context", 0.0))
    total_ms = float(capture_ms) + gate_ms + vision_ms + table_context_ms + engine_ms
    return {
        "capture_ms": round(float(capture_ms), 2),
        "gate_ms": round(gate_ms, 2),
        "vision_ms": round(vision_ms, 2),
        "table_context_ms": round(table_context_ms, 2),
        "engine_ms": round(engine_ms, 2),
        "compute_ms": round(gate_ms + vision_ms + table_context_ms + engine_ms, 2),
        "total_ms": round(total_ms, 2),
    }


def format_status(res: dict, timings: dict, debouncer: StabilityDebouncer) -> str:
    """Legacy full 8-line debug block (used only with --verbose)."""
    top = res.get("top_card") or {}
    hands = res.get("hand_cards") or []
    gate = res.get("gate") or {}
    decision = res.get("decision") or {}
    action = str(res.get("action_line", "N"))
    parsed_kind = res.get("action_kind", "N")
    fence_ok = bool(
        res.get("protocol_ok", False)
        and (res.get("y_norm") is None or int(res["y_norm"]) >= FENCE_Y_MIN_NORM)
    )
    selected = decision.get("selected_card") or "-"
    lines = [
        "==================== SHADOW MODE (READ-ONLY) ====================",
        f"UI status : scene={res.get('scene')} operable={gate.get('gate_operable')} turn_owner={res.get('turn_owner')} protocol_ok={res.get('protocol_ok')} fence_ok={fence_ok}",
        f"Top card  : {top.get('label', res.get('top_card_label'))} (color={top.get('color')} symbol={top.get('symbol')} conf={top.get('confidence')} unk={top.get('unknown_conf')})",
        f"Eff color : {res.get('effective_color')} (raw={res.get('effective_color_raw', res.get('effective_color'))})",
        f"Hand({len(hands)}): {' '.join(hands) if hands else '-'}",
        f"Recommend : {action}   | kind={parsed_kind} target_card={selected}",
        f"Timings   : capture_ms={timings['capture_ms']} gate_ms={timings['gate_ms']} vision_ms={timings['vision_ms']} engine_ms={timings['engine_ms']} total_ms={timings['total_ms']}",
        f"Lock      : stable_streak={debouncer.streak} locked_turn={'yes' if debouncer.locked_turn else 'no'} unlocks={debouncer.unlock_count} read_only=YES",
    ]
    if res.get("battlefield_line"):
        lines.append(f"Battlefield: {res.get('battlefield_line')}")
    if res.get("strategy_reason"):
        lines.append(f"Strategy  : {res.get('strategy_reason')}")
    lines.append("================================================================")
    return "\n".join(lines)


def _format_recommendation(res: dict) -> str:
    kind = str(res.get("action_kind") or "N")
    decision = res.get("decision") or {}
    flags = decision.get("flags") or {}
    target = decision.get("selected_card") or ""
    x_norm, y_norm = res.get("x_norm"), res.get("y_norm")
    if kind in ("P", "UP", "PC", "UPC"):
        coords = f" ({int(x_norm)},{int(y_norm)})" if x_norm is not None and y_norm is not None else ""
        if flags.get("button") == "plus4_decline_btn":
            target = "接受加牌"
        if kind in ("PC", "UPC"):
            color = res.get("color") or decision.get("color") or "?"
            return f"{kind} {target or '-'} -> {color}{coords}"
        return f"{kind} {target or '-'}{coords}"
    if kind == "C":
        color = res.get("color") or decision.get("color") or "?"
        return f"C -> {color}"
    if kind == "D":
        return "D 抽牌"
    if kind == "CHALLENGE_DECLINE":
        return "CHALLENGE_DECLINE 接受加牌"
    if kind == "CHALLENGE_CALL":
        return "CHALLENGE_CALL 质疑!"
    if kind in ("DRAW_PLAY", "DRAW_KEEP"):
        verb = "打出" if kind == "DRAW_PLAY" else "保留"
        return f"{kind} {verb} {target or '?'}"
    return kind


def format_status_compact(res: dict, timings: dict, debouncer: StabilityDebouncer | None = None,
                          *, show_recommendation: bool = True) -> str:
    """Default compact 1-line status (example format from the task brief)."""
    ts = time.strftime("%H:%M:%S")
    scene = str(res.get("scene") or "other").upper()
    gate = res.get("gate") or {}
    operable = bool(gate.get("gate_operable", False))
    if operable:
        tag = "MY_TURN"
    elif str(res.get("scene") or "") in MODAL_SCENES:
        tag = "MODAL"
    else:
        tag = "WAIT"
    top = res.get("top_card_label") or "unknown"
    eff = res.get("effective_color") or "?"
    cards = list(res.get("hand_cards") or [])
    hand = " ".join(cards) if cards else "-"
    flags = (res.get("decision") or {}).get("flags") or {}
    marks = ""
    if res.get("modal_occluded") or flags.get("modal_occluded"):
        marks += "[modal_occluded]"
    if res.get("ghost_filtered") or flags.get("ghost_filtered"):
        marks += "[ghost_filtered]"
    if res.get("plus2_stack_active") is False:
        marks += "[plus2_resolved]"
    elif res.get("plus2_stack_active") is True:
        marks += "[plus2_stack]"
    if res.get("float_gate_blocked") or flags.get("float_gate_blocked"):
        marks += "[float_gate]"
    line = f"[{ts}] [{scene}|{tag}] 顶:{top}(色:{eff}) | 手({len(cards)}){marks}: {hand}"
    kind = str(res.get("action_kind") or "N")
    if show_recommendation and (kind != "N" or str(res.get("scene") or "") in MODAL_SCENES):
        line += f" | >>> 推荐: {_format_recommendation(res)} <<<"
    if res.get("battlefield_line"):
        line += f" | {res['battlefield_line']}"
    if res.get("strategy_reason"):
        line += f" | 理由:{res['strategy_reason']}"
    line += f" | {float(timings.get('total_ms', 0.0)):.0f}ms"
    return line


def save_annotated_image(path: Path, rgb: np.ndarray, res: dict) -> None:
    """Save diagnostic annotated frame (no device interaction)."""
    im = Image.fromarray(rgb).convert("RGB")
    d = ImageDraw.Draw(im)
    top_det = res.get("top_det") or {}
    box = top_det.get("box_abs")
    if box:
        x, y, w, h = (float(v) for v in box)
        d.rectangle([x, y, x + w, y + h], outline=(255, 40, 40), width=4)
    crop = top_det.get("crop_box")
    if crop:
        x, y, w, h = (int(v) for v in crop)
        d.rectangle([x, y, x + w, y + h], outline=(255, 220, 0), width=2)
    for s in res.get("hand_slots") or []:
        vb = s.get("visible_box")
        if vb:
            x, y, w, h = (int(v) for v in vb)
            d.rectangle([x, y, x + w, y + h], outline=(0, 210, 255), width=2)
        cb = s.get("clickable_box")
        if cb:
            x, y, w, h = (int(v) for v in cb)
            d.rectangle([x, y, x + w, y + h], outline=(0, 150, 90), width=2)
    xc, yc = res.get("x_crop"), res.get("y_crop")
    if xc is not None and yc is not None:
        d.ellipse([xc - 14, yc - 14, xc + 14, yc + 14], outline=(230, 30, 30), width=4)
        d.line([xc - 22, yc, xc + 22, yc], fill=(230, 30, 30), width=3)
        d.line([xc, yc - 22, xc, yc + 22], fill=(230, 30, 30), width=3)
    ctx = res.get("table_context") or {}
    if ctx:
        dbg = ctx.get("debug") or {}
        tm = (dbg.get("teammate") or {}).get("boxes") or []
        for i, bx in enumerate(tm):
            x, y, w, h = (int(v) for v in bx[:4])
            d.rectangle([x, y, x + w, y + h], outline=(255, 140, 0), width=2)
            lbl = ((dbg.get("teammate") or {}).get("labels") or [])
            if i < len(lbl):
                d.text((x + 2, max(0, y - 16)), str(lbl[i]), fill=(255, 160, 0),
                       stroke_width=2, stroke_fill=(0, 0, 0))
        lc = ctx.get("left_opponent_count")
        rc = ctx.get("right_opponent_count")
        cd_txt = ctx.get("countdown_text") or (
            f"{int(ctx['countdown_s'])//60:02d}:{int(ctx['countdown_s'])%60:02d}"
            if ctx.get("countdown_s") is not None else "??:??"
        )
        d.text((50, 690), f"L={lc}", fill=(255, 70, 70), stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((1440, 700), f"R={rc}", fill=(255, 70, 70), stroke_width=2, stroke_fill=(0, 0, 0))
        d.rectangle([145, 20, 445, 110], outline=(0, 255, 180), width=2)
        d.text((450, 40), f"countdown={cd_txt}", fill=(0, 255, 180), stroke_width=2,
               stroke_fill=(0, 0, 0))
        seat = str(ctx.get("active_seat") or "unknown")
        centers = {"left": (145, 378), "top": (625, 128), "right": (1560, 380),
                   "self": (310, 790)}
        if seat in centers:
            cx, cy = centers[seat]
            d.ellipse([cx - 90, cy - 90, cx + 90, cy + 90], outline=(0, 230, 255), width=4)
            d.text((cx - 30, cy - 108), f"active={seat}", fill=(0, 230, 255),
                   stroke_width=2, stroke_fill=(0, 0, 0))
    txt = [
        f"scene={res.get('scene')} operable={res.get('gate', {}).get('gate_operable')}",
        f"top={res.get('top_card_label')} eff={res.get('effective_color')} hands={res.get('hand_count')}",
        f"action={res.get('action_line')} target={res.get('decision', {}).get('selected_card')}",
    ]
    if res.get("battlefield_line"):
        txt.append(str(res["battlefield_line"]))
    strat = res.get("strategy_reason") or (res.get("decision") or {}).get("strategy_reason")
    if strat:
        txt.append(f"理由: {strat}")
    for i, line in enumerate(txt):
        d.text((12, 12 + i * 22), line, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


def _is_substantive_change(res: dict, state_changed: bool, prev_scene: str | None) -> bool:
    if not state_changed:
        return False
    scene = str(res.get("scene") or "other")
    if scene in MODAL_SCENES or scene == "round_end":
        return True
    if scene == "normal" and bool((res.get("gate") or {}).get("gate_operable", False)):
        return True
    # entering/leaving normal self turn; suppress pure animation/wait churn
    return prev_scene in MODAL_SCENES or prev_scene == "round_end"


def run_shadow(
    *,
    predictor: Any,
    capture_fn: Callable[[], np.ndarray],
    max_frames: int = 0,
    interval_s: float = 0.0,
    save_log_dir: str | Path | None = None,
    serial: str = DEFAULT_SERIAL,
    print_fn: Callable[[str], None] = print,
    time_fn: Callable[[], float] = time.perf_counter,
    verbose: bool = False,
) -> list[dict]:
    """Read-only shadow loop.  ``max_frames=0`` loops until interrupted."""
    debouncer = StabilityDebouncer(needed=2, clock=time_fn)
    events: list[dict] = []
    log_dir = Path(save_log_dir) if save_log_dir else None
    jsonl_path = None
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        jsonl_path = log_dir / "shadow_events.jsonl"
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="shadow-save") if log_dir else None
    futures: list[Any] = []
    frame_idx = 0
    prev_state_sig: tuple | None = None
    prev_scene: str | None = None
    try:
        while max_frames <= 0 or frame_idx < max_frames:
            t0 = time_fn()
            rgb = capture_fn()
            capture_ms = (time_fn() - t0) * 1000.0
            res = predictor.predict_rgb(rgb, timings=True)
            stable, recommend = debouncer.update(res)
            timings = _stage_timings(res, capture_ms)
            state_sig = (
                bool((res.get("gate") or {}).get("gate_operable", False)),
                str(res.get("scene")),
                str(res.get("effective_color")),
                int(res.get("hand_count", 0)),
                str(res.get("top_card_label", "")),
            )
            state_changed = prev_state_sig is not None and state_sig != prev_state_sig
            substantive = _is_substantive_change(res, state_changed, prev_scene)
            prev_state_sig = state_sig
            prev_scene = str(res.get("scene") or "other")
            emit = bool(recommend or (substantive if not verbose else state_changed))
            if emit:
                if verbose:
                    status = format_status(res, timings, debouncer)
                else:
                    status = format_status_compact(res, timings, debouncer, show_recommendation=bool(recommend))
                print_fn(status)
                ev = {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "frame_idx": frame_idx,
                    "event": "recommendation" if recommend else "state_change",
                    "stable": bool(stable),
                    "recommend": bool(recommend),
                    "state_changed": bool(state_changed),
                    "scene": res.get("scene"),
                    "gate_operable": bool((res.get("gate") or {}).get("gate_operable", False)),
                    "effective_color": res.get("effective_color"),
                    "effective_color_raw": res.get("effective_color_raw", res.get("effective_color")),
                    "color_jitter_blocked": bool(res.get("color_jitter_blocked", False)),
                    "hand_jitter_blocked": bool(res.get("hand_jitter_blocked", False)),
                    "modal_occluded": bool(res.get("modal_occluded", False)),
                    "ghost_filtered": bool(res.get("ghost_filtered", False)),
                    "plus2_stack_active": res.get("plus2_stack_active"),
                    "float_gate_blocked": bool(res.get("float_gate_blocked", False)),
                    "floated_count": int(res.get("floated_count", 0) or 0),
                    "drawn_card": res.get("drawn_card"),
                    "drawn_card_info": res.get("drawn_card_info"),
                    "color": res.get("color") or (res.get("decision") or {}).get("color"),
                    "color_reason": ((res.get("decision") or {}).get("flags") or {}).get("color_reason"),
                    "color_counts": ((res.get("decision") or {}).get("flags") or {}).get("color_counts"),
                    "top_card_label": res.get("top_card_label"),
                    "top_det": res.get("top_det"),
                    "hand_count": int(res.get("hand_count", 0)),
                    "hand_cards": res.get("hand_cards", []),
                    "recommended_action": res.get("action_line"),
                    "recommendation_display": res.get("recommendation_display")
                    or (res.get("decision") or {}).get("display"),
                    "action_kind": res.get("action_kind"),
                    "target_card": (res.get("decision") or {}).get("selected_card"),
                    "target_slot": ((res.get("decision") or {}).get("flags") or {}).get("target_slot"),
                    "reason": (res.get("decision") or {}).get("reason"),
                    "strategy_reason": res.get("strategy_reason")
                    or (res.get("decision") or {}).get("strategy_reason"),
                    "battlefield_line": res.get("battlefield_line"),
                    "table_context": res.get("table_context"),
                    "x_norm": res.get("x_norm"),
                    "y_norm": res.get("y_norm"),
                    "x_crop": res.get("x_crop"),
                    "y_crop": res.get("y_crop"),
                    "protocol_ok": res.get("protocol_ok"),
                    "timings_ms": timings,
                    "read_only": True,
                }
                events.append(ev)
                if jsonl_path is not None:
                    with jsonl_path.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
                    if executor is not None:
                        img_path = log_dir / f"frame_{frame_idx:06d}_{'rec' if recommend else 'chg'}.png"
                        futures.append(executor.submit(save_annotated_image, img_path, rgb.copy(), res))
            frame_idx += 1
            if interval_s > 0:
                time.sleep(interval_s)
    except KeyboardInterrupt:
        print_fn("[shadow] interrupted by user (no device action taken)")
    finally:
        if executor is not None:
            executor.shutdown(wait=True)
    return events


def build_predictor(top_crop_mode: str = "yolo", device: str | None = None,
                    *, auto_penalty_on_plus2: bool = True,
                    enable_table_context: bool = False):
    from track_a_v3.pipeline_v3 import TrackAV3Predictor

    return TrackAV3Predictor(
        hand_color_ckpt=DEFAULT_CKPTS["hand_color_ckpt"],
        hand_symbol_ckpt=DEFAULT_CKPTS["hand_symbol_ckpt"],
        top_color_ckpt=DEFAULT_CKPTS["top_color_ckpt"],
        top_symbol_ckpt=DEFAULT_CKPTS["top_symbol_ckpt"],
        yolo_onnx=DEFAULT_CKPTS["yolo_onnx"],
        hand_yolo_onnx=DEFAULT_CKPTS["hand_yolo_onnx"],
        top_crop_mode=top_crop_mode,
        device=device,
        enable_color_hysteresis=True,
        enable_plus2_tracker=True,
        enable_modal_hand_cache=True,
        enable_hand_label_stabilizer=True,
        hand_label_switch_min_conf=0.55,
        auto_penalty_on_plus2=auto_penalty_on_plus2,
        strict_gate_popup=True,
        enable_float_constraint=True,
        enable_table_context=enable_table_context,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", default=DEFAULT_SERIAL,
                    help="ADB serial (default: WAYDROID_ADB_SERIAL / ANDROID_SERIAL env)")
    ap.add_argument("--capture-mode", choices=["raw", "png"], default="raw")
    ap.add_argument("--top-crop-mode", choices=["yolo", "seg", "fixed"], default="yolo")
    ap.add_argument("--interval-ms", type=int, default=50)
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--save-log", default=None, help="directory e.g. runs/shadow_20261219_120000")
    ap.add_argument("--device", default=None)
    ap.add_argument("--verbose", action="store_true", help="show full 8-line debug output instead of compact line")
    args = ap.parse_args(argv)
    try:
        serial = resolve_serial(args.serial)
    except CaptureError as exc:
        print(f"[shadow] {exc}")
        return 2
    if not is_device_online(serial):
        print(f"[shadow] device offline: {serial}")
        return 2
    predictor = build_predictor(args.top_crop_mode, args.device, enable_table_context=True)

    def _capture() -> np.ndarray:
        return capture_rgb(serial, args.capture_mode)

    print(f"[shadow] READ-ONLY observer started serial={serial} capture={args.capture_mode} top_crop={args.top_crop_mode} v3.1_hybrid=YES verbose={args.verbose}")
    events = run_shadow(
        predictor=predictor,
        capture_fn=_capture,
        max_frames=args.max_frames,
        interval_s=args.interval_ms / 1000.0,
        save_log_dir=args.save_log,
        serial=serial,
        verbose=args.verbose,
    )
    print(f"[shadow] stopped after {len(events)} logged events; no device input was ever sent.")
    if args.save_log:
        try:
            from tools.replay_shadow_log import generate_replay_report
            rep = generate_replay_report(args.save_log, out_dir=Path(args.save_log) / "replay")
            print(f"[shadow] post-game replay report -> {rep['contact_sheet']} ({rep['stats']['total_turns']} turns)")
        except Exception as exc:
            print(f"[shadow] replay report skipped: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
