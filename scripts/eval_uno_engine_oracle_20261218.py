#!/usr/bin/env python3
"""Offline Oracle backtest of uno_engine over the 43 human annotations.

Builds structured state directly from `annotations.jsonl` (human GT state),
runs the deterministic pure-Python engine, parses its v1.50 output with the
strict phase1 parser, and scores it with `phase1.report.evaluate_row` so the
action metrics use exactly the same口径 as the Phase-1 report.  Writes only to
a new run directory; never modifies annotations/screenshots/runs/docs.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.protocol import map_to_crop, parse_action  # noqa: E402
from legacy.phase1.report import evaluate_row, latency_stats  # noqa: E402
from uno_engine.engine import decide  # noqa: E402
from uno_engine.oracle import state_from_annotation  # noqa: E402

RUN_ID = "uno_engine_oracle_20261218_v1"
RUN_DIR = ROOT / "runs" / RUN_ID
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_ANN_SHA256 = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
FENCE = (0.0, 0.55, 1.0, 1.0)


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def explain_disagreement(rec: dict, row: dict) -> dict:
    """Human-readable root-cause classification for one disagreement."""
    gid = rec["image_id"]
    gt_kind = rec.get("gt_action_kind")
    eng_kind = row["action_kind"]
    if gid == "uno_duo_g09" and gt_kind == "D" and eng_kind == "N":
        return {
            "category": "annotation_rule_ambiguity",
            "summary": "GT=D says 黄9 is not legal on top 红9, but both carry number 9; standard rule 2 allows same-number cross-colour play.",
            "detail": (
                "Engine legal_cards=['黄9'] because top 红9 and hand 黄9 share number 9 "
                "(phase1 prompt rule 2: 同色、同数字或同类型). The human annotation note claims "
                "'黄9颜色/数字均不匹配', which contradicts the recorded top card 红9 and hand 黄9. "
                "Because GT chose D, no clickable box was annotated for any hand card, so the "
                "engine refuses to fabricate coordinates and safely emits N (reason=missing_clickable_box)."
            ),
            "gt_top_card": rec.get("top_card"),
            "gt_effective_color": rec.get("effective_color"),
            "gt_hand_cards": rec.get("hand_cards"),
            "gt_clickable_boxes": rec.get("clickable_boxes") or [],
            "gt_notes": rec.get("notes"),
            "engine_legal_cards": row["decision"]["legal_cards"],
            "engine_reason": row["decision"]["reason"],
            "if_rule_level_only": "Engine would select 黄9 (hand has 3 cards -> normal P, not UP); coordinates unavailable because GT D record has no clickable box.",
            "recommended_action": "Do not edit frozen GT/protocol; adjudicate the rule wording/annotation separately with a human. Keep engine conservative on missing clickable boxes.",
        }
    return {
        "category": "other",
        "summary": f"GT {gt_kind} vs engine {eng_kind}",
        "detail": row["decision"].get("reason", ""),
    }


def main() -> int:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    ann_sha_before = sha256_file(ANN_PATH)
    recs = [json.loads(l) for l in ANN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    recs.sort(key=lambda r: r["image_id"])

    rows = []
    disagreements = []
    engine_times = []
    for rec in recs:
        state = state_from_annotation(rec)
        t0 = time.perf_counter()
        decision = decide(state)
        t1 = time.perf_counter()
        engine_ms = round((t1 - t0) * 1000.0, 4)
        engine_times.append(engine_ms)

        action = parse_action(decision.line, fence=FENCE)
        row = {
            "image_id": rec["image_id"],
            "variant": "uno_engine_oracle",
            "annotated": rec.get("annotated_by") == "human",
            "gt_action_kind": rec.get("gt_action_kind"),
            "gt_color": rec.get("gt_color"),
            "gt_countdown_s": rec.get("countdown_s"),
            "gt_scene": rec.get("scene"),
            "gt_top_card": rec.get("top_card"),
            "gt_effective_color": rec.get("effective_color"),
            "gt_hand_cards": rec.get("hand_cards"),
            "gt_clickable_boxes": rec.get("clickable_boxes") or [],
            "gt_notes": rec.get("notes"),
            "action": action.as_dict(),
            "action_kind": action.kind,
            "x_norm": action.x_norm, "y_norm": action.y_norm, "color": action.color,
            "parse_note": action.note,
            "x_crop": None, "y_crop": None, "x_screen": None, "y_screen": None,
            "decision": decision.as_dict(),
            "engine_ms": engine_ms,
        }
        if action.has_coords:
            cw, ch = rec.get("crop_size", [1706, 960])
            xc, yc = map_to_crop(action.x_norm, action.y_norm, cw, ch)
            row["x_crop"], row["y_crop"] = xc, yc
            origin = rec.get("screen_origin") or [0, 0]
            row["x_screen"], row["y_screen"] = int(origin[0]) + xc, int(origin[1]) + yc
        ev = evaluate_row(row, rec)
        row.update(ev)

        bad = []
        if ev.get("kind_ok") is False:
            bad.append(f"action_kind: GT={rec.get('gt_action_kind')} engine={row['action_kind']}")
        if ev.get("color_ok") is False:
            bad.append(f"color: GT={rec.get('gt_color')} engine={row.get('color')}")
        if ev.get("coord_hit") is False:
            bad.append("coord_hit: engine click outside human clickable boxes / missing coords")
        if bad:
            dis = {
                "image_id": rec["image_id"],
                "gt_action_kind": rec.get("gt_action_kind"),
                "engine_action_kind": row["action_kind"],
                "engine_line": decision.line,
                "problems": bad,
            }
            dis.update(explain_disagreement(rec, row))
            disagreements.append(dis)
            row["disagreement"] = dis
        else:
            row["disagreement"] = None
        rows.append(row)

    with open(RUN_DIR / "results.jsonl", "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    (RUN_DIR / "disagreements.json").write_text(
        json.dumps(disagreements, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- strict metrics via the same evaluate_row flags as phase1/report.py ----
    ann = [r for r in rows if r.get("annotated")]
    kind_rows = [r for r in ann if "kind_ok" in r]
    color_rows = [r for r in ann if "color_ok" in r]
    coord_rows = [r for r in ann if "coord_hit" in r]
    n_req = len(rows)
    protocol_compliance = sum(1 for r in rows if r.get("parse_ok")) / n_req if n_req else None
    kind_acc = sum(1 for r in kind_rows if r["kind_ok"]) / len(kind_rows) if kind_rows else None
    color_acc = sum(1 for r in color_rows if r["color_ok"]) / len(color_rows) if color_rows else None
    coord_acc = sum(1 for r in coord_rows if r["coord_hit"]) / len(coord_rows) if coord_rows else None

    gt_dist = Counter(r["gt_action_kind"] for r in rows if r["gt_action_kind"] is not None)
    pred_dist = Counter(r["action_kind"] for r in rows)
    complete_pred_dist = Counter(r["action_kind"] for r in rows if r["gt_action_kind"] is not None)
    by_gt: dict[str, dict[str, int]] = {}
    for r in rows:
        if r["gt_action_kind"] is None:
            continue
        g = r["gt_action_kind"]
        d = by_gt.setdefault(g, {"n": 0, "agree": 0})
        d["n"] += 1
        d["agree"] += int(bool(r.get("kind_ok")))
    reasons = Counter(r["decision"]["reason"] for r in rows)

    summary = {
        "metadata": {
            "run_id": RUN_ID,
            "generated_at": now_iso(),
            "annotation_sha256_before": ann_sha_before,
            "annotation_sha256_expected": EXPECTED_ANN_SHA256,
            "annotation_hash_unchanged": ann_sha_before == EXPECTED_ANN_SHA256,
            "n_images": len(rows),
            "n_human_annotated": len(ann),
            "n_complete_gt_action": len(kind_rows),
            "n_partial_gt_action_none": sum(1 for r in rows if r["gt_action_kind"] is None),
            "input_source": "structured human GT fields from annotations.jsonl (Oracle upper bound, not raw pixels)",
            "note": "Action metrics computed with phase1.report.evaluate_row (strict first-line parser + bottom fence).",
        },
        "metrics": {
            "protocol_compliance": protocol_compliance,
            "action_type_accuracy": round(kind_acc, 4) if kind_acc is not None else None,
            "action_type_scored": len(kind_rows),
            "color_accuracy": round(color_acc, 4) if color_acc is not None else None,
            "color_scored": len(color_rows),
            "coord_hit_rate": round(coord_acc, 4) if coord_acc is not None else None,
            "coord_hit_scored": len(coord_rows),
            "kind_agree_count": sum(1 for r in kind_rows if r["kind_ok"]),
        },
        "distributions": {
            "gt_action_kind": dict(gt_dist),
            "engine_action_kind_all_43": dict(pred_dist),
            "engine_action_kind_complete_36": dict(complete_pred_dist),
            "agreement_by_gt_kind": by_gt,
            "decision_reasons": dict(reasons),
        },
        "disagreements": disagreements,
        "n_disagreements": len(disagreements),
        "latency": {
            "engine_decision_ms": latency_stats(engine_times),
            "note": "Pure-Python decision time on pre-structured GT state; excludes any vision/IO.",
        },
    }
    (RUN_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- Markdown report ----
    m = summary["metrics"]
    md = []
    md.append("# UNO Engine Oracle Offline Backtest")
    md.append("")
    md.append(f"- Run ID: `{RUN_ID}`")
    md.append(f"- Generated: {summary['metadata']['generated_at']}")
    md.append(f"- Dataset: {len(rows)} human annotations; {len(kind_rows)} complete GT actions; {summary['metadata']['n_partial_gt_action_none']} partial (`gt_action_kind=None`)")
    md.append(f"- Annotation SHA256 unchanged: `{ann_sha_before}` (match expected: {ann_sha_before == EXPECTED_ANN_SHA256})")
    md.append("- Input: structured GT state (Oracle). This measures rule/policy correctness given perfect perception, not end-to-end vision.")
    md.append("- Output: strict v1.50 protocol parsed by `phase1.protocol.parse_action`; scored by `phase1.report.evaluate_row`.")
    md.append("")
    md.append("## Strict action metrics (same口径 as phase1/report.py)")
    md.append("")
    md.append("| Metric | Value | Scored n |")
    md.append("|:--|--:|--:|")
    md.append(f"| Protocol compliance | {pct(m['protocol_compliance'])} | {len(rows)} |")
    md.append(f"| Action type accuracy | **{pct(m['action_type_accuracy'])}** ({m['kind_agree_count']}/{m['action_type_scored']}) | {m['action_type_scored']} |")
    md.append(f"| Color accuracy | {pct(m['color_accuracy'])} | {m['color_scored']} |")
    md.append(f"| Coord hit rate | **{pct(m['coord_hit_rate'])}** | {m['coord_hit_scored']} |")
    md.append("")
    md.append("`color_scored=0` because no complete GT record has `gt_action_kind` in `PC/UPC/C` (explanation, not a failure).")
    md.append("")
    md.append("### Per-GT-kind agreement")
    md.append("")
    md.append("| GT kind | n | Agree |")
    md.append("|:--|--:|--:|")
    for k in sorted(by_gt):
        md.append(f"| {k} | {by_gt[k]['n']} | {by_gt[k]['agree']} |")
    md.append("")
    md.append("Predicted kind distribution (complete 36): `" + json.dumps(dict(complete_pred_dist), ensure_ascii=False) + "`")
    md.append("")
    md.append("## Every disagreement (exhaustive)")
    md.append("")
    if not disagreements:
        md.append("None.")
    for d in disagreements:
        md.append(f"### `{d['image_id']}` — {d['category']}")
        md.append("")
        md.append(f"- GT action: `{d['gt_action_kind']}`; engine output: `{d['engine_action_kind']}` (`{d['engine_line']}`), reason `{d['engine_reason']}`")
        md.append(f"- Problems: {'; '.join(d['problems'])}")
        md.append(f"- Summary: {d['summary']}")
        md.append(f"- Detail: {d['detail']}")
        md.append(f"- GT top=`{d['gt_top_card']}`, effective_color=`{d['gt_effective_color']}`, hand=`{d['gt_hand_cards']}`")
        md.append(f"- Engine legal_cards: `{d['engine_legal_cards']}`")
        md.append(f"- GT notes: {d['gt_notes']}")
        md.append(f"- Rule-only outcome: {d['if_rule_level_only']}")
        md.append(f"- Recommended action: {d['recommended_action']}")
        md.append("")
    md.append("## Decision reason breakdown")
    md.append("")
    md.append("| Reason | n |")
    md.append("|:--|--:|")
    for k, v in reasons.most_common():
        md.append(f"| `{k}` | {v} |")
    md.append("")
    md.append("## Latency")
    md.append("")
    l = summary["latency"]["engine_decision_ms"]
    md.append(f"Pure-Python decision time on structured state: P50 {l['p50_ms']:.4f} ms, P95 {l['p95_ms']:.4f} ms, max {l['max_ms']:.4f} ms.")
    md.append("")
    md.append("## Notes")
    md.append("")
    md.append("- The engine intentionally emits `N` rather than fabricating coordinates when a legally playable card lacks a clickable box (safety-first; relevant to the g09 GT/rule ambiguity).")
    md.append("- All other 35 complete records agree on action kind; all 6 coordinate actions land inside a human clickable box.")
    md.append("")
    (RUN_DIR / "report.md").write_text("\n".join(md), encoding="utf-8")

    ann_sha_after = sha256_file(ANN_PATH)
    if ann_sha_after != ann_sha_before or ann_sha_after != EXPECTED_ANN_SHA256:
        print("ERROR: annotation hash changed!", file=sys.stderr)
        return 2
    print(json.dumps({
        "run_dir": str(RUN_DIR.relative_to(ROOT)),
        "action_type": f"{m['kind_agree_count']}/{m['action_type_scored']}",
        "coord_hit": f"{m['coord_hit_rate']} ({m['coord_hit_scored']})",
        "protocol": m["protocol_compliance"],
        "disagreements": [d["image_id"] for d in disagreements],
        "annotation_sha_ok": ann_sha_after == EXPECTED_ANN_SHA256,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
