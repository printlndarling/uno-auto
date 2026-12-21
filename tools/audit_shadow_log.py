#!/usr/bin/env python3
"""Offline read-only audit / replay of a Shadow Mode event log.

Reads ``shadow_events.jsonl`` + saved diagnostic frames and compares:
  * old logged effective colours / decisions vs. the fixed Track A v3.1 gate,
    +2 settled-state tracker, deterministic engine and turn-lock debouncer;
  * blue/green flicker in blue-card phases (raw new gate on saved frames);
  * wrong D on settled +2 turns (engine replay + debounced recommendations);
  * locked_turn behaviour (locks only on operable/modal stable frames,
    immediate unlock on operable=False / scene switch / hand-count change).

This tool never talks to the device and never modifies the audited run dir.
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

from tools.shadow_mode_waydroid import StabilityDebouncer  # noqa: E402
from uno_engine.engine import decide  # noqa: E402
from uno_engine.state import GameState  # noqa: E402
from vision_gate.gate import analyze_path  # noqa: E402
from vision_gate.plus2 import is_draw2_label  # noqa: E402
from vision_gate.plus2 import Plus2StateTracker  # noqa: E402


def _find_frame(log_dir: Path, frame_idx: int) -> Path | None:
    for suffix in ("rec", "chg"):
        p = log_dir / f"frame_{frame_idx:06d}_{suffix}.png"
        if p.exists():
            return p
    return None


def _synthetic_hand(labels: list[str]) -> list[dict]:
    return [
        {"card": label, "box": (100 + 150 * i, 780, 120, 160)}
        for i, label in enumerate(labels)
    ]


def audit_log(log_dir: str | Path) -> dict[str, Any]:
    log_dir = Path(log_dir)
    events = [json.loads(line) for line in (log_dir / "shadow_events.jsonl").open(encoding="utf-8") if line.strip()]
    tracker = Plus2StateTracker(other_turn_min_frames=2)
    debouncer = StabilityDebouncer(needed=2)

    rows: list[dict[str, Any]] = []
    new_recommendations: list[dict[str, Any]] = []
    lock_timeline: list[dict[str, Any]] = []
    for ev in events:
        fi = int(ev["frame_idx"])
        img = _find_frame(log_dir, fi)
        if img is None:
            continue
        gate = analyze_path(img)
        new_scene = gate["scene"]
        new_op = bool(gate["gate_operable"])
        new_eff = gate["effective_color"]
        badge = bool(gate["flags"].get("plus2_effect_badge", False))
        top = str(ev.get("top_card_label") or "unknown")
        hand_cards = list(ev.get("hand_cards") or [])
        new_plus2 = None
        if is_draw2_label(top):
            new_plus2 = tracker.update(
                top,
                scene=new_scene,
                gate_operable=new_op,
                badge_visible=badge,
            )
        state = GameState(
            ui_state=new_scene,
            top_card=top,
            active_color=new_eff,
            hand_cards=_synthetic_hand(hand_cards),
            hand_cards_complete=True,
            turn_owner="self" if new_op else "unknown",
            plus2_stack_active=new_plus2,
        )
        dec = decide(state)
        if new_scene == "challenge_prompt":
            # Mirror CHALLENGE_POLICY="DO_NOT_CHALLENGE": click left 接受加牌.
            dec_kind, dec_line, dec_target, dec_reason = "P", "P 374 719", "接受加牌", "challenge_prompt_auto_decline"
        else:
            dec_kind, dec_line, dec_target, dec_reason = dec.kind, dec.line, dec.selected_card, dec.reason
        res = {
            "scene": new_scene,
            "gate": {"gate_operable": new_op},
            "effective_color": new_eff,
            "hand_count": len(hand_cards),
            "hand_cards": hand_cards,
            "top_card_label": top,
            "decision": {
                "flags": {
                    "plus2_stack_active": new_plus2,
                    "modal_occluded": new_scene in ("challenge_prompt", "color_select", "draw_result"),
                }
            },
            "action_line": dec_line,
            "action_kind": dec_kind,
            "selected_card": dec_target,
        }
        stable, recommend = debouncer.update(res)
        locked_after = debouncer.locked_turn
        row = {
            "frame_idx": fi,
            "old_event": ev.get("event"),
            "old_scene": ev.get("scene"),
            "old_operable": bool(ev.get("gate_operable")),
            "old_effective_color": ev.get("effective_color"),
            "old_action_kind": ev.get("action_kind"),
            "old_action_line": ev.get("recommended_action"),
            "old_top": top,
            "old_hand": hand_cards,
            "new_scene": new_scene,
            "new_operable": new_op,
            "new_effective_color": new_eff,
            "new_badge": badge,
            "new_plus2_stack_active": new_plus2,
            "new_engine_kind": dec_kind,
            "new_engine_line": dec_line,
            "new_engine_target": dec_target,
            "new_engine_reason": dec_reason,
            "new_stable": bool(stable),
            "new_recommend": bool(recommend),
            "new_locked_turn": bool(locked_after),
            "new_streak": debouncer.streak,
            "new_unlock_count": debouncer.unlock_count,
            "new_lock_count": debouncer.lock_count,
        }
        rows.append(row)
        lock_timeline.append({
            "frame_idx": fi,
            "scene": new_scene,
            "operable": new_op,
            "locked": bool(locked_after),
            "unlock_count": debouncer.unlock_count,
        })
        if recommend:
            new_recommendations.append(row)

    # Adjacent effective-colour B<->G transitions on normal-scene events.
    def _bg_transitions(key: str) -> list[dict[str, Any]]:
        out = []
        prev = None
        for r in rows:
            c = str(r.get(key) or "")
            if r.get("old_scene" if key.startswith("old_") else "new_scene") != "normal":
                prev = None
                continue
            if c not in ("B", "G"):
                prev = None
                continue
            if prev is not None and prev[1] != c:
                out.append({"from_frame": prev[0], "to_frame": r["frame_idx"],
                            "from_color": prev[1], "to_color": c})
            prev = (r["frame_idx"], c)
        return out

    old_bg = _bg_transitions("old_effective_color")
    new_bg = _bg_transitions("new_effective_color")

    # Count classic A->B->A flicker triples in adjacent normal-scene events.
    def _reversals(key: str) -> list[int]:
        seq = [
            (r["frame_idx"], str(r.get(key) or ""))
            for r in rows
            if r.get("old_scene" if key.startswith("old_") else "new_scene") == "normal"
            and str(r.get(key) or "") in ("B", "G")
        ]
        out = []
        i = 0
        while i + 2 < len(seq):
            if seq[i][1] == seq[i + 2][1] and seq[i][1] != seq[i + 1][1]:
                out.append(seq[i + 2][0])
                i += 2
            else:
                i += 1
        return out

    # Blue-card phase: all saved normal frames in the blue-card sequence
    # 108..131 where the fixed raw gate sees blue; check old vs new labels.
    blue_phase_rows = [
        r for r in rows
        if 108 <= r["frame_idx"] <= 131 and r["new_scene"] == "normal"
    ]
    blue_old_bad = [
        r["frame_idx"] for r in blue_phase_rows
        if r["old_scene"] == "normal" and r["old_effective_color"] != "B"
    ]
    blue_new_bad = [
        r["frame_idx"] for r in blue_phase_rows
        if r["new_effective_color"] != "B"
    ]

    old_wrong_d_all = [
        r for r in rows
        if r["old_action_kind"] == "D" and is_draw2_label(str(r["old_top"]))
    ]
    old_wrong_d_recommendations = [
        r for r in old_wrong_d_all if r["old_event"] == "recommendation"
    ]
    new_wrong_d_recommendations = [
        r for r in new_recommendations
        if r["new_engine_kind"] == "D" and is_draw2_label(str(r["old_top"]))
    ]
    settled_plus2_targets = {
        str(r["frame_idx"]): {
            "top": r["old_top"],
            "hand": r["old_hand"],
            "old_action": r["old_action_line"],
            "new_engine": r["new_engine_line"],
            "new_target": r["new_engine_target"],
            "new_plus2_stack_active": r["new_plus2_stack_active"],
            "new_recommend": r["new_recommend"],
        }
        for r in rows
        if r["frame_idx"] in (166, 183, 184, 347, 348)
    }

    # Lock behaviour summary: first lock / unlock frames.
    first_lock = next((t for t in lock_timeline if t["locked"]), None)
    ever_locked_on_non_actionable = any(
        t["locked"] and t["scene"] in ("animation", "other", "round_end", "unknown", "partial")
        for t in lock_timeline
    )

    stats = {
        "log_events": len(events),
        "audited_frames": len(rows),
        "old_bg_transitions_normal": len(old_bg),
        "old_bg_reversals_normal": _reversals("old_effective_color"),
        "new_bg_transitions_normal": len(new_bg),
        "new_bg_reversals_normal": _reversals("new_effective_color"),
        "old_blue_phase_non_blue_frames": blue_old_bad,
        "new_blue_phase_non_blue_frames": blue_new_bad,
        "old_wrong_d_candidates_all": [
            {"frame_idx": r["frame_idx"], "event": r["old_event"], "top": r["old_top"],
             "action": r["old_action_line"]}
            for r in old_wrong_d_all
        ],
        "old_wrong_d_recommendations": [r["frame_idx"] for r in old_wrong_d_recommendations],
        "new_wrong_d_recommendations": [r["frame_idx"] for r in new_wrong_d_recommendations],
        "new_recommendation_frames": [
            {"frame_idx": r["frame_idx"], "scene": r["new_scene"],
             "action": r["new_engine_line"], "target": r["new_engine_target"]}
            for r in new_recommendations
        ],
        "settled_plus2_targets": settled_plus2_targets,
        "new_lock_count": debouncer.lock_count,
        "new_unlock_count": debouncer.unlock_count,
        "new_first_lock": first_lock,
        "new_locked_on_non_actionable": ever_locked_on_non_actionable,
        "new_modal_scene_rows": sum(
            1 for r in rows if r["new_scene"] in ("challenge_prompt", "color_select", "draw_result")
        ),
    }
    return {"log_dir": str(log_dir), "stats": stats, "rows": rows, "lock_timeline": lock_timeline}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log_dir")
    ap.add_argument("--out", default=None, help="optional JSON output path")
    args = ap.parse_args(argv)
    res = audit_log(args.log_dir)
    st = res["stats"]
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({"stats": st}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(st, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
