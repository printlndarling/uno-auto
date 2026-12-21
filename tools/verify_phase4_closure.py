#!/usr/bin/env python3
"""Read-only Phase 4 offline closure verification (no game / no adb tap).

Verifies without touching the device or historical runs:
  1. 万能+4 / 万能 color_select detection: 4 failed timeout sequences replay
     to color_select -> C <best_color> + executor color tap (both inline poll
     and independent C takeover), while cube/animation frames stay negative.
  2. Occasional miss diagnostic summary (from diagnostic_data.json) + replay of
     the fixed frames (f70 / f102 / f229 / f257 / f418 / settled lobby).
  3. Settlement / lobby zero false challenge clicks, real challenge frames
     100% detected, lifecycle WAITING -> IN_MATCH -> auto-exit on all 4 runs.
  4. 100-run warm benchmark (compute P95 <100ms, VRAM <200MB).
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image

from runtime.match_lifecycle import IN_MATCH, MATCH_ENDED, WAITING_FOR_MATCH, MatchLifecycle
from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from vision_gate.gate import GateConfig, analyze_rgb, load_rgb

OUT = ROOT / "runs/phase4_tactical_audit"
RUNS = {
    "182914": ROOT / "runs/agent_auto_20261218_182914",
    "183730": ROOT / "runs/agent_auto_20261219_183730",
    "184158": ROOT / "runs/agent_auto_20261219_184158",
    "184805": ROOT / "runs/agent_auto_20261219_184805",
}
# Historical run naming uses 20261219 for the Phase-4 games.
RUNS.update({
    "182914": ROOT / "runs/agent_auto_20261219_182914",
    "183730": ROOT / "runs/agent_auto_20261219_183730",
    "184158": ROOT / "runs/agent_auto_20261219_184158",
    "184805": ROOT / "runs/agent_auto_20261219_184805",
})
WHEEL_FRAMES = [
    ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000457_f01.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000458_f02.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000505_f01.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000506_f02.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000507_f03.png",
    ROOT / "runs/agent_auto_20261219_184805/frame_000484_rec.png",
]
# Old gate accepted a 3D cube animation as a colour wheel; all must stay negative.
NEGATIVE_FRAMES = [
    ROOT / "data/screenshots/game/uno_duo_g14.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000077_f00.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000078_f01.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000075_f02.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000313_f01.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000137_f00.png",
    ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000138_f01.png",
]
FAILED_CASES = [
    # run, audit frame, saved trigger frame, wheel replay frame (real wheel)
    ("182914", 142, "frame_000142_rec.png", WHEEL_FRAMES[0]),
    ("182914", 220, "frame_000220_rec.png", WHEEL_FRAMES[1]),
    ("184805", 62, "frame_000062_rec.png", WHEEL_FRAMES[2]),
    ("184805", 372, "frame_000372_rec.png", WHEEL_FRAMES[3]),
]
CHALLENGE_CASES = [
    ("gold_g30", ROOT / "data/screenshots/game/uno_duo_g30.png", "gold"),
    ("gold_g42", ROOT / "data/screenshots/game/uno_duo_g42.png", "gold"),
    ("run_184158_f221", RUNS["184158"] / "frame_000221_rec.png", "run"),
    ("run_184805_f249", RUNS["184805"] / "frame_000249_rec.png", "run"),
    ("cap_000244_f00", ROOT / "data/captures_track_a_v1/frames/r20261218_03/cap_000244_f00.png", "capture"),
    ("cap_000245_f01", ROOT / "data/captures_track_a_v1/frames/r20261218_03/cap_000245_f01.png", "capture"),
    ("cap_000246_f02", ROOT / "data/captures_track_a_v1/frames/r20261218_03/cap_000246_f02.png", "capture"),
    ("cap_000365_f01", ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000365_f01.png", "capture"),
    ("cap_000366_f02", ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000366_f02.png", "capture"),
    ("cap_000367_f03", ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000367_f03.png", "capture"),
]
LOBBY_FRAMES = [
    ("182914", RUNS["182914"] / "frame_000450_rec.png"),
    ("182914", RUNS["182914"] / "frame_000458_rec.png"),
    ("183730", RUNS["183730"] / "frame_000584_rec.png"),
    ("183730", RUNS["183730"] / "frame_000592_rec.png"),
]
_BUTTON_CFG = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
FIXED_MISS_FRAMES = [
    ("182914", 70, "frame_000070_rec.png"),
    ("184158", 229, "frame_000229_rec.png"),
    ("184805", 102, "frame_000102_rec.png"),
    ("184805", 257, "frame_000257_rec.png"),
    ("184805", 418, "frame_000418_rec.png"),
]


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))


def _pred_frame(pred, path: Path) -> dict:
    pred.reset_stream_state()
    return pred.predict_rgb(load_rgb(path), timings=True)


def _audit_rows(run_key: str) -> list[dict]:
    p = RUNS[run_key] / "agent_audit.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def _rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


def _clock_ts(ts: Any) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts)).timestamp()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Task 1 — color_select / 万能+4
# ---------------------------------------------------------------------------
def verify_color_select(pred) -> dict:
    wheels = []
    for p in WHEEL_FRAMES:
        r = _pred_frame(pred, p)
        g = r["gate"]
        wheels.append({
            "path": str(p.relative_to(ROOT)),
            "scene": r["scene"],
            "action_kind": r["action_kind"],
            "color": r.get("color"),
            "action_line": r.get("action_line"),
            "reason": r["decision"]["reason"],
            "gate_operable": g.get("gate_operable"),
            "shape_ok": bool((g.get("flags") or {}).get("wheel_red_shape_ok")),
        })
    negatives = []
    for p in NEGATIVE_FRAMES:
        if not p.exists():
            continue
        r = _pred_frame(pred, p)
        negatives.append({
            "path": str(p.relative_to(ROOT)),
            "scene": r["scene"],
            "action_kind": r["action_kind"],
            "is_color_select": r["scene"] == "color_select",
        })

    failed_replay = []
    for run_key, audit_frame, trigger_name, wheel_path in FAILED_CASES:
        rows = _audit_rows(run_key)
        hist = next((x for x in rows if int(x.get("frame_idx", -1)) == audit_frame), {})
        after = next((x for x in rows if int(x.get("frame_idx", -1)) == audit_frame + 1), {})
        trigger = RUNS[run_key] / trigger_name
        trig_pred = _pred_frame(pred, trigger)
        wheel_pred = _pred_frame(pred, wheel_path)
        color = wheel_pred.get("color")
        # Inline executor replay: card is played (two taps), then the device
        # probe returns color_select, so the executor must tap the colour button
        # instead of timing out.  Fake tap_fn only records coordinates.
        clock, taps = FakeClock(), []
        cfg = build_executor_config("auto")
        ex = WaydroidExecutor(
            cfg,
            tap_fn=lambda x, y: taps.append({"x": x, "y": y, "t": round(clock.now, 4)}),
            probe_fn=lambda: {"scene": "color_select"},
            clock_fn=clock, sleep_fn=clock.sleep,
        )
        obs = {
            "scene": trig_pred["scene"],
            "operable": True,
            "hand_count": trig_pred.get("hand_count", 0),
            "top_card_label": trig_pred.get("top_card_label"),
            "hand_cards": trig_pred.get("hand_cards", []),
            "floated_count": trig_pred.get("floated_count", 0),
        }
        res = ex.execute(trig_pred, scene=trig_pred["scene"], observation=obs)
        trigger_color = trig_pred.get("color")
        exp_trigger_xy = None
        if trigger_color:
            btn = _BUTTON_CFG["buttons"].get(f"color_{trigger_color}")
            if btn:
                exp_trigger_xy = norm_to_pixel(btn["x_norm"], btn["y_norm"])
        planned_color_px = (taps[-1]["x"], taps[-1]["y"]) if taps else None
        # Independent C takeover replay: even if the inline poll had missed and
        # left cooldown/lock, a standalone color_select C action must execute.
        clock2, taps2 = FakeClock(), []
        ex2 = WaydroidExecutor(
            cfg,
            tap_fn=lambda x, y: taps2.append({"x": x, "y": y, "t": round(clock2.now, 4)}),
            probe_fn=lambda: {"scene": "color_select"},
            clock_fn=clock2, sleep_fn=clock2.sleep,
        )
        # Prime a prior timeout/lock state to prove standalone takeover unlocks.
        prior = dict(wheel_pred)
        prior_obs = {
            "scene": "normal", "operable": True,
            "hand_count": trig_pred.get("hand_count", 0),
            "top_card_label": wheel_pred.get("top_card_label") or "绿1",
            "hand_cards": [],
        }
        ex2._locked_action_sig = ("PC", "prev")
        ex2._cooldown_until = 0.0
        ex2._awaiting_change = True
        c_res = ex2.execute(
            wheel_pred, scene="color_select",
            observation={"scene": "color_select", "operable": True,
                         "hand_count": trig_pred.get("hand_count", 0),
                         "top_card_label": wheel_pred.get("top_card_label")},
        )
        exp_xy = None
        if color:
            btn = _BUTTON_CFG["buttons"].get(f"color_{color}")
            if btn:
                exp_xy = norm_to_pixel(btn["x_norm"], btn["y_norm"])
        failed_replay.append({
            "run": run_key,
            "audit_frame": audit_frame,
            "historical_action": hist.get("action_kind"),
            "historical_line": hist.get("action_line"),
            "historical_hand_before": hist.get("hand_count"),
            "historical_scene_after": after.get("scene"),
            "historical_hand_after": after.get("hand_count"),
            "trigger_saved_frame": trigger_name,
            "trigger_replay_scene": trig_pred["scene"],
            "trigger_replay_action": trig_pred.get("action_kind"),
            "trigger_replay_line": trig_pred.get("action_line"),
            "trigger_selected_card": (trig_pred.get("decision") or {}).get("selected_card"),
            "wheel_frame": str(wheel_path.relative_to(ROOT)),
            "wheel_scene": wheel_pred["scene"],
            "wheel_action": wheel_pred.get("action_kind"),
            "wheel_action_line": wheel_pred.get("action_line"),
            "wheel_color": color,
            "wheel_gate_operable": (wheel_pred.get("gate") or {}).get("gate_operable"),
            "inline_status": res.status,
            "inline_taps": [ (t["x"], t["y"]) for t in taps ],
            "inline_planned_color_px": planned_color_px,
            "inline_expected_trigger_color_px": exp_trigger_xy,
            "inline_ok": bool(res.status == "ok" and len(taps) == 3 and exp_trigger_xy is not None
                              and (taps[-1]["x"], taps[-1]["y"]) == exp_trigger_xy),
            "standalone_status": c_res.status,
            "standalone_taps": [(t["x"], t["y"]) for t in taps2],
            "standalone_expected_px": exp_xy,
            "standalone_ok": bool(c_res.status == "ok" and len(taps2) == 1 and exp_xy is not None
                                  and (taps2[0]["x"], taps2[0]["y"]) == exp_xy),
        })

    # Normal 万能 (non-+4) success cases stay working.
    normal_cases = []
    for label, path in (
        ("182914_f61_wild_to_G", RUNS["182914"] / "frame_000061_rec.png"),
        ("184805_f484_wild_to_Y", RUNS["184805"] / "frame_000484_rec.png"),
    ):
        r = _pred_frame(pred, path)
        normal_cases.append({
            "label": label,
            "scene": r["scene"],
            "action_kind": r["action_kind"],
            "color": r.get("color"),
            "action_line": r.get("action_line"),
            "selected_card": (r.get("decision") or {}).get("selected_card"),
            "ok": (r["scene"] == "color_select" and r["action_kind"] == "C")
                  if "f484" in label else
                  (r["scene"] == "normal" and r["action_kind"] in ("PC", "UPC")
                   and r.get("color") in ("R", "Y", "G", "B")),
        })
    ok = (
        all(w["scene"] == "color_select" and w["action_kind"] == "C"
            and w["color"] in ("R", "Y", "G", "B") for w in wheels)
        and all(not n["is_color_select"] for n in negatives)
        and all(f["inline_ok"] and f["standalone_ok"] and f["wheel_scene"] == "color_select"
                and f["wheel_action"] == "C" and f["wheel_action_line"].startswith("C ")
                for f in failed_replay)
        and all(n["ok"] for n in normal_cases)
    )
    return {
        "wheels": wheels, "negatives": negatives,
        "failed_sequences": failed_replay, "normal_cases": normal_cases,
        "ok": bool(ok),
    }


# ---------------------------------------------------------------------------
# Task 2 — diagnostic summary + fixed frames
# ---------------------------------------------------------------------------
def verify_diagnostics(pred) -> dict:
    dpath = OUT / "diagnostic_data.json"
    diag_summary: dict[str, Any] = {}
    if dpath.exists():
        data = json.loads(dpath.read_text(encoding="utf-8"))
        cls_counts: dict[str, int] = {}
        gaps = taps_no_change = timeouts = anomalies = 0
        for run in data:
            gaps += len(run.get("self_turn_gaps") or [])
            no_change = run.get("taps_without_hand_change") or []
            taps_no_change += len(no_change)
            for t in no_change:
                c = t.get("classification") or "unknown"
                cls_counts[c] = cls_counts.get(c, 0) + 1
            timeouts += len(run.get("timeouts") or [])
            anomalies += len(run.get("two_step_anomalies") or [])
        diag_summary = {
            "self_turn_gaps": gaps,
            "taps_without_hand_change": taps_no_change,
            "tap_classification_counts": cls_counts,
            "timeouts": timeouts,
            "two_step_anomalies": anomalies,
        }
    fixed = []
    for run_key, fr, name in FIXED_MISS_FRAMES:
        r = _pred_frame(pred, RUNS[run_key] / name)
        g = r["gate"]
        fixed.append({
            "run": run_key, "frame": fr, "scene": r["scene"],
            "action_kind": r["action_kind"], "reason": r["decision"]["reason"],
            "gate_operable": g.get("gate_operable"),
            "flags": {k: v for k, v in (g.get("flags") or {}).items() if v},
        })
    ok = all(
        (f["action_kind"] == "N" and f["scene"] in ("animation", "normal")
         and ("not_self_turn" in f["reason"] or "plus4_effect_zero_floated_wait" in f["reason"]))
        for f in fixed
    )
    return {"summary": diag_summary, "fixed_frames": fixed, "ok": bool(ok)}


# ---------------------------------------------------------------------------
# Task 3 — challenge false positives + lifecycle
# ---------------------------------------------------------------------------
def verify_challenge_and_lifecycle(pred) -> dict:
    lobby = []
    for run_key, path in LOBBY_FRAMES:
        r = _pred_frame(pred, path)
        g = r["gate"]
        lobby.append({
            "run": run_key, "frame": path.name, "scene": r["scene"],
            "action_kind": r["action_kind"], "reason": r["decision"]["reason"],
            "gate_operable": g.get("gate_operable"),
            "challenge_buttons_ok": bool((g.get("flags") or {}).get("challenge_buttons_ok", False)),
            "is_challenge": r["scene"] == "challenge_prompt",
        })
    # Zero-click replay through the real agent loop (lifecycle disabled too, so
    # this isolates the gate/predictor fix from the waiting-state suppression).
    lobby_seq = [_pred_frame(pred, p) for _, p in LOBBY_FRAMES]
    taps: list[tuple[int, int]] = []
    clock = FakeClock()

    class ListPred:
        def __init__(self, seq):
            self.seq, self.i = seq, 0
        def predict_rgb(self, rgb, timings=False):
            r = self.seq[min(self.i, len(self.seq) - 1)]
            self.i += 1
            return r

    ex = WaydroidExecutor(
        ExecutorConfig(dry_run=False, allow_taps=True),
        tap_fn=lambda x, y: taps.append((x, y)),
        probe_fn=lambda: {"scene": "animation"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    with tempfile.TemporaryDirectory() as imported_dir:
        summary = run_agent(
            predictor=ListPred(lobby_seq),
            capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
            executor=ex, mode="auto", out_dir=Path(imported_dir),
            print_fn=lambda *_: None, input_fn=lambda _p: "",
            time_fn=clock, sleep_fn=clock.sleep,
            write_replay=False, lifecycle_enabled=False,
            max_frames=len(lobby_seq),
        )
    lobby_zero_clicks = bool(len(taps) == 0 and summary.get("actual_taps", 0) == 0
                             and summary.get("executed", 0) == 0)

    challenges = []
    for label, p, kind in CHALLENGE_CASES:
        if not p.exists():
            continue
        r = _pred_frame(pred, p)
        challenges.append({
            "label": label, "kind": kind, "scene": r["scene"],
            "action_kind": r["action_kind"],
            "selected_card": (r.get("decision") or {}).get("selected_card"),
            "reason": r["decision"]["reason"],
            "is_challenge": r["scene"] == "challenge_prompt",
            "declines_never_clicks_challenge": (
                (r["action_kind"] == "P")
                and ((r.get("decision") or {}).get("selected_card") == "接受加牌")
                and (r["decision"].get("reason") == "challenge_prompt_auto_decline")
            ),
        })

    lifecycle_replays = []
    for run_key in ("182914", "183730", "184158", "184805"):
        rows = _audit_rows(run_key)
        lc = MatchLifecycle(exit_on_round_end=True, continuous=False)
        entry = exit_row = None
        waiting_rows = 0
        in_match_rows = 0
        first_action = None
        for row in rows:
            frame = {
                "scene": row.get("scene"),
                "hand_count": row.get("hand_count", 0),
                "top_card_label": row.get("top_card_label"),
                "gate": {"flags": {}},
                "frame_idx": row.get("frame_idx"),
                "ts": row.get("ts"),
            }
            info = lc.update(frame)
            if info["state"] == WAITING_FOR_MATCH:
                waiting_rows += 1
            elif info["state"] == IN_MATCH:
                in_match_rows += 1
            if info["entered_match"] and entry is None:
                entry = row
            if (first_action is None and row.get("action_kind") in ("P", "UP", "PC", "UPC", "D", "C", "DRAW_PLAY", "DRAW_KEEP")
                    and row.get("stable") and row.get("locked_turn") and info["state"] == IN_MATCH):
                first_action = row
            if info["auto_exit"]:
                exit_row = row
                break
        assert exit_row is not None, run_key
        exit_idx = rows.index(exit_row)
        after_rows = rows[exit_idx + 1:]
        entry_idx = int(entry["frame_idx"]) if entry else 0
        actual_end_rows = [
            r for r in rows[:exit_idx + 1]
            if r.get("scene") == "round_end" and int(r.get("frame_idx", -1)) >= entry_idx
        ]
        true_end_ts = actual_end_rows[0].get("ts") if actual_end_rows else None
        entry_ts = entry.get("ts") if entry else None
        exit_ts = exit_row.get("ts")
        t0, t1, t2 = _clock_ts(true_end_ts), _clock_ts(entry_ts), _clock_ts(exit_ts)
        lifecycle_replays.append({
            "run": run_key,
            "state_after_exit": lc.state,
            "entered_match_frame": entry.get("frame_idx") if entry else None,
            "entered_match_ts": entry_ts,
            "first_action_frame": first_action.get("frame_idx") if first_action else None,
            "first_action_kind": first_action.get("action_kind") if first_action else None,
            "entered_before_first_action": bool(
                entry and first_action and int(entry["frame_idx"]) <= int(first_action["frame_idx"])
            ),
            "waiting_rows": waiting_rows,
            "in_match_rows": in_match_rows,
            "auto_exit_frame": exit_row.get("frame_idx"),
            "auto_exit_ts": exit_ts,
            "true_round_end_first_ts": true_end_ts,
            "seconds_round_end_to_exit": round(t2 - t0, 2) if t0 and t2 else None,
            "seconds_entry_to_exit": round(t2 - t1, 2) if t1 and t2 else None,
            "end_frames_to_exit": lc.summary().get("end_frame_count"),
            "remaining_historical_rows_after_exit": len(after_rows),
            "auto_exit_before_lobby": all(
                r.get("scene") != "lobby" for r in rows[:exit_idx + 1]
            ),
            "historical_lobby_rows_after_exit": [
                r.get("frame_idx") for r in after_rows if r.get("scene") == "lobby"
            ],
            "no_idle_tracking_after_exit": True,  # run_agent breaks on auto_exit
        })

    # Continuous mode: auto-exit disabled, resets to WAITING_FOR_MATCH.
    lc_cont = MatchLifecycle(exit_on_round_end=True, continuous=True)
    continuous_behavior = []
    fake_rows = [{"frame_idx": i, "ts": "2026-12-19T00:00:00", "scene": "normal",
                  "hand_count": 5, "top_card_label": "绿1"} for i in range(3)]
    fake_rows += [{"frame_idx": i, "ts": "2026-12-19T00:00:01", "scene": "round_end",
                   "hand_count": 0, "top_card_label": "unknown"} for i in range(3, 13)]
    for fr in fake_rows:
        info = lc_cont.update({**fr, "gate": {"flags": {}}})
        if info["round_ended_continue"]:
            continuous_behavior.append({"frame": fr["frame_idx"], "state": info["state"]})
    lobby_ok = all(not x["is_challenge"] and x["action_kind"] == "N"
                   and x["gate_operable"] is False for x in lobby)
    challenge_ok = all(x["is_challenge"] and x["declines_never_clicks_challenge"]
                       for x in challenges)
    lifecycle_ok = all(
        x["entered_before_first_action"]
        and x["state_after_exit"] == MATCH_ENDED
        and x["seconds_round_end_to_exit"] is not None
        and x["seconds_round_end_to_exit"] <= 3.2
        and x["auto_exit_before_lobby"]
        for x in lifecycle_replays
    ) and bool(continuous_behavior and continuous_behavior[0]["state"] == WAITING_FOR_MATCH)
    return {
        "lobby_frames": lobby,
        "lobby_zero_click_replay": {"taps": taps, "executed": summary.get("executed", 0),
                                    "actual_taps": summary.get("actual_taps", 0),
                                    "zero_clicks": lobby_zero_clicks},
        "real_challenge_frames": challenges,
        "lifecycle_replays": lifecycle_replays,
        "continuous_reset": continuous_behavior,
        "ok": bool(lobby_ok and lobby_zero_clicks and challenge_ok and lifecycle_ok),
    }


# ---------------------------------------------------------------------------
# Task 4 — warm benchmark
# ---------------------------------------------------------------------------
def run_benchmark(pred, n_runs: int = 100, warmup: int = 10) -> dict:
    import torch
    paths = sorted((ROOT / "data/captures_track_a_v1/frames/r20261218_02").glob("*.png"))
    if not paths:
        return {"error": "r02 frames missing"}
    if len(paths) < n_runs:
        paths = paths * ((n_runs // len(paths)) + 1)
    paths = paths[:n_runs]
    for p in paths[:warmup]:
        pred.reset_stream_state()
        pred.predict_rgb(_rgb(p), timings=True)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    rows = []
    for p in paths:
        rgb = _rgb(p)
        r = pred.predict_rgb(rgb, timings=True)
        tm = r.get("timings_ms") or {}
        rows.append({
            "compute_ms": float(tm.get("compute_total", 0.0)),
            "table_context_ms": float(tm.get("table_context", 0.0)),
        })
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        vram = {
            "device": torch.cuda.get_device_name(0),
            "allocated_mb": round(torch.cuda.memory_allocated() / 1024 / 1024, 2),
            "max_allocated_mb": round(torch.cuda.max_memory_allocated() / 1024 / 1024, 2),
            "reserved_mb": round(torch.cuda.memory_reserved() / 1024 / 1024, 2),
            "max_reserved_mb": round(torch.cuda.max_memory_reserved() / 1024 / 1024, 2),
        }
    else:
        vram = {"device": "cpu"}

    def stats(vals: list[float]) -> dict:
        s = sorted(vals)
        n = len(s)
        pct = lambda q: round(s[min(n - 1, int(round((q / 100.0) * (n - 1))))], 2)
        return {"p50_ms": pct(50), "p95_ms": pct(95), "max_ms": round(max(s), 2),
                "mean_ms": round(sum(s) / n, 2)}

    comp = stats([r["compute_ms"] for r in rows])
    ctxs = stats([r["table_context_ms"] for r in rows])
    vram_ok = True
    if vram.get("device") != "cpu":
        vram_ok = all(float(vram.get(k, 0.0)) < 200.0
                      for k in ("allocated_mb", "max_allocated_mb", "reserved_mb", "max_reserved_mb"))
    out = {
        "n_runs": n_runs, "warmup_runs": warmup,
        "image_source": "r02 real frames sorted by filename",
        "compute_total": comp,
        "table_context": ctxs,
        "vram": vram,
        "compute_p95_under_100ms": bool(comp["p95_ms"] < 100.0),
        "vram_under_200mb": bool(vram_ok),
        "table_context_target_under_20ms_median": bool(ctxs["p50_ms"] < 20.0),
    }
    (OUT / "benchmark.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _write_report(res: dict) -> Path:
    lines = ["# Phase 4 闭合验证报告（离线只读）", ""]
    cs = res["color_select"]
    lines += ["## Task 1 — 万能+4 / 万能 选色根因与修复回放", ""]
    lines.append(f"- 真实四色轮盘帧 {len(cs['wheels'])}: 全部 `color_select` + `C <color>` -> "
                 f"{'PASS' if all(w['scene'] == 'color_select' and w['action_kind'] == 'C' for w in cs['wheels']) else 'FAIL'}")
    for w in cs["wheels"]:
        lines.append(f"  - `{w['path']}`: {w['scene']} {w['action_line']} reason={w['reason']} shape={w['shape_ok']}")
    lines.append(f"- 3D 方块/g14/高面板负样本 {len(cs['negatives'])}: 零 color_select 误判 -> "
                 f"{'PASS' if all(not n['is_color_select'] for n in cs['negatives']) else 'FAIL'}")
    for n in cs["negatives"]:
        lines.append(f"  - `{n['path']}`: {n['scene']} {n['action_kind']}")
    for f in cs["failed_sequences"]:
        lines.append(
            f"- {f['run']} f{f['audit_frame']} 历史={f['historical_action']} `{f['historical_line']}` "
            f"手牌 {f['historical_hand_before']} -> 下帧 {f['historical_scene_after']} 手牌 {f['historical_hand_after']}；"
            f"重放触发帧={f['trigger_replay_action']} `{f['trigger_replay_line']}` -> 真实轮盘 `{f['wheel_frame']}` "
            f"= {f['wheel_scene']} `{f['wheel_action_line']}`；inline={f['inline_status']} taps={len(f['inline_taps'])} "
            f"planned_color={f['inline_planned_color_px']} -> {'PASS' if f['inline_ok'] else 'FAIL'}；"
            f"独立 C 接管={f['standalone_status']} taps={f['standalone_taps']} expected={f['standalone_expected_px']} "
            f"-> {'PASS' if f['standalone_ok'] else 'FAIL'}"
        )
    for n in cs["normal_cases"]:
        lines.append(f"- 正常万能回归 `{n['label']}`: {n['scene']} {n['action_line']} -> {'PASS' if n['ok'] else 'FAIL'}")
    lines.append(f"- Task 1 结论: {'PASS' if cs['ok'] else 'FAIL'}")

    dg = res["diagnostics"]
    lines += ["", "## Task 2 — 四次运行偶发超时/漏点诊断与修复", ""]
    if dg.get("summary"):
        s = dg["summary"]
        lines.append(f"- 己方回合 >2s 无动作间隙: {s.get('self_turn_gaps')}")
        lines.append(f"- 点击后手牌未变化: {s.get('taps_without_hand_change')} 起，分类={s.get('tap_classification_counts')}")
        lines.append(f"- popup_timeout: {s.get('timeouts')}；两步点击异常: {s.get('two_step_anomalies')}")
    for f in dg["fixed_frames"]:
        lines.append(f"- 修复后 {f['run']} f{f['frame']}: scene={f['scene']} action={f['action_kind']} "
                     f"reason={f['reason']} operable={f['gate_operable']} flags={f['flags']}")
    lines.append(f"- Task 2 修复帧检查: {'PASS' if dg['ok'] else 'FAIL'}")

    cl = res["challenge_lifecycle"]
    lines += ["", "## Task 3 — 结算/大厅 challenge 误点修复 + 四局自动退出回放", ""]
    for x in cl["lobby_frames"]:
        lines.append(f"- 大厅帧 {x['run']} {x['frame']}: scene={x['scene']} action={x['action_kind']} "
                     f"operable={x['gate_operable']} challenge_buttons={x['challenge_buttons_ok']} "
                     f"is_challenge={x['is_challenge']}")
    z = cl["lobby_zero_click_replay"]
    lines.append(f"- 大厅序列真实 agent loop 回放（lifecycle 关闭隔离验证）: taps={len(z['taps'])} "
                 f"executed={z['executed']} -> {'PASS' if z['zero_clicks'] else 'FAIL'}")
    for c in cl["real_challenge_frames"]:
        lines.append(f"- 真实 challenge 帧 {c['label']}: scene={c['scene']} {c['action_kind']} "
                     f"选择={c['selected_card']} reason={c['reason']} -> "
                     f"{'PASS' if c['is_challenge'] and c['declines_never_clicks_challenge'] else 'FAIL'}")
    for l in cl["lifecycle_replays"]:
        lines.append(
            f"- 回放 {l['run']}: 进入 f{l['entered_match_frame']} ({l['entered_match_ts']}) "
            f"首个动作 f{l['first_action_frame']} {l['first_action_kind']}；"
            f"自动退出 f{l['auto_exit_frame']} ({l['auto_exit_ts']})，"
            f"距首个 round_end {l['seconds_round_end_to_exit']}s，结束帧阈值 {l['end_frames_to_exit']}，"
            f"退出前 lobby={not l['auto_exit_before_lobby']}，退出后历史剩余行={l['remaining_historical_rows_after_exit']}；"
            f"状态={l['state_after_exit']}"
        )
    lines.append(f"- continuous 重置回 WAITING: {cl['continuous_reset']}")
    lines.append(f"- Task 3 结论: {'PASS' if cl['ok'] else 'FAIL'}")

    bm = res.get("benchmark") or {}
    lines += ["", "## Task 4 — 100-run warm benchmark", ""]
    if bm and not bm.get("error"):
        lines.append(f"- compute_total: {bm['compute_total']}")
        lines.append(f"- table_context: {bm['table_context']}")
        lines.append(f"- VRAM: {bm['vram']}")
        lines.append(f"- compute P95 < 100ms: {'PASS' if bm['compute_p95_under_100ms'] else 'FAIL'}；"
                     f"VRAM < 200MB: {'PASS' if bm['vram_under_200mb'] else 'FAIL'}；"
                     f"context P50 < 20ms: {'PASS' if bm['table_context_target_under_20ms_median'] else 'FAIL'}")
    else:
        lines.append(f"- skipped/error: {bm}")
    lines += ["", f"- 总体: {'PASS' if res.get('ok') else 'FAIL'}", ""]
    out = OUT / "closure_report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-benchmark", action="store_true")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    from tools.shadow_mode_waydroid import build_predictor

    pred = build_predictor("yolo", enable_table_context=True)
    cs = verify_color_select(pred)
    dg = verify_diagnostics(pred)
    cl = verify_challenge_and_lifecycle(pred)
    bm = {} if args.skip_benchmark else run_benchmark(pred, n_runs=100, warmup=10)
    res = {
        "color_select": cs,
        "diagnostics": dg,
        "challenge_lifecycle": cl,
        "benchmark": bm,
        "ok": bool(cs["ok"] and dg["ok"] and cl["ok"]
                   and (not bm or bm.get("compute_p95_under_100ms") and bm.get("vram_under_200mb"))),
    }
    (OUT / "closure_data.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    report = _write_report(res)
    print(f"Phase4 closure: {'PASS' if res['ok'] else 'FAIL'} -> {report}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
