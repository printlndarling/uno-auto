#!/usr/bin/env python3
"""UNO Duo Waydroid agent: capture -> vision_gate -> Track A v3.1 -> engine -> executor.

Modes
-----
``dry-run`` (default)
    Zero-tap: prints the deterministic recommendation and the exact planned
    ADB tap steps that *would* be sent.  No ADB input command is ever built.
``supervised``
    Same pipeline, but every planned action requires human confirmation via
    Enter/y (execute), n (skip this turn) or q (quit immediately).
``auto``
    Unattended execution through the guarded Waydroid executor.  Ctrl+C /
    SIGINT sets the stop flag and interrupts immediately; the executor checks
    the stop flag before every tap so no residual tap is sent afterwards.

Audit output (default ``runs/agent_<mode>_<timestamp>/``):
  * ``shadow_events.jsonl`` — replay-compatible recommendation events
  * ``agent_audit.jsonl``   — per-frame concise decision/execution audit
  * ``taps.jsonl``          — every actual tap: coords + timestamps + role
  * ``agent_guard.jsonl``   — executor guard events (locks/retries/fuse/...)
  * ``frame_XXXXXX_rec.png`` — annotated trigger screenshots
  * ``agent_summary.json``  — counters/status on exit
  * ``replay/summary_turns.png`` — compact contact-sheet replay on exit

This tool never starts the game and never sends a tap in dry-run mode.
"""
from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from runtime.waydroid_capture import CaptureError, DEFAULT_SERIAL, capture_rgb, is_device_online, resolve_serial
from runtime.match_lifecycle import (
    IN_MATCH,
    LEAVING_LEADERBOARD,
    MATCH_ENDED,
    MATCHMAKING,
    POST_MATCH_RESULT,
    WAITING_FOR_MATCH,
    WAITING_IN_LOBBY,
    MatchLifecycle,
)
from runtime.match_archive import MatchArchive, summarize_results
from runtime.ui_detectors import (
    detect_blocker_popup,
    validate_lobby_room,
    validate_result_leaderboard,
)
from runtime.waydroid_executor import (
    ExecutorConfig,
    WaydroidExecutor,
    _BlockedExecution,
)
from tools.shadow_mode_waydroid import (
    StabilityDebouncer,
    _format_recommendation,
    _stage_timings,
    save_annotated_image,
)
from uno_engine.cards import parse_card

logger = logging.getLogger(__name__)

MODES = ("dry-run", "supervised", "auto")
ACTIONABLE_KINDS = {
    "P", "UP", "PC", "UPC", "C", "D",
    "DRAW_PLAY", "DRAW_KEEP", "CHALLENGE_DECLINE", "CHALLENGE_CALL",
}


# Phase 12 Endgame Stall (default on; --no-endgame-stall disables).
# In a 3-minute limited-time match, when the global countdown is close to
# expiry and our side is clearly safe (teammate almost out or self ahead
# with low penalty), delay the ordinary play briefly so the opponent has no
# time to answer with +4 / reverse.  Conservative bounds keep >=1.5-2s of the
# ~5s per-turn timeout as buffer and never block the perception/stop loop.
ENDGAME_STALL_MIN_COUNTDOWN = 2.0
ENDGAME_STALL_MAX_COUNTDOWN = 8.0
ENDGAME_STALL_MAX_DELAY_S = 2.6
ENDGAME_STALL_RELEASE_COUNTDOWN = 2.0
ENDGAME_STALL_NEG_SCORE_MAX = 30.0
ENDGAME_STALL_TEAMMATE_MAX = 2
ENDGAME_STALL_ORDINARY_SCENES = {"normal", "uno_two_cards", "plus2_stack"}
ENDGAME_STALL_MODAL_SCENES = {"challenge_prompt", "draw_result", "color_select"}
ENDGAME_STALL_ALLOWED_KINDS = {"P", "PC"}


def _extract_countdown_s(res: dict) -> Optional[float]:
    tc = res.get("table_context") or {}
    cd = tc.get("countdown_s")
    if cd is None:
        cd = res.get("countdown_s")
    if cd is None:
        return None
    try:
        return float(cd)
    except (TypeError, ValueError):
        return None


def _estimate_hand_penalty_score(hand_cards: Any) -> int:
    """Sum UNO end-of-round penalty magnitudes (Card.cost) for hand cards."""
    total = 0
    if not isinstance(hand_cards, (list, tuple)):
        return total
    for item in hand_cards:
        if isinstance(item, dict):
            label = item.get("card") or item.get("label") or ""
        else:
            label = item
        s = str(label or "").strip()
        # Display strings may carry a "(浮)" float marker.
        for sep in ("(", "（"):
            if sep in s:
                s = s.split(sep, 1)[0].strip()
        card = parse_card(s)
        if card is None:
            total += 20  # conservative unknown penalty
        else:
            total += int(card.cost)
    return total


def endgame_stall_eligibility(res: dict) -> dict[str, Any]:
    """Pure eligibility check for conservative 3-minute endgame stall.

    All conditions must hold:
      1. real self ordinary turn (not challenge_prompt/draw_result/color_select,
         operable, no endgame/challenge guard, active seat self/unknown);
      2. 2 < countdown_s <= 8 (not zero);
      3. hand_count > 1, not UP / UPC / winning hand, selected card not 万能+4,
         and safe advantage: teammate_count <= 2 OR
         (hand_count <= next_opponent_count and estimated hand penalty <= 30);
      4. no modal-occluded/ghost frame.
    """
    out: dict[str, Any] = {
        "eligible": False,
        "reason": "",
        "countdown_s": None,
        "hand_penalty": None,
        "teammate_count": None,
        "next_opponent_count": None,
        "delay_s": 0.0,
        "selected_card": "",
    }
    if not isinstance(res, dict):
        out["reason"] = "invalid_res"
        return out
    tc = res.get("table_context") or {}
    dec = res.get("decision") or {}
    flags = dec.get("flags") or {}
    scene = str(res.get("scene") or "").strip().lower()
    out["countdown_s"] = _extract_countdown_s(res)
    kind = str(res.get("action_kind") or dec.get("kind") or "N").strip().upper()
    selected = str(
        dec.get("selected_card") or res.get("selected_card")
        or res.get("target_card") or ""
    ).strip()
    out["selected_card"] = selected
    if scene in ENDGAME_STALL_MODAL_SCENES:
        out["reason"] = f"modal_scene:{scene}"
        return out
    if scene not in ENDGAME_STALL_ORDINARY_SCENES:
        out["reason"] = f"non_ordinary_scene:{scene or 'unknown'}"
        return out
    if (
        tc.get("endgame_timeup_guard") is True
        or tc.get("plus4_challenge_guard") is True
        or flags.get("endgame_timeup_guard") is True
        or flags.get("plus4_challenge_guard") is True
    ):
        out["reason"] = "runtime_guard_active"
        return out
    if res.get("modal_occluded") or res.get("ghost_filtered"):
        out["reason"] = "modal_or_ghost"
        return out
    gate = res.get("gate")
    if isinstance(gate, dict):
        if "gate_operable" in gate and not bool(gate.get("gate_operable")):
            out["reason"] = "gate_not_operable"
            return out
    elif res.get("gate_operable") is False:
        out["reason"] = "gate_not_operable"
        return out
    active = str(tc.get("active_seat") or "").strip().lower()
    if active and active not in ("self", "unknown"):
        out["reason"] = f"not_self_turn:{active}"
        return out
    cd = out["countdown_s"]
    if cd is None:
        out["reason"] = "countdown_missing"
        return out
    if not (ENDGAME_STALL_MIN_COUNTDOWN < cd <= ENDGAME_STALL_MAX_COUNTDOWN):
        out["reason"] = f"countdown_out_of_range:{cd:g}"
        return out
    if kind in ("UP", "UPC") or kind not in ENDGAME_STALL_ALLOWED_KINDS:
        out["reason"] = f"unsupported_action_kind:{kind}"
        return out
    reason_l = str(dec.get("reason") or res.get("reason") or "").lower()
    if "win" in reason_l or flags.get("win_bonus") is True:
        out["reason"] = "winning_hand"
        return out
    hand_cards = res.get("hand_cards") or []
    try:
        hand_count = int(res.get("hand_count", len(hand_cards)) or 0)
        if hand_count <= 0 and hand_cards:
            hand_count = len(hand_cards)
    except (TypeError, ValueError):
        hand_count = len(hand_cards) if isinstance(hand_cards, (list, tuple)) else 0
    if hand_count <= 1:
        out["reason"] = "last_card_or_empty"
        return out
    if selected == "万能+4" or selected.lower().startswith("wild4") or selected.startswith("万能+4"):
        out["reason"] = "urgent_wild4_dump"
        return out
    penalty = _estimate_hand_penalty_score(hand_cards)
    out["hand_penalty"] = penalty
    # Teammate count from raw table context, tracker snapshot or card_counter.
    teammate_raw = tc.get("teammate_count")
    if teammate_raw is None:
        hc_map = ((tc.get("card_counter") or {}).get("hand_counts") or {})
        teammate_raw = hc_map.get("top")
    teammate = None
    try:
        if teammate_raw is not None:
            teammate = int(teammate_raw)
    except (TypeError, ValueError):
        teammate = None
    out["teammate_count"] = teammate
    # Next opponent count: tracker opponent_counts (authoritative) first.
    next_opp = str(tc.get("next_opponent") or "right").strip().lower()
    if next_opp not in ("left", "right"):
        next_opp = "right"
    next_raw = None
    opps = tc.get("opponent_counts")
    if isinstance(opps, dict) and opps.get(next_opp) is not None:
        next_raw = opps.get(next_opp)
    if next_raw is None:
        next_raw = tc.get("next_opponent_count")
    if next_raw is None:
        next_raw = tc.get(
            "right_opponent_count" if next_opp == "right" else "left_opponent_count"
        )
    next_count = None
    try:
        if next_raw is not None:
            next_count = int(next_raw)
    except (TypeError, ValueError):
        next_count = None
    out["next_opponent_count"] = next_count
    safe_adv = bool(
        (teammate is not None and teammate <= ENDGAME_STALL_TEAMMATE_MAX)
        or (
            next_count is not None
            and hand_count <= next_count
            and penalty <= ENDGAME_STALL_NEG_SCORE_MAX
        )
    )
    if not safe_adv:
        out["reason"] = "not_safe_advantage_or_high_penalty"
        return out
    out["eligible"] = True
    out["reason"] = "safe_advantage_near_timeout"
    out["delay_s"] = max(
        0.0,
        min(
            ENDGAME_STALL_MAX_DELAY_S,
            cd - ENDGAME_STALL_RELEASE_COUNTDOWN,
        ),
    )
    return out


def _jsonl_append(path: Path, obj: dict) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


SEAT_CN = {"left": "上家(左)", "right": "下家(右)", "top": "队友(上)", "self": "自己"}
SEAT_SHORT = {"left": "左", "right": "右", "top": "队友", "self": "己"}
COLOR_CN = {"R": "红", "Y": "黄", "G": "绿", "B": "蓝", "WILD": "万能"}
DIR_CN = {"ccw": "逆时针", "cw": "顺时针"}


def _color_cn(c: Any) -> str:
    return COLOR_CN.get(str(c or "").upper(), str(c or "?"))


def _ts_hms(iso_ts: str) -> str:
    try:
        return str(iso_ts)[11:19] if len(str(iso_ts)) >= 19 else time.strftime("%H:%M:%S")
    except (TypeError, ValueError, IndexError) as exc:
        logger.debug("timestamp parse failed for %r: %s", iso_ts, exc)
        return time.strftime("%H:%M:%S")


