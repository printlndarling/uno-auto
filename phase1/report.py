"""Metrics aggregation and Markdown report rendering for Phase 1.

Accuracy metrics are computed ONLY from human-annotated records
(`annotated_by == "human"` in data/annotations/annotations.jsonl).  Each metric
is scored only on records where the corresponding ground-truth field was
explicitly filled and is definite (an explicit `unknown` is not scored).  When
no record qualifies, the metric is `None` and rendered as `n/a`.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Iterable

from .annotations import (
    ACTION_KINDS, COLORS, COLOR_KINDS, COORD_KINDS, SCENES, UNKNOWN,
    bucket_for, record_status,
)


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    xs = sorted(values)
    if len(xs) == 1:
        return float(xs[0])
    k = (len(xs) - 1) * (p / 100.0)
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return float(xs[lo])
    return float(xs[lo] + (xs[hi] - xs[lo]) * (k - lo))


def latency_stats(values: list[float]) -> dict:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0}
    return {
        "n": len(vals),
        "mean_ms": round(sum(vals) / len(vals), 1),
        "p50_ms": round(percentile(vals, 50), 1),
        "p95_ms": round(percentile(vals, 95), 1),
        "p99_ms": round(percentile(vals, 99), 1),
        "max_ms": round(max(vals), 1),
        "min_ms": round(min(vals), 1),
    }


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def normalize_card(s: Any) -> str:
    if s is None:
        return ""
    t = str(s).strip().lower()
    t = t.replace("红色", "红").replace("蓝色", "蓝").replace("黄色", "黄").replace("绿色", "绿")
    t = t.replace("red", "红").replace("blue", "蓝").replace("yellow", "黄").replace("green", "绿")
    t = t.replace(" ", "").replace("色", "")
    return t


def normalize_color(s: Any) -> str:
    if s is None:
        return ""
    t = str(s).strip().upper()
    mapping = {"红": "R", "蓝": "B", "黄": "Y", "绿": "G", "RED": "R", "BLUE": "B", "YELLOW": "Y", "GREEN": "G",
               "红色": "R", "蓝色": "B", "黄色": "Y", "绿色": "G"}
    return mapping.get(t, t)


def normalize_scene(s: Any) -> str:
    if s is None:
        return ""
    return str(s).strip().lower().replace(" ", "_").replace("-", "_")


def parse_countdown(v: Any) -> float | None:
    """Normalise a probe countdown value (number or mm:ss string) to seconds."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s or normalize_card(s) == UNKNOWN:
        return None
    if ":" in s:
        parts = s.split(":")
        try:
            if len(parts) == 2:
                return float(int(parts[0]) * 60 + int(parts[1]))
            if len(parts) == 3:
                return float(int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]))
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def _definite(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, str) and (v.strip() == "" or v.strip().lower() == UNKNOWN):
        return False
    return True


def _numbered(p: dict) -> str:
    """Insert a compact scored-n marker into an accuracy value for JSON."""
    return ""


def evaluate_row(row: dict, gt: dict | None) -> dict:
    """Attach correctness flags for one prediction row (crop-pixel mapping).

    A flag is only attached when the corresponding ground-truth value is
    definite; partial annotations therefore contribute per metric rather than
    being silently counted as wrong.
    """
    ev: dict[str, Any] = {
        "parse_ok": not (row["action_kind"] == "N" and row.get("parse_note")),
        "annotated": bool(gt and gt.get("annotated_by") == "human"),
    }
    if not ev["annotated"]:
        return ev
    gtk = gt.get("gt_action_kind")
    if gtk in ACTION_KINDS:
        # A malformed output that the strict parser records as N (with parse_note)
        # must never count as a correct "N" action just because GT is N.
        ev["kind_ok"] = bool(ev["parse_ok"]) and row["action_kind"] == gtk
    if gtk in COLOR_KINDS and gt.get("gt_color") in COLORS:
        ev["color_ok"] = normalize_color(row.get("color")) == normalize_color(gt.get("gt_color"))
    if gtk in COORD_KINDS and (gt.get("clickable_boxes") or []):
        if row.get("x_crop") is None or row.get("y_crop") is None:
            ev["coord_hit"] = False
        else:
            x, y = row["x_crop"], row["y_crop"]
            ev["coord_hit"] = any(
                int(b["x"]) <= x < int(b["x"]) + int(b["w"]) and int(b["y"]) <= y < int(b["y"]) + int(b["h"])
                for b in (gt.get("clickable_boxes") or [])
            )
    return ev


