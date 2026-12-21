#!/usr/bin/env python3
"""Offline verification for the 200804 D-destuck + timeout-evidence patch.

Read-only on historical runs; no device/adb/API access.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import torch
from PIL import Image

from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from tools.shadow_mode_waydroid import StabilityDebouncer

RUN = ROOT / "runs/agent_auto_20261219_200804"
OUT = ROOT / "runs/phase4_hotfix_d_200804"
CAP = ROOT / "data/captures_track_a_v1/frames"
CFG = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
BASELINE_EVAL = ROOT / "runs/track_a_v31_eval_20261219_after_real_fixes/summary.json"
FROZEN_SHA = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))


class ListPredictor:
    def __init__(self, seq: list[dict]) -> None:
        self.seq = seq
        self.i = 0

    def predict_rgb(self, rgb, timings=False):
        r = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return r


def _entry_frames() -> list[dict]:
    out = []
    for _ in range(3):
        out.append({
            "scene": "normal",
            "gate": {"gate_operable": False, "scene": "normal", "flags": {}},
            "effective_color": "R", "effective_color_raw": "R",
            "color_jitter_blocked": False,
            "plus2_stack_active": None, "floated_count": 0, "any_floated": False,
            "top_card_label": "红2", "top_card": {"label": "红2"},
            "hand_count": 1, "hand_cards": ["红3"], "hand_slots": [],
            "decision": {"kind": "N", "line": "N", "reason": "not_self_turn:waiting",
                         "selected_card": None, "flags": {}},
            "action_kind": "N", "action_line": "N", "color": None,
            "x_norm": None, "y_norm": None,
            "modal_occluded": False, "ghost_filtered": False,
            "timings_ms": {"vision_gate": 1.0, "hand_strip_yolo": 1.0,
                           "top_card_yolo": 1.0, "top_card_cls": 1.0,
                           "hand_slot_cls": 1.0, "uno_engine": 1.0,
                           "compute_ms": 6.0, "total_ms": 7.0},
        })
    return out


def _row_to_result(row: dict, idx: int, *, unknown_hand: bool,
                   eff_cycle: tuple[str, ...]) -> dict:
    eff = eff_cycle[idx % len(eff_cycle)]
    raw = eff_cycle[(idx + 1) % len(eff_cycle)]  # raw flicker blocked by hysteresis
    top = row["top_card_label"]
    plus2 = False if "+2" in top else None
    hand = ["unknown"] if unknown_hand else ["红3"]
    flags = {"floated_count": 0, "plus2_stack_active": plus2}
    return {
        "scene": row["scene"],
        "gate": {"gate_operable": bool(row["gate_operable"]),
                 "scene": row["scene"], "effective_color": eff, "flags": {}},
        "effective_color": eff, "effective_color_raw": raw,
        "color_jitter_blocked": raw != eff,
        "plus2_stack_active": plus2,
        "floated_count": 0, "any_floated": False,
        "top_card_label": top, "top_card": {"label": top},
        "hand_count": int(row["hand_count"]), "hand_cards": hand, "hand_slots": [],
        "decision": {"kind": row["action_kind"], "line": row["action_line"],
                     "reason": row["reason"], "selected_card": None, "flags": flags},
        "action_kind": row["action_kind"], "action_line": row["action_line"],
        "color": None, "x_norm": None, "y_norm": None,
        "modal_occluded": False, "ghost_filtered": False,
        "timings_ms": {"vision_gate": 1.0, "hand_strip_yolo": 1.0,
                       "top_card_yolo": 1.0, "top_card_cls": 1.0,
                       "hand_slot_cls": 1.0, "uno_engine": 1.0,
                       "compute_ms": 6.0, "total_ms": 7.0},
    }


def replay_d_window(rows_by_idx: dict[int, dict], start: int, end: int,
                    *, unknown_hand: bool, label: str) -> dict:
    window = [rows_by_idx[i] for i in range(start, end + 1)]
    assert all(r["action_kind"] == "D" and r["scene"] == "normal"
               and r["gate_operable"] and r["reason"] == "no_legal_floated_draw"
               for r in window), (start, end)
    # First two audit D frames trigger the draw.  A real client responds
    # immediately with the draw animation, so the remaining audit frames
    # (which in the original run continued only because no tap was ever sent)
    # are modeled as post-draw animation to exercise duplicate suppression.
    d_frames = [
        _row_to_result(r, k, unknown_hand=unknown_hand, eff_cycle=("R", "Y"))
        for k, r in enumerate(window[:2])
    ]
    anim_row = dict(window[0], scene="animation", gate_operable=False,
                    action_kind="N", action_line="N",
                    reason="not_self_turn:unknown")
    post_anim = [
        _row_to_result(anim_row, k, unknown_hand=unknown_hand, eff_cycle=("R", "Y"))
        for k in range(len(window) - 2)
    ]
    seq = [*_entry_frames(), *d_frames, *post_anim]
    clock = FakeClock()
    taps: list[dict] = []
    ex = WaydroidExecutor(
        build_executor_config("auto"),
        tap_fn=lambda x, y: taps.append({"x": x, "y": y, "t": round(clock.now, 4)}),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        summary = run_agent(
            predictor=ListPredictor(seq),
            capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
            executor=ex, mode="auto", out_dir=out, max_frames=len(seq),
            interval_s=0.46, time_fn=clock, sleep_fn=clock.sleep,
            write_replay=False, lifecycle_enabled=True,
            save_trigger_fn=lambda *_a: None, print_fn=lambda _s: None,
        )
        audits = [json.loads(l) for l in (out / "agent_audit.jsonl").read_text().splitlines() if l.strip()]
    d_audits = [a for a in audits if a["action_kind"] == "D"]
    first = d_audits[0]
    stable_rows = [a for a in d_audits if a["stable"]]
    exec_rows = [a for a in d_audits if a.get("execution", {}).get("status") == "ok"]
    first_exec = exec_rows[0] if exec_rows else None
    t_first = first_exec["timings_ms"]["total_ms"] if False else None
    dx, dy = norm_to_pixel(CFG["buttons"]["draw_pile"]["x_norm"],
                           CFG["buttons"]["draw_pile"]["y_norm"])
    elapsed = (taps[0]["t"] - first["frame_idx"] * 0.46) if taps else None
    # first D frame absolute clock = first["frame_idx"] * interval_s
    result = {
        "label": label,
        "window": [start, end],
        "frames_in_window": len(window),
        "effective_color_sim": "stress: alternating R<->Y every frame (worst-case debouncer key churn); raw also alternates",
        "hand_cards_sim": "unknown" if unknown_hand else "known",
        "post_tap_model": (
            "first 2 audit D frames trigger draw; remaining window frames modeled "
            "as post-draw animation (real client transitions immediately). "
            "Full-window debouncer trajectory separately asserts exactly 1 recommendation."
        ),
        "historical_audit_note": (
            "Historical agent_audit.jsonl rows do not contain effective_color; "
            "replay reconstructs the audit row invariants and injects the colour "
            "flicker described in the report to exercise the debouncer."
        ),
        "first_d_frame_index": first["frame_idx"],
        "first_d_stable": first["stable"],
        "first_d_recommend": first["recommend"],
        "stable_d_frames": len(stable_rows),
        "executed_d_frames": len(exec_rows),
        "first_exec_frame_index": first_exec["frame_idx"] if first_exec else None,
        "taps": taps,
        "draw_pile_expected_px": [dx, dy],
        "elapsed_from_first_d_to_tap_s": round(elapsed, 4) if elapsed is not None else None,
        "summary_actual_taps": summary["actual_taps"],
        "summary_executed": summary["executed"],
        "summary_timeouts": summary["timeouts"],
        "ok": bool(
            len(taps) == 1
            and (taps[0]["x"], taps[0]["y"]) == (dx, dy)
            and first["stable"] is False
            and first_exec is not None
            and elapsed is not None and elapsed < 1.0
            and summary["actual_taps"] == 1
            and summary["executed"] == 1
            and summary["timeouts"] == 0
        ),
    }
    return result


def verify_d_windows() -> dict:
    rows = [json.loads(l) for l in (RUN / "agent_audit.jsonl").read_text().splitlines() if l.strip()]
    by_idx = {r["frame_idx"]: r for r in rows}
    # Confirm the audit invariants and lack of effective_color in historical log.
    hist_keys = sorted(rows[0].keys())
    windows = {}
    for start, end, top in ((366, 387, "红2"), (429, 451, "红+2")):
        w = [by_idx[i] for i in range(start, end + 1)]
        invariant = {
            "all_kind_D": all(r["action_kind"] == "D" for r in w),
            "all_scene_normal": all(r["scene"] == "normal" for r in w),
            "all_operable_true": all(r["gate_operable"] for r in w),
            "all_hand_count_1": all(r["hand_count"] == 1 for r in w),
            "top_labels": sorted(set(r["top_card_label"] for r in w)),
            "all_reason_no_legal_floated_draw": all(
                r["reason"] == "no_legal_floated_draw" for r in w),
            "all_stable_false": all(not r["stable"] for r in w),
            "all_recommend_false": all(not r["recommend"] for r in w),
            "all_gate_ms": [round(statistics.mean([r["timings_ms"]["gate_ms"] for r in w]), 2)],
        }
        assert invariant["all_kind_D"] and invariant["all_scene_normal"]
        assert invariant["all_operable_true"] and invariant["all_hand_count_1"]
        assert invariant["all_reason_no_legal_floated_draw"] and invariant["all_stable_false"]
        assert invariant["all_recommend_false"]
        assert invariant["top_labels"] == [top]
        r_known = replay_d_window(by_idx, start, end, unknown_hand=False,
                                  label=f"f{start}-f{end}-known-hand")
        r_unknown = replay_d_window(by_idx, start, end, unknown_hand=True,
                                    label=f"f{start}-f{end}-unknown-hand")
        windows[f"f{start}-f{end}"] = {
            "audit_invariants": invariant,
            "replay_known_hand": r_known,
            "replay_unknown_hand": r_unknown,
            "ok": bool(r_known["ok"] and r_unknown["ok"]),
        }
    # Also verify direct debouncer trajectory for one window.
    deb = StabilityDebouncer(needed=2)
    traj = []
    for k, i in enumerate(range(366, 388)):
        res = _row_to_result(by_idx[i], k, unknown_hand=True, eff_cycle=("R", "Y"))
        st, rec = deb.update(res)
        traj.append({"frame": i, "eff": res["effective_color"],
                     "raw": res["effective_color_raw"], "stable": st,
                     "recommend": rec, "locked_turn": deb.locked_turn})
    deb_ok = (traj[0]["stable"] is False and traj[1]["stable"] is True
              and traj[1]["recommend"] is True
              and sum(int(x["recommend"]) for x in traj) == 1)
    return {
        "historical_audit_keys": hist_keys,
        "historical_audit_has_effective_color": "effective_color" in hist_keys,
        "note": (
            "Historical agent_audit.jsonl does not log effective_color (fields: "
            f"{', '.join(hist_keys)}); it only logs stable/recommend, so the exact "
            "historical colour trajectory cannot be recovered from the frozen log. "
            "All other StabilityDebouncer.stability_key components "
            "(gate_operable=True, scene=normal, hand_count=1) were constant while "
            "stable stayed False for 22/23 frames. Moreover engine reason "
            "no_legal_floated_draw (not no_legal_play_draw) shows hand labels were "
            "unparsed/unknown, which triggered the all_unknown ghost early-return "
            "before the streak could ever advance. Note runtime ColorHysteresis "
            "(switch_streak=2) absorbs 1-frame raw flips, so sustained effective_color "
            "jitter as the sole blocker is also inconsistent with needed=2. The patch "
            "therefore decouples eligible zero-floated D from effective_color AND "
            "lets it update stability despite unknown hand labels. "
            "effective_color/raw/color_jitter_blocked/floated_count/plus2_stack_active "
            "are now logged on every audit row for future runs."
        ),
        "windows": windows,
        "debouncer_trajectory_f366_387": traj,
        "debouncer_trajectory_ok": deb_ok,
        "ok": bool(all(w["ok"] for w in windows.values()) and deb_ok),
    }


def verify_timeout_snapshot() -> dict:
    """Exercise popup_timeout:* frame persistence using a synthetic run dir."""
    clock = FakeClock()
    taps: list[tuple] = []
    fill = 37
    rgb = np.full((960, 1706, 3), fill, dtype=np.uint8)
    ex = WaydroidExecutor(
        ExecutorConfig(serial="mock", allow_taps=True, dry_run=False,
                       color_select_timeout_ms=120.0,
                       color_select_poll_interval_ms=40.0),
        tap_fn=lambda x, y: taps.append((x, y)),
        capture_fn=lambda: rgb,
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    pc = _row_to_result(
        {"scene": "normal", "gate_operable": True, "hand_count": 3,
         "top_card_label": "蓝禁止", "action_kind": "PC",
         "action_line": "PC 455 819 G", "reason": "tactical_teammate_setup"},
        0, unknown_hand=False, eff_cycle=("G",),
    )
    pc.update({"hand_cards": ["万能+4", "黄Reverse", "绿3"], "color": "G",
               "x_norm": 455, "y_norm": 819,
               "decision": {"kind": "PC", "line": "PC 455 819 G",
                            "reason": "tactical_teammate_setup", "color": "G",
                            "x_norm": 455, "y_norm": 819,
                            "selected_card": "万能+4",
                            "flags": {"target_slot": 0, "floated_count": 0}}})
    seq = [*_entry_frames(), pc, pc]
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        summary = run_agent(
            predictor=ListPredictor(seq),
            capture_fn=lambda: rgb,
            executor=ex, mode="auto", out_dir=out, max_frames=len(seq),
            interval_s=0.46, time_fn=clock, sleep_fn=clock.sleep,
            write_replay=False, lifecycle_enabled=True,
            save_trigger_fn=lambda *_a: None, print_fn=lambda _s: None,
        )
        audits = [json.loads(l) for l in (out / "agent_audit.jsonl").read_text().splitlines() if l.strip()]
        row = next(a for a in audits
                   if a.get("execution", {}).get("blocked_reason") == "popup_timeout:color_select")
        path = Path(row.get("timeout_frame", ""))
        ok = path.exists() and path.name == f"frame_{row['frame_idx']:06d}_timeout.png"
        shape = None
        if path.exists():
            arr = np.asarray(Image.open(path).convert("RGB"))
            shape = list(arr.shape)
            ok = ok and arr.shape == (960, 1706, 3) and int(arr[0, 0, 0]) == fill
    return {
        "timeout_blocked_reason": row.get("execution", {}).get("blocked_reason"),
        "timeout_frame_name": path.name,
        "saved_shape": shape,
        "hand_taps_without_color": len(taps),
        "summary_timeouts": summary["timeouts"],
        "ok": bool(ok and len(taps) == 2 and summary["timeouts"] == 1),
    }


def verify_audit_and_saved_frames(pred) -> dict:
    # Saved trigger frames still produce same action scenes; D patch doesn't
    # create false D on non-D saved frames.
    rows = [json.loads(l) for l in (RUN / "agent_audit.jsonl").read_text().splitlines() if l.strip()]
    ann = {r["frame_idx"]: r for r in rows}
    out = []
    from vision_gate.gate import load_rgb
    for p in sorted(RUN.glob("frame_*_rec.png")):
        idx = int(p.name.split("_")[-2])
        pred.reset_stream_state()
        r = pred.predict_rgb(load_rgb(p), timings=True)
        exp = ann.get(idx, {})
        out.append({
            "frame": idx, "scene": r["scene"], "kind": r["action_kind"],
            "line": r["action_line"], "drawn_card": r.get("drawn_card"),
            "audit_kind": exp.get("action_kind"),
            "same_kind": r["action_kind"] == exp.get("action_kind"),
            "no_false_challenge": r["action_kind"] != "CHALLENGE_DECLINE",
            "d_only_zero_floated_normal": (
                r["action_kind"] != "D"
                or (r["scene"] == "normal" and bool(r.get("gate_operable"))
                    and int(r.get("floated_count", 0) or 0) == 0)
            ),
        })
    return {
        "frames": out,
        "ok": bool(all(x["same_kind"] and x["no_false_challenge"]
                       and x["d_only_zero_floated_normal"] for x in out)),
    }


def run_benchmark(pred, n_runs: int = 100, warmup: int = 10) -> dict:
    paths = sorted((CAP / "r20261218_02").glob("*.png"))
    if len(paths) < n_runs:
        paths = paths * ((n_runs // max(1, len(paths))) + 1)
    paths = paths[:n_runs]
    from vision_gate.gate import load_rgb

    def rgb(p):
        return np.asarray(Image.open(p).convert("RGB"))

    for p in paths[:warmup]:
        pred.reset_stream_state()
        pred.predict_rgb(rgb(p), timings=True)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    vals = []
    for p in paths:
        r = pred.predict_rgb(rgb(p), timings=True)
        vals.append(float((r.get("timings_ms") or {}).get("compute_total", 0.0)))
    s = sorted(vals)
    n = len(s)
    pct = lambda q: round(s[min(n - 1, int(round((q / 100.0) * (n - 1))))], 2)
    vram = {"device": "cpu"}
    if torch.cuda.is_available():
        vram = {
            "device": torch.cuda.get_device_name(0),
            "allocated_mb": round(torch.cuda.memory_allocated() / 1024 / 1024, 2),
            "max_allocated_mb": round(torch.cuda.max_memory_allocated() / 1024 / 1024, 2),
            "reserved_mb": round(torch.cuda.memory_reserved() / 1024 / 1024, 2),
            "max_reserved_mb": round(torch.cuda.max_memory_reserved() / 1024 / 1024, 2),
        }
    vram_ok = vram["device"] == "cpu" or all(
        float(vram[k]) < 200.0 for k in ("allocated_mb", "max_allocated_mb",
                                         "reserved_mb", "max_reserved_mb"))
    out = {
        "n_runs": n_runs, "warmup_runs": warmup,
        "compute_total": {"p50_ms": pct(50), "p95_ms": pct(95),
                          "max_ms": round(max(s), 2), "mean_ms": round(sum(s) / n, 2)},
        "vram": vram,
        "compute_p95_under_100ms": bool(pct(95) < 100.0),
        "vram_under_200mb": bool(vram_ok),
    }
    (OUT / "benchmark.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def check_official_eval() -> dict:
    summary_path = OUT / "official_eval" / "summary.json"
    if not summary_path.exists():
        return {"skipped": True}
    new = json.loads(summary_path.read_text())
    base = json.loads(BASELINE_EVAL.read_text())
    diffs = []

    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                if k in ("metadata", "timestamp", "baselines", "wall_ms",
                         "latency_wall_ms"):
                    continue
                walk(a.get(k), b.get(k), f"{path}.{k}")
        elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if abs(float(a) - float(b)) > 1e-12:
                diffs.append({"path": path, "baseline": a, "new": b})
        elif a != b:
            diffs.append({"path": path, "baseline": a, "new": b})

    for key in ("gold", "r02"):
        walk(new.get(key), base.get(key), key)
    meta = new.get("metadata", {})
    out = {
        "baseline_eval": str(BASELINE_EVAL.relative_to(ROOT)),
        "new_eval": str(summary_path.relative_to(ROOT)),
        "semantic_metric_diffs": diffs,
        "zero_semantic_regression": len(diffs) == 0,
        "gold_sha256": meta.get("gold_sha_after"),
        "gold_sha_matches_frozen": (
            meta.get("gold_sha_after") == FROZEN_SHA
            and meta.get("gold_sha_before") == FROZEN_SHA),
        "gold_unchanged": bool(meta.get("gold_unchanged")),
        "ok": bool(len(diffs) == 0 and meta.get("gold_sha_after") == FROZEN_SHA
                   and meta.get("gold_unchanged")),
    }
    (OUT / "official_eval_diff.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def write_report(res: dict) -> Path:
    lines = ["# Phase 4 二次收口报告 — 200804 D 抽牌防卡死 + popup_timeout 抓图", ""]
    d = res["d_windows"]
    lines += ["## 1) f366–387 / f429–451 D 抽牌根因与修复", ""]
    lines.append(f"- 历史 audit 字段: {', '.join(d['historical_audit_keys'])}")
    lines.append(f"- 历史 audit 是否包含 effective_color: {d['historical_audit_has_effective_color']}")
    lines.append(f"- 审计说明: {d['note']}")
    for name, w in d["windows"].items():
        inv = w["audit_invariants"]
        lines.append(f"- {name}: invariants={inv}")
        for key in ("replay_known_hand", "replay_unknown_hand"):
            r = w[key]
            lines.append(
                f"  - {key}: first D f{r['first_d_frame_index']} stable={r['first_d_stable']} "
                f"recommend={r['first_d_recommend']}; exec f{r['first_exec_frame_index']} "
                f"taps={r['taps']} elapsed={r['elapsed_from_first_d_to_tap_s']}s "
                f"timeouts={r['summary_timeouts']} -> {'PASS' if r['ok'] else 'FAIL'}")
    lines.append(f"- Debouncer f366–387 轨迹: "
                 + ", ".join(f"f{x['frame']} eff={x['eff']}/raw={x['raw']} "
                             f"stable={x['stable']} rec={x['recommend']}"
                             for x in d["debouncer_trajectory_f366_387"][:5])
                 + f" ... 共 {len(d['debouncer_trajectory_f366_387'])} 帧; "
                 f"ok={d['debouncer_trajectory_ok']}")
    lines.append("- 修复: StabilityDebouncer 对“己方 normal + operable + 非 +2/+4 罚牌期 + "
                 "官方 UI 0 张牌上浮 + 推荐 D”使用剔除 effective_color（及抖动牌名）的稳定键与回合键；"
                 "连续 2 帧即 stable/recommend 并执行 D，同回合不重复触发；"
                 "all_unknown 幽灵帧早退对合格 D 不再生效；+2/+4 罚牌、上浮牌、ghost 帧仍被排除。")
    lines.append(f"- 本节结论: {'PASS' if d['ok'] else 'FAIL'}")

    lines += ["", "## 2) popup_timeout 现场抓图", ""]
    t = res["timeout_snapshot"]
    lines.append(f"- 合成触发 popup_timeout:color_select -> 保存 {t['timeout_frame_name']} "
                 f"shape={t['saved_shape']}，hand taps={t['hand_taps_without_color']}，"
                 f"timeout={t['summary_timeouts']} -> {'PASS' if t['ok'] else 'FAIL'}")
    lines.append("- 实现: WaydroidExecutor._poll_for_popup 保留轮询末帧，超时时 run_agent 将原始 RGB "
                 "保存为 run 目录 frame_XXXXXX_timeout.png，并把路径写入 audit_row.timeout_frame。")

    lines += ["", "## 3) 全链路与回归", ""]
    sf = res["saved_frames"]
    lines.append(f"- 200804 已保存 11 张触发帧全链路回放: same_kind="
                 f"{sum(x['same_kind'] for x in sf['frames'])}/{len(sf['frames'])}，"
                 f"零 challenge 误触={all(x['no_false_challenge'] for x in sf['frames'])}，"
                 f"D 仅零上浮 normal={all(x['d_only_zero_floated_normal'] for x in sf['frames'])} "
                 f"-> {'PASS' if sf['ok'] else 'FAIL'}")
    for x in sf["frames"]:
        lines.append(f"  - f{x['frame']}: {x['scene']} {x['kind']} {x['line']} "
                     f"drawn={x['drawn_card']} audit_kind={x['audit_kind']}")
    bm = res.get("benchmark") or {}
    if bm:
        lines.append(f"- 100-run warm benchmark: compute={bm['compute_total']} VRAM={bm['vram']} "
                     f"-> P95<100={'PASS' if bm['compute_p95_under_100ms'] else 'FAIL'} "
                     f"VRAM<200={'PASS' if bm['vram_under_200mb'] else 'FAIL'}")
    off = res.get("official_eval") or {}
    if not off.get("skipped"):
        lines.append(f"- 官方 Gold-43/r02: diffs={off['semantic_metric_diffs']} "
                     f"zero_regression={off['zero_semantic_regression']} "
                     f"gold_sha={off['gold_sha256']} -> {'PASS' if off['ok'] else 'FAIL'}")
    else:
        lines.append(f"- 官方评测: skipped")
    lines += ["", f"- 总体: {'PASS' if res['ok'] else 'FAIL'}", ""]
    out = OUT / "report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-benchmark", action="store_true")
    ap.add_argument("--skip-official-eval", action="store_true")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    from tools.shadow_mode_waydroid import build_predictor
    pred = build_predictor("yolo", enable_table_context=True)
    d_windows = verify_d_windows()
    timeout_snapshot = verify_timeout_snapshot()
    saved = verify_audit_and_saved_frames(pred)
    bm = {} if args.skip_benchmark else run_benchmark(pred, 100, 10)
    off = {"skipped": True} if args.skip_official_eval else check_official_eval()
    res = {
        "d_windows": d_windows,
        "timeout_snapshot": timeout_snapshot,
        "saved_frames": saved,
        "benchmark": bm,
        "official_eval": off,
        "ok": bool(
            d_windows["ok"] and timeout_snapshot["ok"] and saved["ok"]
            and (not bm or (bm.get("compute_p95_under_100ms") and bm.get("vram_under_200mb")))
            and (off.get("skipped") or off.get("ok"))
        ),
    }
    (OUT / "hotfix_data.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    rep = write_report(res)
    print(f"200804 D-hotfix verification: {'PASS' if res['ok'] else 'FAIL'} -> {rep}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