def _tracker_event_line(ev: dict, res: dict, iso_ts: str) -> str:
    hms = _ts_hms(iso_ts)
    et = str(ev.get("type") or "")
    seat = str(ev.get("seat") or ev.get("trigger_seat") or "")
    seat_cn = SEAT_CN.get(seat, seat or "?")
    seat_s = SEAT_SHORT.get(seat, seat or "?")
    tc = res.get("table_context") or {}
    top = res.get("top_card_label") or (ev.get("top_card") or "")
    eff = ev.get("effective_color") or res.get("effective_color") or "?"
    if et == "CARD_PLAYED":
        card = ev.get("card") or "?"
        fr = ev.get("from_count")
        to = ev.get("to_count", ev.get("hand_count"))
        cnt = f"({seat_s}:{fr}→{to}张)" if fr is not None and to is not None else f"({seat_s}:{to}张)"
        return (
            f"[{hms}] [事件] {seat_cn} 出 {card} {cnt} | "
            f"顶:{top or '-'}(色:{eff})"
        )
    if et == "PLAYER_DREW":
        delta = int(ev.get("delta", 1) or 1)
        fr = ev.get("from_count")
        to = ev.get("to_count")
        c = str(ev.get("effective_color") or eff)
        tail = f" -> 记{seat_cn.replace('上家(','').replace('下家(','').replace(')','')}缺{_color_cn(c)}" if seat != "self" else ""
        conf = None
        if tail and isinstance(tc.get("lacks_beliefs"), dict):
            b = (tc.get("lacks_beliefs") or {}).get(seat, {}).get(c)
            if isinstance(b, dict):
                conf = b.get("confidence")
        if conf is not None:
            tail += f"(conf={float(conf):.2f})"
        cnt = f"({seat_s}:{fr}→{to}张, 当时色:{c})" if fr is not None and to is not None else f"({seat_s}:{c})"
        return f"[{hms}] [事件] {seat_cn} 摸{delta}张 {cnt}{tail}"
    if et == "DIRECTION_FLIPPED":
        fd = ev.get("from_dir") or "ccw"
        td = ev.get("to_dir") or "ccw"
        via = ev.get("via_reverse_or_active") or "?"
        return (
            f"[{hms}] [事件] 方向翻转 {DIR_CN.get(fd, fd)}→{DIR_CN.get(td, td)} "
            f"(触发:{seat_cn}, 来源:{via})"
        )
    if et == "UNO_ALERT":
        return f"[{hms}] [事件] {seat_cn} UNO警报"
    if et == "COLOR_SELECTED":
        col = ev.get("color") or "?"
        return f"[{hms}] [事件] {seat_cn} 选色 -> {_color_cn(col)}({col})"
    if et in ("OPENING_CARD", "INITIAL_CARD"):
        card = ev.get("card") or ev.get("top_card") or "?"
        return f"[{hms}] [事件] 开局 初始牌 {card}"
    return f"[{hms}] [事件] {et} {json.dumps(ev, ensure_ascii=False)}"


def _is_wild_play_res(res: dict) -> bool:
    """True when a DRAW_PLAY action plays a drawn wild / wild+4 card."""
    dec = res.get("decision") or {}
    flags = dec.get("flags") or {}
    selected = str(dec.get("selected_card") or res.get("selected_card") or "")
    drawn = str(res.get("drawn_card") or flags.get("drawn_card") or "")
    blob = f"{selected} {drawn}".lower()
    return ("万能" in blob) or ("wild" in blob)


def _candidate_rows(res: dict) -> list[tuple[str, dict]]:
    """Return (category, candidate_row) from decision flags for logs/replay.

    ``candidate_scores`` and ``draw_result_candidate_scores`` carry the same
    rows for draw_result decisions; de-duplicate so the terminal block prints
    each scored option exactly once.
    """
    dec = res.get("decision") or {}
    flags = dec.get("flags") or {}
    out: list[tuple[str, dict]] = []
    seen: set[str] = set()

    def _add(cat: str, row: Any) -> None:
        if not isinstance(row, dict):
            return
        sig = json.dumps(
            {k: row.get(k) for k in ("option", "card", "color", "total", "selected")},
            ensure_ascii=False, sort_keys=True,
        )
        if sig in seen:
            return
        seen.add(sig)
        out.append((cat, row))

    dr = list(flags.get("draw_result_candidate_scores") or [])
    cand = list(flags.get("candidate_scores") or [])
    for row in dr:
        _add("draw", row)
    for row in cand:
        _add("card", row)
    for row in flags.get("color_candidate_scores") or []:
        _add("color", row)
    return out


def _compact_components(comp: Any, *, max_items: int = 6) -> str:
    if not isinstance(comp, dict):
        return "{}"
    items = [
        (k, v) for k, v in comp.items()
        if isinstance(v, (int, float)) and abs(float(v)) > 1e-9
    ]
    if not items:
        return "{}"
    items.sort(key=lambda kv: -abs(float(kv[1])))
    parts = []
    for k, v in items[:max_items]:
        fv = float(v)
        txt = str(int(fv)) if abs(fv - round(fv)) < 1e-9 else f"{fv:.1f}"
        parts.append(f"{k}={'+' if fv > 0 else ''}{txt}")
    if len(items) > max_items:
        parts.append(f"...共{len(items)}项")
    return "[" + ",".join(parts) + "]"


def _turn_block_lines(
    res: dict, iso_ts: str, *,
    desktop_top: Optional[str] = None,
    desktop_eff: Optional[str] = None,
) -> list[str]:
    ctx = res.get("table_context") or {}
    dec = res.get("decision") or {}
    flags = dec.get("flags") or {}
    direction = ctx.get("play_direction") or "ccw"
    cd = ctx.get("countdown_s")
    cd_txt = f"{int(cd)//60:02d}:{int(cd)%60:02d}" if isinstance(cd, (int, float)) else "--:--"
    top = res.get("top_card_label") or "unknown"
    eff = res.get("effective_color") or "?"
    scene_l = str(res.get("scene") or "").lower()
    # DRAW_PLAY/DRAW_KEEP popup top detection sees the just-drawn card; keep
    # the last known desktop top/colour in the decision snapshot instead.
    if scene_l == "draw_result" and desktop_top and str(desktop_top).lower() not in (
        "unknown", "none",
    ):
        top = str(desktop_top)
        if desktop_eff:
            eff = str(desktop_eff)
    beliefs = ctx.get("lacks_beliefs") or ctx.get("beliefs") or {}
    def _lack_txt(seat: str) -> str:
        smap = beliefs.get(seat) if isinstance(beliefs, dict) else None
        if not isinstance(smap, dict) or not smap:
            lacks = (ctx.get("lacks_color") or {}).get(seat) or []
            return ",".join(_color_cn(c) for c in lacks) if lacks else "-"
        parts = []
        for col, ev in smap.items():
            if isinstance(ev, dict):
                parts.append(f"{_color_cn(col)}(conf={float(ev.get('confidence', 0)):.2f})")
        return ",".join(parts) if parts else "-"
    counts = ctx.get("opponent_counts") or {
        "left": ctx.get("left_opponent_count"), "right": ctx.get("right_opponent_count")
    }
    left_n = counts.get("left")
    right_n = counts.get("right")
    tm_cards = list(ctx.get("teammate_cards") or ctx.get("teammate_concrete_cards") or [])
    tm_n = ctx.get("teammate_count")
    if tm_cards:
        shown = tm_cards[:10]
        tm_txt = ",".join(shown)
        if len(tm_cards) > 10:
            tm_txt += f" ...共{len(tm_cards)}张"
        elif tm_n is not None and int(tm_n) != len(tm_cards):
            tm_txt += f" (识别{len(tm_cards)}/总数{tm_n})"
    else:
        tm_txt = "-"
    played = ctx.get("played_counts") or {}
    played_txt = (
        f"共{played.get('total', 0)}张 色={played.get('colors')} "
        f"动作={played.get('actions')}"
        if played else "-"
    )
    direction_raw = str(
        ctx.get("play_direction_raw", ctx.get("play_direction", "")) or ""
    ).lower()
    direction_pending = bool(
        ctx.get("direction_pending")
        or str(ctx.get("direction_status") or "").lower() == "pending"
        or direction_raw in ("pending", "unknown")
        or str(ctx.get("play_direction") or "").lower() in ("pending", "unknown")
    )
    if direction_pending:
        line_bf = (
            f"[战局] 方向:待确认 | 余:{cd_txt} | 顶:{top}(色:{eff}) | "
            f"左:{left_n}张 缺:{_lack_txt('left')} | "
            f"右:{right_n}张 缺:{_lack_txt('right')} | "
            f"队友(上):{tm_n}张 具体:[{tm_txt}] | 已出:{played_txt}"
        )
    else:
        next_seat = str(
            ctx.get("next_opponent") or ("right" if direction == "ccw" else "left")
        )
        prev_seat = str(
            ctx.get("prev_opponent") or ("left" if direction == "ccw" else "right")
        )
        if next_seat not in ("left", "right"):
            next_seat = "right" if direction == "ccw" else "left"
        if prev_seat not in ("left", "right"):
            prev_seat = "left" if direction == "ccw" else "right"

        def _rel_lbl(rel: str, seat: str) -> str:
            side = {"left": "左", "right": "右"}.get(seat, SEAT_CN.get(seat, seat))
            return f"{rel}({side})"

        next_n = counts.get(next_seat)
        prev_n = counts.get(prev_seat)
        line_bf = (
            f"[战局] 方向:{DIR_CN.get(direction, direction)} | 余:{cd_txt} | "
            f"顶:{top}(色:{eff}) | "
            f"{_rel_lbl('下家', next_seat)}:{next_n}张 缺:{_lack_txt(next_seat)} | "
            f"{_rel_lbl('上家', prev_seat)}:{prev_n}张 缺:{_lack_txt(prev_seat)} | "
            f"队友(上):{tm_n}张 具体:[{tm_txt}] | 已出:{played_txt}"
        )
    # Own hand full + floated.  Single-card "(浮)" marks must use the same
    # legal-floated source as the "浮起可出" summary (raw geometric is_floated
    # can mark non-legal raised cards; 211859 m002 f333 / m005 f1149).
    hand = list(res.get("hand_cards") or [])
    slots = res.get("hand_slots") or []
    raw_floats = [
        (i < len(slots) and isinstance(slots[i], dict)
         and slots[i].get("is_floated") is True)
        for i in range(len(hand))
    ]
    floated = list(flags.get("floated_legal_cards") or [])
    legal_slots = flags.get("floated_legal_slots")
    if "floated_legal_cards" not in flags and "floated_legal_slots" not in flags:
        float_marks = raw_floats
    elif isinstance(legal_slots, list):
        legal_idx = {
            int(x) for x in legal_slots
            if isinstance(x, int) and not isinstance(x, bool)
        }
        float_marks = [i in legal_idx for i in range(len(hand))]
    else:
        remaining = list(floated)
        float_marks = [False] * len(hand)
        for i, lab in enumerate(hand):
            if raw_floats[i] and lab in remaining:
                float_marks[i] = True
                remaining.remove(lab)
        for i, lab in enumerate(hand):
            if not float_marks[i] and lab in remaining:
                float_marks[i] = True
                remaining.remove(lab)
    hand_parts = []
    for i, lab in enumerate(hand):
        mark = "(浮)" if float_marks[i] else ""
        hand_parts.append(f"{lab}{mark}")
    line_hand = (
        f"[己方] 手牌({len(hand)}):[{','.join(hand_parts) or '-'}] | "
        f"浮起可出:[{','.join(floated) if floated else '-'}]"
    )
    rows = _candidate_rows(res)
    lines = [line_bf, line_hand]
    if rows:
        # Sort all candidates by total; categories colored in label.
        sorted_rows = sorted(
            rows, key=lambda cr: -float((cr[1].get("total") or 0))
        )
        parts = []
        for cat, row in sorted_rows[:4]:
            name = (
                row.get("card") or row.get("label") or row.get("option")
                or row.get("color") or "?"
            )
            if cat == "draw":
                name = f"{row.get('option', '?')}:{name}"
            elif cat == "color":
                name = f"色:{_color_cn(name)}({name})"
            sel = "*" if row.get("selected") else ""
            parts.append(
                f"{sel}{name} total={row.get('total')} "
                f"{_compact_components(row.get('components'))}"
            )
        lines.append("[候选评分] " + " || ".join(parts))
    return lines