def _acc_block(rows: list[dict]) -> dict:
    ann = [r for r in rows if r.get("annotated")]
    n = len(rows)
    out: dict[str, Any] = {
        "n_requests": n,
        "protocol_compliance": _rate(sum(1 for r in rows if r.get("parse_ok")), n),
        "truncated": sum(1 for r in rows if r.get("finish_reason") == "length"),
        "n_annotated": len(ann),
    }
    kind = [r for r in ann if "kind_ok" in r]
    if kind:
        out["action_type_accuracy"] = _rate(sum(1 for r in kind if r["kind_ok"]), len(kind))
        out["action_type_scored"] = len(kind)
    col = [r for r in ann if "color_ok" in r]
    if col:
        out["color_accuracy"] = _rate(sum(1 for r in col if r["color_ok"]), len(col))
        out["color_scored"] = len(col)
    co = [r for r in ann if "coord_hit" in r]
    if co:
        out["coord_hit_rate"] = _rate(sum(1 for r in co if r["coord_hit"]), len(co))
        out["coord_hit_scored"] = len(co)
    return out


def _multiset(tokens: list[str]) -> Counter:
    return Counter(normalize_card(t) for t in tokens if str(t).strip())


def _probe_metrics_rows(probe_rows: list[dict], annotations: dict[str, dict]) -> dict:
    """Per-variant probe vs human annotation metrics (diagnostic prompt only)."""
    out: dict[str, Any] = {}
    for variant in sorted({r["variant"] for r in probe_rows}):
        rows_all = [r for r in probe_rows if r["variant"] == variant]
        parsed = [r for r in rows_all if r.get("probe_parsed") and isinstance(r.get("probe"), dict)]
        ann_rows = [r for r in rows_all if (annotations.get(r["image_id"]) or {}).get("annotated_by") == "human"]
        block: dict[str, Any] = {
            "n_total": len(rows_all),
            "n_parsed": len(parsed),
            "parse_rate": _rate(len(parsed), len(rows_all)),
            "n_annotated": len(ann_rows),
        }

        def _scored(items: list[tuple[bool, Any]]) -> tuple[float | None, int, dict]:
            n = len(items)
            return (_rate(sum(1 for ok, _ in items if ok), n) if n else None), n, {}

        # top card
        items = []
        for r in parsed:
            gt = annotations.get(r["image_id"]) or {}
            if gt.get("annotated_by") != "human":
                continue
            g = gt.get("top_card")
            if not _definite(g):
                continue
            items.append((normalize_card(r["probe"].get("top_card")) == normalize_card(g), r["image_id"]))
        acc, n, _ = _scored(items)
        block["top_card_accuracy"], block["top_card_scored"] = acc, n

        # effective color
        items = []
        for r in parsed:
            gt = annotations.get(r["image_id"]) or {}
            if gt.get("annotated_by") != "human":
                continue
            g = gt.get("effective_color")
            if not _definite(g) or normalize_color(g) not in COLORS:
                continue
            items.append((normalize_color(r["probe"].get("effective_color")) == normalize_color(g), r["image_id"]))
        acc, n, _ = _scored(items)
        block["effective_color_accuracy"], block["effective_color_scored"] = acc, n

        # countdown (numeric)
        items = []
        for r in parsed:
            gt = annotations.get(r["image_id"]) or {}
            if gt.get("annotated_by") != "human":
                continue
            g = gt.get("countdown_s")
            if not (isinstance(g, (int, float)) and not isinstance(g, bool)):
                continue
            pv = parse_countdown(r["probe"].get("countdown_s"))
            items.append((pv is not None and abs(pv - float(g)) < 1e-6, r["image_id"]))
        acc, n, _ = _scored(items)
        block["countdown_accuracy"], block["countdown_scored"] = acc, n

        # UI state (probe scene vs annotated scene)
        items = []
        for r in parsed:
            gt = annotations.get(r["image_id"]) or {}
            if gt.get("annotated_by") != "human":
                continue
            g = normalize_scene(gt.get("scene"))
            if g not in SCENES:
                continue
            items.append((normalize_scene(r["probe"].get("scene")) == g, r["image_id"]))
        acc, n, _ = _scored(items)
        block["ui_state_accuracy"], block["ui_state_scored"] = acc, n

        # hand count (probe len(hand_cards) vs annotated hand_count)
        items = []
        for r in parsed:
            gt = annotations.get(r["image_id"]) or {}
            if gt.get("annotated_by") != "human":
                continue
            g = gt.get("hand_count")
            if not (isinstance(g, int) and not isinstance(g, bool)):
                continue
            hc = r["probe"].get("hand_cards")
            if not isinstance(hc, list):
                items.append((False, r["image_id"]))
            else:
                items.append((len(hc) == g, r["image_id"]))
        acc, n, _ = _scored(items)
        block["hand_count_accuracy"], block["hand_count_scored"] = acc, n

        # key hand cards (only complete lists)
        exact_items = []
        recalls, precisions = [], []
        for r in parsed:
            gt = annotations.get(r["image_id"]) or {}
            if gt.get("annotated_by") != "human":
                continue
            if gt.get("hand_cards_complete") is not True:
                continue
            cards = gt.get("hand_cards")
            if not isinstance(cards, list) or not cards:
                continue
            pc = r["probe"].get("hand_cards")
            if not isinstance(pc, list):
                exact_items.append((False, r["image_id"]))
                recalls.append(0.0); precisions.append(0.0)
                continue
            gm, pm = _multiset(cards), _multiset(pc)
            inter = sum((gm & pm).values())
            exact_items.append((gm == pm, r["image_id"]))
            recalls.append(inter / len(cards))
            precisions.append(inter / max(1, len(pc)))
        acc, n, _ = _scored(exact_items)
        block["key_hand_cards_exact_accuracy"], block["key_hand_cards_scored"] = acc, n
        block["key_hand_cards_mean_recall"] = round(sum(recalls) / len(recalls), 4) if recalls else None
        block["key_hand_cards_mean_precision"] = round(sum(precisions) / len(precisions), 4) if precisions else None
        out[variant] = block
    return out


