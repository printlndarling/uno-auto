#!/usr/bin/env python3
"""Post-game visual replay report for Shadow Mode logs (read-only).

Reads ``<log_dir>/shadow_events.jsonl`` + saved annotated frames and writes:
  * ``summary_turns.png``  contact sheet of every actionable recommendation turn
    and key popup frame (original saved frame + recognition overlays + red
    recommended-click dot + concise caption);
  * ``summary_stats.json`` / ``summary_stats.txt``  brief stats: turns, latency
    P50/P95, jitter-blocked counts, popup counts.
No device interaction and no modification of frozen GT/history inputs.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from tools.eval_track_a_v1 import _get_font, make_contact_sheet

MODAL_SCENES = {"challenge_prompt", "color_select", "draw_result"}
ACTIONABLE_KINDS = {"P", "UP", "PC", "UPC", "C", "D", "DRAW_PLAY", "DRAW_KEEP", "CHALLENGE_DECLINE", "CHALLENGE_CALL"}


def load_events(log_dir: Path) -> list[dict]:
    jsonl = log_dir / "shadow_events.jsonl"
    if not jsonl.exists():
        alt = Path(log_dir)
        if alt.is_file():
            jsonl = alt
            log_dir = alt.parent
        else:
            raise FileNotFoundError(f"shadow_events.jsonl not found in {log_dir}")
    rows = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows.sort(key=lambda r: int(r.get("frame_idx", 0)))
    return rows


def _image_for_event(log_dir: Path, ev: dict) -> Path | None:
    idx = int(ev.get("frame_idx", -1))
    suffix = "rec" if ev.get("recommend") or ev.get("event") == "recommendation" else "chg"
    for cand in (
        log_dir / f"frame_{idx:06d}_{suffix}.png",
        log_dir / f"frame_{idx:06d}_{'chg' if suffix == 'rec' else 'rec'}.png",
    ):
        if cand.exists():
            return cand
    matches = sorted(log_dir.glob(f"frame_{idx:06d}_*.png"))
    return matches[0] if matches else None


def _clamp_reason(text: Any, limit: int = 90) -> str:
    s = str(text or "")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def select_sheet_events(events: list[dict]) -> list[tuple[dict, str]]:
    """Return (event, cell_kind) for actionable recommendations + key popups."""
    selected: list[tuple[dict, str]] = []
    seen_reco_turns: set[tuple] = set()
    popup_blocks: set[tuple] = set()
    last_popup_scene: str | None = None
    last_popup_frame = -999
    for ev in events:
        scene = str(ev.get("scene") or "")
        kind = str(ev.get("action_kind") or "N")
        recommend = bool(ev.get("recommend") or ev.get("event") == "recommendation")
        actionable = (
            (recommend and kind in ACTIONABLE_KINDS and scene not in ("animation", "other", "round_end"))
            or (
                # keep legacy wrong-D state_change snapshots (e.g. settled +2 D)
                scene == "normal" and kind == "D"
                and str(ev.get("top_card_label") or "").endswith("+2")
            )
        )
        if actionable:
            turn_key = (
                scene,
                str(ev.get("top_card_label") or ""),
                tuple(ev.get("hand_cards") or []),
                kind,
                str(ev.get("target_card") or ""),
            )
            if turn_key in seen_reco_turns:
                continue
            seen_reco_turns.add(turn_key)
            selected.append((ev, "turn"))
        if scene in MODAL_SCENES:
            idx = int(ev.get("frame_idx", 0))
            if scene != last_popup_scene or idx - last_popup_frame > 5:
                block_key = (scene, idx)
                if block_key not in popup_blocks:
                    popup_blocks.add(block_key)
                    selected.append((ev, "popup"))
            last_popup_scene = scene
            last_popup_frame = idx
        elif scene not in ("animation", "other"):
            last_popup_scene = None
    # frame order, popups after adjacent turn if same frame
    selected.sort(key=lambda t: (int(t[0].get("frame_idx", 0)), 0 if t[1] == "turn" else 1))
    return selected


def _heuristic_legacy_flicker(events: list[dict]) -> int:
    """Count short-window A->B->A effective-colour flips in legacy logs."""
    flips = 0
    for i in range(2, len(events)):
        a, b, c = events[i - 2], events[i - 1], events[i]
        if a.get("scene") in ("animation", "round_end"):
            continue
        if not (a.get("scene") == b.get("scene") == c.get("scene")):
            continue
        if not (a.get("gate_operable") == b.get("gate_operable") == c.get("gate_operable")):
            continue
        gap1 = int(b.get("frame_idx", 0)) - int(a.get("frame_idx", 0))
        gap2 = int(c.get("frame_idx", 0)) - int(b.get("frame_idx", 0))
        if (
            gap1 <= 4 and gap2 <= 4
            and a.get("effective_color") == c.get("effective_color")
            and b.get("effective_color") != a.get("effective_color")
        ):
            flips += 1
    return flips


def compute_stats(events: list[dict], cells: list[tuple[dict, str]]) -> dict:
    total_totals = [
        float((ev.get("timings_ms") or {}).get("total_ms", 0.0))
        for ev in events if ev.get("timings_ms")
    ]
    comps = []
    for ev in events:
        tm = ev.get("timings_ms") or {}
        if not tm:
            continue
        if "compute_ms" in tm:
            comps.append(float(tm["compute_ms"]))
        else:
            comps.append(float(tm.get("gate_ms", 0.0)) + float(tm.get("vision_ms", 0.0)) + float(tm.get("engine_ms", 0.0)))
    def pct(xs: list[float], q: float) -> float:
        return round(float(np.percentile(xs, q)), 2) if xs else 0.0
    color_blocked = sum(1 for ev in events if ev.get("color_jitter_blocked"))
    hand_blocked = sum(1 for ev in events if ev.get("hand_jitter_blocked"))
    has_explicit = any("color_jitter_blocked" in ev or "hand_jitter_blocked" in ev for ev in events)
    legacy_flips = 0 if has_explicit else _heuristic_legacy_flicker(events)
    turns = [ev for ev, k in cells if k == "turn"]
    popups = [ev for ev, k in cells if k == "popup"]
    return {
        "log_events": len(events),
        "total_turns": len(turns),
        "recommendation_events": sum(1 for ev in events if ev.get("recommend") or ev.get("event") == "recommendation"),
        "popup_frames": len(popups),
        "contact_sheet_cells": len(cells),
        "actionable_turns_with_coords": sum(1 for ev in turns if ev.get("x_crop") is not None),
        "latency_total_p50_ms": pct(total_totals, 50),
        "latency_total_p95_ms": pct(total_totals, 95),
        "latency_compute_p50_ms": pct(comps, 50),
        "latency_compute_p95_ms": pct(comps, 95),
        "jitter_blocked_count": int(color_blocked + hand_blocked) if has_explicit else int(legacy_flips),
        "color_jitter_blocked": int(color_blocked),
        "hand_jitter_blocked": int(hand_blocked),
        "legacy_color_flicker_estimate": int(legacy_flips),
        "modal_occluded_events": sum(1 for ev in events if ev.get("modal_occluded")),
        "ghost_filtered_events": sum(1 for ev in events if ev.get("ghost_filtered")),
        "wrong_D_candidates": sum(
            1 for ev in events
            if str(ev.get("action_kind")) == "D" and str(ev.get("top_card_label") or "").endswith("+2")
        ),
    }


def _caption_for(ev: dict, cell_kind: str) -> list[tuple[str, int, tuple[int, int, int]]]:
    scene = str(ev.get("scene") or "?")
    top = str(ev.get("top_card_label") or "unknown")
    eff = str(ev.get("effective_color") or "?")
    cards = " ".join(ev.get("hand_cards") or []) or "-"
    tm = ev.get("timings_ms") or {}
    kind = str(ev.get("action_kind") or "N")
    target = str(ev.get("target_card") or "-")
    line1 = f"#{int(ev.get('frame_idx', 0))} {scene} top={top} eff={eff} hand={int(ev.get('hand_count', 0))}"
    if cell_kind == "popup":
        line2 = f"POPUP {scene} policy/action={ev.get('recommended_action')} target={target}"
    else:
        line2 = f"REC {kind} {ev.get('recommended_action')} target={target} ({ev.get('x_norm')},{ev.get('y_norm')})"
    flags = []
    if ev.get("modal_occluded"):
        flags.append("modal_occluded")
    if ev.get("ghost_filtered"):
        flags.append("ghost_filtered")
    if ev.get("color_jitter_blocked"):
        flags.append("color_jitter_blocked")
    if ev.get("hand_jitter_blocked"):
        flags.append("hand_jitter_blocked")
    if ev.get("plus2_stack_active") is False:
        flags.append("plus2_resolved")
    elif ev.get("plus2_stack_active") is True:
        flags.append("plus2_stack")
    line3 = f"cards: {cards}"
    line4 = f"{float(tm.get('total_ms', 0.0)):.0f}ms" + (f" | {' '.join(flags)}" if flags else "")
    out = [
        (line1, 13, (0, 0, 0)),
        (line2, 13, (190, 0, 0) if cell_kind == "turn" else (150, 80, 0)),
    ]
    strat = ev.get("strategy_reason") or ""
    if strat:
        out.append((f"理由: {str(strat)[:58]}", 12, (0, 105, 45)))
    # Phase 6 replay transparency: teammate concrete cards + Top2 candidates
    # (kept compatible with the existing summary_turns.png layout).
    tc = ev.get("table_context") or {}
    tm_cards = list(
        tc.get("teammate_cards") or tc.get("teammate_concrete_cards") or []
    )
    if tm_cards:
        shown = " ".join(str(x) for x in tm_cards[:8])
        if len(tm_cards) > 8:
            shown += f" (+{len(tm_cards) - 8},共{len(tm_cards)}张)"
        out.append((f"队友具体: {shown}", 11, (90, 40, 120)))
    else:
        out.append(("队友具体: -", 11, (120, 120, 120)))
    cands = ev.get("candidate_scores") or []
    if not cands:
        dec_flags = (ev.get("decision") or {}).get("flags") or {}
        cands = dec_flags.get("candidate_scores") or []
    if not cands:
        cands = ev.get("draw_result_candidate_scores") or []
    if not cands:
        cands = ev.get("color_candidate_scores") or []
    if cands:
        def _name(r: dict) -> str:
            if r.get("option"):
                return f"{r.get('option')}:{r.get('card') or ''}"
            if r.get("color") and not r.get("card"):
                return f"色{r.get('color')}"
            return str(r.get("card") or r.get("label") or "?")
        ordered = sorted(cands, key=lambda r: -float(r.get("total") or 0))[:2]
        top_txt = " | ".join(
            f"{'*' if r.get('selected') else ''}{_name(r)}={r.get('total')}"
            for r in ordered if isinstance(r, dict)
        )
        if top_txt:
            out.append((f"候选Top2: {top_txt[:70]}", 11, (150, 70, 0)))
    out.extend([
        (line3, 12, (40, 60, 110)),
        (line4, 12, (70, 70, 70)),
    ])
    return out


def generate_replay_report(
    log_dir: str | Path,
    *,
    out_dir: str | Path | None = None,
    title: str | None = None,
    cols: int = 4,
    cell_w: int = 430,
) -> dict:
    log_dir = Path(log_dir)
    events = load_events(log_dir)
    out_dir = Path(out_dir) if out_dir else log_dir / "replay"
    out_dir.mkdir(parents=True, exist_ok=True)
    cells = select_sheet_events(events)
    cards: list[dict] = []
    for ev, cell_kind in cells:
        img_path = _image_for_event(log_dir, ev)
        if img_path is None:
            continue
        try:
            rel_path = str(img_path.resolve().relative_to(ROOT.resolve()))
        except Exception:
            rel_path = str(img_path.resolve())
        overlays: list[dict] = []
        if ev.get("x_crop") is not None and ev.get("y_crop") is not None:
            overlays.append({
                "point": [ev["x_crop"], ev["y_crop"]],
                "color": (230, 20, 20),
            })
        cards.append({
            "image_path": rel_path,
            "overlays": overlays,
            "caption": _caption_for(ev, cell_kind),
        })
    sheet_title = title or f"Shadow replay — {log_dir.name} — actionable turns + key popups (n={len(cards)})"
    if not cards:
        sheet_title = title or f"Shadow replay — {log_dir.name} — no actionable turns/popups"
    sheet_path = out_dir / "summary_turns.png"
    make_contact_sheet(cards, sheet_path, sheet_title, cols=cols, cell_w=cell_w)
    stats = compute_stats(events, cells)
    stats["log_dir"] = str(log_dir)
    stats["contact_sheet"] = str(sheet_path)
    stats["cards_in_sheet"] = len(cards)
    (out_dir / "summary_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        f"Shadow replay stats — {log_dir.name}",
        f"total_turns={stats['total_turns']}  popup_frames={stats['popup_frames']}  cells={stats['cards_in_sheet']}",
        f"latency_total_p50/p95={stats['latency_total_p50_ms']:.1f}/{stats['latency_total_p95_ms']:.1f} ms  "
        f"compute_p50/p95={stats['latency_compute_p50_ms']:.1f}/{stats['latency_compute_p95_ms']:.1f} ms",
        f"jitter_blocked_count={stats['jitter_blocked_count']} "
        f"(color={stats['color_jitter_blocked']}, hand={stats['hand_jitter_blocked']}, "
        f"legacy_flicker_est={stats['legacy_color_flicker_estimate']})",
        f"modal_occluded_events={stats['modal_occluded_events']}  ghost_filtered_events={stats['ghost_filtered_events']}  "
        f"wrong_D_candidates={stats['wrong_D_candidates']}",
        f"contact_sheet={sheet_path}",
        f"stats_json={out_dir / 'summary_stats.json'}",
    ]
    txt_path = out_dir / "summary_stats.txt"
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    stats["stats_txt"] = str(txt_path)
    return {"contact_sheet": str(sheet_path), "stats": stats, "out_dir": str(out_dir)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log_dir", help="runs/shadow_* directory or shadow_events.jsonl path")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--cell-w", type=int, default=430)
    args = ap.parse_args(argv)
    log_path = Path(args.log_dir)
    if log_path.is_file():
        log_dir = log_path.parent
    else:
        log_dir = log_path
    rep = generate_replay_report(
        log_dir,
        out_dir=args.out_dir,
        cols=args.cols,
        cell_w=args.cell_w,
    )
    st = rep["stats"]
    print(f"[replay] contact sheet -> {rep['contact_sheet']}")
    print(f"[replay] total_turns={st['total_turns']} popup_frames={st['popup_frames']} "
          f"latency_total_p50/p95={st['latency_total_p50_ms']:.1f}/{st['latency_total_p95_ms']:.1f}ms "
          f"jitter_blocked={st['jitter_blocked_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