def build_observation(res: dict) -> dict:
    gate = res.get("gate") or {}
    return {
        "scene": res.get("scene"),
        "gate_operable": bool(gate.get("gate_operable", False)),
        "operable": bool(gate.get("gate_operable", False)),
        "hand_count": int(res.get("hand_count", 0) or 0),
        "hand_cards": list(res.get("hand_cards") or []),
        "top_card_label": res.get("top_card_label"),
        "effective_color": res.get("effective_color"),
        "active_seat": (res.get("table_context") or {}).get("active_seat"),
        "countdown_s": (res.get("table_context") or {}).get("countdown_s"),
        "gate": gate,
    }


def build_executor_config(mode: str, *, serial: str = DEFAULT_SERIAL,
                          config_path: str | Path | None = None,
                          executor_kwargs: Optional[dict] = None) -> ExecutorConfig:
    if mode not in MODES:
        raise ValueError(f"unknown agent mode: {mode}")
    kw = dict(executor_kwargs or {})
    kw["serial"] = serial
    if config_path is not None:
        kw["config_path"] = config_path
    if mode == "dry-run":
        kw["dry_run"] = True
        kw["allow_taps"] = False
    else:
        kw["dry_run"] = False
        kw["allow_taps"] = True
    return ExecutorConfig(**kw)


def _recommendation_event(res: dict, *, frame_idx: int, timings: dict,
                          mode: str, execution: dict | None,
                          planned_text: str) -> dict:
    decision = res.get("decision") or {}
    flags = decision.get("flags") or {}
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "frame_idx": int(frame_idx),
        "event": "recommendation",
        "recommend": True,
        "stable": True,
        "state_changed": True,
        "mode": mode,
        "read_only": mode == "dry-run",
        "scene": res.get("scene"),
        "gate_operable": bool((res.get("gate") or {}).get("gate_operable", False)),
        "gate_operable_raw": (res.get("gate") or {}).get("gate_operable_raw"),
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
        "color": res.get("color") or decision.get("color"),
        "color_reason": flags.get("color_reason"),
        "color_counts": flags.get("color_counts"),
        "top_card_label": res.get("top_card_label"),
        "top_det": res.get("top_det"),
        "hand_count": int(res.get("hand_count", 0) or 0),
        "hand_cards": res.get("hand_cards", []),
        "hand_slots": res.get("hand_slots", []),
        "candidate_scores": flags.get("candidate_scores", []),
        "color_candidate_scores": flags.get("color_candidate_scores", []),
        "draw_result_candidate_scores": flags.get("draw_result_candidate_scores", []),
        "lacks_beliefs": (res.get("table_context") or {}).get("lacks_beliefs", {}),
        "played_counts": (res.get("table_context") or {}).get("played_counts", {}),
        "card_counter": (res.get("table_context") or {}).get("card_counter", {}),
        "tracker_events": res.get("tracker_events", []),
        "draw_result_popup_hint": bool(res.get("draw_result_popup_hint", False)),
        "draw_result_top_occluded": bool(res.get("draw_result_top_occluded", False)),
        "recommended_action": res.get("action_line"),
        "recommendation_display": res.get("recommendation_display")
        or decision.get("display"),
        "action_kind": res.get("action_kind"),
        "target_card": decision.get("selected_card"),
        "target_slot": flags.get("target_slot"),
        "reason": decision.get("reason"),
        "strategy_reason": res.get("strategy_reason") or decision.get("strategy_reason"),
        "battlefield_line": res.get("battlefield_line"),
        "table_context": res.get("table_context"),
        "x_norm": res.get("x_norm"),
        "y_norm": res.get("y_norm"),
        "x_crop": res.get("x_crop"),
        "y_crop": res.get("y_crop"),
        "protocol_ok": res.get("protocol_ok"),
        "timings_ms": timings,
        "planned_text": planned_text,
        "execution": execution,
    }


def _decision_reason(res: dict) -> str:
    decision = res.get("decision") or {}
    return str(res.get("strategy_reason") or decision.get("strategy_reason")
               or decision.get("reason") or "-")


def _emit_decision_summary(print_fn: Callable[[str], None], res: dict, *,
                           mode: str, frame_idx: int, text: str) -> None:
    """Legacy dry-run summary only; [战局]/[执行] are the canonical lines.

    Old ``[战场]`` and auto/supervised ``[auto] ... 理由:`` duplicate lines
    were removed so each auto action has one appendable decision block plus
    one ``[执行]`` line.  Dry-run keeps its historical 理由 line for callers
    that parse dry-run output.
    """
    if mode != "dry-run":
        return
    print_fn(f"[dry-run] frame={frame_idx} {text} | 理由: {_decision_reason(res)}")