def build_summary(pred_rows: list[dict], probe_rows: list[dict], extra_rows: list[dict],
                  annotations: dict[str, dict], cfg, metadata: dict) -> dict:
    variants: dict[str, list[dict]] = defaultdict(list)
    for r in pred_rows:
        variants[r["variant"]].append(r)
    summary: dict[str, Any] = {"metadata": metadata, "variants": {}, "buckets": {}, "state_probe": {}}

    # Annotation progress snapshot (does not alter any annotation).
    root = getattr(cfg, "root", cfg)
    from pathlib import Path
    root = Path(root)
    st_counts = {"unannotated": 0, "partial": 0, "complete": 0}
    for rec in annotations.values():
        st, _e, _m = record_status(root, rec)
        st_counts[st] += 1
    summary["annotation_status"] = {
        "total": len(annotations),
        "unannotated": st_counts["unannotated"],
        "partial": st_counts["partial"],
        "complete": st_counts["complete"],
    }

    budget = float(cfg.benchmark.get("latency_p95_budget_ms", 2500))
    for variant, rows in variants.items():
        lat = latency_stats([r["wall_ms"] for r in rows])
        lat["budget_p95_ms"] = budget
        lat["p95_pass"] = bool(lat.get("p95_ms") is not None and lat["p95_ms"] <= budget)
        extra = [r for r in extra_rows if r["variant"] == variant]
        block = {
            "max_tokens": rows[0]["max_tokens"],
            "image_target": rows[0]["image_target"],
            "sent_sizes": sorted({tuple(r["sent_size"]) for r in rows}),
            "latency": lat,
            "latency_only": latency_stats([r["wall_ms"] for r in extra]),
            "server_prompt_ms": latency_stats([r.get("server_prompt_ms") for r in rows if r.get("server_prompt_ms") is not None]),
            "server_predicted_ms": latency_stats([r.get("server_predicted_ms") for r in rows if r.get("server_predicted_ms") is not None]),
            "prompt_tokens": latency_stats([r.get("prompt_tokens") for r in rows if r.get("prompt_tokens") is not None]),
            "accuracy": _acc_block(rows),
        }
        summary["variants"][variant] = block

    # Stratified by hand-count bucket (annotated only).
    bucket_rows: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in pred_rows:
        if not r.get("annotated"):
            continue
        gt = annotations.get(r["image_id"])
        b = bucket_for((gt or {}).get("hand_count")) or "unknown"
        bucket_rows[r["variant"]][b].append(r)
    for variant, by_b in bucket_rows.items():
        summary["buckets"][variant] = {b: _acc_block(rows) for b, rows in sorted(by_b.items())}

    if probe_rows:
        summary["state_probe"] = _probe_metrics_rows(probe_rows, annotations)
    return summary


