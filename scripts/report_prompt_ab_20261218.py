#!/usr/bin/env python3
"""Build paired v1.50 vs tuned prompt evaluation report for the 43-image A/B run."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from legacy.phase1.annotations import record_status
from legacy.phase1.report import (
    evaluate_row, latency_stats, normalize_card, normalize_color,
    normalize_scene, parse_countdown,
)

ROOT = Path(__file__).resolve().parent.parent
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"
RUNS = {
    "v150": ROOT / "runs" / "game_duo_prompt_v150_20261218_v3",
    "tuned": ROOT / "runs" / "game_duo_prompt_tuned_20261218_v3",
}
V2_RUN = ROOT / "runs" / "game_duo_screening_20261218_v2"
OUT = ROOT / "runs" / "game_duo_prompt_ab_20261218_v3"
DOC = ROOT / "docs" / "PROMPT_TUNING_AB_20261218.md"


def jl(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def definite(v):
    if v is None:
        return False
    if isinstance(v, str) and (v.strip() == "" or v.strip().lower() == "unknown"):
        return False
    return True


def pct(n, d):
    return "n/a" if not d else f"{100.0*n/d:.1f}% ({n}/{d})"


def multiset(cards):
    return Counter(normalize_card(x) for x in cards if str(x).strip())


def parse_ok(r):
    return r.get("parse_ok", not (r.get("action_kind") == "N" and r.get("parse_note")))


def arm_action(rows, anns):
    c = Counter()
    by_gt = {"P": [0, 0], "D": [0, 0], "N": [0, 0]}  # correct, total
    pred_counts = {"P": 0, "D": 0, "N": 0}
    partial_pred = Counter()
    errors = []
    for r in rows:
        gt = anns[r["image_id"]]
        gk = gt.get("gt_action_kind")
        ok = parse_ok(r)
        pk = r.get("action_kind")
        pcol = pk if ok else f"PARSE_FAIL({pk})"
        if gk in by_gt:
            c[(gk, pcol)] += 1
            by_gt[gk][1] += 1
            if ok and pk == gk:
                by_gt[gk][0] += 1
            else:
                errors.append(r["image_id"])
            pred_counts[pk] += 1
        else:
            partial_pred[pk] += 1
    coord_scored = [r for r in rows if anns[r["image_id"]].get("gt_action_kind") in ("P", "UP", "PC", "UPC") and (anns[r["image_id"]].get("clickable_boxes") or [])]
    coord_hits = [r["image_id"] for r in coord_scored if r.get("coord_hit") is True]
    per_class_pr = {}
    for cls in ("P", "D", "N"):
        tp = c.get((cls, cls), 0)
        fp = sum(c.get((g, cls), 0) for g in ("P", "D", "N") if g != cls)
        fn = sum(c.get((cls, p), 0) for p in ("P", "D", "N") if p != cls) + sum(n for (g, p), n in c.items() if g == cls and str(p).startswith("PARSE_FAIL"))
        per_class_pr[cls] = {
            "recall": round(tp / by_gt[cls][1], 4) if by_gt[cls][1] else None,
            "precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
            "tp": tp, "fp": fp, "fn": fn,
        }
    return {
        "n": len(rows),
        "parse_ok": sum(1 for r in rows if parse_ok(r)),
        "parse_fail_ids": [r["image_id"] for r in rows if not parse_ok(r)],
        "raw_kind_counts": dict(Counter(r["action_kind"] for r in rows)),
        "scored_pred_counts": pred_counts,
        "partial_pred_counts": dict(partial_pred),
        "correct": sum(v[0] for v in by_gt.values()),
        "scored": sum(v[1] for v in by_gt.values()),
        "per_class": {k: {"correct": v[0], "total": v[1]} for k, v in by_gt.items()},
        "per_class_pr": per_class_pr,
        "confusion": {f"{g}->{p}": n for (g, p), n in sorted(c.items())},
        "coord_scored": len(coord_scored), "coord_hits": len(coord_hits), "coord_hit_ids": coord_hits,
        "errors": errors,
        "http_errors": sum(1 for r in rows if r.get("http_status") != 200 or r.get("error")),
        "truncated": sum(1 for r in rows if r.get("finish_reason") == "length"),
        "stop": sum(1 for r in rows if r.get("finish_reason") == "stop"),
    }


def arm_probe(probe_rows, anns):
    rows = probe_rows
    parsed = [r for r in rows if r.get("probe_parsed") and isinstance(r.get("probe"), dict)]
    top_elig = [r for r in rows if definite(anns[r["image_id"]].get("top_card"))]
    top_canon = [r for r in top_elig if __import__("re").match(r"^(红|黄|蓝|绿)(\d+|Reverse|禁止|\+2)$|^万能$|^万能\+4$", str(anns[r["image_id"]].get("top_card")))]
    ec_elig = [r for r in rows if anns[r["image_id"]].get("effective_color") in ("R", "B", "G", "Y")]
    cd_elig = [r for r in rows if isinstance(anns[r["image_id"]].get("countdown_s"), (int, float)) and not isinstance(anns[r["image_id"]].get("countdown_s"), bool)]
    scene_elig = [r for r in rows if anns[r["image_id"]].get("scene")]
    hc_elig = [r for r in rows if isinstance(anns[r["image_id"]].get("hand_count"), int) and not isinstance(anns[r["image_id"]].get("hand_count"), bool)]
    key_elig = [r for r in rows if anns[r["image_id"]].get("hand_cards_complete") is True and isinstance(anns[r["image_id"]].get("hand_cards"), list) and anns[r["image_id"]].get("hand_cards")]
    def ok_top(r): return r.get("probe_parsed") and normalize_card((r.get("probe") or {}).get("top_card")) == normalize_card(anns[r["image_id"]].get("top_card"))
    def ok_ec(r): return r.get("probe_parsed") and normalize_color((r.get("probe") or {}).get("effective_color")) == normalize_color(anns[r["image_id"]].get("effective_color"))
    def ok_cd(r):
        if not r.get("probe_parsed"): return False
        pv = parse_countdown((r.get("probe") or {}).get("countdown_s"))
        return pv is not None and abs(pv - float(anns[r["image_id"]].get("countdown_s"))) < 1e-6
    def ok_scene(r): return r.get("probe_parsed") and normalize_scene((r.get("probe") or {}).get("scene")) == normalize_scene(anns[r["image_id"]].get("scene"))
    def ok_hc(r):
        hc = (r.get("probe") or {}).get("hand_cards") if r.get("probe_parsed") else None
        return isinstance(hc, list) and len(hc) == anns[r["image_id"]].get("hand_count")
    def ok_key(r):
        pc = (r.get("probe") or {}).get("hand_cards") if r.get("probe_parsed") else None
        return isinstance(pc, list) and multiset(pc) == multiset(anns[r["image_id"]].get("hand_cards"))
    def key_stats(elig):
        recs, precs = [], []
        for r in elig:
            if not r.get("probe_parsed") or not isinstance((r.get("probe") or {}).get("hand_cards"), list):
                recs.append(0.0); precs.append(0.0); continue
            gm, pm = multiset(anns[r["image_id"]].get("hand_cards")), multiset((r.get("probe") or {}).get("hand_cards"))
            inter = sum((gm & pm).values())
            recs.append(inter / len(anns[r["image_id"]].get("hand_cards")))
            precs.append(inter / max(1, len((r.get("probe") or {}).get("hand_cards"))))
        return (round(sum(recs)/len(recs), 4) if recs else None, round(sum(precs)/len(precs), 4) if precs else None)
    def metric(elig, fn):
        cond = [r for r in parsed if r in elig]
        return {
            "ok": sum(1 for r in elig if fn(r)), "cond_ok": sum(1 for r in cond if fn(r)),
            "cond_n": len(cond), "strict_n": len(elig),
            "cond": pct(sum(1 for r in cond if fn(r)), len(cond)),
            "strict": pct(sum(1 for r in elig if fn(r)), len(elig)),
        }
    kr_cond = key_stats([r for r in parsed if r in key_elig])
    kr_strict = key_stats(key_elig)
    return {
        "n_total": len(rows), "n_parsed": len(parsed),
        "parse_rate": pct(len(parsed), len(rows)),
        "parse_fail_ids": [r["image_id"] for r in rows if not r.get("probe_parsed")],
        "loop_failures": [{"image_id": r["image_id"], "raw": r.get("raw")} for r in rows if not r.get("probe_parsed")],
        "top_card": metric(top_elig, ok_top),
        "top_card_canonical": metric(top_canon, ok_top),
        "effective_color": metric(ec_elig, ok_ec),
        "countdown": metric(cd_elig, ok_cd),
        "ui_scene": metric(scene_elig, ok_scene),
        "hand_count": metric(hc_elig, ok_hc),
        "key_cards_exact": metric(key_elig, ok_key),
        "key_cards_recall_precision_cond": kr_cond,
        "key_cards_recall_precision_strict": kr_strict,
        "scene_outputs": dict(Counter((r.get("probe") or {}).get("scene") for r in parsed)),
        "scene_confusion": {f"{g}->{p}": n for (g, p), n in sorted(Counter((anns[r['image_id']].get('scene'), (r.get('probe') or {}).get('scene')) for r in parsed).items())},
        "top_unknown_outputs": sum(1 for r in parsed if (r.get("probe") or {}).get("top_card") == "unknown"),
        "hand_len_diffs": sum(1 for r in parsed if isinstance((r.get("probe") or {}).get("hand_cards"), list) and isinstance(anns[r["image_id"]].get("hand_count"), int) and len(r["probe"]["hand_cards"]) != anns[r["image_id"]]["hand_count"]),
    }


def main():
    anns_list = jl(ANN_PATH)
    anns = {r["image_id"]: r for r in anns_list}
    data = {}
    for arm, rd in RUNS.items():
        preds = jl(rd / "predictions.jsonl")
        probes = jl(rd / "probe.jsonl")
        extra = jl(rd / "latency_only.jsonl")
        # re-evaluate to guard against stale flags
        for r in preds:
            r.update(evaluate_row(r, anns.get(r["image_id"])))
        data[arm] = {
            "run_dir": rd,
            "preds": preds, "probes": probes, "extra": extra,
            "summary": json.loads((rd / "summary.json").read_text(encoding="utf-8")),
            "system_prompt": (rd / "system_prompt.txt").read_text(encoding="utf-8"),
            "probe_prompt": (rd / "probe_prompt.txt").read_text(encoding="utf-8"),
            "action": arm_action(preds, anns),
            "probe": arm_probe(probes, anns),
            "latency": latency_stats([r["wall_ms"] for r in preds]),
            "latency_only": latency_stats([r["wall_ms"] for r in extra]),
            "prompt_ms": latency_stats([r.get("server_prompt_ms") for r in preds if r.get("server_prompt_ms") is not None]),
            "predicted_ms": latency_stats([r.get("server_predicted_ms") for r in preds if r.get("server_predicted_ms") is not None]),
            "prompt_tokens": latency_stats([r.get("prompt_tokens") for r in preds if r.get("prompt_tokens") is not None]),
            "completion_tokens": latency_stats([r.get("completion_tokens") for r in preds if r.get("completion_tokens") is not None]),
        }
    # paired per-image action
    by_arm = {arm: {r["image_id"]: r for r in data[arm]["preds"]} for arm in RUNS}
    by_probe = {arm: {r["image_id"]: r for r in data[arm]["probes"]} for arm in RUNS}
    paired_actions = []
    for img in sorted(anns):
        gt = anns[img]
        a = by_arm["v150"][img]; b = by_arm["tuned"][img]
        gk = gt.get("gt_action_kind")
        def good(r): return parse_ok(r) and r.get("action_kind") == gk if gk else None
        ga, gb = good(a), good(b)
        if gk is None:
            status = "partial_not_scored"
        elif ga and gb:
            status = "both_correct"
        elif not ga and gb:
            status = "improved"
        elif ga and not gb:
            status = "regressed"
        else:
            status = "both_wrong"
        pa, pb = by_probe["v150"][img], by_probe["tuned"][img]
        paired_actions.append({
            "image_id": img, "gt_action_kind": gk, "scene": gt.get("scene"),
            "turn_owner": gt.get("turn_owner"), "hand_count": gt.get("hand_count"),
            "status": status,
            "v150_raw": a.get("action", {}).get("raw"), "v150_kind": a.get("action_kind"),
            "v150_parse_ok": parse_ok(a), "v150_kind_ok": ga, "v150_coord_hit": a.get("coord_hit"),
            "v150_x_norm": a.get("x_norm"), "v150_y_norm": a.get("y_norm"), "v150_x_crop": a.get("x_crop"), "v150_y_crop": a.get("y_crop"),
            "tuned_raw": b.get("action", {}).get("raw"), "tuned_kind": b.get("action_kind"),
            "tuned_parse_ok": parse_ok(b), "tuned_kind_ok": gb, "tuned_coord_hit": b.get("coord_hit"),
            "tuned_x_norm": b.get("x_norm"), "tuned_y_norm": b.get("y_norm"), "tuned_x_crop": b.get("x_crop"), "tuned_y_crop": b.get("y_crop"),
            "v150_probe_parsed": pa.get("probe_parsed"), "v150_probe": pa.get("probe"),
            "tuned_probe_parsed": pb.get("probe_parsed"), "tuned_probe": pb.get("probe"),
        })
    # reproducibility against v2 1024_mt32
    v2p = {r["image_id"]: r for r in jl(V2_RUN / "predictions.jsonl") if r["variant"] == "1024_mt32"}
    repro = {
        "action_raw_identical": sum(1 for i in anns if by_arm["v150"][i]["action"]["raw"] == v2p[i]["action"]["raw"]),
        "action_kind_identical": sum(1 for i in anns if by_arm["v150"][i]["action_kind"] == v2p[i]["action_kind"]),
        "n": len(anns),
    }
    v2pr = {r["image_id"]: r for r in jl(V2_RUN / "probe.jsonl") if r["variant"] == "1024_mt32"}
    repro["probe_raw_identical"] = sum(1 for i in anns if by_probe["v150"][i].get("raw") == v2pr[i].get("raw"))

    hashes = {
        "annotations": sha(ANN_PATH),
        "v150_predictions": sha(RUNS["v150"] / "predictions.jsonl"),
        "tuned_predictions": sha(RUNS["tuned"] / "predictions.jsonl"),
        "v150_probe": sha(RUNS["v150"] / "probe.jsonl"),
        "tuned_probe": sha(RUNS["tuned"] / "probe.jsonl"),
        "v150_config": sha(RUNS["v150"] / "config_snapshot.json"),
        "tuned_config": sha(RUNS["tuned"] / "config_snapshot.json"),
        "v150_system_prompt": sha(RUNS["v150"] / "system_prompt.txt"),
        "tuned_system_prompt": sha(RUNS["tuned"] / "system_prompt.txt"),
        "v150_probe_prompt": sha(RUNS["v150"] / "probe_prompt.txt"),
        "tuned_probe_prompt": sha(RUNS["tuned"] / "probe_prompt.txt"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {
        "generated_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "annotation_counts": dict(Counter(record_status(ROOT, r)[0] for r in anns_list)),
        "hashes": hashes,
        "runs": {arm: {
            "run_id": RUNS[arm].name,
            "latency_base": data[arm]["latency"], "latency_only": data[arm]["latency_only"],
            "prompt_ms": data[arm]["prompt_ms"], "predicted_ms": data[arm]["predicted_ms"],
            "prompt_tokens": data[arm]["prompt_tokens"], "completion_tokens": data[arm]["completion_tokens"],
            "action": data[arm]["action"], "probe": data[arm]["probe"],
        } for arm in RUNS},
        "reproducibility_vs_v2_1024_mt32": repro,
    }
    (OUT / "paired_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(OUT / "paired_predictions.jsonl", "w", encoding="utf-8") as fh:
        for r in paired_actions:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    # full probe side by side
    with open(OUT / "paired_probes.jsonl", "w", encoding="utf-8") as fh:
        for img in sorted(anns):
            gt = anns[img]
            fh.write(json.dumps({
                "image_id": img, "gt_top_card": gt.get("top_card"), "gt_effective_color": gt.get("effective_color"),
                "gt_countdown_s": gt.get("countdown_s"), "gt_scene": gt.get("scene"),
                "gt_hand_count": gt.get("hand_count"), "gt_hand_cards": gt.get("hand_cards"),
                "v150_parsed": by_probe["v150"][img].get("probe_parsed"), "v150_raw": by_probe["v150"][img].get("raw"), "v150_probe": by_probe["v150"][img].get("probe"),
                "tuned_parsed": by_probe["tuned"][img].get("probe_parsed"), "tuned_raw": by_probe["tuned"][img].get("raw"), "tuned_probe": by_probe["tuned"][img].get("probe"),
            }, ensure_ascii=False) + "\n")

    # ---- markdown ----
    md = []
    A = md.append
    A("# 单变量 Prompt 调优配对评测（v1.50 vs tuned，43 张官方标注）")
    A("")
    A("- 日期：2026-12-18；配对 run：`runs/game_duo_prompt_v150_20261218_v3/` 与 `runs/game_duo_prompt_tuned_20261218_v3/`；汇总产物：`runs/game_duo_prompt_ab_20261218_v3/`。")
    A("- 固定条件：**模型、量化、llama.cpp、分辨率 1024×576、`max_tokens=32`、`temperature=0`、`cache_prompt=false`、`--extra-latency 2`、动作协议/解析器、43 条官方人工标注、评分规则全部未改**；唯一变量是 Prompt 文本（动作 System Prompt 与诊断 Probe Prompt），差异见 `docs/PROMPT_DIFF_20261218.md`。")
    A(f"- 标注仍为 36 complete / 7 partial / 0 unannotated（43）；partial 动作不计入 n=36；选色仍因无 PC/UPC/C 样本为 n/a。")
    A(f"- 配置快照哈希一致：v150 `{hashes['v150_config'][:16]}…` / tuned `{hashes['tuned_config'][:16]}…`；与 v2 config 相同（`0f13c88a…`）。")
    A(f"- 复现性：v150 臂与 v2 `1024_mt32` 的 43 条原始动作输出完全相同 {repro['action_raw_identical']}/43，探针原始输出完全相同 {repro['probe_raw_identical']}/43（确定性 greedy 解码验证）。")
    A("")
    A("## 1. 配对结果总览")
    A("")
    A("| 指标 | v1.50 Prompt（配对重跑） | tuned Prompt | 变化 |")
    A("| :--- | --: | --: | --: |")
    a = data["v150"]["action"]; b = data["tuned"]["action"]
    A(f"| 动作类型准确率（n={a['scored']}） | {pct(a['correct'], a['scored'])} | {pct(b['correct'], b['scored'])} | {b['correct']-a['correct']:+d} 条 |")
    A(f"| 协议合规率 | {pct(a['parse_ok'], a['n'])} | {pct(b['parse_ok'], b['n'])} | {b['parse_ok']-a['parse_ok']:+d} 条 |")
    A(f"| 坐标命中率（n={a['coord_scored']}） | {pct(a['coord_hits'], a['coord_scored'])} | {pct(b['coord_hits'], b['coord_scored'])} | {b['coord_hits']-a['coord_hits']:+d} 条 |")
    A(f"| 选色准确率 | n/a | n/a | — |")
    for name, key in [("探针 JSON 解析率", "parse_rate"), ("Top card 当前口径", "top_card"), ("Top card 严格口径", "top_card"),
                      ("有效颜色 当前口径", "effective_color"), ("有效颜色 严格口径", "effective_color"),
                      ("倒计时 当前口径", "countdown"), ("倒计时 严格口径", "countdown"),
                      ("UI 状态 当前口径", "ui_scene"), ("UI 状态 严格口径", "ui_scene"),
                      ("手牌张数 当前口径", "hand_count"), ("手牌张数 严格口径", "hand_count"),
                      ("关键手牌 exact 当前口径", "key_cards_exact"), ("关键手牌 exact 严格口径", "key_cards_exact")]:
        if key == "parse_rate":
            va = data["v150"]["probe"][key]; vb = data["tuned"]["probe"][key]
        else:
            strict = "严格" in name
            va = data["v150"]["probe"][key]["strict" if strict else "cond"]
            vb = data["tuned"]["probe"][key]["strict" if strict else "cond"]
        A(f"| {name} | {va} | {vb} | — |")
    A("")
    A("> 当前口径与 `phase1/report.py` 一致（探针未解析行不进入该字段分母）；严格口径把未解析视为错误并把该字段全部可计分 GT 作分母。Top card 另有标准化单牌子集见 §3。")
    A("")
    A("## 2. 动作类型与混淆矩阵")
    A("")
    for arm, label in [("v150", "v1.50 Prompt"), ("tuned", "tuned Prompt")]:
        x = data[arm]["action"]
        A(f"### {label}")
        A("")
        A(f"- 43 条原始 kind 分布：`{x['raw_kind_counts']}`；协议失败 ID：{x['parse_fail_ids'] or '无'}；HTTP error={x['http_errors']}；stop={x['stop']}/43、length={x['truncated']}。")
        A(f"- scored n={x['scored']}，正确 {x['correct']}；分类别 recall：P {x['per_class']['P']['correct']}/{x['per_class']['P']['total']}，D {x['per_class']['D']['correct']}/{x['per_class']['D']['total']}，N {x['per_class']['N']['correct']}/{x['per_class']['N']['total']}；precision：P {x['per_class_pr']['P']['precision']}，D {x['per_class_pr']['D']['precision']}，N {x['per_class_pr']['N']['precision']}。")
        A(f"- 多数类基线：全预测 N = 27/36 (75.0%)，全预测 P = 6/36 (16.7%)，全预测 D = 3/36 (8.3%)；因此总体 accuracy 必须同时结合 P/D/N 各类 recall 与 precision 解读。partial 7 条预测分布：`{x['partial_pred_counts']}`（不计分）。")
        A("")
        A("| GT \\ 预测 | P | D | N | parse_fail | 合计 |")
        A("| :--- | --: | --: | --: | --: | --: |")
        for g in ("P", "D", "N"):
            vals = [x["confusion"].get(f"{g}->{c}", 0) for c in ("P", "D", "N")]
            pf = sum(n for k, n in x["confusion"].items() if k.startswith(f"{g}->PARSE_FAIL"))
            A(f"| {g} | {vals[0]} | {vals[1]} | {vals[2]} | {pf} | {sum(vals)+pf} |")
        A("")
    A("## 3. 牌面拆解 / UI 状态 / 手牌 / 倒计时（探针）")
    A("")
    A("| 指标 | v1.50 当前 / 严格 | tuned 当前 / 严格 |")
    A("| :--- | --: | --: |")
    for label, key in [("探针解析率", "parse_rate"), ("Top card（全部 definite）", "top_card"), ("Top card（标准单牌子集）", "top_card_canonical"), ("有效颜色", "effective_color"), ("倒计时", "countdown"), ("UI 状态", "ui_scene"), ("手牌张数", "hand_count"), ("关键手牌 exact", "key_cards_exact")]:
        if key == "parse_rate":
            A(f"| {label} | {data['v150']['probe'][key]} | {data['tuned']['probe'][key]} |")
        else:
            va = data["v150"]["probe"][key]; vb = data["tuned"]["probe"][key]
            A(f"| {label} | {va['cond']} / {va['strict']} | {vb['cond']} / {vb['strict']} |")
    A("")
    kr1 = data["v150"]["probe"]["key_cards_recall_precision_cond"]; kr2 = data["tuned"]["probe"]["key_cards_recall_precision_cond"]
    kr1s = data["v150"]["probe"]["key_cards_recall_precision_strict"]; kr2s = data["tuned"]["probe"]["key_cards_recall_precision_strict"]
    A(f"- 关键手牌 mean recall / precision：v1.50 当前 {kr1[0]*100:.1f}% / {kr1[1]*100:.1f}%，严格 {kr1s[0]*100:.1f}% / {kr1s[1]*100:.1f}%；tuned 当前 {kr2[0]*100:.1f}% / {kr2[1]*100:.1f}%，严格 {kr2s[0]*100:.1f}% / {kr2s[1]*100:.1f}%。")
    A(f"- 探针解析失败：v1.50 {len(data['v150']['probe']['parse_fail_ids'])} 行（{', '.join(data['v150']['probe']['parse_fail_ids']) or '无'}）；tuned {len(data['tuned']['probe']['parse_fail_ids'])} 行（{', '.join(data['tuned']['probe']['parse_fail_ids']) or '无'}）。")
    A(f"- UI scene 输出分布：v1.50 `{data['v150']['probe']['scene_outputs']}`；tuned `{data['tuned']['probe']['scene_outputs']}`。")
    A(f"- top_card 输出 unknown 数：v1.50 {data['v150']['probe']['top_unknown_outputs']}；tuned {data['tuned']['probe']['top_unknown_outputs']}。手牌 len!=GT count 的解析行：v1.50 {data['v150']['probe']['hand_len_diffs']}；tuned {data['tuned']['probe']['hand_len_diffs']}。")
    A("")
    A("## 4. 推理耗时")
    A("")
    A("| 臂 | 基础 N=43 P50 / P95 / P99 / Max (ms) | 仅延迟 N=86 P50 / P95 / P99 / Max (ms) | prompt_tokens 均值 | prompt_ms P50/P95 | predicted_ms P50/P95 |")
    A("| :--- | :--- | :--- | --: | --: | --: |")
    for arm, label in [("v150", "v1.50"), ("tuned", "tuned")]:
        l = data[arm]["latency"]; lo = data[arm]["latency_only"]; pm = data[arm]["prompt_ms"]; pr = data[arm]["predicted_ms"]; pt = data[arm]["prompt_tokens"]
        A(f"| {label} | {l['p50_ms']:.1f} / {l['p95_ms']:.1f} / {l['p99_ms']:.1f} / {l['max_ms']:.1f} | {lo['p50_ms']:.1f} / {lo['p95_ms']:.1f} / {lo['p99_ms']:.1f} / {lo['max_ms']:.1f} | {pt.get('mean_ms','n/a')} | {pm['p50_ms']:.1f}/{pm['p95_ms']:.1f} | {pr['p50_ms']:.1f}/{pr['p95_ms']:.1f} |")
    A("")
    A("## 5. 配对逐图变化与具体错误样本")
    A("")
    for status, title in [("improved", "5.1 改善（v1.50 错 → tuned 对）"), ("regressed", "5.2 回归（v1.50 对 → tuned 错）"), ("both_wrong", "5.3 仍错误（两臂都错）"), ("partial_not_scored", "5.4 partial 7 条（不计动作分，仅观察输出变化）")]:
        items = [x for x in paired_actions if x["status"] == status]
        A(f"### {title}（{len(items)} 条）")
        A("")
        if not items:
            A("- 无")
            A("")
            continue
        A("| 图片 ID | GT | scene/turn/hc | v1.50 原始输出 → 解析 | tuned 原始输出 → 解析 | v1.50 kind_ok / coord | tuned kind_ok / coord |")
        A("| :--- | :---: | :--- | :--- | :--- | :--- | :--- |")
        for x in items:
            A(f"| {x['image_id']} | {x['gt_action_kind'] if x['gt_action_kind'] is not None else 'blank(partial)'} | {x['scene']}/{x['turn_owner']}/{x['hand_count']} | `{x['v150_raw']}` → {x['v150_kind']} (ok={x['v150_parse_ok']}) | `{x['tuned_raw']}` → {x['tuned_kind']} (ok={x['tuned_parse_ok']}) | {x['v150_kind_ok']} / {x['v150_coord_hit']} | {x['tuned_kind_ok']} / {x['tuned_coord_hit']} |")
        A("")
    A("### 5.5 坐标命中变化（GT P=6）")
    A("")
    A("- v1.50 命中：" + (", ".join(a for a in data["v150"]["action"]["coord_hit_ids"]) or "无"))
    A("- tuned 命中：" + (", ".join(a for a in data["tuned"]["action"]["coord_hit_ids"]) or "无"))
    A("")
    regs = [x["image_id"] for x in paired_actions if x["status"] == "regressed"]
    imps = [x["image_id"] for x in paired_actions if x["status"] == "improved"]
    pers = [x["image_id"] for x in paired_actions if x["status"] == "both_wrong"]
    A(f"- 改善 ID（{len(imps)}）：{', '.join(imps) or '无'}")
    A(f"- 回归 ID（{len(regs)}）：{', '.join(regs) or '无'}")
    A(f"- 仍错 ID（{len(pers)}）：{', '.join(pers) or '无'}")
    A("")
    A("## 6. 机器可读产物")
    A("")
    A("- `runs/game_duo_prompt_ab_20261218_v3/paired_summary.json`：两臂全部统计与哈希。")
    A("- `runs/game_duo_prompt_ab_20261218_v3/paired_predictions.jsonl`：43 图动作、坐标、探针逐图配对（含 v1.50/tuned 原始输出与解析）。")
    A("- `runs/game_duo_prompt_ab_20261218_v3/paired_probes.jsonl`：43 图探针逐图配对原始输出。")
    A("- 两臂标准 run 产物与精确 Prompt 文本：`runs/game_duo_prompt_v150_20261218_v3/`、`runs/game_duo_prompt_tuned_20261218_v3/`。")
    A("")
    A("## 7. 诊断结论、门槛对照与是否继续本地 4B")
    A("")
    A("### 7.1 单变量调优实际改变了什么")
    A("")
    A("- **格式/协议层明显改善**：探针 JSON 解析率从 88.4% (38/43) 升到 100% (43/43)，v1.50 的 5 条 `hand_cards` 牌名循环至未闭合 JSON 全部消失；动作原始输出 43/43 为合法协议（`N` 38 条、`P` 5 条，无 `D`、无 parse_fail），两臂协议合规率同为 100%，HTTP error=0、finish_reason=stop 43/43。")
    A("- **粗粒度状态字段改善**：UI scene 严格 27.9%→62.8%（旧枚举结构上限仅 39.5%，新枚举覆盖 animation/challenge_prompt/draw_result/round_end）；倒计时严格 19.5%→53.7%；Top card 严格 8.3%→19.4%（标准单牌子集 9.7%→22.6%）；关键手牌 mean recall/precision 严格 35.7%/40.4%→46.0%/50.2%。")
    A("- **细粒度识别没有过关，部分反而下降**：有效颜色严格 36.6%→31.7%；手牌张数严格 51.2%→48.8%（解析行 len!=GT 21/43，12 条少 1 张，主要是漏掉 `万能`，另有 g01 把 6 张读成 5 张且牌面为虚构的 `红+2/绿+4`）；关键手牌 exact 仅 0/40→1/40（仅 g24），远不可用。")
    A("- **动作准确率上升是多数类坍缩，不是动作决策能力提升**：tuned 的 72.2% (26/36) 仍低于“全预测 N”的 75.0% (27/36) 基线；其混淆矩阵为 P→P 2、P→N 4、D→N 3、N→P 3、N→N 24。相较 v1.50，P recall 从 6/6 降到 2/6，D recall 仍 0/3，N recall 24/27；`D` 预测数=0，`N` 原始输出占 38/43。坐标命中反而从 3/6 降到 1/6（仅 g28；g11/g12/g17/g38 四个 GT=P 被改判 N）。因此总 accuracy +20 条基本来自把原先一律 P 的样本改成 N，并未获得区分“己方回合可出牌 / 无合法牌 D / 非己方回合 N”的能力。")
    A("- **耗时**：tuned 基础 N=43 P50/P95=660.9/775.9 ms，仅延迟 N=86 P50/P95=702.9/826.1 ms，均通过 ≤2500 ms P95 门槛；v1.50 为 782.7/795.8 ms 与 840.4/850.2 ms。tuned 略快主要因为输出短 `N` 的样本增多（predicted_ms P50 129.8→15.0），不是视觉编码变快（prompt_ms P50 622.2→616.3 基本不变）。")
    A("")
    A("### 7.2 为什么仍然失败（基于真实样本）")
    A("")
    A("- **为什么旧 Prompt 几乎全 P / N、D 全错**：已由 §5.1/§5.3 证实——调优把 N 规则前置后，24 条 GT=N 被纠正；但模型是“遇不确定就输出 N”，没有学会状态/合法牌判断。3 条 GT=D 全部变 N：g05（uno_two_cards/self，探针手牌 `绿1, 绿Reverse`，却把 scene 判成 animation 并输出 N）、g09（normal/self，手牌 `黄9, 红1, 绿禁止, 红禁止`，无合法牌但输出 N）、g19（plus2_stack/self，顶牌 `红+2`、有效色 R，手牌 `红1, 黄4, 红1`，应 D 而非 N）。模型没有执行“+2 叠加/无合法牌→D”的视觉判定，仍是用 N 兜底。")
    A("- **新 Prompt 的 N 先验也吞掉了真 P**：6 张 GT=P 全部是 normal/self，tuned 只对 g22/g28 输出 P；g11、g38 的探针 scene 被误判为 animation（直接触发 Prompt 的 animation→N 规则），g12、g17 探针 scene 正确为 normal 仍输出 N。g39/g40/g41 三张 GT=N 反而输出 P（g40/g41 探针 scene 为 normal/animation 且顶牌误读 `红+2`），说明模型对计时圈/归属和牌面都没有稳定识别。")
    A("- **P 坐标仍高度模板化**：tuned 仅有的 5 条 P 输出为 `P 480 800`（g22）、`P 520 800`（g28）、`P 580 850`（g39）、`P 550 850`（g40）、`P 550 800`（g41）；只有 g28 坐标落在点击框内，其余 4 条均不受视觉定位支持，属于固定模板先验。")
    A("- **顶牌/关键手牌低分的根因是细粒度牌面识别而非规则缺失**：调优后仍仅 7/36 顶牌完全匹配；典型误读如 g01 `万能+4→绿7`、g02 `绿2→蓝7`、g03 `蓝Reverse→绿禁止`、g05 `万能→红7`、g06 `万能→红9`、g07 `红9→红+2`、g09 `红9→红7`、g12/g22 `绿0→红4`，模型对万能/数字/颜色/功能牌存在系统性混淆；g35/g36/g37/g40/g41 的 GT 是复合描述或 unknown，精确匹配口径本身也偏低，但即使只看 31 张标准单牌也只对 7 张。手牌侧，g11/g12/g13/g15 漏掉 `万能`（7 张 GT 读成 6 张、5 张读成 4 张、4 张读成 3 张），g14 把 `万能` 误读成 `红1`，g01/g02/g03/g06/g07 则虚构或改写了数字/颜色（`绿+4`、`绿0`、`红1` 等），所以张数 48.8%、exact 2.5% 不是 Prompt 能补齐的。")
    A("- **倒计时虽升到 53.7%，但错误仍有明显 OCR 缺失/错位**：g11 GT=154→24、g12 127→7、g17 105→45、g18 100→40、g19 96→186、g35 86→146、g36 262→22、g42 234→34；模型常丢掉十位/分秒或读错区域。有效颜色在调优后从 36.6% 降到 31.7%，大量预测 G/UNKNOWN（如 R→G 3 条、R→UNKNOWN 8 条、Y→UNKNOWN 6 条），说明“中央箭头/环”定义没有带来稳定视觉 grounding。UI scene 的 62.8% 也主要来自对 animation 的过预测（normal→animation 8 条、uno_two_cards→animation 2 条、draw_result→animation 1 条），不是 98% 级 UI 理解。")
    A("")
    A("### 7.3 与冻结 Phase 1 门槛对照")
    A("")
    A("| 门槛（`PROJECT_SPEC.md` v1.50） | 要求 | v1.50（配对） | tuned | 是否通过 |")
    A("| :--- | --: | --: | --: | :---: |")
    A("| 动作类型准确率 | ≥90% | 16.7% (6/36) | 72.2% (26/36)，仍低于全 N 75.0% | FAIL |")
    A("| 协议/动作合法性 | ≥90% | 100% (43/43) | 100% (43/43) | 输出格式 PASS，但动作选择/语义 FAIL |")
    A("| 坐标命中率 | ≥98% | 50.0% (3/6) | 16.7% (1/6) | FAIL |")
    A("| 顶牌识别 | ≥95% | 8.3% (3/36) | 19.4% (7/36)（标准单牌 22.6%, 7/31） | FAIL |")
    A("| 有效颜色识别 | ≥95% | 36.6% (15/41) | 31.7% (13/41) | FAIL |")
    A("| 手牌张数 | ≥95% | 51.2% (21/41) | 48.8% (20/41) | FAIL |")
    A("| 关键手牌 exact | ≥95% | 0.0% (0/40) | 2.5% (1/40) | FAIL |")
    A("| UI 状态 | ≥98% | 27.9% (12/43) | 62.8% (27/43) | FAIL |")
    A("| 选色准确率 | — | n/a（无 GT PC/UPC/C） | n/a | 无正例，不能宣称通过 |")
    A("| 延迟 P95 | ≤2500 ms | 795.8 ms（独立 850.2 ms） | 775.9 ms（独立 826.1 ms） | PASS |")
    A("")
    A("### 7.4 最终建议")
    A("")
    A("- **明确建议停止当前本地 `Qwen3-VL-4B-Instruct` Q4_K_M 路线的 Prompt 迭代，不要继续在本 4B 上反复改 Prompt。** 本轮单变量调优把协议合规、JSON 解析、循环失败、倒计时/粗粒度 scene 和顶牌从“极低”拉到“仍远离门槛”，但动作选择仍低于多数类基线（72.2% < 75.0%），P/D 判别（2/6、0/3）与坐标（1/6）无可用提升，关键手牌 exact 仅 2.5%、顶牌 19.4%、有效颜色 31.7%、UI 62.8%。这些瓶颈主要是 4B Q4 模型的细粒度中文牌面 OCR、空间归属（头像计时圈/顶牌/己方手牌）和回合状态判断能力不足，不是 Prompt 文本长度或措辞可以修复的。")
    A("- **Phase 1 结论不变：FAIL / No-Go**，不进入 Phase 2/3；不进行自动点击、自动出牌、自动 UNO 或任何游戏输入。")
    A("- **按 `PROJECT_SPEC.md` §1.3 的止损路径**：下一步应转为评估云端非思考快速视觉 API（或经用户明确批准后更换更强的本地模型/量化）来做同口径离线验证；在未获授权前不调用外部服务、不改模型/分辨率/解析评分规则。当前 43 张人工标注与 v2/v1 原始产物均未改动，Prompt 调优 A/B 仅作为“已排除 Prompt 作为主因”的证据留存。")
    A("")
    DOC.write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {DOC} and {OUT}")
    print(json.dumps({"v150_action": data["v150"]["action"]["correct"], "tuned_action": data["tuned"]["action"]["correct"], "repro": repro}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