def run_agent(
    *,
    predictor: Any,
    capture_fn: Callable[[], np.ndarray],
    executor: WaydroidExecutor,
    mode: str = "dry-run",
    out_dir: str | Path,
    max_frames: int = 0,
    interval_s: float = 0.0,
    print_fn: Callable[[str], None] = print,
    input_fn: Callable[[str], str] = input,
    stop_event: Optional[threading.Event] = None,
    save_trigger_fn: Callable[[Path, np.ndarray, dict], None] = save_annotated_image,
    time_fn: Callable[[], float] = time.perf_counter,
    sleep_fn: Callable[[float], None] = time.sleep,
    write_replay: bool = True,
    exit_on_round_end: Optional[bool] = None,
    continuous: bool = False,
    lifecycle_enabled: Optional[bool] = None,
    auto_start: bool = False,
    auto_continue: bool = False,
    auto_queue: bool = False,
    max_games: int | None = None,
    post_match_delay_ms: int = 0,
    history_path: str | Path | None = None,
    matchmaking_timeout_s: float = 60.0,
    matchmaking_timeout_frames: int = 0,
    lobby_confirm_frames: int = 3,
    leaderboard_confirm_frames: int = 3,
    endgame_stall: bool = True,
) -> dict:
    """Run the agent loop with injected predictor/capture/executor (testable)."""
    if mode not in MODES:
        raise ValueError(f"unknown agent mode: {mode}")
    if auto_queue:
        auto_start = True
        auto_continue = True
        continuous = True
    if exit_on_round_end is None:
        exit_on_round_end = mode in ("auto", "supervised")
    if continuous:
        exit_on_round_end = False
    if lifecycle_enabled is None:
        lifecycle_enabled = (
            mode in ("auto", "supervised") or bool(exit_on_round_end)
            or bool(continuous) or bool(auto_start or auto_continue or auto_queue)
        )
    if auto_start or auto_continue or auto_queue:
        lifecycle_enabled = True
    _btn_chk = getattr(executor, "button_is_verified", None)
    _lobby_verified = None
    _continue_verified = None
    if callable(_btn_chk):
        try:
            _lobby_verified = bool(_btn_chk("lobby_start_btn"))
            _continue_verified = bool(_btn_chk("leaderboard_continue_btn"))
        except Exception as exc:
            logger.warning("button verification probe failed: %s", exc)
            _lobby_verified = None
            _continue_verified = None
    lifecycle = (
        MatchLifecycle(
            exit_on_round_end=bool(exit_on_round_end),
            continuous=bool(continuous),
            auto_start=bool(auto_start),
            auto_continue=bool(auto_continue),
            auto_queue=bool(auto_queue),
            max_games=max_games,
            lobby_button_verified=_lobby_verified,
            continue_button_verified=_continue_verified,
            matchmaking_timeout_s=float(matchmaking_timeout_s),
            matchmaking_timeout_frames=int(matchmaking_timeout_frames),
            lobby_confirm_frames=int(lobby_confirm_frames),
            leaderboard_confirm_frames=int(leaderboard_confirm_frames),
        )
        if lifecycle_enabled else None
    )
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    shadow_jsonl = out_path / "shadow_events.jsonl"
    audit_jsonl = out_path / "agent_audit.jsonl"
    taps_jsonl = out_path / "taps.jsonl"
    guard_jsonl = out_path / "agent_guard.jsonl"
    multi_match = bool(continuous or auto_queue or (auto_start and auto_continue))
    started_iso = time.strftime("%Y-%m-%dT%H:%M:%S")
    archive = MatchArchive(
        out_path,
        multi_match=multi_match,
        history_path=history_path,
        mode=mode,
        time_fn=time_fn,
    )

    stop = stop_event if stop_event is not None else threading.Event()
    executor.stop_fn = lambda: bool(stop.is_set())
    prev_log_fn = executor.log_fn
    def _guard_log(ev: dict) -> None:
        _jsonl_append(guard_jsonl, ev)
        if prev_log_fn is not None:
            prev_log_fn(ev)
    executor.log_fn = _guard_log

    debouncer = StabilityDebouncer(needed=2, clock=time_fn)
    summary: dict[str, Any] = {
        "mode": mode,
        "started": started_iso,
        "frames": 0,
        "recommendations": 0,
        "executed": 0,
        "dry_run_plans": 0,
        "declined": 0,
        "blocked": 0,
        "timeouts": 0,
        "ui_clicks": 0,
        "settlement_skip_clicks": 0,
        "actual_taps": 0,
        "stopped": False,
        "round_end_auto_exit": False,
        "lifecycle": lifecycle.summary() if lifecycle is not None else None,
        "out_dir": str(out_path),
        "multi_match": multi_match,
        "history_path": str(archive.history_path),
        "auto_start": bool(auto_start),
        "auto_continue": bool(auto_continue),
        "auto_queue": bool(auto_queue),
        "max_games": max_games,
        "post_match_delay_ms": int(post_match_delay_ms),
        "endgame_stall_enabled": bool(endgame_stall),
        "endgame_stall_count": 0,
        "endgame_stall_released": 0,
        "endgame_stall_skipped_frames": 0,
        "endgame_stall_last": None,
    }
    if not multi_match:
        archive.start_match(
            frame_idx=0, ts=started_iso, trigger="run_start",
            lifecycle_state=lifecycle.state if lifecycle is not None else None,
        )

    def _record_event_json(ev: dict[str, Any]) -> None:
        if archive.current is None and multi_match:
            return
        try:
            archive.append_event(ev)
        except Exception as exc:
            logger.warning("failed to append event to archive: %s", exc)

    def _write_decision_trace(
        p_res: dict, result: Any, planned_text: str, row_ts: str, fi: int, tim: dict
    ) -> None:
        if archive.current is None and multi_match:
            return
        dec = p_res.get("decision") or {}
        flags = dec.get("flags") or {}
        tc = p_res.get("table_context") or {}
        tc_summary = {
            k: tc.get(k) for k in (
                "active_seat", "play_direction", "next_opponent", "prev_opponent",
                "left_opponent_count", "right_opponent_count", "opponent_counts",
                "teammate_count", "teammate_cards", "teammate_concrete_cards",
                "teammate_colors", "lacks_color", "lacks_beliefs", "beliefs",
                "played_counts", "card_counter", "countdown_s", "prev_played_card",
                "draw_events", "opening", "strict_tracker",
            ) if k in tc
        }
        row = {
            "ts": row_ts,
            "frame_idx": int(fi),
            "event": "decision",
            "scene": p_res.get("scene"),
            "action_kind": p_res.get("action_kind"),
            "action_line": p_res.get("action_line"),
            "recommendation_display": p_res.get("recommendation_display"),
            "selected_card": dec.get("selected_card"),
            "selected_color": p_res.get("color") or dec.get("color"),
            "reason": dec.get("reason"),
            "strategy_reason": p_res.get("strategy_reason") or dec.get("strategy_reason"),
            "hand_cards": p_res.get("hand_cards", []),
            "hand_slots": p_res.get("hand_slots", []),
            "floated_legal_cards": flags.get("floated_legal_cards", []),
            "top_card_label": p_res.get("top_card_label"),
            "effective_color": p_res.get("effective_color"),
            "drawn_card": p_res.get("drawn_card"),
            "drawn_card_info": p_res.get("drawn_card_info"),
            "draw_result_popup_hint": bool(p_res.get("draw_result_popup_hint", False)),
            "draw_result_top_occluded": bool(p_res.get("draw_result_top_occluded", False)),
            "table_context": tc_summary,
            "lacks_beliefs": tc.get("lacks_beliefs") or {},
            "played_counts": tc.get("played_counts") or {},
            "card_counter": tc.get("card_counter") or {},
            "candidate_scores": flags.get("candidate_scores", []),
            "plus2_penalty_window": p_res.get("plus2_penalty_window"),
            "challenge_evaluation": (
                flags.get("challenge_evaluation") or p_res.get("challenge_evaluation")
            ),
            "color_candidate_scores": flags.get("color_candidate_scores", []),
            "draw_result_candidate_scores": flags.get("draw_result_candidate_scores", []),
            "timings_ms": tim,
            "planned_text": planned_text,
            "execution": result.as_dict() if result is not None and hasattr(result, "as_dict") else None,
        }
        try:
            archive.append_decision(row)
        except Exception as exc:
            logger.warning("failed to append decision trace: %s", exc)

    def _finalize_current(fi: int, ts: str) -> dict[str, Any] | None:
        if archive.current is None:
            return None
        if archive.current.get("finalized"):
            return archive.current.get("record")
        outcome = str(archive.current.get("outcome") or "UNKNOWN")
        try:
            archive.append_event({
                "ts": ts, "frame_idx": int(fi), "type": "MATCH_ENDED",
                "outcome": outcome,
                "settlement": archive.current.get("settlement"),
                "card_counter": (archive.current.get("settlement") or {}).get("card_counter"),
            })
        except Exception as exc:
            logger.warning("failed to append MATCH_ENDED event: %s", exc)
        rec = archive.finalize_match(
            end_frame_idx=fi,
            end_ts=ts,
            lifecycle_summary=lifecycle.summary() if lifecycle is not None else None,
        )
        summary["matches"] = [dict(r) for r in archive.records]
        summary["results_summary"] = summarize_results(archive.records)
        summary["match_record"] = str(archive.artifacts()["record"])
        return rec

    def _append_tap(tap: dict[str, Any]) -> None:
        if archive.current is None and multi_match:
            _jsonl_append(taps_jsonl, tap)
            return
        try:
            archive.append_tap(tap)
        except Exception as exc:
            logger.warning("archive append_tap failed, falling back to taps.jsonl: %s", exc)
            _jsonl_append(taps_jsonl, tap)

    def _do_ui_tap(button: str, fi: int, reason: str) -> Any:
        fn = getattr(executor, "tap_ui_button", None)
        if not callable(fn):
            return None
        try:
            return fn(button, frame_idx=fi, reason=reason)
        except Exception as exc:
            logger.warning("UI tap %s failed: %s", button, exc)
            summary.setdefault("ui_click_errors", []).append(str(exc))
            return None

    post_match_result_time: float | None = None

    def _confirm_factory(res: dict):
        def _confirm(a: dict, steps: list, plan_text: str) -> bool:
            label = _format_recommendation(res)
            line = str(res.get("action_line") or a.get("line") or "")
            print_fn(f"[supervised] 推荐: {label} | 协议: {line}")
            print_fn(f"[supervised] 计划: {plan_text}")
            try:
                ans = str(input_fn("[supervised] Enter/y=执行  n=跳过  q=退出 > ")).strip().lower()
            except EOFError:
                stop.set()
                raise _BlockedExecution("stopped", "supervised_input_eof")
            if ans in ("", "y", "yes", "enter"):
                return True
            if ans in ("n", "no"):
                return False
            if ans in ("q", "quit", "exit"):
                stop.set()
                raise _BlockedExecution("stopped", "human_quit")
            print_fn(f"[supervised] 未识别输入 {ans!r}，按跳过处理")
            return False
        return _confirm

    frame_idx = 0
    pending: Optional[dict] = None
    standalone_color_session = False
    # Ownership window for standalone C color-wheel takeover: armed only right
    # after our own active wild colour play (PC / UPC / DRAW_PLAY 万能|万能+4).
    # Prevents stealing an opponent's colour wheel (100707 f175 gee姐 wild).
    SELF_COLOR_OWNERSHIP_TTL_S = 6.0
    self_color_owned_until = 0.0
    self_color_owned_turn: Any = None
    self_color_owned_top = ""
    last_turn_block_key: Any = None
    last_turn_block_time: float = -1e9
    last_desktop_top: str = ""
    last_desktop_eff: str = ""
    TURN_BLOCK_DEBOUNCE_S = 1.5
    # Short tail-frame guard: after an action block prints, a different-looking
    # next-frame recommendation (e.g. f154 P 绿5 -> f155 tail P 红1) must not
    # immediately duplicate the [战局] snapshot.
    TURN_BLOCK_MIN_GAP_S = 1.0
    TRANSIENT_REASONS = {
        "post_action_cooldown",
        "awaiting_visible_state_change",
        "turn_locked_waiting_state_change",
        "standalone_color_cooldown",
        "post_challenge_guard",
    }
    try:
        while (max_frames <= 0 or frame_idx < max_frames) and not stop.is_set():
            t0 = time_fn()
            if lifecycle is not None:
                try:
                    set_lc = getattr(predictor, "set_lifecycle_state", None)
                    if callable(set_lc):
                        set_lc(lifecycle.state)
                    set_fi = getattr(predictor, "set_frame_idx", None)
                    if callable(set_fi):
                        set_fi(frame_idx)
                except Exception as exc:
                    logger.warning("predictor state sync failed: %s", exc)
            rgb = capture_fn()
            capture_ms = (time_fn() - t0) * 1000.0
            res = predictor.predict_rgb(rgb, timings=True)
            timings = _stage_timings(res, capture_ms)
            obs = build_observation(res)
            kind = str(res.get("action_kind") or "N")
            scene_now = str(res.get("scene") or "")
            if scene_now.lower() in ("normal", "uno_two_cards", "plus2_stack"):
                cur_top = res.get("top_card_label")
                if cur_top not in (None, "", "unknown", "UNKNOWN", "None"):
                    last_desktop_top = str(cur_top)
                    cur_eff = res.get("effective_color")
                    if cur_eff:
                        last_desktop_eff = str(cur_eff)
            unlock_before = debouncer.unlock_count
            stable, recommend = debouncer.update(res)
            row_ts = time.strftime("%Y-%m-%dT%H:%M:%S")
            hms_now = _ts_hms(row_ts)

            # Realtime discrete tracker event stream (event-driven terminal +
            # match_events.jsonl; does not rescan any frames).
            tracker_events = list(res.get("tracker_events") or [])
            tc_for_ev = res.get("table_context") or {}
            endgame_timeup_guard = bool(
                tc_for_ev.get("endgame_timeup_guard") is True
            )
            for ev in tracker_events:
                if (endgame_timeup_guard
                        and str(ev.get("type") or "") == "UNO_ALERT"):
                    # Defense in depth: never emit fake UNO alerts during the
                    # time-up / settlement transition (--:-- + 0-card seat).
                    continue
                try:
                    print_fn(_tracker_event_line(ev, res, row_ts))
                except Exception as exc:
                    logger.debug("failed to print tracker event line: %s", exc)
                ev_row = {
                    "ts": row_ts,
                    "frame_idx": frame_idx,
                    **ev,
                    "beliefs": tc_for_ev.get("lacks_beliefs") or {},
                    "lacks_beliefs": tc_for_ev.get("lacks_beliefs") or {},
                    "played_counts": tc_for_ev.get("played_counts") or {},
                    "card_counter": tc_for_ev.get("card_counter") or {},
                    "hand_counts": (tc_for_ev.get("card_counter") or {}).get("hand_counts") or {},
                    "teammate_cards": tc_for_ev.get("teammate_cards") or [],
                    "top_card_label": res.get("top_card_label"),
                    "effective_color": res.get("effective_color"),
                }
                _record_event_json(ev_row)
            if archive.current is not None or not multi_match:
                try:
                    archive.note_frame(
                        frame_idx,
                        turn_seq=(tc_for_ev or {}).get("turn_seq"),
                    )
                except Exception as exc:
                    logger.debug("archive note_frame failed: %s", exc)

            # Match lifecycle: zero-click lobby wait, in-match play, and
            # automatic end detection / graceful exit.  Phase 6 controlled
            # auto flags add lobby/matchmaking/result/leaderboard handling.
            lifecycle_action = "continue"
            lifecycle_state = lifecycle.state if lifecycle is not None else None
            lc_info: dict[str, Any] = {}
            result_det_this_frame: dict[str, Any] | None = None
            if lifecycle is not None:
                gate_payload = res.get("gate") or {}
                st_before = lifecycle.state
                lobby_det = None
                result_det = None
                popup_det = None
                try:
                    hand_n = int(res.get("hand_count", 0) or 0)
                except (TypeError, ValueError) as exc:
                    logger.debug("invalid hand_count %r: %s", res.get("hand_count"), exc)
                    hand_n = 0
                top_now = res.get("top_card_label")
                if (st_before in (
                        WAITING_IN_LOBBY, WAITING_FOR_MATCH,
                        LEAVING_LEADERBOARD)
                        and (auto_start or auto_queue
                             or st_before in (WAITING_IN_LOBBY,
                                              LEAVING_LEADERBOARD))):
                    try:
                        lobby_det = validate_lobby_room(rgb)
                    except Exception as exc:
                        logger.debug("validate_lobby_room failed: %s", exc)
                        lobby_det = None
                end_like = (
                    scene_now in ("round_end", "lobby", "settlement")
                    or (hand_n == 0 and top_now in (None, "", "unknown", "None", "UNKNOWN"))
                    or st_before in (POST_MATCH_RESULT, LEAVING_LEADERBOARD)
                )
                if end_like or (auto_continue or auto_queue):
                    try:
                        result_det = validate_result_leaderboard(rgb)
                    except Exception as exc:
                        logger.debug("validate_result_leaderboard failed: %s", exc)
                        result_det = None
                    result_det_this_frame = result_det
                if lifecycle.phase6_auto and st_before in (
                    WAITING_IN_LOBBY, MATCHMAKING, POST_MATCH_RESULT,
                    LEAVING_LEADERBOARD,
                ):
                    try:
                        popup_det = detect_blocker_popup(rgb)
                    except Exception as exc:
                        logger.debug("detect_blocker_popup failed: %s", exc)
                        popup_det = None
                payload = {
                    "scene": res.get("scene") or gate_payload.get("scene"),
                    "hand_count": hand_n,
                    "top_card_label": top_now,
                    "gate": gate_payload,
                    "panel_count": gate_payload.get("panel_count"),
                    "frame_idx": frame_idx,
                    "ts": row_ts,
                    "now": time_fn(),
                    "lobby_room": lobby_det,
                    "leaderboard": result_det,
                    "outcome": (result_det or {}).get("outcome"),
                    "popup_blocker": popup_det,
                }
                lc_info = lifecycle.update(payload)
                lifecycle_action = lc_info["action"]
                lifecycle_state = lifecycle.state
                if lc_info.get("lobby_confirmed"):
                    print_fn(
                        f"[auto] frame={frame_idx} 已离开排行榜并确认合法2v2房间 "
                        f"-> {lifecycle_state} (continue_clicks="
                        f"{lc_info.get('continue_click_count', 0)})"
                    )
                if lc_info.get("entered_match"):
                    print_fn(f"[agent] frame={frame_idx} 已进入对局，开始正常决策与执行")
                    # Pre-match match-frame lookahead may have locked the
                    # debouncer while actions were still suppressed, leaving a
                    # self-first opening turn with no fresh recommendation.
                    # Release that stale pre-match lock on IN_MATCH entry.
                    try:
                        debouncer.unlock("entered_match")
                    except Exception as exc:
                        logger.debug("debouncer unlock on match entry failed: %s", exc)
                    if multi_match and (
                        archive.current is None
                        or bool(archive.current.get("finalized"))
                    ):
                        try:
                            archive.start_match(
                                frame_idx=frame_idx, ts=row_ts,
                                trigger="entered_match",
                                lifecycle_state=lifecycle_state,
                            )
                            _record_event_json({
                                "ts": row_ts, "frame_idx": frame_idx,
                                "type": "MATCH_STARTED",
                                "match_id": archive.current.get("match_id"),
                            })
                        except Exception as exc:
                            logger.warning("failed to start match archive on entry: %s", exc)

                def _break_stop(audit: dict[str, Any] | None = None) -> None:
                    audit_row_local = audit or {
                        "ts": row_ts,
                        "frame_idx": frame_idx,
                        "scene": res.get("scene"),
                        "gate_operable": obs["gate_operable"],
                        "hand_count": obs["hand_count"],
                        "top_card_label": res.get("top_card_label"),
                        "action_kind": kind,
                        "action_line": res.get("action_line"),
                        "reason": (res.get("decision") or {}).get("reason"),
                        "stable": bool(stable),
                        "recommend": False,
                        "locked_turn": bool(debouncer.locked_turn),
                        "lifecycle_state": lifecycle_state,
                        "timings_ms": timings,
                    }
                    _jsonl_append(audit_jsonl, audit_row_local)
                    summary["frames"] = frame_idx + 1
                    return

                if lifecycle_action == "round_ended_continue":
                    print_fn(f"[{mode}] frame={frame_idx} 检测到本局已结束，--continuous 继续等待下一局")
                    pending = None
                    standalone_color_session = False
                    if archive.current is not None and not archive.current.get("finalized"):
                        _finalize_current(frame_idx, row_ts)
                        if multi_match:
                            archive.close_current_after_finalize()
                elif lifecycle_action == "click_lobby_start":
                    pending = None
                    standalone_color_session = False
                    if archive.current is None or bool(archive.current.get("finalized")):
                        try:
                            archive.start_match(
                                frame_idx=frame_idx, ts=row_ts,
                                trigger="click_lobby_start",
                                lifecycle_state=lifecycle_state,
                            )
                            _record_event_json({
                                "ts": row_ts, "frame_idx": frame_idx,
                                "type": "MATCH_STARTED",
                                "click_button": "lobby_start_btn",
                                "match_id": archive.current.get("match_id"),
                            })
                        except Exception as exc:
                            logger.warning("failed to start match archive for lobby start: %s", exc)
                    ui_res = _do_ui_tap("lobby_start_btn", frame_idx, "auto_start")
                    if ui_res is None:
                        print_fn(f"[auto] frame={frame_idx} lobby_start_btn 不可执行(无UI tap接口)")
                        summary["ui_click_blocked"] = "no_ui_method"
                        stop.set()
                    else:
                        for tap in getattr(ui_res, "taps", []) or []:
                            if tap.get("actual"):
                                _append_tap(tap)
                        if str(ui_res.status) in ("ok", "dry_run"):
                            summary["ui_clicks"] = int(summary.get("ui_clicks", 0)) + 1
                            print_fn(
                                f"[auto] frame={frame_idx} 点击 lobby_start_btn "
                                f"(合法2v2房间已连续确认) -> MATCHMAKING "
                                f"status={ui_res.status} taps={len(getattr(ui_res, 'taps', []) or [])}"
                            )
                            _record_event_json({
                                "ts": row_ts, "frame_idx": frame_idx,
                                "type": "UI_CLICK", "button": "lobby_start_btn",
                                "status": ui_res.status,
                            })
                        else:
                            print_fn(
                                f"[auto] frame={frame_idx} lobby_start_btn 被阻止: "
                                f"{ui_res.status} {getattr(ui_res, 'blocked_reason', '')}"
                            )
                            summary["ui_click_blocked"] = getattr(ui_res, "blocked_reason", "blocked")
                            stop.set()
                elif lifecycle_action == "click_settlement_skip":
                    pending = None
                    standalone_color_session = False
                    # QoL only: independent bottom 点击跳过 tap on the 4-person
                    # LOSS card page.  Never finalizes the match archive, never
                    # changes continue_click_count and never enters
                    # LEAVING_LEADERBOARD.
                    ui_res = _do_ui_tap(
                        "settlement_skip_btn", frame_idx, "auto_skip_settlement"
                    )
                    if ui_res is None:
                        print_fn(
                            f"[auto] frame={frame_idx} settlement_skip_btn 不可执行"
                        )
                        summary["settlement_skip_blocked"] = "no_ui_method"
                    else:
                        for tap in getattr(ui_res, "taps", []) or []:
                            if tap.get("actual"):
                                _append_tap(tap)
                        if str(ui_res.status) in ("ok", "dry_run"):
                            summary["ui_clicks"] = int(summary.get("ui_clicks", 0)) + 1
                            summary["settlement_skip_clicks"] = int(
                                summary.get("settlement_skip_clicks", 0)
                            ) + 1
                            print_fn(
                                f"[auto] frame={frame_idx} 点击 settlement_skip_btn "
                                f"(4人结算卡片页 点击跳过, 第"
                                f"{lc_info.get('settlement_skip_click_count', 1)}次) "
                                f"status={ui_res.status}"
                            )
                            _record_event_json({
                                "ts": row_ts, "frame_idx": frame_idx,
                                "type": "UI_CLICK", "button": "settlement_skip_btn",
                                "status": ui_res.status,
                                "settlement_skip_click_count": lc_info.get(
                                    "settlement_skip_click_count"
                                ),
                                "outcome": (result_det or {}).get("outcome"),
                            })
                        else:
                            print_fn(
                                f"[auto] frame={frame_idx} settlement_skip_btn 被阻止: "
                                f"{ui_res.status} {getattr(ui_res, 'blocked_reason', '')}"
                            )
                            summary["settlement_skip_blocked"] = getattr(
                                ui_res, "blocked_reason", "blocked"
                            )
                elif lifecycle_action == "click_leaderboard_continue":
                    pending = None
                    standalone_color_session = False
                    is_retry = bool(lc_info.get("continue_retry"))
                    # Record raw leaderboard before the first continue tap;
                    # retry taps must not duplicate archive capture/finalize.
                    if (not is_retry and archive.current is not None
                            and not archive.current.get("finalized")):
                        try:
                            if result_det_this_frame is None:
                                result_det_this_frame = validate_result_leaderboard(rgb)
                            archive.update_settlement(result_det_this_frame)
                            if result_det_this_frame.get("is_leaderboard"):
                                archive.save_frame("frame_leaderboard", rgb)
                                if not archive.current.get("frame_result_saved"):
                                    archive.save_frame("frame_result", rgb)
                        except Exception as exc:
                            logger.warning("failed to archive leaderboard frame before continue: %s", exc)
                    if (not is_retry and post_match_delay_ms
                            and post_match_result_time is not None):
                        rem = (float(post_match_delay_ms) / 1000.0) - (time_fn() - post_match_result_time)
                        if rem > 0:
                            sleep_fn(rem)
                    ui_res = _do_ui_tap("leaderboard_continue_btn", frame_idx, "auto_continue")
                    if ui_res is None:
                        print_fn(f"[auto] frame={frame_idx} leaderboard_continue_btn 不可执行")
                        summary["ui_click_blocked"] = "no_ui_method"
                        stop.set()
                    else:
                        for tap in getattr(ui_res, "taps", []) or []:
                            if tap.get("actual"):
                                _append_tap(tap)
                        if str(ui_res.status) in ("ok", "dry_run"):
                            summary["ui_clicks"] = int(summary.get("ui_clicks", 0)) + 1
                            if is_retry:
                                summary["leaderboard_continue_retries"] = int(
                                    summary.get("leaderboard_continue_retries", 0)
                                ) + 1
                            print_fn(
                                f"[auto] frame={frame_idx} 点击 leaderboard_continue_btn "
                                f"({'冷却补点重试' if is_retry else '排行榜就绪按钮连续确认'}, "
                                f"第{lc_info.get('continue_click_count', 1)}次) "
                                f"-> {lifecycle_state} status={ui_res.status}"
                            )
                            _record_event_json({
                                "ts": row_ts, "frame_idx": frame_idx,
                                "type": "UI_CLICK", "button": "leaderboard_continue_btn",
                                "status": ui_res.status,
                                "retry": is_retry,
                                "continue_click_count": lc_info.get("continue_click_count"),
                                "outcome": (result_det or {}).get("outcome"),
                            })
                            if not is_retry:
                                _finalize_current(frame_idx, row_ts)
                                if multi_match:
                                    archive.close_current_after_finalize()
                                post_match_result_time = None
                        else:
                            print_fn(
                                f"[auto] frame={frame_idx} leaderboard_continue_btn 被阻止: "
                                f"{ui_res.status} {getattr(ui_res, 'blocked_reason', '')}"
                            )
                            summary["ui_click_blocked"] = getattr(ui_res, "blocked_reason", "blocked")
                            stop.set()
                elif lifecycle_action == "post_match_result":
                    pending = None
                    standalone_color_session = False
                    if archive.current is None:
                        try:
                            archive.start_match(
                                frame_idx=frame_idx, ts=row_ts,
                                trigger="post_match_result",
                                lifecycle_state=lifecycle_state,
                            )
                        except Exception as exc:
                            logger.warning("failed to start match archive for post_match_result: %s", exc)
                    try:
                        if result_det_this_frame is None:
                            result_det_this_frame = validate_result_leaderboard(rgb)
                        archive.update_settlement(result_det_this_frame)
                        archive.save_frame("frame_result", rgb)
                        if result_det_this_frame.get("is_leaderboard"):
                            archive.save_frame("frame_leaderboard", rgb)
                        _record_event_json({
                            "ts": row_ts, "frame_idx": frame_idx,
                            "type": "OUTCOME_DETECTED",
                            "outcome": result_det_this_frame.get("outcome"),
                            "is_leaderboard": bool(result_det_this_frame.get("is_leaderboard")),
                            "settlement": result_det_this_frame.get("settlement"),
                        })
                    except Exception as exc:
                        logger.warning("failed to archive post_match_result outcome: %s", exc)
                        try:
                            archive.note_exception(exc)
                        except Exception as note_exc:
                            logger.debug("archive note_exception failed: %s", note_exc)
                    post_match_result_time = time_fn()
                    if lc_info.get("auto_exit_after_capture") or not lc_info.get("can_continue", True):
                        if post_match_delay_ms:
                            rem = float(post_match_delay_ms) / 1000.0
                            if rem > 0:
                                sleep_fn(rem)
                        rec = _finalize_current(frame_idx, row_ts)
                        max_reached = bool(lc_info.get("max_games_reached"))
                        try:
                            if lifecycle is not None:
                                lifecycle.state = MATCH_ENDED
                                lifecycle_state = MATCH_ENDED
                        except Exception as exc:
                            logger.warning("failed to set lifecycle state to MATCH_ENDED: %s", exc)
                        print_fn(
                            f"[auto] frame={frame_idx} 本局结束"
                            + ("（达到最大局数）" if max_reached else "")
                            + f" outcome={(rec or {}).get('outcome', 'UNKNOWN')}，自动退出并汇总结果"
                        )
                        summary["round_end_auto_exit"] = True
                        summary["lifecycle_end_frame"] = frame_idx
                        summary["lifecycle_end_ts"] = row_ts
                        summary["max_games_reached"] = max_reached
                        stop.set()
                        _break_stop()
                        frame_idx += 1
                        break
                elif lifecycle_action == "stop_popup":
                    pending = None
                    standalone_color_session = False
                    popup_path = out_path / f"frame_{frame_idx:06d}_popup_blocker.png"
                    try:
                        from PIL import Image as _Image
                        _Image.fromarray(rgb).save(popup_path)
                        if archive.current is not None:
                            try:
                                _Image.fromarray(rgb).save(
                                    archive.match_dir / "frame_popup_blocker.png"
                                )
                            except Exception as exc:
                                logger.warning("failed to save match popup blocker frame: %s", exc)
                    except Exception as exc:
                        logger.warning("failed to save popup blocker frame %s: %s", popup_path, exc)
                    kind_popup = lc_info.get("popup_kind") or "unknown_popup"
                    print_fn(
                        f"[auto] frame={frame_idx} 检测到弹窗({kind_popup})，"
                        f"停止自动流程并保存截图: {popup_path}"
                    )
                    _record_event_json({
                        "ts": row_ts, "frame_idx": frame_idx,
                        "type": "POPUP_BLOCKER", "popup_kind": kind_popup,
                        "image": str(popup_path),
                    })
                    summary["popup_blocker_kind"] = kind_popup
                    summary["popup_blocker_frame"] = str(popup_path)
                    if archive.current is not None and not archive.current.get("finalized"):
                        _finalize_current(frame_idx, row_ts)
                    stop.set()
                    _break_stop()
                    frame_idx += 1
                    break
                elif lifecycle_action in (
                    "unverified_button_blocked", "matchmaking_timeout",
                    "max_games_reached", "leaderboard_leave_timeout",
                ) or (lifecycle_action == "auto_exit" and lifecycle.phase6_auto):
                    pending = None
                    standalone_color_session = False
                    if lifecycle_action == "unverified_button_blocked":
                        blocked_btn = lc_info.get("unverified_button") or "button"
                        print_fn(
                            f"[auto] frame={frame_idx} 未验证按钮 {blocked_btn} 拒绝点击，"
                            f"安全停止"
                        )
                        summary["unverified_button_blocked"] = blocked_btn
                        try:
                            from PIL import Image as _Image
                            pth = out_path / f"frame_{frame_idx:06d}_unverified_button.png"
                            _Image.fromarray(rgb).save(pth)
                        except Exception as exc:
                            logger.warning("failed to save unverified-button frame: %s", exc)
                    elif lifecycle_action == "matchmaking_timeout":
                        print_fn(
                            f"[auto] frame={frame_idx} 匹配超时保护触发，停止等待并保存当前帧"
                        )
                        summary["matchmaking_timeout"] = True
                        try:
                            from PIL import Image as _Image
                            pth = out_path / f"frame_{frame_idx:06d}_matchmaking_timeout.png"
                            _Image.fromarray(rgb).save(pth)
                        except Exception as exc:
                            logger.warning("failed to save matchmaking-timeout frame: %s", exc)
                    else:
                        max_reached = bool(lc_info.get("max_games_reached")) or lifecycle_action == "max_games_reached"
                        if lifecycle_action == "leaderboard_leave_timeout":
                            summary["leaderboard_leave_timeout"] = True
                            print_fn(
                                f"[auto] frame={frame_idx} 排行榜离开超时保护触发"
                                f"(clicks={lc_info.get('continue_click_count')})，安全退出"
                            )
                        else:
                            print_fn(
                                f"[auto] frame={frame_idx} 自动对局流程结束"
                                + ("（达到最大局数）" if max_reached else "")
                                + "，自动退出并汇总结果"
                            )
                        summary["max_games_reached"] = max_reached
                    if archive.current is not None and not archive.current.get("finalized"):
                        try:
                            if result_det_this_frame is not None:
                                archive.update_settlement(result_det_this_frame)
                            archive.save_frame("frame_result", rgb)
                            if (result_det_this_frame or {}).get("is_leaderboard"):
                                archive.save_frame("frame_leaderboard", rgb)
                        except Exception as exc:
                            logger.warning("failed to archive match result frame: %s", exc)
                        _finalize_current(frame_idx, row_ts)
                    summary["round_end_auto_exit"] = True
                    summary["lifecycle_end_frame"] = frame_idx
                    summary["lifecycle_end_ts"] = row_ts
                    stop.set()
                    _break_stop()
                    frame_idx += 1
                    break
                elif lifecycle_action == "auto_exit":
                    # Phase 4 default safe auto-exit path (unchanged message).
                    print_fn("[auto] 检测到本局已结束，自动退出并生成复盘报告")
                    pending = None
                    standalone_color_session = False
                    try:
                        if result_det_this_frame is None:
                            result_det_this_frame = validate_result_leaderboard(rgb)
                        if archive.current is not None:
                            archive.update_settlement(result_det_this_frame)
                            archive.save_frame("frame_result", rgb)
                            if (result_det_this_frame or {}).get("is_leaderboard"):
                                archive.save_frame("frame_leaderboard", rgb)
                        _record_event_json({
                            "ts": row_ts, "frame_idx": frame_idx,
                            "type": "MATCH_END_DETECTED",
                            "outcome": (result_det_this_frame or {}).get("outcome", "UNKNOWN"),
                        })
                        _finalize_current(frame_idx, row_ts)
                    except Exception as exc:
                        logger.warning("failed to archive MATCH_END_DETECTED outcome: %s", exc)
                        try:
                            archive.note_exception(exc)
                        except Exception as note_exc:
                            logger.debug("archive note_exception failed: %s", note_exc)
                    summary["round_end_auto_exit"] = True
                    summary["lifecycle_end_frame"] = frame_idx
                    summary["lifecycle_end_ts"] = row_ts
                    stop.set()
                    audit_row = {
                        "ts": row_ts,
                        "frame_idx": frame_idx,
                        "scene": res.get("scene"),
                        "gate_operable": obs["gate_operable"],
                        "hand_count": obs["hand_count"],
                        "top_card_label": res.get("top_card_label"),
                        "action_kind": kind,
                        "action_line": res.get("action_line"),
                        "reason": (res.get("decision") or {}).get("reason"),
                        "stable": bool(stable),
                        "recommend": False,
                        "locked_turn": bool(debouncer.locked_turn),
                        "lifecycle_state": lifecycle_state,
                        "timings_ms": timings,
                    }
                    _jsonl_append(audit_jsonl, audit_row)
                    frame_idx += 1
                    summary["frames"] = frame_idx
                    break

            suppress_actions = bool(
                lifecycle is not None and lifecycle.state != IN_MATCH
            )

            # Independent color_select fallback takeover: a late four-colour
            # wheel frame must trigger C immediately even if the inline PC /
            # UPC poll already timed out and turn-lock/cooldown is active.
            if scene_now != "color_select":
                standalone_color_session = False
            tc_own = res.get("table_context") or {}
            own_active_seat = str(tc_own.get("active_seat") or "")
            own_turn_seq = tc_own.get("turn_seq")
            own_top = str(res.get("top_card_label") or "")
            if self_color_owned_until > 0:
                expired = time_fn() >= self_color_owned_until
                other_active = own_active_seat in ("left", "right", "top")
                turn_changed = (
                    self_color_owned_turn is not None and own_turn_seq is not None
                    and int(own_turn_seq) != int(self_color_owned_turn)
                )
                top_left = bool(
                    self_color_owned_top and own_top
                    and own_top != self_color_owned_top and turn_changed
                    and scene_now != "color_select"
                )
                if expired or other_active or top_left or (
                    turn_changed and scene_now != "color_select"
                ):
                    self_color_owned_until = 0.0
                    self_color_owned_turn = None
                    self_color_owned_top = ""
            color_owned = self_color_owned_until > 0
            force_color_takeover = bool(
                scene_now == "color_select" and kind == "C"
                and not standalone_color_session
                and not suppress_actions
                and color_owned
            )

            # A scene / hand-count / operable change ends the old turn and
            # cancels any pending retry for the previous action.
            if pending is not None and (
                debouncer.unlock_count != unlock_before or not debouncer.locked_turn
            ):
                pending = None

            # Always feed observations so a visible state change unlocks the
            # executor's strict turn lock even on N / non-recommended frames.
            executor.observe(obs)

            if (suppress_actions or tc_own.get("endgame_timeup_guard")
                    or tc_own.get("plus4_challenge_guard")):
                pending = None
            audit_row = {
                "ts": row_ts,
                "frame_idx": frame_idx,
                "scene": res.get("scene"),
                "gate_operable": obs["gate_operable"],
                "hand_count": obs["hand_count"],
                "top_card_label": res.get("top_card_label"),
                "effective_color": res.get("effective_color"),
                "effective_color_raw": res.get(
                    "effective_color_raw", res.get("effective_color")),
                "color_jitter_blocked": bool(res.get("color_jitter_blocked", False)),
                "floated_count": int(res.get("floated_count", 0) or 0),
                "plus2_stack_active": res.get("plus2_stack_active"),
                "plus2_penalty_window": res.get("plus2_penalty_window"),
                "challenge_evaluation": res.get("challenge_evaluation"),
                "action_kind": kind,
                "action_line": res.get("action_line"),
                "reason": (res.get("decision") or {}).get("reason"),
                "stable": bool(stable),
                "recommend": bool(recommend),
                "locked_turn": bool(debouncer.locked_turn),
                "active_seat": (res.get("table_context") or {}).get("active_seat"),
                "plus4_penalty_window": (
                    ((res.get("decision") or {}).get("flags") or {}).get(
                        "plus4_penalty_window"
                    )
                ),
                "endgame_timeup_guard": bool(
                    tc_own.get("endgame_timeup_guard") is True
                ),
                "plus4_challenge_guard": bool(
                    tc_own.get("plus4_challenge_guard") is True
                ),
                "lifecycle_state": lifecycle_state,
                "post_challenge_guard": (
                    executor.post_challenge_guard_state()
                    if callable(getattr(executor, "post_challenge_guard_state", None))
                    else None
                ),
                "timings_ms": timings,
            }

            is_new = False
            color_action_allowed = (kind != "C") or color_owned
            if ((recommend or force_color_takeover) and kind in ACTIONABLE_KINDS
                    and color_action_allowed and not stop.is_set()
                    and not suppress_actions
                    and not tc_own.get("endgame_timeup_guard")
                    and not tc_own.get("plus4_challenge_guard")):
                pending = {
                    "res": res, "kind": kind, "scene": scene_now,
                    "tkey": debouncer.turn_key(res),
                    "standalone_color": force_color_takeover,
                    "turn_entered_ts": time_fn(),
                }
                is_new = True
                if endgame_stall:
                    st = endgame_stall_eligibility(res)
                    if st.get("eligible"):
                        pending["stall"] = {
                            "active": True,
                            "released": False,
                            "logged": False,
                            "turn_entered_ts": float(pending["turn_entered_ts"]),
                            "countdown_s": st.get("countdown_s"),
                            "delay_s": float(st.get("delay_s", ENDGAME_STALL_MAX_DELAY_S)),
                            "hand_penalty": st.get("hand_penalty"),
                            "teammate_count": st.get("teammate_count"),
                            "next_opponent_count": st.get("next_opponent_count"),
                            "started_frame": int(frame_idx),
                        }
                        summary["endgame_stall_count"] = int(
                            summary.get("endgame_stall_count", 0) or 0
                        ) + 1
                        summary["endgame_stall_last"] = {
                            "frame_idx": int(frame_idx),
                            "countdown_s": st.get("countdown_s"),
                            "delay_s": float(st.get("delay_s", ENDGAME_STALL_MAX_DELAY_S)),
                            "hand_penalty": st.get("hand_penalty"),
                            "teammate_count": st.get("teammate_count"),
                            "next_opponent_count": st.get("next_opponent_count"),
                            "selected_card": st.get("selected_card"),
                        }

            # Phase 12 Endgame Stall: non-blocking wait inside the normal frame
            # loop.  Every frame still captures/predicts/polls stop; release
            # immediately once elapsed >= 2.6s OR current countdown <= 2.0s,
            # then execute the original pending action.
            stall_wait = False
            just_released = False
            if (pending is not None and not stop.is_set()
                    and not suppress_actions and pending.get("stall")):
                stall = pending["stall"]
                if stall.get("active") and not stall.get("released"):
                    now_stall = time_fn()
                    entered_ts = float(stall.get("turn_entered_ts", now_stall))
                    elapsed = max(0.0, now_stall - entered_ts)
                    cur_cd = _extract_countdown_s(res)
                    init_cd = stall.get("countdown_s")
                    if not stall.get("logged"):
                        cd_log = init_cd if init_cd is not None else cur_cd
                        cd_txt = f"{float(cd_log):g}" if cd_log is not None else "?"
                        delay_log = float(stall.get("delay_s", ENDGAME_STALL_MAX_DELAY_S))
                        print_fn(
                            f"[压表] 残局余{cd_txt}s 延迟{delay_log:.1f}s出牌 "
                            f"(防对手反打+4/逆转)"
                        )
                        stall["logged"] = True
                        audit_row["endgame_stall"] = {
                            "state": "started",
                            "countdown_s": init_cd,
                            "planned_delay_s": round(delay_log, 3),
                            "hand_penalty": stall.get("hand_penalty"),
                            "turn_entered_ts": entered_ts,
                        }
                    release_stall = bool(
                        elapsed >= ENDGAME_STALL_MAX_DELAY_S
                        or (
                            cur_cd is not None
                            and cur_cd <= ENDGAME_STALL_RELEASE_COUNTDOWN
                        )
                    )
                    if release_stall:
                        stall["active"] = False
                        stall["released"] = True
                        stall["released_ts"] = now_stall
                        stall["elapsed_s"] = round(elapsed, 3)
                        just_released = True
                        summary["endgame_stall_released"] = int(
                            summary.get("endgame_stall_released", 0) or 0
                        ) + 1
                        audit_row["endgame_stall"] = {
                            "state": "released",
                            "countdown_s": cur_cd if cur_cd is not None else init_cd,
                            "elapsed_s": round(elapsed, 3),
                            "hand_penalty": stall.get("hand_penalty"),
                        }
                    else:
                        stall_wait = True
                        summary["endgame_stall_skipped_frames"] = int(
                            summary.get("endgame_stall_skipped_frames", 0) or 0
                        ) + 1
                        audit_row["endgame_stall"] = {
                            "state": "waiting",
                            "countdown_s": cur_cd if cur_cd is not None else init_cd,
                            "elapsed_s": round(elapsed, 3),
                            "planned_delay_s": round(
                                float(stall.get("delay_s", ENDGAME_STALL_MAX_DELAY_S)), 3
                            ),
                            "hand_penalty": stall.get("hand_penalty"),
                        }

            if (pending is not None and not stop.is_set() and not suppress_actions
                    and not stall_wait):
                p_res = pending["res"]
                p_kind = pending["kind"]
                emit_new = bool(is_new or just_released)
                if emit_new:
                    trigger_path = out_path / f"frame_{frame_idx:06d}_rec.png"
                    save_trigger_fn(trigger_path, rgb.copy(), p_res)
                    try:
                        now_block = time_fn()
                        block_key = pending.get("tkey")

                        def _block_same_action(a: Any, b: Any) -> bool:
                            # Ignore volatile hand_count/top/hand labels during
                            # the top-card animation; a truly different action
                            # (kind/colour/card/slot) still prints immediately.
                            if not isinstance(a, tuple) or not isinstance(b, tuple):
                                return a == b
                            if len(a) < 11 or len(b) < 11:
                                return a == b
                            keep = (0, 1, 2, 6, 7, 8, 9, 10)
                            return all(a[i] == b[i] for i in keep)

                        elapsed_block = now_block - last_turn_block_time
                        same_block_action = _block_same_action(
                            block_key, last_turn_block_key
                        )
                        if same_block_action:
                            should_print_block = (
                                elapsed_block >= TURN_BLOCK_DEBOUNCE_S
                            )
                        else:
                            should_print_block = (
                                elapsed_block >= TURN_BLOCK_MIN_GAP_S
                            )
                        if should_print_block:
                            for _line in _turn_block_lines(
                                p_res, row_ts,
                                desktop_top=last_desktop_top or None,
                                desktop_eff=last_desktop_eff or None,
                            ):
                                print_fn(_line)
                            last_turn_block_key = block_key
                            last_turn_block_time = now_block
                    except Exception as exc:
                        logger.debug("turn block rendering failed: %s", exc)

                confirm_fn = _confirm_factory(p_res) if mode == "supervised" else None
                result = executor.execute(
                    p_res,
                    scene=pending["scene"],
                    observation=obs,
                    frame_idx=frame_idx,
                    confirm_fn=confirm_fn,
                )
                if (result.status == "timeout"
                        and str(result.blocked_reason).startswith("popup_timeout:")):
                    # Persist the final captured poll frame next to trigger
                    # screenshots so every real popup timeout has image proof.
                    frame = None
                    take = getattr(executor, "take_timeout_frame", None)
                    if callable(take):
                        frame = take()
                    if frame is not None:
                        try:
                            from PIL import Image as _Image
                            timeout_path = out_path / f"frame_{frame_idx:06d}_timeout.png"
                            _Image.fromarray(frame).save(timeout_path)
                            audit_row["timeout_frame"] = str(timeout_path)
                        except Exception as exc:
                            logger.warning("failed to save popup timeout frame: %s", exc)
                            audit_row["timeout_frame_error"] = str(exc)
                transient = (
                    result.status == "blocked"
                    and result.blocked_reason in TRANSIENT_REASONS
                )

                if transient:
                    # Waiting on cooldown / visible state change / retry clock:
                    # stay quiet (no duplicate recommendation spam) and retry
                    # on subsequent frames; the executor performs at most one
                    # stuck retry after 2s and then suspends.
                    audit_row["execution"] = {
                        "status": result.status,
                        "blocked_reason": result.blocked_reason,
                        "taps": len(result.taps),
                        "retry": result.retry,
                    }
                else:
                    if result.retry:
                        save_trigger_fn(
                            out_path / f"frame_{frame_idx:06d}_rec.png", rgb.copy(), p_res
                        )
                    summary["recommendations"] += 1
                    planned_text = executor.format_plan_text(executor.plan_action(
                        p_res, scene=pending["scene"], observation=obs,
                    )) if result.planned_steps else ""
                    if result.status == "dry_run":
                        summary["dry_run_plans"] += 1
                        print_fn(
                            f"[dry-run] frame={frame_idx} {_format_recommendation(p_res)} "
                            f"| 计划: {planned_text or '(无)'}"
                        )
                    elif result.status == "ok":
                        if result.retry:
                            print_fn(
                                f"[{mode}] frame={frame_idx} 安全重试 {_format_recommendation(p_res)} "
                                f"| taps={len(result.taps)}"
                            )
                        else:
                            # Canonical action/plan/reason is printed by the
                            # [执行] line below; keep only a terse auto status.
                            print_fn(f"[{mode}] frame={frame_idx} taps={len(result.taps)}")
                        summary["executed"] += 1
                        summary["actual_taps"] += len(result.taps)
                    elif result.status == "declined":
                        summary["declined"] += 1
                        print_fn(f"[supervised] frame={frame_idx} 已跳过 {_format_recommendation(p_res)}")
                    elif result.status == "timeout":
                        summary["timeouts"] += 1
                        print_fn(f"[{mode}] frame={frame_idx} 弹窗等待超时: {result.blocked_reason}")
                    else:
                        summary["blocked"] += 1
                        print_fn(
                            f"[{mode}] frame={frame_idx} 阻止 {_format_recommendation(p_res)} "
                            f"status={result.status} reason={result.blocked_reason}"
                        )

                    for tap in result.taps:
                        if tap.get("actual"):
                            _append_tap(tap)
                    if emit_new or result.retry:
                        try:
                            archive.note_action(
                                p_kind, executed=(result.status == "ok"),
                                recommended=bool(emit_new),
                            )
                        except Exception as exc:
                            logger.debug("archive note_action failed: %s", exc)
                    try:
                        archive.note_execution(
                            result.status, result.blocked_reason, retry=bool(result.retry)
                        )
                        if getattr(result, "error", ""):
                            archive.note_exception(str(result.error))
                    except Exception as exc:
                        logger.debug("archive note_execution failed: %s", exc)
                    try:
                        print_fn(
                            f"[{hms_now}] [执行] 动作:{_format_recommendation(p_res)} | "
                            f"像素计划:{planned_text or '(无)'} | "
                            f"理由:{_decision_reason(p_res)}"
                        )
                    except Exception as exc:
                        logger.debug("failed to print execution summary line: %s", exc)

                    if result.status == "dry_run":
                        _emit_decision_summary(
                            print_fn, p_res, mode="dry-run", frame_idx=frame_idx,
                            text=f"计划 {_format_recommendation(p_res)}",
                        )
                    elif result.status == "ok":
                        _emit_decision_summary(
                            print_fn, p_res, mode=mode, frame_idx=frame_idx,
                            text=f"{'安全重试 ' if result.retry else '执行 '}"
                                 f"{_format_recommendation(p_res)}",
                        )
                    elif result.status == "declined":
                        _emit_decision_summary(
                            print_fn, p_res, mode="supervised", frame_idx=frame_idx,
                            text=f"已跳过 {_format_recommendation(p_res)}",
                        )
                    elif result.status == "timeout":
                        _emit_decision_summary(
                            print_fn, p_res, mode=mode, frame_idx=frame_idx,
                            text=f"弹窗等待超时: {result.blocked_reason}",
                        )
                    else:
                        _emit_decision_summary(
                            print_fn, p_res, mode=mode, frame_idx=frame_idx,
                            text=f"阻止 {_format_recommendation(p_res)} "
                                 f"status={result.status} reason={result.blocked_reason}",
                        )
                    if pending is not None and p_kind == "C" and p_res.get("scene") == "color_select":
                        standalone_color_session = True
                    if p_kind == "C" and (
                            result.status in ("ok", "dry_run", "timeout") or bool(result.taps)):
                        # One colour click consumes the ownership window.
                        self_color_owned_until = 0.0
                        self_color_owned_turn = None
                        self_color_owned_top = ""
                    if p_kind in ("P", "UP", "PC", "UPC", "DRAW_PLAY") and (
                            result.status in ("ok", "timeout") or bool(result.taps)):
                        debouncer.note_play_completed(p_res)
                    wild_draw_play = (p_kind == "DRAW_PLAY" and _is_wild_play_res(p_res))
                    if (p_kind in ("PC", "UPC") or wild_draw_play) and (
                            result.status in ("ok", "timeout", "dry_run")
                            or bool(result.taps)):
                        p_tc = p_res.get("table_context") or {}
                        self_color_owned_until = time_fn() + SELF_COLOR_OWNERSHIP_TTL_S
                        self_color_owned_turn = p_tc.get("turn_seq")
                        p_sel = str((p_res.get("decision") or {}).get("selected_card") or "")
                        p_top = str(p_res.get("top_card_label") or "")
                        if wild_draw_play:
                            self_color_owned_top = p_sel if ("万能" in p_sel or "wild" in p_sel.lower()) else "万能"
                        else:
                            self_color_owned_top = p_top
                    if (p_kind in ("PC", "UPC") and result.status == "timeout") or (
                            wild_draw_play and (
                                result.status == "timeout" or len(result.taps) < 2)):
                        arm_fn = getattr(predictor, "arm_color_select_expectation", None)
                        if callable(arm_fn):
                            arm_fn(frames=12)
                    ev = _recommendation_event(
                        p_res, frame_idx=frame_idx, timings=timings, mode=mode,
                        execution=result.as_dict(), planned_text=planned_text,
                    )
                    _jsonl_append(shadow_jsonl, ev)
                    _write_decision_trace(
                        p_res, result, planned_text, row_ts, frame_idx, timings
                    )
                    audit_row["execution"] = {
                        "status": result.status,
                        "blocked_reason": result.blocked_reason,
                        "taps": len(result.taps),
                        "retry": result.retry,
                    }

                    # Terminal / non-retryable outcomes end this pending action.
                    if result.status in ("dry_run", "declined", "timeout", "fused",
                                         "stopped", "suspended", "blocked"):
                        pending = None
                    if result.status == "fused":
                        stop.set()
                        summary["fused"] = True
                    if result.status == "stopped" and stop.is_set():
                        summary["stopped"] = True
            _jsonl_append(audit_jsonl, audit_row)
            frame_idx += 1
            summary["frames"] = frame_idx
            if interval_s > 0 and (max_frames <= 0 or frame_idx < max_frames) and not stop.is_set():
                sleep_fn(interval_s)
    except KeyboardInterrupt:
        stop.set()
        summary["stopped"] = True
        print_fn(f"[{mode}] interrupted (SIGINT) — stopped immediately, no residual taps")
    except Exception as exc:
        stop.set()
        summary["stopped"] = True
        summary["exception"] = str(exc)
        try:
            archive.note_exception(exc)
        except Exception as note_exc:
            logger.debug("archive note_exception failed: %s", note_exc)
        print_fn(f"[{mode}] exception: {exc} — stopped safely")
    finally:
        summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        # Fallback finalize only if a real match lifecycle reached its end.
        try:
            if (archive.current is not None
                    and not archive.current.get("finalized")
                    and lifecycle is not None
                    and (lifecycle.match_end_frame is not None
                         or lifecycle.games_completed > 0)):
                archive.finalize_match(
                    end_frame_idx=lifecycle.match_end_frame,
                    end_ts=lifecycle.match_end_ts or summary["finished"],
                    lifecycle_summary=lifecycle.summary(),
                )
        except Exception as exc:
            logger.warning("fallback match finalize failed: %s", exc)
        try:
            summary["matches"] = [dict(r) for r in archive.records]
            summary["results_summary"] = summarize_results(archive.records)
            summary["history_path"] = str(archive.history_path)
            if archive.records:
                summary["results_table"] = summary["results_summary"]["results_table"]
        except Exception as exc:
            logger.warning("failed to collect match summary: %s", exc)
        if lifecycle is not None:
            summary["lifecycle"] = lifecycle.summary()
            summary["lifecycle_state"] = lifecycle.state
        summary["executor"] = {
            "fused": bool(getattr(executor, "_fused", False)),
            "suspended": bool(getattr(executor, "_suspended", False)),
            "retry_count": int(getattr(executor, "_retry_count", 0)),
        }
        if archive.records:
            try:
                rs = summary.get("results_summary") or summarize_results(archive.records)
                print_fn(
                    f"[汇总] 局数={rs['games']} 胜={rs['wins']} 负={rs['losses']} "
                    f"平={rs['draws']} 未知={rs['unknown']} 胜率={rs['win_rate']}"
                )
                for row in rs.get("results_table") or []:
                    print_fn(
                        f"[战绩] {row.get('match_id')} outcome={row.get('outcome')} "
                        f"turns={row.get('total_turns')} dur={row.get('duration_s')}s "
                        f"actions={row.get('own_action_distribution')}"
                    )
            except Exception as exc:
                logger.warning("failed to print match results summary: %s", exc)
        if write_replay:
            try:
                from tools.replay_shadow_log import generate_replay_report
                rep = generate_replay_report(
                    out_path,
                    out_dir=out_path / "replay",
                    title=f"UNO agent {mode} replay — {out_path.name}",
                )
                summary["replay_contact_sheet"] = rep["contact_sheet"]
            except Exception as exc:  # replay failure must not lose audit logs
                logger.warning("replay report generation failed: %s", exc)
                summary["replay_error"] = str(exc)
        (out_path / "agent_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return summary


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=MODES, default="dry-run",
                    help="dry-run (default, zero tap) | supervised | auto")
    ap.add_argument("--serial", default=DEFAULT_SERIAL,
                    help="ADB serial (default: WAYDROID_ADB_SERIAL / ANDROID_SERIAL env)")
    ap.add_argument("--capture-mode", choices=["raw", "png"], default="raw")
    ap.add_argument("--top-crop-mode", choices=["yolo", "seg", "fixed"], default="yolo")
    ap.add_argument("--device", default=None)
    ap.add_argument("--config", default=None, help="button config JSON path")
    ap.add_argument("--out-dir", default=None, help="default: runs/agent_<mode>_<YYYYmmdd_HHMMSS>")
    ap.add_argument("--interval-ms", type=int, default=50)
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--no-replay", action="store_true")
    ap.add_argument("--exit-on-round-end", dest="exit_on_round_end",
                    action="store_true", default=None,
                    help="本局结束后自动退出并生成复盘（auto/supervised 默认开启）")
    ap.add_argument("--continuous", action="store_true",
                    help="结束后不退出，零点击等待并继续下一局（覆盖 --exit-on-round-end）")
    ap.add_argument("--auto-start", action="store_true",
                    help="Phase 6 受控自动开局: 连续3帧合法2v2房间确认+verified开始按钮后点击开始（默认关闭）")
    ap.add_argument("--auto-continue", action="store_true",
                    help="Phase 6 受控自动继续: 排行榜连续3帧确认+verified继续按钮后点击返回房间（默认关闭）")
    ap.add_argument("--auto-queue", action="store_true",
                    help="Phase 6 受控自动排队: 等价于 --auto-start + --auto-continue + --continuous")
    ap.add_argument("--max-games", type=int, default=None,
                    help="受控自动流程最多进行的局数（达到后安全退出并汇总）")
    ap.add_argument("--post-match-delay-ms", type=int, default=0,
                    help="结算页确认后点击继续/退出前的延迟毫秒数")
    ap.add_argument("--history-path", default=None,
                    help="覆盖全局 match_history.jsonl 路径（测试用）")
    ap.add_argument("--matchmaking-timeout-s", type=float, default=60.0,
                    help="MATCHMAKING 静默等待超时秒数（默认60）")
    ap.add_argument("--matchmaking-timeout-frames", type=int, default=0,
                    help="MATCHMAKING 最大等待帧数（0=仅按秒超时）")
    ap.add_argument("--lobby-confirm-frames", type=int, default=3)
    ap.add_argument("--leaderboard-confirm-frames", type=int, default=3)
    ap.add_argument("--no-endgame-stall", dest="endgame_stall",
                    action="store_false", default=True,
                    help="关闭残局压表拖时间策略（默认开启：倒计时2<s<=8且我方安全优势时最多延迟2.6s出牌）")
    ap.add_argument("--no-signal-handlers", action="store_true", help=argparse.SUPPRESS)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        serial = resolve_serial(args.serial)
    except CaptureError as exc:
        print(f"[agent] {exc}")
        return 2
    if not is_device_online(serial):
        print(f"[agent] device offline: {serial}")
        return 2

    from tools.shadow_mode_waydroid import build_predictor
    predictor = build_predictor(args.top_crop_mode, args.device, enable_table_context=True)
    cfg = build_executor_config(
        args.mode, serial=serial, config_path=args.config,
    )
    def _capture() -> np.ndarray:
        return capture_rgb(serial, args.capture_mode)
    executor = WaydroidExecutor(
        cfg,
        capture_fn=_capture,
    )
    out_dir = Path(args.out_dir) if args.out_dir else (
        ROOT / "runs" / f"agent_{args.mode}_{time.strftime('%Y%m%d_%H%M%S')}"
    )
    stop_event = threading.Event()

    if not args.no_signal_handlers:
        def _on_signal(signum: int, _frame: Any) -> None:
            stop_event.set()
            raise KeyboardInterrupt
        try:
            signal.signal(signal.SIGINT, _on_signal)
            signal.signal(signal.SIGTERM, _on_signal)
        except (ValueError, OSError) as exc:
            logger.warning("failed to install signal handlers: %s", exc)

    auto_queue = bool(args.auto_queue)
    auto_start = bool(args.auto_start or auto_queue)
    auto_continue = bool(args.auto_continue or auto_queue)
    continuous = bool(args.continuous or auto_queue)
    if continuous:
        exit_on_round_end = False
    elif args.exit_on_round_end is not None:
        exit_on_round_end = True
    else:
        exit_on_round_end = args.mode in ("auto", "supervised")
    life_txt = (
        "auto_queue" if auto_queue else
        ",".join(x for x in (
            "auto_start" if auto_start else "",
            "auto_continue" if auto_continue else "",
            "continuous" if continuous else "",
            "exit_on_round_end" if exit_on_round_end else "",
        ) if x) or "off"
    )
    print(
        f"[agent] mode={args.mode} serial={serial} capture={args.capture_mode} "
        f"top_crop={args.top_crop_mode} out={out_dir} taps={'OFF (dry-run)' if args.mode == 'dry-run' else 'ON'} "
        f"lifecycle={life_txt} max_games={args.max_games} "
        f"post_match_delay_ms={args.post_match_delay_ms}"
    )
    summary = run_agent(
        predictor=predictor,
        capture_fn=_capture,
        executor=executor,
        mode=args.mode,
        out_dir=out_dir,
        max_frames=args.max_frames,
        interval_s=args.interval_ms / 1000.0,
        stop_event=stop_event,
        write_replay=not args.no_replay,
        exit_on_round_end=exit_on_round_end,
        continuous=continuous,
        auto_start=auto_start,
        auto_continue=auto_continue,
        auto_queue=auto_queue,
        max_games=args.max_games,
        post_match_delay_ms=args.post_match_delay_ms,
        history_path=args.history_path,
        matchmaking_timeout_s=args.matchmaking_timeout_s,
        matchmaking_timeout_frames=args.matchmaking_timeout_frames,
        lobby_confirm_frames=args.lobby_confirm_frames,
        leaderboard_confirm_frames=args.leaderboard_confirm_frames,
        endgame_stall=bool(args.endgame_stall),
    )
    print(
        f"[agent] done frames={summary['frames']} recs={summary['recommendations']} "
        f"taps={summary['actual_taps']} out={out_dir} "
        f"replay={summary.get('replay_contact_sheet', '-')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