def _fmt_acc_row(name: str, a: dict) -> str:
    def cell(acc_key: str, n_key: str) -> str:
        v = a.get(acc_key)
        if v is None:
            return "n/a"
        return f"{_pct(v)} ({a.get(n_key, 0)})"
    return (f"| {name} | {a['n_requests']} | {_pct(a.get('protocol_compliance'))} | {a.get('truncated', 0)} | "
            f"{a.get('n_annotated', 0)} | {cell('action_type_accuracy', 'action_type_scored')} | "
            f"{cell('color_accuracy', 'color_scored')} | {cell('coord_hit_rate', 'coord_hit_scored')} |")


def _fmt_lat_row(name: str, l: dict) -> str:
    if not l or not l.get("n"):
        return f"| {name} | 0 | - | - | - | - | - | - | - |"
    return (f"| {name} | {l['n']} | {l['p50_ms']:.1f} | {l['p95_ms']:.1f} | {l['p99_ms']:.1f} | {l['max_ms']:.1f} | "
            f"{l['mean_ms']:.1f} | {l.get('p95_pass', 'n/a') if isinstance(l.get('p95_pass'), str) else ('PASS' if l.get('p95_pass') else 'FAIL' if 'p95_pass' in l else 'n/a')} |")


def _acc_n_cell(acc: float | None, n: int) -> str:
    return "n/a" if acc is None else f"{_pct(acc)} ({n})"


