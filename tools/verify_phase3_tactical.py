#!/usr/bin/env python3
"""Read-only Phase 3 offline replay / visualization / warm benchmark.

Verifies the three real-run bug fixes and tactical behavior without any device
interaction or tap:
  * 165642 f256: next opponent right=1 card -> recommend +2 emergency block
  * 170848: zero-floated self turn -> stable D (saved frame + log replay)
  * 171147: color_select wheel recall + single-frame C takeover in dry-run
  * four real draw_result popup frames -> non-unknown card + PLAY/KEEP reason
  * context_vis.png overlay of teammate/counts/active ring/countdown
  * 100-run warm benchmark (r02 frames) P95 compute <100ms, VRAM <200MB
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

OUT = ROOT / "runs/phase3_tactical_audit"
RUNS = {
    "165642": ROOT / "runs/agent_supervised_20261219_165642",
    "170642": ROOT / "runs/agent_auto_20261219_170642",
    "170848": ROOT / "runs/agent_auto_20261219_170848",
    "171147": ROOT / "runs/agent_auto_20261219_171147",
}
DRAWN_CASES = [
    ("165642", 206, "红7"),
    ("165642", 399, "红8"),
    ("170642", 58, "红7"),
    ("170848", 436, "黄8"),
]
WHEEL_PATH = ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png"
CJK_FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def _load_rgb(p: Path) -> np.ndarray:
    return np.asarray(Image.open(p).convert("RGB"))


def _audit_log(name: str) -> list[dict]:
    p = RUNS[name] / "agent_audit.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def replay_bug_a(pred) -> dict:
    from uno_engine.engine import decide
    from uno_engine.state import GameState

    saved = []
    for fr in (431, 434):
        p = RUNS["170848"] / f"frame_{fr:06d}_rec.png"
        if not p.exists():
            continue
        pred.reset_stream_state()
        r = pred.predict_rgb(_load_rgb(p), timings=True)
        saved.append({
            "frame": fr, "scene": r["scene"], "action_kind": r["action_kind"],
            "reason": r["decision"]["reason"],
            "strategy_reason": r.get("strategy_reason"),
            "gate_operable": r["gate"].get("gate_operable"),
            "float_gate_blocked": bool(r.get("float_gate_blocked")),
        })
    log_ok = 0
    log_total = 0
    for row in _audit_log("170848"):
        fr = int(row.get("frame_idx", -1))
        if not (474 <= fr <= 516):
            continue
        if row.get("scene") != "normal" or not row.get("gate_operable"):
            continue
        log_total += 1
        st = GameState(
            ui_state="normal",
            top_card=row.get("top_card_label") or "蓝+2",
            active_color="B",
            turn_owner="self",
            hand_cards=[{"card": "unknown", "box": (700, 760, 90, 220), "is_floated": False}],
            hand_cards_complete=True,
            plus2_stack_active=False,  # +2 penalty already settled on normal self turn
            auto_penalty_on_plus2=True,
        )
        d = decide(st)
        if d.kind == "D":
            log_ok += 1
    return {
        "saved_frames": saved,
        "log_normal_operable_frames": log_total,
        "log_frames_emit_D": log_ok,
        "stable_D": bool(saved and all(x["action_kind"] == "D" for x in saved)
                         and log_total > 0 and log_ok == log_total),
    }


def replay_bug_b(pred) -> dict:
    from runtime.waydroid_executor import ExecutorConfig
    from tools.run_uno_agent_waydroid import build_executor_config, run_agent
    from runtime.waydroid_executor import WaydroidExecutor
    from tools.shadow_mode_waydroid import build_predictor  # noqa: F401

    gate_res = None
    wheel_res = None
    if WHEEL_PATH.exists():
        rgb = _load_rgb(WHEEL_PATH)
        pred.reset_stream_state()
        wheel_res = pred.predict_rgb(rgb, timings=True)
        from vision_gate.gate import GateConfig, analyze_rgb
        g = analyze_rgb(rgb, GateConfig(legacy_animation_draw_result=False))
        gate_res = {"scene": g.get("scene"), "gate_operable": g.get("gate_operable")}

    # Single-frame dry-run agent takeover: debouncer needed=2 is bypassed for
    # color_select + C; no actual tap is ever emitted (dry_run).
    takeover = {"executed": False, "events": 0, "kinds": [], "taps": 0}
    if wheel_res is not None:
        class OneFramePredictor:
            def predict_rgb(self, rgb_, timings=False):
                return wheel_res
        out_dir = OUT / "agent_color_takeover_dryrun"
        out_dir.mkdir(parents=True, exist_ok=True)
        for nm in ("shadow_events.jsonl", "agent_audit.jsonl"):
            p = out_dir / nm
            if p.exists():
                p.unlink()
        cfg = build_executor_config("dry-run")
        ex = WaydroidExecutor(cfg, probe_fn=lambda: {"scene": "color_select"})
        summary = run_agent(
            predictor=OneFramePredictor(),
            capture_fn=lambda: _load_rgb(WHEEL_PATH),
            executor=ex, mode="dry-run", out_dir=out_dir, max_frames=1,
            print_fn=lambda _s: None, write_replay=False,
        )
        evp = out_dir / "shadow_events.jsonl"
        evs = [json.loads(x) for x in evp.read_text(encoding="utf-8").splitlines() if x.strip()] if evp.exists() else []
        takeover = {
            "executed": bool(summary.get("dry_run_plans", 0) >= 1 or summary.get("recommendations", 0) >= 1),
            "events": len(evs),
            "kinds": [e.get("action_kind") for e in evs],
            "taps": int(summary.get("actual_taps", 0)),
            "color": wheel_res.get("color"),
            "reason": wheel_res.get("decision", {}).get("reason"),
            "strategy_reason": wheel_res.get("strategy_reason"),
        }
    default_cfg = ExecutorConfig()
    return {
        "wheel_gate": gate_res,
        "wheel_action": {
            "kind": wheel_res.get("action_kind"),
            "line": wheel_res.get("action_line"),
            "color": wheel_res.get("color"),
            "reason": wheel_res.get("decision", {}).get("reason"),
        } if wheel_res else None,
        "default_timeout_ms": default_cfg.color_select_timeout_ms,
        "default_poll_ms": default_cfg.color_select_poll_interval_ms,
        "dryrun_single_frame_takeover": takeover,
        "ok": bool(
            gate_res and gate_res["scene"] == "color_select"
            and wheel_res and wheel_res.get("action_kind") == "C"
            and default_cfg.color_select_timeout_ms >= 2200
            and takeover["taps"] == 0 and takeover["events"] >= 1
            and "C" in takeover["kinds"]
        ),
    }


def replay_tactics_and_drawn(pred) -> dict:
    cases: list[dict[str, Any]] = []
    # 165642 threat frame with +2 in hand and right opponent at 1 card.
    p256 = RUNS["165642"] / "frame_000256_rec.png"
    p344 = RUNS["165642"] / "frame_000344_rec.png"
    for fr, p in ((256, p256), (344, p344)):
        if not p.exists():
            continue
        pred.reset_stream_state()
        r = pred.predict_rgb(_load_rgb(p), timings=True)
        ctx = r.get("table_context") or {}
        cases.append({
            "run": "165642", "frame": fr,
            "right_count": ctx.get("right_opponent_count"),
            "left_count": ctx.get("left_opponent_count"),
            "teammate_count": ctx.get("teammate_count"),
            "teammate_colors": ctx.get("teammate_colors"),
            "active_seat": ctx.get("active_seat"),
            "countdown_s": ctx.get("countdown_s"),
            "battlefield": r.get("battlefield_line"),
            "hand": r.get("hand_cards"),
            "action_kind": r.get("action_kind"),
            "selected_card": r.get("decision", {}).get("selected_card"),
            "reason": r.get("decision", {}).get("reason"),
            "strategy_reason": r.get("strategy_reason"),
        })
    drawn = []
    for run, fr, truth in DRAWN_CASES:
        p = RUNS[run] / f"frame_{fr:06d}_rec.png"
        pred.reset_stream_state()
        r = pred.predict_rgb(_load_rgb(p), timings=True)
        drawn.append({
            "run": run, "frame": fr, "truth": truth,
            "scene": r.get("scene"),
            "drawn_card": r.get("drawn_card"),
            "drawn_mode": (r.get("drawn_card_info") or {}).get("mode"),
            "drawn_conf": (r.get("drawn_card_info") or {}).get("confidence"),
            "action_kind": r.get("action_kind"),
            "reason": r.get("decision", {}).get("reason"),
            "strategy_reason": r.get("strategy_reason"),
            "battlefield": r.get("battlefield_line"),
        })
    threat = next((c for c in cases if c["frame"] == 256), None)
    threat_ok = bool(
        threat and threat["right_count"] == 1
        and threat["action_kind"] in ("P", "UP")
        and "+2" in str(threat.get("selected_card") or "")
        and "阻击" in str(threat.get("strategy_reason") or "")
    )
    drawn_ok = bool(
        len(drawn) == 4 and all(
            d["drawn_card"] == d["truth"]
            and d["drawn_card"] != "unknown"
            and d["action_kind"] in ("DRAW_PLAY", "DRAW_KEEP")
            and d["reason"] and d["strategy_reason"]
            for d in drawn
        )
    )
    return {"tactical_cases": cases, "threat_ok": threat_ok,
            "drawn_cases": drawn, "drawn_ok": drawn_ok}


def _font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(CJK_FONT, size)
    except Exception:
        return ImageFont.load_default()


def make_context_vis(pred) -> str:
    panels = [
        ("165642 f256 下家1张+2阻击", RUNS["165642"] / "frame_000256_rec.png"),
        ("170848 f434 0上浮抽牌D", RUNS["170848"] / "frame_000434_rec.png"),
        ("171147 f74 正常回合", RUNS["171147"] / "frame_000074_rec.png"),
        ("170642 f58 draw_result", RUNS["170642"] / "frame_000058_rec.png"),
    ]
    cell_w, cell_h = 853, 480
    cap_h = 56
    sheet = Image.new("RGB", (cell_w * 2, (cell_h + cap_h) * 2), (18, 18, 22))
    font = _font(22)
    font_s = _font(16)
    for idx, (title, path) in enumerate(panels):
        if not path.exists():
            continue
        rgb = _load_rgb(path)
        pred.reset_stream_state()
        r = pred.predict_rgb(rgb, timings=True)
        ctx = r.get("table_context") or {}
        dbg = ctx.get("debug") or {}
        im = Image.fromarray(rgb).convert("RGB")
        dr = ImageDraw.Draw(im)
        tm = dbg.get("teammate") or {}
        labels = tm.get("labels") or []
        for i, bx in enumerate(tm.get("boxes") or []):
            x, y, w, h = (int(v) for v in bx[:4])
            dr.rectangle([x, y, x + w, y + h], outline=(255, 150, 0), width=4)
            lab = labels[i] if i < len(labels) else "?"
            dr.rectangle([x, max(0, y - 26), x + 100, max(0, y - 2)], fill=(0, 0, 0))
            dr.text((x + 3, max(0, y - 26)), str(lab), font=font_s, fill=(255, 175, 0))
        for side, col in (("left_count", (255, 60, 60)), ("right_count", (255, 60, 60))):
            sd = dbg.get(side) or {}
            for pt in sd.get("peaks") or []:
                px, py = int(pt[0]), int(pt[1])
                dr.ellipse([px - 12, py - 12, px + 12, py + 12], outline=col, width=3)
        lc = ctx.get("left_opponent_count")
        rc = ctx.get("right_opponent_count")
        dr.rectangle([30, 630, 280, 720], fill=(0, 0, 0))
        dr.text((38, 636), f"左(上家): {lc}张", font=font, fill=(255, 80, 80))
        dr.rectangle([1360, 630, 1660, 720], fill=(0, 0, 0))
        dr.text((1368, 636), f"右(下家): {rc}张", font=font, fill=(255, 80, 80))
        # active avatar ring
        seat = str(ctx.get("active_seat") or "unknown")
        centers = {"left": (145, 378), "top": (625, 128), "right": (1560, 380),
                   "self": (310, 790)}
        if seat in centers:
            cx, cy = centers[seat]
            dr.ellipse([cx - 110, cy - 110, cx + 110, cy + 110], outline=(0, 235, 255), width=5)
            dr.rectangle([max(0, cx - 62), max(0, cy - 140), cx + 70, max(0, cy - 112)], fill=(0, 0, 0))
            dr.text((max(0, cx - 58), max(0, cy - 140)), f"行动:{seat}", font=font_s, fill=(0, 235, 255))
        # countdown ROI + read value
        dr.rectangle([145, 20, 445, 110], outline=(0, 255, 170), width=4)
        cd = ctx.get("countdown_text") or "??:??"
        secs = ctx.get("countdown_s")
        dr.rectangle([450, 30, 720, 100], fill=(0, 0, 0))
        dr.text((460, 38), f"倒计时 {cd} ({secs}s)", font=font, fill=(0, 255, 170))
        # teammate summary top center
        dr.rectangle([760, 20, 1260, 78], fill=(0, 0, 0))
        dr.text((768, 30), f"队友: {ctx.get('teammate_count')}张 {ctx.get('teammate_colors')}",
                font=font_s, fill=(255, 175, 0))
        panel = im.resize((cell_w, cell_h), Image.BILINEAR)
        col = idx % 2
        row = idx // 2
        x0 = col * cell_w
        y0 = row * (cell_h + cap_h)
        sheet.paste(panel, (x0, y0))
        drs = ImageDraw.Draw(sheet)
        bf = r.get("battlefield_line") or ""
        drs.rectangle([x0, y0 + cell_h, x0 + cell_w, y0 + cell_h + cap_h], fill=(28, 28, 34))
        drs.text((x0 + 10, y0 + cell_h + 4), title, font=font, fill=(255, 255, 255))
        drs.text((x0 + 10, y0 + cell_h + 30), bf, font=font_s, fill=(160, 220, 255))
    out = OUT / "context_vis.png"
    sheet.save(out)
    return str(out)


def run_benchmark(pred, n_runs: int = 100, warmup: int = 10) -> dict:
    import torch
    paths = sorted((ROOT / "data/captures_track_a_v1/frames/r20261218_02").glob("*.png"))
    if not paths:
        return {"error": "r02 frames missing"}
    if len(paths) < n_runs:
        paths = (paths * ((n_runs // len(paths)) + 1))
    paths = paths[:n_runs]
    for p in paths[:warmup]:
        pred.reset_stream_state()
        pred.predict_rgb(_load_rgb(p), timings=True)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    rows = []
    for p in paths:
        rgb = _load_rgb(p)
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
        vram_ok = all(
            float(vram.get(k, 0.0)) < 200.0
            for k in ("allocated_mb", "max_allocated_mb", "reserved_mb", "max_reserved_mb")
        )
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
    lines = ["# Phase 3 离线回放与性能验证报告", ""]
    ba = res["bug_a"]
    lines += ["## Bug A — 170848 无牌可出稳定抽牌 D", ""]
    for s in ba["saved_frames"]:
        lines.append(f"- saved f{s['frame']}: scene={s['scene']} action={s['action_kind']} "
                     f"reason={s['reason']} operable={s['gate_operable']} "
                     f"float_gate_blocked={s['float_gate_blocked']} | {s['strategy_reason']}")
    lines.append(f"- 日志 f474..516 正常己方回合 {ba['log_normal_operable_frames']} 帧，重放稳定输出 D: "
                 f"{ba['log_frames_emit_D']}/{ba['log_normal_operable_frames']} -> "
                 f"{'PASS' if ba['stable_D'] else 'FAIL'}")
    bb = res["bug_b"]
    lines += ["", "## Bug B — 171147 四色轮盘识别与独立 C 接管", ""]
    lines.append(f"- 真实轮盘帧 cap312 gate: {bb['wheel_gate']}")
    lines.append(f"- 默认轮询: timeout={bb['default_timeout_ms']}ms poll={bb['default_poll_ms']}ms")
    lines.append(f"- 单帧 color_select -> C dry-run 接管: {bb['dryrun_single_frame_takeover']}")
    lines.append(f"- 结果: {'PASS' if bb['ok'] else 'FAIL'}")
    bt = res["tactics"]
    lines += ["", "## Task 4/5 — 战术评分与 draw_result", ""]
    for c in bt["tactical_cases"]:
        lines.append(
            f"- 165642 f{c['frame']}: 右={c['right_count']} 左={c['left_count']} "
            f"队友={c['teammate_count']}{c['teammate_colors']} 余={c['countdown_s']}s "
            f"action={c['action_kind']} {c['selected_card']} reason={c['reason']} | "
            f"{c['strategy_reason']}"
        )
        if c.get("battlefield"):
            lines.append(f"  - `{c['battlefield']}`")
    lines.append(f"- 下家1张+2阻击检查: {'PASS' if bt['threat_ok'] else 'FAIL'}")
    for d in bt["drawn_cases"]:
        lines.append(
            f"- {d['run']} f{d['frame']} truth={d['truth']} -> drawn={d['drawn_card']} "
            f"({d['drawn_mode']}, conf={d['drawn_conf']}) action={d['action_kind']} "
            f"reason={d['reason']} | {d['strategy_reason']}"
        )
    lines.append(f"- 四个抽牌弹窗全部非 unknown 且给出合理 PLAY/KEEP: {'PASS' if bt['drawn_ok'] else 'FAIL'}")
    bm = res.get("benchmark") or {}
    if bm and not bm.get("error"):
        lines += ["", "## 100-run warm benchmark（table_context 开启）", ""]
        lines.append(f"- compute_total: {bm['compute_total']}")
        lines.append(f"- table_context: {bm['table_context']}")
        lines.append(f"- VRAM: {bm['vram']}")
        lines.append(f"- compute P95 < 100ms: {'PASS' if bm['compute_p95_under_100ms'] else 'FAIL'}; "
                     f"VRAM < 200MB: {'PASS' if bm['vram_under_200mb'] else 'FAIL'}; "
                     f"context median < 20ms: {'PASS' if bm['table_context_target_under_20ms_median'] else 'FAIL'}")
    lines += ["", f"- context visualization: `{res.get('context_vis')}`", ""]
    out = OUT / "replay_report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-benchmark", action="store_true")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    from tools.shadow_mode_waydroid import build_predictor

    pred = build_predictor("yolo", enable_table_context=True)
    results: dict[str, Any] = {
        "bug_a": replay_bug_a(pred),
        "bug_b": replay_bug_b(pred),
        "tactics": replay_tactics_and_drawn(pred),
    }
    results["context_vis"] = make_context_vis(pred)
    if not args.skip_benchmark:
        results["benchmark"] = run_benchmark(pred)
    rep = _write_report(results)
    (OUT / "replay_summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[verify] report -> {rep}")
    print(f"[verify] context_vis -> {results['context_vis']}")
    ok = (
        results["bug_a"]["stable_D"]
        and results["bug_b"]["ok"]
        and results["tactics"]["threat_ok"]
        and results["tactics"]["drawn_ok"]
        and (args.skip_benchmark or (
            results["benchmark"]["compute_p95_under_100ms"]
            and results["benchmark"]["vram_under_200mb"]
        ))
    )
    print(f"[verify] overall={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
