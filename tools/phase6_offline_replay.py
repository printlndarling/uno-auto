"""Phase 6 offline replay regression over runs 234748 / 235122 / 235350.

Read-only over historical runs.  Produces replay_summary.json + report.md in
runs/phase6_tactical_upgrade/offline_replay.  No device / adb / paid API.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.shadow_mode_waydroid import build_predictor
from vision_gate.gate import load_rgb

RUN_IDS = ("234748", "235122", "235350")
OUT = ROOT / "runs/phase6_tactical_upgrade/offline_replay"


def _pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, int(round((q / 100.0) * (len(s) - 1))))
    return round(s[idx], 2)


def _compact_result(r: dict, hist: dict | None) -> dict:
    dec = r.get("decision") or {}
    flags = dec.get("flags") or {}
    tc = r.get("table_context") or {}
    cand = flags.get("candidate_scores") or flags.get("draw_result_candidate_scores") or []
    beliefs = {
        seat: {col: ev for col, ev in (bmap or {}).items() if isinstance(ev, dict)}
        for seat, bmap in (tc.get("lacks_beliefs") or {}).items()
        if bmap
    }
    return {
        "frame_idx": r.get("frame_idx"),
        "scene": r.get("scene"),
        "action_kind": r.get("action_kind"),
        "selected_card": dec.get("selected_card") or r.get("color"),
        "strategy_reason": r.get("strategy_reason") or "",
        "drawn_card": r.get("drawn_card"),
        "drawn_card_info": r.get("drawn_card_info"),
        "top_card_label": r.get("top_card_label"),
        "effective_color": r.get("effective_color"),
        "draw_result_popup_hint": bool(r.get("draw_result_popup_hint", False)),
        "draw_result_top_occluded": bool(r.get("draw_result_top_occluded", False)),
        "opening": bool(tc.get("opening", False)),
        "lacks_color": {k: v for k, v in (tc.get("lacks_color") or {}).items() if v},
        "lacks_beliefs": beliefs,
        "tracker_events": r.get("tracker_events") or [],
        "tracker_snapshot": r.get("tracker_snapshot"),
        "candidate_scores_top": [
            {
                "option": c.get("option"), "card": c.get("card"),
                "label": c.get("label"), "total": c.get("total"),
                "components": c.get("components"), "selected": c.get("selected"),
            }
            for c in cand[:4]
        ],
        "historical": (
            {
                "action_kind": hist.get("action_kind"),
                "selected_card": (hist.get("decision") or {}).get("selected_card") or hist.get("color"),
                "strategy_reason": hist.get("strategy_reason") or "",
            }
            if hist else None
        ),
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    pred = build_predictor("yolo", enable_table_context=True)
    runs_out: dict[str, dict] = {}
    all_seq_ms: list[float] = []
    all_pf_ms: list[float] = []
    opening_fake_lacks: list[dict] = []
    direction_events: dict[str, list[dict]] = {}
    for run in RUN_IDS:
        rdir = ROOT / f"runs/agent_auto_20261219_{run}"
        audit = {
            int(x["frame_idx"]): x
            for x in (json.loads(l) for l in (rdir / "agent_audit.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())
        }
        shadow = {
            int(x["frame_idx"]): x
            for x in (json.loads(l) for l in (rdir / "shadow_events.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())
        }
        frames = sorted(
            rdir.glob("frame_*_rec.png"),
            key=lambda p: int(p.stem.split("_")[1]),
        )
        # --- sequential saved-frame replay (stream state retained) ---
        pred.reset_stream_state()
        seq_rows = []
        dir_ev = []
        for p in frames:
            idx = int(p.stem.split("_")[1])
            lc = audit.get(idx, {}).get("lifecycle_state") or "IN_MATCH"
            pred.set_lifecycle_state(lc)
            pred.set_frame_idx(idx)
            rgb = load_rgb(p)
            r = pred.predict_rgb(rgb, timings=True)
            r["frame_idx"] = idx
            row = _compact_result(r, shadow.get(idx))
            tm = r.get("timings_ms") or {}
            row["compute_ms"] = float(tm.get("compute_total", 0.0))
            all_seq_ms.append(row["compute_ms"])
            seq_rows.append(row)
            if row["opening"] and row["lacks_beliefs"]:
                opening_fake_lacks.append({
                    "run": run, "frame_idx": idx, "lacks_beliefs": row["lacks_beliefs"],
                })
            for ev in row["tracker_events"]:
                if ev.get("type") == "DIRECTION_FLIPPED":
                    dir_ev.append({"frame_idx": idx, **ev})
        direction_events[run] = dir_ev

        # --- per-frame reset decision replay (independent saved frames) ---
        pf_rows = []
        for p in frames:
            idx = int(p.stem.split("_")[1])
            lc = audit.get(idx, {}).get("lifecycle_state") or "IN_MATCH"
            pred.reset_stream_state()
            pred.set_lifecycle_state(lc)
            pred.set_frame_idx(idx)
            rgb = load_rgb(p)
            r = pred.predict_rgb(rgb, timings=True)
            r["frame_idx"] = idx
            row = _compact_result(r, shadow.get(idx))
            tm = r.get("timings_ms") or {}
            row["compute_ms"] = float(tm.get("compute_total", 0.0))
            all_pf_ms.append(row["compute_ms"])
            pf_rows.append(row)

        by_idx = {r["frame_idx"]: r for r in pf_rows}
        seq_by_idx = {r["frame_idx"]: r for r in seq_rows}
        runs_out[run] = {
            "run_dir": str(rdir.relative_to(ROOT)),
            "saved_frames": len(frames),
            "original_run_summary": json.loads((rdir / "agent_summary.json").read_text(encoding="utf-8")).get("results_summary")
            if (rdir / "agent_summary.json").exists() else None,
            "sequential_replay": seq_rows,
            "per_frame_reset_replay": pf_rows,
            "opening_fake_lacks": [x for x in opening_fake_lacks if x["run"] == run],
            "direction_flip_events": dir_ev,
            "key_frames": {
                str(k): (seq_by_idx.get(k) or by_idx.get(k))
                for k in ({"234748": [62, 91, 110, 187, 538, 565],
                           "235122": [288], "235350": [222, 270]}.get(run, []))
            },
        }

    # --- official benchmark + Gold-43/r02 semantic regression + SHA checks ---
    import hashlib
    gold_path = ROOT / "data/annotations/annotations.jsonl"
    gold_sha = hashlib.sha256(gold_path.read_bytes()).hexdigest()
    expected_sha = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
    eval_summary_path = OUT.parent / "eval_track_a_v31_phase6/summary.json"
    eval_summary = json.loads(eval_summary_path.read_text(encoding="utf-8")) if eval_summary_path.exists() else {}
    bench = eval_summary.get("benchmark") or {}
    bench_comp = (bench.get("stages") or {}).get("compute_total") or {}
    bench_vram = bench.get("vram") or {}
    bench_p95 = float(bench_comp.get("p95_ms", 9999.0))
    vram_values = [
        float(bench_vram.get(k, 0.0))
        for k in ("allocated_mb", "max_allocated_mb", "reserved_mb", "max_reserved_mb")
    ]
    vram_ok = bool(
        bench_vram.get("device") == "cpu"
        or (vram_values and all(v < 200.0 for v in vram_values))
    )

    def _strip_semantic(obj):
        if isinstance(obj, dict):
            return {
                k: _strip_semantic(v) for k, v in obj.items()
                if k not in (
                    "draw_result_popup_hint", "draw_result_top_occluded",
                    "tracker_events", "tracker_snapshot",
                    "wall_ms", "latency_wall_ms", "timings_ms", "ms",
                )
            }
        if isinstance(obj, list):
            return [_strip_semantic(v) for v in obj]
        return obj

    base_eval = ROOT / "runs/track_a_v31_eval_20261219_phase5_fixes"
    sem_diff: dict[str, dict[str, int]] = {}
    semantic_zero = True
    for fname, key in (
        ("predictions_gold43_routeB.jsonl", "gold43"),
        ("predictions_r02_routeB.jsonl", "r02"),
    ):
        bp = base_eval / fname
        np_ = OUT.parent / "eval_track_a_v31_phase6" / fname
        if not bp.exists() or not np_.exists():
            sem_diff[key] = {"compared": 0, "diffs": -1}
            semantic_zero = False
            continue
        brows = [json.loads(l) for l in bp.read_text(encoding="utf-8").splitlines() if l.strip()]
        nrows = [json.loads(l) for l in np_.read_text(encoding="utf-8").splitlines() if l.strip()]
        diffs = sum(
            1 for x, y in zip(brows, nrows)
            if _strip_semantic(x) != _strip_semantic(y)
        ) + abs(len(brows) - len(nrows))
        sem_diff[key] = {"compared": len(brows), "diffs": diffs}
        if diffs:
            semantic_zero = False

    # Targeted regression checks.
    r234 = runs_out["234748"]
    pf234 = {r["frame_idx"]: r for r in r234["per_frame_reset_replay"]}
    seq234 = {r["frame_idx"]: r for r in r234["sequential_replay"]}
    f538 = pf234.get(538)
    f565 = pf234.get(565)
    f62_pf = pf234.get(62)
    f62_seq = seq234.get(62)
    pf122 = {r["frame_idx"]: r for r in runs_out["235122"]["per_frame_reset_replay"]}
    f288 = pf122.get(288)
    checks = {
        "no_opening_fake_lack_all_3_runs": len(opening_fake_lacks) == 0,
        "f62_no_fake_lack_seq": bool(f62_seq and not f62_seq["lacks_color"] and not f62_seq["lacks_beliefs"]),
        "f62_no_fake_lack_per_frame": bool(f62_pf and not f62_pf["lacks_color"] and not f62_pf["lacks_beliefs"]),
        "f62_no_fake_lack_reason": bool(f62_seq and "命中下家缺色" not in f62_seq["strategy_reason"]),
        "f538_fixed_draw_play_yellow6": bool(
            f538 and f538["scene"] == "draw_result"
            and f538["action_kind"] == "DRAW_PLAY" and f538["drawn_card"] == "黄6"
            and f538["draw_result_popup_hint"]
        ),
        "f565_fixed_draw_play_red4": bool(
            f565 and f565["scene"] == "draw_result"
            and f565["action_kind"] == "DRAW_PLAY" and f565["drawn_card"] == "红4"
            and (f565.get("drawn_card_info") or {}).get("pixel_color") == "R"
        ),
        "f288_rationale_fixed_no_hardcode": bool(
            f288 and "避开其1张" not in f288["strategy_reason"]
            and "仅剩2张" in f288["strategy_reason"]
        ),
        "direction_no_erratic_flips_frames_91_110_187": not any(
            e.get("frame_idx") in (91, 110, 187)
            for e in r234["direction_flip_events"]
        ),
        "official_benchmark_compute_p95_under_100ms": bench_p95 < 100.0,
        "official_benchmark_vram_under_200mb": vram_ok,
        "gold43_zero_semantic_regression": sem_diff.get("gold43", {}).get("diffs") == 0,
        "r02_zero_semantic_regression": sem_diff.get("r02", {}).get("diffs") == 0,
        "frozen_gold43_annotations_sha_unchanged": gold_sha == expected_sha,
    }
    summary = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "runs": list(RUN_IDS),
        "note": "Read-only offline replay of saved *_rec.png frames; historical runs untouched.",
        "opening_fake_lacks": opening_fake_lacks,
        "direction_flip_events": direction_events,
        "timing_ms": {
            "sequential_saved_frames": {
                "n": len(all_seq_ms), "p50": _pct(all_seq_ms, 50),
                "p95": _pct(all_seq_ms, 95), "max": round(max(all_seq_ms or [0.0]), 2),
            },
            "per_frame_reset": {
                "n": len(all_pf_ms), "p50": _pct(all_pf_ms, 50),
                "p95": _pct(all_pf_ms, 95), "max": round(max(all_pf_ms or [0.0]), 2),
            },
        },
        "official_benchmark": {
            "compute_p95_ms": bench_p95,
            "vram": bench_vram,
            "vram_under_200mb": vram_ok,
            "source": str(eval_summary_path.relative_to(ROOT)) if eval_summary_path.exists() else None,
        },
        "semantic_regression": sem_diff,
        "frozen_gold43_sha256": gold_sha,
        "frozen_gold43_sha_expected": expected_sha,
        "replay_timing_note": (
            "Saved *_rec.png frames are annotated overlays; some frames infer 8-12 hand "
            "boxes and are slower than raw r02 captures. Authoritative whole-chain "
            "P95/VRAM comes from the 100-run warm real-frame benchmark above."
        ),
        "checks": checks,
        "all_checks_pass": all(bool(v) for v in checks.values()),
        "per_run": runs_out,
    }
    (OUT / "replay_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Phase 6 offline replay regression — runs 234748 / 235122 / 235350",
        "",
        f"- timestamp: {summary['timestamp']}",
        f"- all checks pass: **{summary['all_checks_pass']}**",
        f"- saved frames replayed: {len(all_seq_ms)} per mode",
        f"- official 100-run warm benchmark compute p95: {summary['official_benchmark']['compute_p95_ms']} ms",
        f"- official VRAM: {summary['official_benchmark']['vram']}",
        f"- Gold-43 semantic diff: {summary['semantic_regression'].get('gold43')}; "
        f"r02 semantic diff: {summary['semantic_regression'].get('r02')}",
        f"- frozen Gold-43 SHA256: {summary['frozen_gold43_sha256']} "
        f"(unchanged={checks['frozen_gold43_annotations_sha_unchanged']})",
        f"- replay saved-frame compute ms sequential: p50={summary['timing_ms']['sequential_saved_frames']['p50']} "
        f"p95={summary['timing_ms']['sequential_saved_frames']['p95']} "
        f"max={summary['timing_ms']['sequential_saved_frames']['max']} (annotated rec frames; informational)",
        f"- replay saved-frame compute ms per-frame reset: p50={summary['timing_ms']['per_frame_reset']['p50']} "
        f"p95={summary['timing_ms']['per_frame_reset']['p95']} "
        f"max={summary['timing_ms']['per_frame_reset']['max']} (informational)",
        "",
        "## Checks",
    ]
    for k, v in checks.items():
        lines.append(f"- {'PASS' if v else 'FAIL'} `{k}`")
    lines += ["", "## Key frames"]
    for run, r in runs_out.items():
        lines.append(f"### {run} ({r['saved_frames']} saved frames)")
        for fk, row in r["key_frames"].items():
            if not row:
                continue
            h = row.get("historical") or {}
            lines.append(
                f"- f{fk}: hist `{h.get('action_kind')}` / new `{row.get('action_kind')}` "
                f"drawn=`{row.get('drawn_card')}` reason=`{row.get('strategy_reason')}` "
                f"lacks=`{row.get('lacks_color')}` opening=`{row.get('opening')}`"
            )
        lines.append(f"- direction flips: {r['direction_flip_events']}")
    (OUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"checks": checks, "all": summary["all_checks_pass"],
                      "timing": summary["timing_ms"]}, ensure_ascii=False, indent=2))
    return 0 if summary["all_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