def render_markdown(summary: dict) -> str:
    md = []
    m = summary.get("metadata", {})
    md.append("# Phase 1 Offline Validation Report")
    md.append("")
    md.append(f"- Run ID: `{m.get('run_id', '')}`")
    md.append(f"- Generated: {m.get('generated_at', '')}")
    md.append(f"- Server: `{m.get('base_url', '')}`  |  model alias: `{m.get('model', '')}`")
    md.append(f"- Dataset: {m.get('n_images', 0)} images ({m.get('n_annotated', 0)} human-annotated)")
    st = summary.get("annotation_status")
    if st:
        md.append(f"- Annotation status now: {st.get('complete', 0)} complete / {st.get('partial', 0)} partial / "
                  f"{st.get('unannotated', 0)} unannotated (total {st.get('total', 0)})")
    md.append(f"- Note: {m.get('note', '')}")
    md.append("")
    md.append("## Latency (warm server, wall time per HTTP request)")
    md.append("")
    md.append("| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms | P95 budget |")
    md.append("|:--|--:|--:|--:|--:|--:|--:|:--|")
    for name, b in summary["variants"].items():
        md.append(_fmt_lat_row(name, b["latency"]))
        md.append("")
    md.append("Budget: P95 ≤ " + str(next(iter(summary["variants"].values()))["latency"]["budget_p95_ms"] if summary["variants"] else "") + " ms (PROJECT_SPEC.md §7.4).")
    md.append("")
    if any((b.get("latency_only") or {}).get("n") for b in summary["variants"].values()):
        md.append("### Latency-only repeats (excluded from recognition samples)")
        md.append("")
        md.append("| Variant | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |")
        md.append("|:--|--:|--:|--:|--:|--:|--:|")
        for name, b in summary["variants"].items():
            l = b.get("latency_only") or {}
            if l.get("n"):
                md.append(f"| {name} | {l['n']} | {l['p50_ms']:.1f} | {l['p95_ms']:.1f} | {l['p99_ms']:.1f} | {l['max_ms']:.1f} | {l['mean_ms']:.1f} |")
        md.append("")
    md.append("### Server-side timing split")
    md.append("")
    md.append("| Variant | prompt tokens (mean) | prompt_ms P50/P95 | predicted_ms P50/P95 |")
    md.append("|:--|--:|--:|--:|")
    for name, b in summary["variants"].items():
        pt = b.get("prompt_tokens", {})
        pm = b.get("server_prompt_ms", {})
        pr = b.get("server_predicted_ms", {})
        md.append(f"| {name} | {pt.get('mean_ms', 'n/a')} | {pm.get('p50_ms', '-')}/{pm.get('p95_ms', '-')} | {pr.get('p50_ms', '-')}/{pr.get('p95_ms', '-')} |")
    md.append("")
    md.append("## Accuracy (against human annotations only; `(n)` = scored samples)")
    md.append("")
    md.append("| Variant | Requests | Protocol compliance | Truncated | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |")
    md.append("|:--|--:|--:|--:|--:|--:|--:|--:|")
    for name, b in summary["variants"].items():
        md.append(_fmt_acc_row(name, b["accuracy"]))
    md.append("")
    md.append("`n/a` = no scored sample (n=0) for that metric; a metric is scored only on records whose "
             "corresponding annotation field is filled and definite (`unknown` is not scored).")
    md.append("")
    md.append("## Accuracy by hand-count bucket")
    md.append("")
    md.append("| Variant | Bucket | Requests | Protocol compliance | Annotated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |")
    md.append("|:--|:--|--:|--:|--:|--:|--:|--:|")
    for variant, by_b in summary.get("buckets", {}).items():
        for b, a in by_b.items():
            md.append(_fmt_acc_row(f"{variant} / {b}", a))
    md.append("")
    if summary.get("state_probe"):
        md.append("## State probe / card decomposition (diagnostic prompt only; against human annotations)")
        md.append("")
        md.append("| Variant | Parsed (rate) | Annotated | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Key cards recall / precision |")
        md.append("|:--|--:|--:|--:|--:|--:|--:|--:|--:|:--|")
        for v, s in summary["state_probe"].items():
            kc = "n/a"
            if s.get("key_hand_cards_mean_recall") is not None:
                kc = f"{s['key_hand_cards_mean_recall'] * 100:.1f}% / {s['key_hand_cards_mean_precision'] * 100:.1f}%"
            md.append(f"| {v} | {s['n_parsed']}/{s['n_total']} ({_pct(s.get('parse_rate'))}) | {s['n_annotated']} | "
                      f"{_acc_n_cell(s.get('top_card_accuracy'), s.get('top_card_scored', 0))} | "
                      f"{_acc_n_cell(s.get('effective_color_accuracy'), s.get('effective_color_scored', 0))} | "
                      f"{_acc_n_cell(s.get('countdown_accuracy'), s.get('countdown_scored', 0))} | "
                      f"{_acc_n_cell(s.get('ui_state_accuracy'), s.get('ui_state_scored', 0))} | "
                      f"{_acc_n_cell(s.get('hand_count_accuracy'), s.get('hand_count_scored', 0))} | "
                      f"{_acc_n_cell(s.get('key_hand_cards_exact_accuracy'), s.get('key_hand_cards_scored', 0))} | {kc} |")
        md.append("")
        md.append("Definitions: **UI state** = probe `scene` vs annotated `scene`; **Hand count** = `len(probe.hand_cards)` vs "
                 "annotated `hand_count`; **Key cards** = exact multiset match of normalised `probe.hand_cards` vs annotated "
                 "`hand_cards` only for records with `hand_cards_complete=true` (recall/precision are mean per-image ratios).")
        md.append("")
    md.append("## Notes")
    md.append("")
    for line in summary.get("notes", []):
        md.append(f"- {line}")
    md.append("")
    return "\n".join(md)
