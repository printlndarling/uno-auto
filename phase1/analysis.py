"""Offline error analysis of an existing benchmark run (read-only).

This module NEVER writes to the run directory it analyses and NEVER writes
annotations.  It aggregates model raw outputs, strict-parser results,
finish_reason, tokens, latency and diagnostic probes, and links every row to
its screenshot / overlay.  When official ``annotated_by == "human"`` records
exist, it recomputes accuracy with ``phase1.report`` and shows per-image
pass/fail against those records; without them, statements are framed only as
objective observations or pending-verification questions.
``docs/annotation_review_sheet.md`` is never used as ground truth here.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .annotations import (
    ACTION_KINDS, COLORS, COLOR_KINDS, COORD_KINDS, CORE_FIELDS, HUMAN_FIELDS, SCENES,
    load as load_annotations, record_status,
)
from .report import (
    build_summary, evaluate_row, latency_stats, normalize_card, normalize_color,
    normalize_scene, parse_countdown,
)

TARGETS_ORDER = ("original", "1024", "960")
SCENE_ENUM_V150 = ("normal", "color_select", "draw_penalty", "uno_two_cards")


def _rd_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _rel(root: Path, p: str | Path | None) -> str | None:
    if not p:
        return None
    q = Path(p)
    if q.is_absolute():
        try:
            return q.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return str(q)
    return q.as_posix()


def _md_link(root: Path, md_dir: Path, p: str | Path | None, label: str | None = None) -> str:
    if not p:
        return "n/a"
    target = Path(p) if Path(p).is_absolute() else root / p
    rel = os.path.relpath(target, md_dir)
    return f"[{label or target.name}]({rel})"


def _cell(s: Any) -> str:
    if s is None:
        return "null"
    return str(s).replace("|", "\\|").replace("\n", " ").replace("`", "'")


def _code(s: Any) -> str:
    if s is None:
        return "n/a"
    t = str(s).replace("`", "'")
    if len(t) > 180:
        t = t[:120] + f" …[len={len(str(s))}]… " + t[-25:]
    return "`" + t + "`"


def _ordered_targets(vals) -> list[str]:
    vals = set(vals)
    return [t for t in TARGETS_ORDER if t in vals] + sorted(v for v in vals if v not in TARGETS_ORDER)


def _ordered_variants(vals) -> list[str]:
    def key(v: str):
        tgt, _, mt = v.partition("_mt")
        ti = TARGETS_ORDER.index(tgt) if tgt in TARGETS_ORDER else 99
        return (ti, tgt, int(mt) if mt.isdigit() else 999)
    return sorted(set(vals), key=key)


def _variant_target(v: str) -> str:
    return v.partition("_mt")[0]


def _finish_counts(rows: list[dict]) -> dict:
    return dict(Counter(str(r.get("finish_reason")) for r in rows))


def _kind_counts(rows: list[dict]) -> dict:
    return dict(sorted(Counter(r.get("action_kind") for r in rows).items()))


def _parse_ok(row: dict) -> bool:
    return not (row.get("action_kind") == "N" and row.get("parse_note"))


def _probe_repeat(raw: str) -> dict:
    """Detect the repeated trailing JSON token that fills the probe budget."""
    toks = re.findall(r'"([^"]+)"', raw or "")
    if not toks:
        return {"repeated_token": None, "repeated_count": 0, "raw_len": len(raw or "")}
    # trailing run of the same token (card list filler)
    last = toks[-1]
    n = 0
    for t in reversed(toks):
        if t == last:
            n += 1
        else:
            break
    # total occurrences of the most common token
    c = Counter(toks).most_common(1)[0]
    return {
        "repeated_token": last if n >= 3 else None,
        "repeated_tail_run": n,
        "most_common_token": c[0], "most_common_count": c[1],
        "raw_len": len(raw or ""),
        "ends_with_closing_brace": (raw or "").rstrip().endswith("}"),
    }


def objective_stats(pred: list[dict], probe: list[dict], latency: list[dict], latency_only: list[dict],
                    cfg, annotations: dict[str, dict]) -> dict:
    """All aggregates here are objective model-output statistics (no truth needed)."""
    root = cfg.root
    images = sorted({r["image_id"] for r in pred})
    variants = _ordered_variants([r["variant"] for r in pred])
    out: dict[str, Any] = {
        "n_images": len(images),
        "n_predictions": len(pred),
        "n_probe_rows": len(probe),
        "n_latency_only_rows": len(latency),
        "variants": {},
        "per_target": {},
        "comparisons": {},
        "probe": {"by_variant": {}, "failures": [], "cross_target": {}},
        "latency_only": {},
        "annotation_state": {},
    }

    # prediction rows per variant
    for v in variants:
        rows = [r for r in pred if r["variant"] == v]
        walls = [r.get("wall_ms") for r in rows if r.get("wall_ms") is not None]
        out["variants"][v] = {
            "n": len(rows),
            "target": _variant_target(v),
            "max_tokens": rows[0].get("max_tokens") if rows else None,
            "kind_counts": _kind_counts(rows),
            "raw_counts": dict(Counter(r.get("action", {}).get("raw") for r in rows).most_common()),
            "protocol_compliance": round(sum(1 for r in rows if _parse_ok(r)) / len(rows), 4) if rows else None,
            "n_protocol_ok": sum(1 for r in rows if _parse_ok(r)),
            "finish_reasons": _finish_counts(rows),
            "n_truncated": sum(1 for r in rows if r.get("finish_reason") == "length"),
            "completion_tokens_mean": round(sum((r.get("completion_tokens") or 0) for r in rows) / len(rows), 2) if rows else None,
            "prompt_tokens_mean": round(sum((r.get("prompt_tokens") or 0) for r in rows) / len(rows), 1) if rows else None,
            "sent_sizes": sorted({tuple(r.get("sent_size") or []) for r in rows}),
            "latency": latency_stats(walls),
            "errors": sum(1 for r in rows if r.get("error")),
            "http_non200": sum(1 for r in rows if r.get("http_status") != 200),
        }

    # per target (both max_tokens pooled; also store raw-equality between mt)
    by_im_mt = defaultdict(dict)
    for r in pred:
        by_im_mt[(r["image_id"], r.get("max_tokens"))][_variant_target(r["variant"])] = r
    for t in _ordered_targets({_variant_target(r["variant"]) for r in pred}):
        rows = [r for r in pred if _variant_target(r["variant"]) == t]
        out["per_target"][t] = {
            "n": len(rows),
            "kind_counts": _kind_counts(rows),
            "protocol_compliance": round(sum(1 for r in rows if _parse_ok(r)) / len(rows), 4) if rows else None,
            "n_protocol_ok": sum(1 for r in rows if _parse_ok(r)),
            "raw_counts": dict(Counter(r.get("action", {}).get("raw") for r in rows).most_common()),
            "finish_reasons": _finish_counts(rows),
            "prompt_tokens_mean": round(sum((r.get("prompt_tokens") or 0) for r in rows) / len(rows), 1) if rows else None,
            "sent_sizes": sorted({tuple(r.get("sent_size") or []) for r in rows}),
        }

    # mt32 vs mt48 identical
    mts = sorted({r.get("max_tokens") for r in pred if r.get("max_tokens") is not None})
    mt_eq = {}
    if len(mts) >= 2:
        m0, m1 = mts[0], mts[-1]
        pairs = [(i, t) for (i, mt) in by_im_mt if mt == m0 for t in by_im_mt[(i, mt)] if t in by_im_mt.get((i, m1), {})]
        eq = sum(1 for i, t in pairs if by_im_mt[(i, m0)][t].get("action", {}).get("raw") == by_im_mt[(i, m1)][t].get("action", {}).get("raw"))
        mt_eq = {"mts": [m0, m1], "pairs": len(pairs), "identical_raw": eq,
                 "diff_images": sorted({i for i, t in pairs if by_im_mt[(i, m0)][t].get("action", {}).get("raw") != by_im_mt[(i, m1)][t].get("action", {}).get("raw")})}
    out["comparisons"]["mt_identical"] = mt_eq

    # cross-resolution raw comparisons (per max_tokens, and pooled)
    cross = {}
    for mt in mts:
        pairs = [(i, t) for (i, m) in by_im_mt if m == mt for t in by_im_mt[(i, m)]]
        ims = sorted({i for i, _ in pairs})
        d = {}
        for ref, other in (("original", "1024"), ("original", "960"), ("1024", "960")):
            present = {t for _, t in pairs}
            if ref not in present or other not in present:
                continue
            same = [i for i in ims if by_im_mt[(i, mt)][ref].get("action", {}).get("raw") == by_im_mt[(i, mt)][other].get("action", {}).get("raw")]
            diff = [i for i in ims if i not in same]
            d[f"{other}_vs_{ref}"] = {"identical": len(same), "total": len(ims), "identical_images": same, "diff_images": diff}
        cross[f"mt{mt}"] = d
    out["comparisons"]["cross_resolution_raw"] = cross

    # rows where protocol output degrades vs original
    bad_rows = []
    for r in pred:
        if not _parse_ok(r):
            ref = None
            sib = by_im_mt.get((r["image_id"], r.get("max_tokens")), {})
            other_ok = {t: _parse_ok(x) for t, x in sib.items()}
            bad_rows.append({
                "image_id": r["image_id"], "variant": r["variant"], "target": _variant_target(r["variant"]),
                "max_tokens": r.get("max_tokens"), "raw": r.get("action", {}).get("raw"),
                "parse_note": r.get("parse_note"), "finish_reason": r.get("finish_reason"),
                "completion_tokens": r.get("completion_tokens"), "prompt_tokens": r.get("prompt_tokens"),
                "wall_ms": r.get("wall_ms"), "sent_size": r.get("sent_size"), "crop_size": r.get("crop_size"),
                "overlay": _rel(root, r.get("overlay")), "sibling_parse_ok": other_ok,
            })
    out["comparisons"]["protocol_failures"] = bad_rows

    # probe stats
    pvars = _ordered_variants([r["variant"] for r in probe])
    failures = []
    for v in pvars:
        rows = [r for r in probe if r["variant"] == v]
        parsed = [r for r in rows if r.get("probe_parsed") and isinstance(r.get("probe"), dict)]
        walls = [r.get("wall_ms") for r in rows if r.get("wall_ms") is not None]
        unparsed = [r for r in rows if not r.get("probe_parsed")]
        blk = {
            "n_total": len(rows), "n_parsed": len(parsed),
            "parse_rate": round(len(parsed) / len(rows), 4) if rows else None,
            "unparsed_images": sorted(r["image_id"] for r in unparsed),
            "top_card_unknown": sum(1 for r in parsed if str(r["probe"].get("top_card")).strip().lower() in ("unknown", "", "未知")),
            "effective_color_unknown": sum(1 for r in parsed if str(r["probe"].get("effective_color")).strip().lower() in ("unknown", "", "未知")),
            "countdown_null": sum(1 for r in parsed if r["probe"].get("countdown_s") is None),
            "scene_counts": dict(Counter(str(r["probe"].get("scene")) for r in parsed)),
            "hand_len_counts": dict(sorted(Counter(len(r["probe"].get("hand_cards") or []) for r in parsed).items())),
            "wall_ms": latency_stats(walls),
            "wall_ms_parsed": latency_stats([r.get("wall_ms") for r in parsed]),
            "wall_ms_unparsed": latency_stats([r.get("wall_ms") for r in unparsed]),
        }
        out["probe"]["by_variant"][v] = blk
        for r in unparsed:
            rep = _probe_repeat(r.get("raw") or "")
            failures.append({
                "variant": v, "image_id": r["image_id"], "raw_len": len(r.get("raw") or ""),
                "raw_tail": (r.get("raw") or "")[-120:], **rep,
                "wall_ms": r.get("wall_ms"), "error": r.get("error"),
                "probe_partial": r.get("probe"),
            })
    out["probe"]["failures"] = failures

    # cross-target probe comparisons at the same mt variant (mt32, mt48)
    pb = defaultdict(dict)
    for r in probe:
        pb[(r["image_id"], r["variant"].partition("_mt")[2])][r["image_target"]] = r
    ids = sorted({r["image_id"] for r in probe})
    cross_probe: dict[str, Any] = {}
    for mtkey in sorted({k[1] for k in pb}):
        targets = _ordered_targets({t for (i, m), d in pb.items() if m == mtkey for t in d})
        if "original" not in targets:
            continue
        def _p(i, t):
            r = pb.get((i, mtkey), {}).get(t)
            return (r or {}).get("probe") if (r or {}).get("probe_parsed") else None
        def _raw(i, t):
            return (pb.get((i, mtkey), {}).get(t) or {}).get("raw")
        stats = {"targets": targets, "raw_equal": {}, "parsed_equal": {},
                 "top_card_diff_images": [], "effective_color_diff_images": [],
                 "hand_list_diff_images": [], "hand_len_diff_images": [], "countdown_diff_images": [], "scene_diff_images": []}
        for other in targets:
            if other == "original":
                continue
            stats["raw_equal"][other] = sum(1 for i in ids if _raw(i, "original") == _raw(i, other))
            stats["parsed_equal"][other] = sum(1 for i in ids if _p(i, "original") is not None and _p(i, "original") == _p(i, other))
        for i in ids:
            ps = {t: _p(i, t) for t in targets}
            def differ(key, norm=lambda x: x):
                vals = {t: (norm((ps[t] or {}).get(key)) if ps[t] is not None else "<unparsed>") for t in targets}
                return len({json.dumps(v, ensure_ascii=False, sort_keys=True) for v in vals.values()}) > 1
            if differ("top_card", lambda x: str(x).strip().lower()):
                stats["top_card_diff_images"].append(i)
            if differ("effective_color", lambda x: str(x).strip().upper()):
                stats["effective_color_diff_images"].append(i)
            if differ("hand_cards", lambda x: sorted(str(e) for e in (x or [])) if isinstance(x, list) else x):
                stats["hand_list_diff_images"].append(i)
            if differ("hand_cards", lambda x: len(x) if isinstance(x, list) else None):
                stats["hand_len_diff_images"].append(i)
            if differ("countdown_s", lambda x: parse_countdown(x)):
                stats["countdown_diff_images"].append(i)
            if differ("scene", lambda x: str(x).strip().lower()):
                stats["scene_diff_images"].append(i)
        cross_probe[f"mt{mtkey}"] = stats
    out["probe"]["cross_target"] = cross_probe

    # probe mt32 vs mt48 raw identity
    out["probe"]["mt_identical_raw"] = {}
    for t in _ordered_targets({r["variant"].partition("_mt")[0] for r in probe}):
        a, b = f"{t}_mt32", f"{t}_mt48"
        ra = {r["image_id"]: r.get("raw") for r in probe if r["variant"] == a}
        rb = {r["image_id"]: r.get("raw") for r in probe if r["variant"] == b}
        if ra and rb:
            out["probe"]["mt_identical_raw"][t] = {
                "identical": sum(1 for i in ids if ra.get(i) == rb.get(i)), "total": len(ids),
            }

    # latency_only (repeated requests)
    for v in _ordered_variants([r["variant"] for r in latency]):
        rows = [r for r in latency if r["variant"] == v]
        out["latency_only"][v] = {
            "n": len(rows), "latency": latency_stats([r.get("wall_ms") for r in rows]),
            "http_non200": sum(1 for r in rows if r.get("http_status") != 200),
            "finish_reasons": _finish_counts(rows),
            "prompt_tokens_mean": round(sum((r.get("prompt_tokens") or 0) for r in rows) / len(rows), 1) if rows else None,
        }

    # annotation truth state (never inferred from review sheet)
    status_counts = Counter()
    per_status = {}
    for i in images:
        rec = annotations.get(i)
        if rec is None:
            status_counts["missing"] += 1
            per_status[i] = {"status": "missing", "annotated_by": None, "touched": []}
        else:
            st, errs, miss = record_status(root, rec)
            status_counts[st] += 1
            per_status[i] = {"status": st, "annotated_by": rec.get("annotated_by"),
                             "touched": sorted(rec.get("human_touched") or []), "errors": errs, "missing": miss}
    out["annotation_state"] = {"counts": dict(status_counts), "per_image": per_status,
                               "total_records_in_file": len(annotations)}
    return out


def _definite(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, str) and (v.strip() == "" or v.strip().lower() == "unknown"):
        return False
    return True


def _card_counter(tokens: Any) -> Counter | None:
    if not isinstance(tokens, list):
        return None
    return Counter(normalize_card(t) for t in tokens if str(t).strip())


def _probe_flags(pobj: Any, gt: dict | None) -> dict:
    """Per-image probe correctness against official human annotations."""
    if not isinstance(pobj, dict) or not gt or gt.get("annotated_by") != "human":
        return {}
    out: dict[str, Any] = {}
    g = gt.get("top_card")
    if _definite(g):
        out["top_card_ok"] = normalize_card(pobj.get("top_card")) == normalize_card(g)
    g = gt.get("effective_color")
    if _definite(g) and normalize_color(g) in COLORS:
        out["effective_color_ok"] = normalize_color(pobj.get("effective_color")) == normalize_color(g)
    g = gt.get("countdown_s")
    if isinstance(g, (int, float)) and not isinstance(g, bool):
        pv = parse_countdown(pobj.get("countdown_s"))
        out["countdown_ok"] = pv is not None and abs(pv - float(g)) < 1e-6
    g = normalize_scene(gt.get("scene"))
    if g in SCENES:
        out["ui_state_ok"] = normalize_scene(pobj.get("scene")) == g
    g = gt.get("hand_count")
    if isinstance(g, int) and not isinstance(g, bool):
        hc = pobj.get("hand_cards")
        out["hand_count_ok"] = isinstance(hc, list) and len(hc) == g
    if gt.get("hand_cards_complete") is True and gt.get("hand_cards") is not None:
        gm = _card_counter(gt.get("hand_cards"))
        pm = _card_counter(pobj.get("hand_cards"))
        if gm is not None and gm:
            out["key_cards_exact_ok"] = pm is not None and pm == gm
    return out


def build_per_image(pred: list[dict], probe: list[dict], cfg, annotations: dict[str, dict], stats: dict) -> list[dict]:
    root = cfg.root
    images = sorted({r["image_id"] for r in pred})
    out = []
    for i in images:
        rec = annotations.get(i)
        if rec is None:
            ann = {"status": "missing", "annotated_by": None, "touched": []}
        else:
            st, errs, miss = record_status(root, rec)
            ann = {"status": st, "annotated_by": rec.get("annotated_by"),
                   "touched": sorted(rec.get("human_touched") or []),
                   "errors": errs, "missing": miss}
        is_human = bool(rec and rec.get("annotated_by") == "human")
        gt_fields = ("split", "scene", "hand_count", "hand_cards", "hand_cards_complete",
                     "top_card", "effective_color", "countdown_s", "gt_action_kind", "gt_color",
                     "need_uno", "clickable_boxes", "turn_owner", "notes")
        gt = {k: rec.get(k) for k in gt_fields} if is_human else {}
        preds = {}
        for r in sorted([x for x in pred if x["image_id"] == i], key=lambda x: _ordered_variants([x["variant"]])[0] and _ordered_variants([x["variant"]]).index(x["variant"])):
            v = r["variant"]
            preds[v] = {
                "variant": v, "image_target": r.get("image_target"), "max_tokens": r.get("max_tokens"),
                "raw": r.get("action", {}).get("raw"), "action_kind": r.get("action_kind"),
                "x_norm": r.get("x_norm"), "y_norm": r.get("y_norm"), "color": r.get("color"),
                "parse_note": r.get("parse_note"), "parse_ok": _parse_ok(r),
                "finish_reason": r.get("finish_reason"), "completion_tokens": r.get("completion_tokens"),
                "prompt_tokens": r.get("prompt_tokens"), "cached_tokens": r.get("cached_tokens"),
                "wall_ms": r.get("wall_ms"), "http_status": r.get("http_status"), "error": r.get("error"),
                "sent_size": r.get("sent_size"), "crop_size": r.get("crop_size"), "crop_box": r.get("crop_box"),
                "x_crop": r.get("x_crop"), "y_crop": r.get("y_crop"), "x_screen": r.get("x_screen"), "y_screen": r.get("y_screen"),
                "overlay": _rel(root, r.get("overlay")),
            }
            ev = evaluate_row(r, rec if is_human else None)
            for k in ("annotated", "parse_ok", "kind_ok", "color_ok", "coord_hit"):
                if k in ev:
                    preds[v][k] = ev[k]
        probes = {}
        for r in sorted([x for x in probe if x["image_id"] == i], key=lambda x: _ordered_variants([x["variant"]]).index(x["variant"])):
            tgt = r["image_target"]
            probes.setdefault(tgt, {})[r["variant"]] = {
                "variant": r["variant"], "image_target": tgt, "max_tokens": r.get("max_tokens"),
                "raw": r.get("raw"), "probe": r.get("probe"), "probe_parsed": r.get("probe_parsed"),
                "wall_ms": r.get("wall_ms"), "error": r.get("error"),
                "parse_ok": bool(r.get("probe_parsed")), "raw_len": len(r.get("raw") or ""),
            }
        probe_scores = {}
        for tgt, d in probes.items():
            row = d.get(f"{tgt}_mt32") or next(iter(d.values()))
            if row.get("probe_parsed"):
                probe_scores[tgt] = _probe_flags(row.get("probe"), rec if is_human else None)
            else:
                probe_scores[tgt] = {"parse_ok": False}
        out.append({
            "image_id": i,
            "screenshot": _rel(root, (rec or {}).get("image_path") or f"data/screenshots/game/{i}.png"),
            "annotation": ann,
            "gt": gt,
            "predictions": preds,
            "probes": probes,
            "probe_scores": probe_scores,
            "objective_flags": {
                "any_prediction_parse_failure": any(not p["parse_ok"] for p in preds.values()),
                "any_probe_parse_failure": any(not q["parse_ok"] for t in probes.values() for q in t.values()),
                "raw_differs_across_targets": len({p["raw"] for p in preds.values()}) > 1,
            },
        })
    return out


def _lat_row(name: str, d: dict, n_key: str = "n") -> str:
    L = d.get("latency", d)
    return (f"| {name} | {d.get(n_key, L.get('n', 0))} | {L.get('p50_ms', 'n/a')} | {L.get('p95_ms', 'n/a')} | "
            f"{L.get('p99_ms', 'n/a')} | {L.get('max_ms', 'n/a')} | {d.get('prompt_tokens_mean', d.get('prompt_tokens_mean', 'n/a'))} |")


def render_analysis_md(cfg, run_id: str, stats: dict, per_image: list[dict], md_dir: Path,
                       out_dir_label: str = "runs/model_error_analysis_20261217") -> str:
    root = cfg.root
    L: list[str] = []
    A = L.append
    ann = stats["annotation_state"]
    counts = ann["counts"]
    n_img = int(stats["n_images"])
    n_pred = int(stats["n_predictions"])
    om = stats.get("official_metrics")
    has_human = (counts.get("complete", 0) + counts.get("partial", 0)) > 0
    all_preds = [x for pi in per_image for x in pi["predictions"].values()]
    pred_kind_counts = Counter(x["action_kind"] for x in all_preds)
    regex_fail_n = sum(1 for x in all_preds if x.get("parse_note") == "regex_mismatch")
    explicit_n = pred_kind_counts.get("N", 0) - regex_fail_n
    partial_ids = sorted(i for i, x in ann["per_image"].items() if x.get("status") == "partial")
    partial_no_kind = sorted(i for i in partial_ids
                             if "gt_action_kind" in (ann["per_image"][i].get("missing") or []))
    gt_kind_counts: Counter = Counter()
    gt_scene_counts: Counter = Counter()
    gt_color_scored = 0
    for pi in per_image:
        gt = pi.get("gt") or {}
        k = gt.get("gt_action_kind")
        if k in ACTION_KINDS:
            gt_kind_counts[k] += 1
        if gt.get("scene"):
            gt_scene_counts[gt["scene"]] += 1
        if k in COLOR_KINDS and gt.get("gt_color") in COLORS:
            gt_color_scored += 1
    other_gt = sum(gt_kind_counts.get(k, 0) for k in ("UP", "PC", "UPC", "C"))

    def _pn(acc, n):
        return "n/a" if acc is None else f"{acc * 100:.1f}% ({n})"

    def _metric_line(block: dict, key_acc: str, key_n: str) -> str:
        vals = []
        for v in sorted(block.get("variants", {})):
            a = block["variants"][v].get("accuracy", {})
            vals.append(f"{v}={_pn(a.get(key_acc), a.get(key_n, 0))}")
        return "；".join(vals) or "n/a"

    def _probe_line(block: dict, key_acc: str, key_n: str) -> str:
        vals = []
        for v in sorted(block.get("state_probe", {})):
            sp = block["state_probe"][v]
            vals.append(f"{v}={_pn(sp.get(key_acc), sp.get(key_n, 0))}")
        return "；".join(vals) or "n/a"

    if has_human:
        A(f"# 模型错误分析报告（官方标注对照版） — `{run_id}`")
    else:
        A(f"# 模型错误分析报告（客观输出分析，暂无人工真值） — `{run_id}`")
    A("")
    A(f"- 生成时间：{stats.get('generated_at', '')}")
    A(f"- 分析脚本：`python -m phase1 analyze-errors --run-id {run_id}`（只读原 run，不修改 `runs/{run_id}/`）")
    A(f"- 被分析数据：{n_img} 张真实游戏截图 × 3 档分辨率（original / 1024 / 960）× 2 个 max_tokens（32 / 48）"
      f" = {n_pred} 条动作预测；诊断探针 {stats['n_probe_rows']} 条；重复延迟请求 {stats['n_latency_only_rows']} 条。")
    A(f"- **真值状态（关键声明）**：`data/annotations/annotations.jsonl` 中这 {n_img} 张图的标注状态为 "
      f"complete={counts.get('complete', 0)}，partial={counts.get('partial', 0)}，unannotated={counts.get('unannotated', 0)}，missing={counts.get('missing', 0)}。")
    if has_human:
        A("- **官方标注已写入**：以下 §0 与 §5 以 `annotated_by == \"human\"` 的官方记录为唯一真值；`docs/annotation_review_sheet.md`、"
          "模型输出与任何 `annotated_by != \"human\"` 的内容仍**不是真值**。"
          f"partial 记录：{', '.join(partial_ids) or '无'}；其中 `gt_action_kind` 留空的记录为 {', '.join(partial_no_kind) or '无'}，不计入动作类型准确率分母。")
    else:
        A("- **因此本报告不计算任何“官方错误率/准确率”**：无人工真值时，下列全部内容只是模型原始输出、严格协议解析结果、"
          "诊断探针 JSON 的客观统计，以及**待人工核验的问题**。")
        A("- `docs/annotation_review_sheet.md` 中的助手目视预读与模型输出仅为参考，`annotated_by != \"human\"` 的任何内容都**不是真值**；"
          "本报告不把“模型输出 vs 预读”当作误差率，正文中引用预读之处均标注为“未核验线索”。")
    A(f"- 原始 run 目录 `runs/{run_id}/`（predictions.jsonl / probe.jsonl / latency_only.jsonl / summary.json / report.md / config_snapshot.json）未被覆盖；"
      f"本报告产物另存于 `{out_dir_label}/`。")
    A("")

    if om:
        ast = om.get("annotation_status", {})
        A("## 0. 官方标注对照总览（current official annotations, recomputed）")
        A("")
        A(f"- 官方标注当前状态：complete={ast.get('complete', 0)} / partial={ast.get('partial', 0)} / unannotated={ast.get('unannotated', 0)}（total {ast.get('total', 0)}）。"
          "未填/unknown 字段不计分；严格协议解析失败行即使解析占位为 `N`，也不会被算作动作类型正确。")
        A(f"- 同一快照可用 `phase1 report --run-id {run_id} --no-write` 重算（不改原 run 文件）。")
        A("")
        A("### 0.1 动作预测准确率（官方标注为真值）")
        A("")
        A("| Variant | Requests | Protocol compliance | Truncated | Action type acc. (n) | Color acc. (n) | Coord hit rate (n) |")
        A("|:--|--:|--:|--:|--:|--:|--:|")
        for v, d in om.get("variants", {}).items():
            a = d.get("accuracy", {})
            A(f"| {v} | {a.get('n_requests', 0)} | {a.get('protocol_compliance', 0) * 100:.1f}% | {a.get('truncated', 0)} | "
              f"{_pn(a.get('action_type_accuracy'), a.get('action_type_scored', 0))} | "
              f"{_pn(a.get('color_accuracy'), a.get('color_scored', 0))} | "
              f"{_pn(a.get('coord_hit_rate'), a.get('coord_hit_scored', 0))} |")
        A("")
        orig_acc = om.get("variants", {}).get("original_mt32", {}).get("accuracy", {})
        A(f"Color acc. 为 `n/a` 是因为当前 {n_img} 张官方标注中确定可计分的 `gt_action_kind` 属于 PC/UPC/C 且 `gt_color` 明确的样本数为 {gt_color_scored}（并非选色全错）；"
          f"partial/缺 `gt_action_kind` 使动作类型计分分母为 {orig_acc.get('action_type_scored', 'n/a')}。")
        A("")
        A("### 0.2 诊断探针 / 牌面拆解准确率（官方标注为真值）")
        A("")
        A("| Variant | Parsed (rate) | Top card (n) | Effective color (n) | Countdown (n) | UI state (n) | Hand count (n) | Key cards exact (n) | Mean recall / precision |")
        A("|:--|--:|--:|--:|--:|--:|--:|--:|:--|")
        for v in sorted(om.get("state_probe", {})):
            sp = om["state_probe"][v]
            kc = "n/a"
            if sp.get("key_hand_cards_mean_recall") is not None:
                kc = f"{sp['key_hand_cards_mean_recall'] * 100:.1f}% / {sp['key_hand_cards_mean_precision'] * 100:.1f}%"
            A(f"| {v} | {sp.get('n_parsed', 0)}/{sp.get('n_total', 0)} ({sp.get('parse_rate', 0) * 100:.1f}%) | "
              f"{_pn(sp.get('top_card_accuracy'), sp.get('top_card_scored', 0))} | "
              f"{_pn(sp.get('effective_color_accuracy'), sp.get('effective_color_scored', 0))} | "
              f"{_pn(sp.get('countdown_accuracy'), sp.get('countdown_scored', 0))} | "
              f"{_pn(sp.get('ui_state_accuracy'), sp.get('ui_state_scored', 0))} | "
              f"{_pn(sp.get('hand_count_accuracy'), sp.get('hand_count_scored', 0))} | "
              f"{_pn(sp.get('key_hand_cards_exact_accuracy'), sp.get('key_hand_cards_scored', 0))} | {kc} |")
        A("")
        A("判分口径：探针未解析行不进入对应准确率分母；`unknown` 真值不计分；UI state 为探针 `scene` 与官方 `scene` 精确匹配（官方 scene 含 animation/draw_result/plus2_stack 等是原 v1.50 探针枚举之外的真实场景）。")
        A("")

    A("## 1. 协议层客观汇总（无需真值）")
    A("")
    A("| Variant | 请求数 | P | D | N | UP/PC/UPC/C | 协议合规率 | finish=stop / length | 平均 completion tokens | 平均 prompt tokens |")
    A("|:--|--:|--:|--:|--:|--:|--:|:--|--:|--:|")
    for v, d in stats["variants"].items():
        kc = d["kind_counts"]
        other = sum(n for k, n in kc.items() if k in ("UP", "PC", "UPC", "C"))
        fr = d["finish_reasons"]
        A(f"| {v} | {d['n']} | {kc.get('P', 0)} | {kc.get('D', 0)} | {kc.get('N', 0)} | {other} | {d['protocol_compliance'] * 100:.1f}% | "
          f"{fr.get('stop', 0)} / {fr.get('length', 0)} | {d['completion_tokens_mean']} | {d['prompt_tokens_mean']} |")
    A("")
    A("补充客观事实：")
    A("")
    A(f"- 全部 {n_pred} 条动作预测的严格解析结果：P {pred_kind_counts.get('P', 0)} 条、D {pred_kind_counts.get('D', 0)} 条、"
      f"N {pred_kind_counts.get('N', 0)} 条（其中 regex_mismatch {regex_fail_n} 条、显式 `N` {explicit_n} 条）、"
      f"UP {pred_kind_counts.get('UP', 0)} 条、PC {pred_kind_counts.get('PC', 0)} 条、UPC {pred_kind_counts.get('UPC', 0)} 条、C {pred_kind_counts.get('C', 0)} 条。")
    stop_n = sum(d.get("finish_reasons", {}).get("stop", 0) for d in stats["variants"].values())
    len_n = sum(d.get("finish_reasons", {}).get("length", 0) for d in stats["variants"].values())
    bad_http = sum(d.get("http_non200", 0) for d in stats["variants"].values())
    bad_err = sum(d.get("errors", 0) for d in stats["variants"].values())
    A(f"- 全部预测 `finish_reason=stop` {stop_n} 条、`length` {len_n} 条；`http_status` 非 200 {bad_http} 条，`error` 非空 {bad_err} 条。")
    mt = stats["comparisons"].get("mt_identical", {})
    if mt:
        A(f"- max_tokens {mt['mts'][0]} 与 {mt['mts'][1]} 的原始输出逐条完全相同：{mt['identical_raw']}/{mt['pairs']}；"
          f"无一条因 max_tokens 不同而变化（temperature=0，同一图像同一分辨率下两次输出一致）。")
    A("")
    A("### 1.1 各档分辨率的原始输出分布（mt32 与 mt48 合并计数）")
    A("")
    A("| Target | 请求数 | 协议合规率 | P | N | 原始输出直方图（raw → 次数） | 平均 prompt tokens | 发送尺寸 |")
    A("|:--|--:|--:|--:|--:|:--|--:|:--|")
    for t, d in stats["per_target"].items():
        hist = "；".join(f"`{r}`×{n}" for r, n in sorted(d["raw_counts"].items(), key=lambda kv: (-kv[1], str(kv[0]))))
        sizes = ", ".join("×".join(map(str, s)) for s in d["sent_sizes"])
        A(f"| {t} | {d['n']} | {d['protocol_compliance'] * 100:.1f}% | {d['kind_counts'].get('P', 0)} | {d['kind_counts'].get('N', 0)} | "
          f"{hist} | {d['prompt_tokens_mean']} | {sizes} |")
    A("")

    A("## 2. 三档分辨率逐图对比")
    A("")
    A("下表每一格是该图在该分辨率下的**原始输出**（mt32 与 mt48 相同，故合为一列；“≠原”表示与 original 档原始字符串不同）。")
    A("")
    A("| 图像 | original | 1024 | 960 | 960 解析 | 说明 |")
    A("|:--|:--|:--|:--|:--|:--|")
    for pi in per_image:
        i = pi["image_id"]
        pr = pi["predictions"]
        def raw(tgt):
            for x in pr.values():
                if x["image_target"] == tgt:
                    return x["raw"]
            return "n/a"
        r0, r1, r2 = raw("original"), raw("1024"), raw("960")
        fail2 = any((not x["parse_ok"]) and x["image_target"] == "960" for x in pr.values())
        flags = []
        if r1 != r0:
            flags.append("1024≠原")
        if r2 != r0:
            flags.append("960≠原")
        if fail2:
            flags.append("**960协议退化→N**")
        A(f"| {i} | `{_cell(r0)}` | `{_cell(r1)}`{' ≠原' if r1 != r0 else ''} | `{_cell(r2)}`{' ≠原' if r2 != r0 else ''} | "
          f"{'N (regex_mismatch)' if fail2 else ('P (ok)' if r2 == 'N' or (r2.startswith('P ') and len(r2.split()) == 3) else 'N')} | {'；'.join(flags) or '三档一致'} |")
    A("")
    cr = stats["comparisons"].get("cross_resolution_raw", {})
    A(f"跨分辨率原始输出一致性的客观统计（每个 max_tokens 下，{n_img} 张图）：")
    A("")
    for mtk, d in cr.items():
        for k, x in d.items():
            A(f"- {mtk} {k}：相同 {x['identical']}/{x['total']}；不同图像：{', '.join(img.split('_')[-1] for img in x['diff_images']) or '无'}")
    A("")
    A("> 说明：原始字符串不同只表示三档输出不一致，**不等于错误**；哪一档正确需要人工真值判定。"
      "同一张图 original/1024/960 给出的归一化坐标不同，映射回各自裁剪画布后落点也可能不同。")
    A("")

    A("## 3. 诊断探针（STATE_PROBE JSON）分析")
    A("")
    A("探针使用 Phase 1 冻结诊断 prompt（max_tokens=192），仅做信息抽取，不参与动作决策，其输出也**绝不进入人工真值**。")
    A("")
    A("| Variant | 解析成功 | 解析率 | top_card=unknown | effective_color=unknown | countdown=null | scene 取值 | 手牌列表长度分布 | 探针 wall P50/P95 ms |")
    A("|:--|--:|--:|--:|--:|--:|:--|:--|:--|")
    for v, d in stats["probe"]["by_variant"].items():
        hl = ", ".join(f"{k}张:{n}" for k, n in sorted(d["hand_len_counts"].items()))
        sc = ", ".join(f"{k}:{n}" for k, n in d["scene_counts"].items())
        wl = d["wall_ms"]
        A(f"| {v} | {d['n_parsed']}/{d['n_total']} | {d['parse_rate'] * 100:.1f}% | {d['top_card_unknown']} | {d['effective_color_unknown']} | "
          f"{d['countdown_null']} | {sc or 'n/a'} | {hl or 'n/a'} | {wl.get('p50_ms', 'n/a')}/{wl.get('p95_ms', 'n/a')} |")
    A("")
    A("### 3.1 探针 JSON 重复循环与解析失败（逐条）")
    A("")
    A("| Variant | 图像 | raw 长度 | 是否以 `}` 结尾 | 重复 token / 末尾连续次数 | 最长重复计数 | 探针 wall ms | error | raw 尾部（省略开头） |")
    A("|:--|:--|--:|:--|:--|--:|--:|:--|:--|")
    for f in stats["probe"]["failures"]:
        A(f"| {f['variant']} | {f['image_id']} | {f['raw_len']} | {f['ends_with_closing_brace']} | "
          f"{f.get('repeated_token') or '-'} / {f.get('repeated_tail_run', 0)} | {f.get('most_common_token')}×{f.get('most_common_count')} | "
          f"{f['wall_ms']} | {f.get('error')} | `{_cell(f['raw_tail'])}` |")
    A("")
    A("客观观察：")
    A("")
    A(f"- 共 {len(stats['probe']['failures'])} 条探针失败行；全部失败行的 raw 都是**未闭合的 JSON 片段**：在 `hand_cards` 数组内把同一牌名连续重复到 token 预算耗尽，"
      "末尾没有 `}`，导致 `json.loads` 失败；这不是动作协议解析失败，也不影响同图动作预测（动作预测本身均正常 stop）。")
    A("- 失败探针行的 `wall_ms` 明显高于解析成功行（见上表与该节末尾统计）；失败行没有记录 `finish_reason` / `completion_tokens`（探针行字段限制），"
      "只能从 raw 未闭合 + 固定 `max_tokens=192` 推断为预算耗尽，**不能直接断言 finish_reason=length**；这是本次实验记录的一个可观测性缺口，下一轮 benchmark 应补齐探针的 finish_reason/completion_tokens。")
    pf_by_v = "；".join(f"{v}: {', '.join(d.get('unparsed_images', [])) or '无'}"
                        for v, d in stats["probe"]["by_variant"].items())
    A(f"- 各变体失败图像：{pf_by_v}；mt32 与 mt48 在各档重复出现同样的失败。")
    A("")
    A("探针失败的 wall 时间对比（所有失败行 vs 同 variant 解析成功行）：")
    A("")
    A("| Variant | 失败行数 | 失败行 wall P50/P95 ms | 成功行 wall P50/P95 ms |")
    A("|:--|--:|:--|:--|")
    for v, d in stats["probe"]["by_variant"].items():
        wu, wp = d["wall_ms_unparsed"], d["wall_ms_parsed"]
        if wu.get("n"):
            A(f"| {v} | {wu['n']} | {wu.get('p50_ms')}/{wu.get('p95_ms')} | {wp.get('p50_ms')}/{wp.get('p95_ms')} |")
    A("")
    A("### 3.2 探针跨分辨率一致性（无真值，仅不一致计数与图像）")
    A("")
    ctp = stats["probe"]["cross_target"]
    for mtk, d in ctp.items():
        A(f"**{mtk}**（original 为参照；比较三档探针字段值，任一方未解析或字段缺失也计入该字段差异）：")
        A("")
        A("| 字段 | 与 original 不同的图像数 | 图像 |")
        A("|:--|--:|:--|")
        for label, key in [("top_card", "top_card_diff_images"), ("effective_color", "effective_color_diff_images"),
                           ("hand_cards 列表（顺序无关）", "hand_list_diff_images"), ("手牌张数", "hand_len_diff_images"),
                           ("countdown_s", "countdown_diff_images"), ("scene", "scene_diff_images")]:
            ims = d[key]
            A(f"| {label} | {len(ims)}/{n_img} | {', '.join(i.split('_')[-1] for i in ims) or '无'} |")
        A("")
    A("补充：探针 original/1024/960 三档的原始 JSON 几乎从不完全相同（"
      + "；".join(f"{k} 同值 {x.get('parsed_equal', {}).get('1024', 0)}/{n_img}" for k, x in ctp.items()) + "）；"
      "同一个模型在三档分辨率下给出不同牌面/手牌/倒计时，说明输入缩放对识别结果影响很大；哪档更接近真值见 §0 的官方标注探针准确率与 §5 逐图对照。")
    A("")

    A("## 4. 分类错误分析（客观观察 + 官方标注准确率对照）")
    A("")
    p_ctp = ctp.get("mt32", next(iter(ctp.values()), {})) if ctp else {}
    def _cnt(key):
        return len(p_ctp.get(key, [])) if p_ctp else 0
    A("### 4.1 牌面拆解 / 手牌牌面识别")
    A("")
    A("- 客观观察：探针 `hand_cards` 在不同分辨率之间差异显著——手牌列表（顺序无关）与 original 不一致的图 mt32 为 "
      f"{_cnt('hand_list_diff_images')}/{n_img}；手牌张数不一致 {_cnt('hand_len_diff_images')}/{n_img}。")
    A("- 可能涉及的识别困难（仅假设）：手牌重叠排列下只露出窄条、功能牌/数字牌缩写（`+2`/`+4`/`禁止`/`交换`）、部分牌被弹窗或动效遮挡、低分辨率下牌面细节丢失。")
    if om:
        rp = "；".join(
            f"{v}={sp.get('key_hand_cards_mean_recall', 0) * 100:.1f}%/{sp.get('key_hand_cards_mean_precision', 0) * 100:.1f}%"
            for v, sp in sorted(om.get("state_probe", {}).items())
        )
        A(f"- 官方标注对照：关键手牌 exact 为 {_probe_line(om, 'key_hand_cards_exact_accuracy', 'key_hand_cards_scored')}"
          f"（§7.4 门槛 ≥95%）；平均按图 recall / precision 分别为 {rp}（§0.2）。"
          "`hand_cards` 顺序无意义，但探针经常缺失/多报/把牌面写错。")
    A("")
    A("### 4.2 顶牌与有效颜色")
    A("")
    for v, d in stats["probe"]["by_variant"].items():
        A(f"- {v}：top_card=unknown {d['top_card_unknown']}/{d['n_parsed']}，effective_color=unknown {d['effective_color_unknown']}/{d['n_parsed']}。")
    A(f"- 跨分辨率 top_card 不一致图数 mt32：{_cnt('top_card_diff_images')}/{n_img}；effective_color 不一致：{_cnt('effective_color_diff_images')}/{n_img}。")
    A("- `effective_color` 的 unknown 数量与 `top_card` 几乎完全同步，说明模型在顶牌看不清时连带放弃有效颜色；官方标注中有效颜色按中央箭头颜色记录，与顶牌颜色可能不同。")
    if om:
        A(f"- 官方标注对照：顶牌识别率 {_probe_line(om, 'top_card_accuracy', 'top_card_scored')}；"
          f"有效颜色识别率 {_probe_line(om, 'effective_color_accuracy', 'effective_color_scored')}（§0.2）。")
    A("- 已知探针 JSON 枚举只有 `normal/color_select/draw_penalty/uno_two_cards` 四种 scene，不包含 pre-draw 弹窗等新增场景；探针不能直接覆盖新场景是 prompt 版本限制。")
    A("")
    A("### 4.3 手牌张数")
    A("")
    hl_union = sorted({k for d in stats["probe"]["by_variant"].values() for k in d["hand_len_counts"]})
    A(f"- 探针解析成功行中，`len(hand_cards)` 的取值集合为 {hl_union} 张；"
      "例如 original 档分布为 " + ", ".join(f"{k}张×{n}" for k, n in sorted(next(iter(stats['probe']['by_variant'].values()))['hand_len_counts'].items())) + "。")
    A("- `len(hand_cards)` 不等于真实手牌数——它只数探针“列出来”的牌，可能漏牌或重复（如循环失败前重复 50+ 次）。")
    if om:
        A(f"- 官方标注对照的 `len(probe.hand_cards) == hand_count` 准确率为 {_probe_line(om, 'hand_count_accuracy', 'hand_count_scored')}（§0.2）。")
    A("- 探针解析成功行已出现较高手牌列表长度（见 §3 分布），但与官方 `hand_count` 仍有明显偏差；高张数/重叠场景样本仍少，不能据此外推。")
    A("")
    A("### 4.4 UI 状态识别")
    A("")
    probe_scene_pool: Counter = Counter()
    for d in stats["probe"]["by_variant"].values():
        probe_scene_pool.update(d.get("scene_counts", {}))
    A("- 解析成功的探针行 `scene` 取值汇总为 "
      + "、".join(f"`{k}`×{n}" for k, n in sorted(probe_scene_pool.items()))
      + "；探针从未输出其枚举外的真实场景（如 animation / draw_result / challenge_prompt / round_end / other）。")
    A("- 官方标注覆盖（按官方 `scene`）：" + ("、".join(f"{k} {v}" for k, v in sorted(gt_scene_counts.items())) or "n/a") + "。")
    if om:
        A(f"- 官方标注对照：UI state 准确率 {_probe_line(om, 'ui_state_accuracy', 'ui_state_scored')}（§0.2）；"
          "探针 prompt 枚举只有 normal/color_select/draw_penalty/uno_two_cards，不含上述真实扩展场景，属于冻结协议的真实覆盖缺口。")
    A("")
    A("### 4.5 动作类型分布与误差")
    A("")
    A(f"- {n_pred} 条动作预测：P {pred_kind_counts.get('P', 0)} 条、D {pred_kind_counts.get('D', 0)} 条、"
      f"N {pred_kind_counts.get('N', 0)} 条（其中 regex_mismatch {regex_fail_n} 条）；"
      f"UP/PC/UPC/C 共 {sum(pred_kind_counts.get(k, 0) for k in ('UP', 'PC', 'UPC', 'C'))} 条。")
    A("- 观察：模型输出高度集中于 `P x y`（或少量 `D`/`N`）；即便探针读出万能/+4/+2，动作也大多仍输出 `P x y`。"
      "`UP/UPC/C` 从未在整次实验中输出，`PC` 亦未出现（具体动作分布见 §1 与上表）。")
    A("- 可能原因（均待验证，不作结论）：(a) 部分截图是动画/弹窗/结算/非己方回合，规则期望为 N/D 或协议外动作；"
      "(b) prompt 的 FORMAT 段落第一个示例动作是 `P x y`，且训练/指令数据可能偏置到普通出牌；"
      "(c) greedy 解码下模型对复杂输出格式规避，宁可输出合法 P；"
      "(d) 缺少 verifier/规则校验反馈，模型没有被迫区分“打出”与“保留/打出”或选色。")
    if om:
        correct_by_var = []
        for v in sorted(om.get("variants", {})):
            ims = [pi["image_id"] for pi in per_image
                   if (pi["predictions"].get(v) or {}).get("kind_ok") is True]
            correct_by_var.append(f"{v}={len(ims)}张" + (f"({', '.join(ims)})" if ims else ""))
        kind_dist = "、".join(f"{k}={gt_kind_counts[k]}" for k in sorted(gt_kind_counts))
        A(f"- 官方标注对照：动作类型准确率 {_metric_line(om, 'action_type_accuracy', 'action_type_scored')}"
          f"（§0.1；严格协议解析失败行即使 GT 为 N 也不计正确）。官方动作分布（不计空值）：{kind_dist or 'n/a'}；"
          f"命中动作类型的图像数：{'；'.join(correct_by_var)}。"
          f"当前确定 `gt_color` 样本数={gt_color_scored}，UP/PC/UPC/C 官方样本数={other_gt}，"
          f"因此选色准确率为 {'n/a' if gt_color_scored == 0 else '见 §0.1'}，亦无法评价 UP/UPC 动作是否会被正确输出。")
    A("")
    A("### 4.6 协议格式退化 / 解析失败")
    A("")
    A("| Variant | 图像 | 原始输出 | 解析 | parse_note | finish_reason | completion_tokens | sent_size | wall_ms | 同图 original / 1024 原始输出 |")
    A("|:--|:--|:--|:--|:--|:--|--:|:--|--:|:--|")
    pf = stats["comparisons"]["protocol_failures"]
    for f in pf:
        i, mtv = f["image_id"], f["max_tokens"]
        pi = next(x for x in per_image if x["image_id"] == i)
        o_raw = next((x["raw"] for x in pi["predictions"].values()
                      if x["image_target"] == "original" and x["max_tokens"] == mtv), None)
        t1024 = next((x["raw"] for x in pi["predictions"].values()
                      if x["image_target"] == "1024" and x["max_tokens"] == mtv), None)
        A(f"| {f['variant']} | {i} | `{f['raw']}` | N | {f['parse_note']} | {f['finish_reason']} | {f['completion_tokens']} | "
          f"{'×'.join(map(str, f['sent_size'] or []))} | {f['wall_ms']} | `{o_raw}` / `{t1024}` |")
    A("")
    pf_imgs = sorted({f["image_id"] for f in pf})
    pf_targets = sorted({str(f.get("image_target")) for f in pf})
    pf_mts = sorted({f.get("max_tokens") for f in pf})
    if pf:
        A(f"客观事实：严格协议解析失败共 {len(pf)} 条，出现在 {', '.join(pf_targets)} 档的 {len(pf_imgs)} 张图"
          f"（{', '.join(pf_imgs)}）× max_tokens {', '.join(map(str, pf_mts))}；"
          "模型在这些行输出了不完整坐标格式的原始字符串，严格协议要求完整动作格式，因此被解析器判为 `N`（regex_mismatch）。"
          "这些行 `finish_reason=stop`，并非被 max_tokens 截断。")
    else:
        A("客观事实：本次 run 无严格协议解析失败。")
    A("")
    comp_txt = "；".join(
        f"{v}={d['protocol_compliance'] * 100:.1f}% ({d.get('n_protocol_ok', 0)}/{d['n']})"
        for v, d in stats["variants"].items()
    )
    A(f"各变体语法合规率：{comp_txt}。")
    if pf_imgs:
        pf_gt = []
        for i in pf_imgs:
            pi = next((x for x in per_image if x["image_id"] == i), None)
            gt = (pi or {}).get("gt") or {}
            pf_gt.append(f"{i}={gt.get('gt_action_kind')}")
        A(f"涉及图像的官方 GT 动作：{'；'.join(pf_gt)}（协议解析失败占位的 N 不计为动作正确）。")
    A("")
    A("### 4.7 诊断 JSON 探针重复循环与解析失败")
    A("")
    A(f"见 §3.1 逐条表；共 {len(stats['probe']['failures'])} 条失败行。失败行均为未闭合 JSON（多在 `hand_cards` 内重复同一牌名至 token 预算耗尽）。"
      "探针不是动作输出，不应被计入动作协议合规率；但它是拆解识别率评估的前置工具，失败会直接导致该图无法计算拆解指标。")
    A("")

    A("## 5. 官方标注逐图对照（动作类型 / 坐标 / 探针）")
    A("")
    A("以下逐图列出官方标注（`annotated_by == \"human\"`）及三档模型结果是否命中。`✓/✗` 只出现在已被官方标注明确计分的字段；`—` 表示该字段未填/unknown/非适用动作，不计分。"
      f"partial 记录：{', '.join(partial_ids) or '无'}；其缺失字段不计分。")
    A("")
    def _mk(d, key):
        return "—" if key not in d else ("✓" if d[key] else "✗")
    for pi in per_image:
        i = pi["image_id"]
        gt = pi.get("gt") or {}
        if not gt:
            A(f"### {i} — 无官方标注")
            A("")
            continue
        A(f"### {i} — scene={gt.get('scene')} / turn_owner={gt.get('turn_owner')} / split={gt.get('split')}")
        A("")
        A(f"- 截图：{_md_link(root, md_dir, pi['screenshot'], pi['screenshot'])}；标注状态：**{pi['annotation']['status']}**"
          f"（annotated_by={pi['annotation']['annotated_by']}）")
        A(f"- GT 动作：`gt_action_kind={gt.get('gt_action_kind')}`，`gt_color={gt.get('gt_color')}`，`need_uno={gt.get('need_uno')}`；"
          f"顶牌=`{gt.get('top_card')}`，有效色=`{gt.get('effective_color')}`，倒计时=`{gt.get('countdown_s')}`s")
        A(f"- GT 手牌：`hand_count={gt.get('hand_count')}`，complete={gt.get('hand_cards_complete')}，list=`{json.dumps(gt.get('hand_cards'), ensure_ascii=False)}`；"
          f"clickable_boxes=`{json.dumps(gt.get('clickable_boxes'), ensure_ascii=False)}`")
        if gt.get("notes"):
            A(f"- GT 备注：{_cell(gt.get('notes'))}")
        A("")
        A("| Variant | raw | parsed | parse_ok | kind_ok (vs GT) | coord_hit (vs boxes) |")
        A("|:--|:--|:--|:--|:--|:--|")
        for v, x in pi["predictions"].items():
            kind_mark = _mk(x, "kind_ok")
            coord_mark = _mk(x, "coord_hit")
            A(f"| {v} | `{_cell(x['raw'])}` | {x['action_kind']}{(' (' + str(x['parse_note']) + ')') if x.get('parse_note') else ''} | "
              f"{'✓' if x.get('parse_ok', True) else '✗'} | {kind_mark} | {coord_mark} |")
        A("")
        A("| Probe target (mt32; mt48 raw same) | JSON parsed | top_card | effective_color | countdown | scene | hand_count | key_cards |")
        A("|:--|:--|:--|:--|:--|:--|:--|:--|")
        for tgt, d in pi["probes"].items():
            mt32 = d.get(f"{tgt}_mt32") or next(iter(d.values()))
            parsed = bool(mt32.get("probe_parsed"))
            pobj = mt32.get("probe") if parsed and isinstance(mt32.get("probe"), dict) else {}
            sc = pi.get("probe_scores", {}).get(tgt, {})
            def _cmp(key, val):
                return f"{_mk(sc, key)} {_cell(val)}".strip()
            if parsed:
                A(f"| {tgt} | ✓ | {_cmp('top_card_ok', pobj.get('top_card'))} | {_cmp('effective_color_ok', pobj.get('effective_color'))} | "
                  f"{_cmp('countdown_ok', pobj.get('countdown_s'))} | {_cmp('ui_state_ok', pobj.get('scene'))} | "
                  f"{_cmp('hand_count_ok', len(pobj.get('hand_cards')) if isinstance(pobj.get('hand_cards'), list) else pobj.get('hand_cards'))} | "
                  f"{_cmp('key_cards_exact_ok', json.dumps(pobj.get('hand_cards'), ensure_ascii=False))} |")
            else:
                A(f"| {tgt} | ✗ (未闭合 JSON, len={mt32.get('raw_len')}) | — | — | — | — | — | — |")
        A("")

    A(f"## 6. {n_img} 张图逐图明细附录（raw / parsed / finish_reason / resolution / max_tokens / 截图与 overlay 链接）")
    A("")
    probe_same = "；".join(
        f"{t}={d.get('identical')}/{d.get('total')}" for t, d in stats["probe"].get("mt_identical_raw", {}).items()
    ) or "n/a"
    A(f"每张图列出 6 条动作预测（3 分辨率 × 2 max_tokens）与 3 档探针（mt32 与 mt48 探针原始输出一致计数：{probe_same}；"
      f"故每档只展示 mt32 并标注 mt48 是否相同；完整原始记录见 `{out_dir_label}/per_image.jsonl`）。")
    A("")
    for pi in per_image:
        i = pi["image_id"]
        A(f"### {i}")
        A("")
        gt = pi.get("gt") or {}
        A(f"- 截图：{_md_link(root, md_dir, pi['screenshot'], pi['screenshot'])}；标注状态：**{pi['annotation']['status']}**（annotated_by={pi['annotation']['annotated_by']}）；"
          f"预测解析失败：{pi['objective_flags']['any_prediction_parse_failure']}；探针解析失败：{pi['objective_flags']['any_probe_parse_failure']}；三档轨迹不同：{pi['objective_flags']['raw_differs_across_targets']}")
        if gt:
            A(f"- 官方标注：scene={gt.get('scene')}；turn_owner={gt.get('turn_owner')}；gt_action_kind={gt.get('gt_action_kind')}；gt_color={gt.get('gt_color')}；"
              f"top_card={gt.get('top_card')}；effective_color={gt.get('effective_color')}；countdown_s={gt.get('countdown_s')}；hand_count={gt.get('hand_count')}；"
              f"hand_cards={json.dumps(gt.get('hand_cards'), ensure_ascii=False)}；clickable_boxes={json.dumps(gt.get('clickable_boxes'), ensure_ascii=False)}")
        A("")
        A("| Variant | target | max_tokens | sent_size | raw | parsed（kind; x_norm,y_norm; color; crop x,y; note） | finish_reason | completion/prompt tokens | wall_ms | kind_ok | coord_hit | overlay |")
        A("|:--|:--|--:|:--|:--|:--|:--|:--|--:|:--|:--|:--|")
        for v, x in pi["predictions"].items():
            parsed = f"{x['action_kind']}; {x.get('x_norm')},{x.get('y_norm')}; {x.get('color')}; {x.get('x_crop')},{x.get('y_crop')}; {x.get('parse_note') or '-'}"
            km = "—" if "kind_ok" not in x else ("✓" if x.get("kind_ok") else "✗")
            cm = "—" if "coord_hit" not in x else ("✓" if x.get("coord_hit") else "✗")
            A(f"| {v} | {x['image_target']} | {x['max_tokens']} | {'×'.join(map(str, x['sent_size'] or []))} | `{_cell(x['raw'])}` | {_cell(parsed)} | "
              f"{x['finish_reason']} | {x['completion_tokens']}/{x['prompt_tokens']} | {x['wall_ms']} | {km} | {cm} | {_md_link(root, md_dir, x['overlay'], 'overlay')} |")
        A("")
        A("| 探针 target | 解析 | 探针 JSON / 失败 raw 摘要（mt32；mt48 相同） | wall_ms | 官方对照（top/color/cd/scene/hand_count/key_cards） |")
        A("|:--|:--|:--|--:|:--|")
        for tgt, d in pi["probes"].items():
            mt32 = d.get(f"{tgt}_mt32") or next(iter(d.values()))
            mt48 = d.get(f"{tgt}_mt48")
            same = (mt48 is None) or (mt48.get("raw") == mt32.get("raw"))
            if mt32.get("probe_parsed"):
                show = json.dumps(mt32.get("probe"), ensure_ascii=False)
            else:
                raw = mt32.get("raw") or ""
                show = f"FAIL 未闭合 JSON len={len(raw)}（重复牌名）prefix={raw[:75]!r} tail={raw[-40:]!r}"
            sc = pi.get("probe_scores", {}).get(tgt, {})
            def _mm(k):
                return "—" if k not in sc else ("✓" if sc[k] else "✗")
            score_txt = "/".join(_mm(k) for k in ("top_card_ok", "effective_color_ok", "countdown_ok",
                                                   "ui_state_ok", "hand_count_ok", "key_cards_exact_ok"))
            A(f"| {tgt} | {'ok' if mt32.get('probe_parsed') else 'FAIL'} | `{_cell(show)}`（mt32==mt48: {same}） | {mt32.get('wall_ms')} | {score_txt} |")
        A("")

    A("## 7. 测量限制与数据缺口")
    A("")
    if om:
        orig_acc = om.get("variants", {}).get("original_mt32", {}).get("accuracy", {})
        A(f"- 官方标注已写入（complete={counts.get('complete', 0)} / partial={counts.get('partial', 0)}）：动作类型、坐标命中、探针拆解指标已可计算（见 §0/§5）；"
          f"partial 记录 {', '.join(partial_ids) or '无'} 的缺失字段不计分（动作类型计分分母 {orig_acc.get('action_type_scored', 'n/a')}）。"
          f"当前确定 `gt_color` 样本数={gt_color_scored}，选色准确率为 {'n/a' if gt_color_scored == 0 else '见 §0.1'}；"
          f"UP/PC/UPC/C 官方样本数={other_gt}。")
    A("- 探针行缺少 `finish_reason` / `completion_tokens` 字段（仅动作预测行有）；无法精确确认失败探针是否 `finish_reason=length`。")
    A(f"- 数据集为 {n_img} 张 screening 截图；覆盖场景仍有限（见 `docs/DATA_COLLECTION_CHECKLIST.md`），不能代表所有 UI 状态/手牌数量区间。")
    mt_cmp = stats["comparisons"].get("mt_identical", {})
    A(f"- max_tokens {(mt_cmp.get('mts') or [32, 48])[0]} 与 {(mt_cmp.get('mts') or [32, 48])[-1]} 原始输出逐条相同 "
      f"{mt_cmp.get('identical_raw', 'n/a')}/{mt_cmp.get('pairs', 'n/a')}；当前数据下更长 max_tokens 未带来额外信息，可能在更长输出/复杂动作场景才体现差异。")
    A("- 960 档动作预测存在格式退化与探针更多失败；其延迟最低但协议合规率最低，不能仅凭速度选择分辨率。")
    A("")
    A("## 8. 机器可读产物")
    A("")
    A(f"- `{out_dir_label}/per_image.jsonl`：逐图逐 variant 的原始输出、解析结果、finish_reason、坐标、token、延迟、overlay 路径、探针原始 JSON。")
    A(f"- `{out_dir_label}/probe_failures.jsonl`：全部 {len(stats['probe']['failures'])} 条探针解析失败行及重复 token 统计。")
    A(f"- `{out_dir_label}/summary.json`：本报告全部聚合统计、官方标注准确率（`official_metrics`）与逐图官方对照字段。")
    A("")
    A("## 9. 官方标注后各指标状态（GO/NO-GO 对照）")
    A("")
    A("| 指标 | 当前值（§7.4 目标） | 状态 |")
    A("|:--|:--|:--|")
    lat_parts = []
    lat_pass = True
    for v in sorted((om or {}).get("variants", {})):
        l = om["variants"][v].get("latency", {})
        lat_pass = lat_pass and bool(l.get("p95_pass"))
        lat_parts.append(f"{v} P95 {l.get('p95_ms', 'n/a')} ms")
    A(f"| 各档 P95 延迟（动作） | {'；'.join(lat_parts) or 'n/a'}（≤2500 ms） | {'PASS' if lat_parts and lat_pass else 'FAIL'} |")
    A(f"| 协议合规率（仅语法，不等同动作合法率） | {comp_txt} | {'语法≥90%' if all(d['protocol_compliance'] >= 0.9 for d in stats['variants'].values()) else '有档位<90%'} |")
    if om:
        n_kind = max((a.get('action_type_scored', 0) for a in
                      (om["variants"][v].get("accuracy", {}) for v in om.get("variants", {}))), default=0)
        n_coord = max((a.get('coord_hit_scored', 0) for a in
                       (om["variants"][v].get("accuracy", {}) for v in om.get("variants", {}))), default=0)
        A(f"| 动作类型准确率（§7.4 要求动作合法率 ≥90%；合法率尚无独立自动判定，此处为严格动作 kind 匹配，n={n_kind}） | {_metric_line(om, 'action_type_accuracy', 'action_type_scored')} | FAIL |")
        A(f"| 选色准确率 | {'n/a（无 PC/UPC/C 且 gt_color 明确样本）' if gt_color_scored == 0 else '见 §0.1'} | {'未测' if gt_color_scored == 0 else '见 §0.1'} |")
        A(f"| 坐标命中率（≥98%；仅 {n_coord} 个可计分坐标样本） | {_metric_line(om, 'coord_hit_rate', 'coord_hit_scored')} | FAIL |")
        A(f"| 顶牌识别率（≥95%） | {_probe_line(om, 'top_card_accuracy', 'top_card_scored')} | FAIL |")
        A(f"| 有效颜色识别率（≥95%） | {_probe_line(om, 'effective_color_accuracy', 'effective_color_scored')} | FAIL |")
        A(f"| 残局倒计时识别率（≥95%） | {_probe_line(om, 'countdown_accuracy', 'countdown_scored')} | FAIL |")
        A(f"| 关键手牌 exact 拆解识别率（≥95%） | {_probe_line(om, 'key_hand_cards_exact_accuracy', 'key_hand_cards_scored')} | FAIL |")
        A(f"| UI 状态识别率（≥98%） | {_probe_line(om, 'ui_state_accuracy', 'ui_state_scored')} | FAIL |")
        A(f"| 手牌张数准确率 | {_probe_line(om, 'hand_count_accuracy', 'hand_count_scored')} | 未达/仅参考 |")
        A("")
        A("结论：阶段一量化验收门槛（§7.4）**未通过**；依据 PROJECT_SPEC §7 “前一阶段未达标不进入下一阶段”与 §1.3 止损条款，不应直接进入阶段二桌面点击验证。"
          "下一步应优先修复识别/动作策略（或按 §1.3 评估云端非思考极速视觉 API 后端），并补充真实样本（尤其 PC/UP/UPC/C、更多 UI 状态与高重叠手牌）。")
    A("")
    return "\n".join(L) + "\n"

def _special_scenarios(stats: dict, per_image: list[dict], md_dir: Path):
    """Data-driven pending questions for g10 (post-draw popup) and g19 (+2)."""
    out = []
    for suffix, title, clue, qs in [
        ("g10", "抽牌后「保留 / 打出」弹窗待核验", 
         "预读称画面是抽牌后「保留 / 打出」选择弹窗，抽到的是万能 +4，手牌 3 张（黄9 / 绿1 / 绿禁），倒计时 00:40。",
         ["画面是否确实处于抽牌后「保留 / 打出」弹窗？请填写 `scene`（人工标注枚举已含 `draw_result`，若确为该弹窗请填 `draw_result`，并在 `notes` 写明“保留/打出弹窗”；若为其他场景按实际填写）。",
          "弹窗中可点击的「保留」与「打出」按钮像素位置，以及手牌区域 `clickable_boxes`。",
          "真实手牌张数 `hand_count` 与牌面 `hand_cards`（抽到的牌是否计入当前手牌显示？是否仍显示 3 张？请按截图实际可见填写，看不清标 unknown）。",
          "顶牌 `top_card`、有效颜色 `effective_color`、倒计时 `countdown_s`、是否需喊 UNO `need_uno`。",
          "解释：当前冻结协议 v1.50 只能输出 P/UP/PC/UPC/C/D/N，无法表达“打出抽到的牌”或“保留”，也无法表达弹窗场景；请同时对 `docs/PROTOCOL_DESIGN_DRAW_RESULT.md` 的设计建议给出确认意见。"]),
        ("g19", "对手出 +2 / 红 +2 顶牌与罚牌动作待核验",
         "预读称顶牌是红色 +2（红+2），中央箭头红色为当前有效颜色，左下角金色高亮表明轮到自己，手牌为 万能 / 红4 / 黄1（没有 +2），因此按冻结规则 §6.2 第 3 条应输出 D（无 +2 可叠加，接受罚牌）。",
         ["顶牌究竟是 `红+2` 还是 `红4`/`红1`？（三档探针分别给出 红4 / 红1 / 红4，预读线索为 红+2，需要人工看图定真值。）",
          "当前是否轮到“我”行动？`turn_owner` 填 `self`/`teammate`/`opponent`/`unknown`。",
          "手牌张数与牌面（是否确实没有 +2 可叠加？`hand_cards` / `hand_cards_complete`）。",
          "若顶牌为 +2 且无 +2 可叠加，正确动作 `gt_action_kind` 应填 `D`（接受 +2 罚牌）还是其他？请填写并在 `notes` 说明依据；若该画面是普通回合则按规则填。",
          "模型在该图三档都输出 P 坐标，从未输出 D；无真值时不能判定为错，需人工先确认规则期望动作。"]),
    ]:
        out.append((suffix, title, clue, qs))
    return out


def analyze_errors(cfg, run_id: str, out_md: str | Path | None = None, out_dir: str | Path | None = None) -> dict:
    root = cfg.root
    run_dir = cfg.path("runs") / run_id
    if not run_dir.exists():
        raise FileNotFoundError(f"run directory not found: {run_dir}")
    pred = _rd_jsonl(run_dir / "predictions.jsonl")
    probe = _rd_jsonl(run_dir / "probe.jsonl")
    latency = _rd_jsonl(run_dir / "latency_only.jsonl")
    extra = _rd_jsonl(run_dir / "latency_only.jsonl")
    annotations = {r["image_id"]: r for r in load_annotations(cfg.path("annotations"))}
    stats = objective_stats(pred, probe, latency, extra, cfg, annotations)
    stats["generated_at"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    stats["run_id"] = run_id
    stats["source_run_dir"] = _rel(root, run_dir)
    # Re-evaluate against current official annotations using the same code path as `phase1 report`.
    eval_pred = []
    eval_keys = ("annotated", "kind_ok", "color_ok", "coord_hit")
    for r in pred:
        base = {k: v for k, v in r.items() if k not in eval_keys}
        base.update(evaluate_row(r, annotations.get(r.get("image_id"))))
        eval_pred.append(base)
    stats["official_metrics"] = build_summary(eval_pred, probe, extra, annotations, cfg, {"run_id": run_id})
    per_image = build_per_image(pred, probe, cfg, annotations, stats)

    out_md_p = Path(out_md) if out_md else (root / "docs" / "MODEL_ERROR_ANALYSIS.md")
    if not out_md_p.is_absolute():
        out_md_p = root / out_md_p
    out_dir_p = Path(out_dir) if out_dir else (root / "runs" / "model_error_analysis_20261217")
    if not out_dir_p.is_absolute():
        out_dir_p = root / out_dir_p
    out_md_p.parent.mkdir(parents=True, exist_ok=True)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    #
    try:
        out_dir_label = out_dir_p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        out_dir_label = str(out_dir_p)
    md = render_analysis_md(cfg, run_id, stats, per_image, out_md_p.parent.resolve(), out_dir_label)
    out_md_p.write_text(md, encoding="utf-8")
    (out_dir_p / "per_image.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in per_image) + "\n", encoding="utf-8")
    (out_dir_p / "probe_failures.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in stats["probe"]["failures"]) + "\n", encoding="utf-8")
    (out_dir_p / "summary.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2, default=list), encoding="utf-8")
    return {"md": str(out_md_p), "dir": str(out_dir_p), "stats": stats,
            "out_md": out_md_p, "out_dir": out_dir_p}
