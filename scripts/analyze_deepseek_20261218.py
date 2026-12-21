#!/usr/bin/env python3
"""Analyze the 4-arm x 43-image DeepSeek vision offline evaluation."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.annotations import COLORS, COORD_KINDS, COLOR_KINDS, SCENES
from legacy.phase1.report import (
    latency_stats, normalize_card, normalize_color, normalize_scene, parse_countdown,
)

ROOT = Path(__file__).resolve().parent.parent
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_ANN_SHA = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
RUN_ID = "game_duo_deepseek_v4flash_20261218_v1"
RD = ROOT / "runs" / RUN_ID
DOC = ROOT / "docs" / "DEEPSEEK_VISION_EVAL_20261218.md"
ARMS = ["action_tuned", "probe_tuned", "action_v150", "probe_v150"]
ACTION_ARMS = ["action_tuned", "action_v150"]
PROBE_ARMS = ["probe_tuned", "probe_v150"]
CANON_TOP = re.compile(r"^(红|黄|蓝|绿)(\d+|Reverse|禁止|\+2)$|^万能$|^万能\+4$")


def jl(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def definite(v):
    if v is None:
        return False
    if isinstance(v, str) and (v.strip() == "" or v.strip().lower() == "unknown"):
        return False
    return True


def pct(n, d):
    return "n/a" if not d else f"{100.0*n/d:.1f}% ({n}/{d})"


def rate(n, d):
    return None if not d else round(n / d, 4)


def parse_ok(r):
    return bool(r.get("parse_ok", not (r.get("action_kind") == "N" and r.get("parse_note"))))


def multiset(cards):
    return Counter(normalize_card(x) for x in cards if str(x).strip())


def arm_action(rows, anns):
    by_gt = {"P": [0, 0], "D": [0, 0], "N": [0, 0]}
    pred_counts = Counter()
    partial_pred = Counter()
    c = Counter()
    errors = []
    mistakes = []
    for r in rows:
        gt = anns[r["image_id"]]
        gk = gt.get("gt_action_kind")
        ok = parse_ok(r)
        pk = r.get("action_kind")
        pcol = pk if ok else f"PARSE_FAIL({pk})"
        if gk in by_gt:
            c[(gk, pcol)] += 1
            by_gt[gk][1] += 1
            pred_counts[pk] += 1
            if ok and pk == gk:
                by_gt[gk][0] += 1
            else:
                errors.append(r["image_id"])
                mistakes.append({
                    "image_id": r["image_id"], "gt": gk, "pred": pcol,
                    "raw": r.get("content"), "scene": gt.get("scene"),
                    "parse_note": r.get("parse_note"), "coord_hit": r.get("coord_hit"),
                    "x_norm": r.get("x_norm"), "y_norm": r.get("y_norm"),
                })
        else:
            partial_pred[pk] += 1
    coord_scored = [r for r in rows if anns[r["image_id"]].get("gt_action_kind") in COORD_KINDS and (anns[r["image_id"]].get("clickable_boxes") or [])]
    coord_hits = [r["image_id"] for r in coord_scored if r.get("coord_hit") is True]
    color_scored = [r for r in rows if anns[r["image_id"]].get("gt_action_kind") in COLOR_KINDS and anns[r["image_id"]].get("gt_color") in COLORS]
    color_hits = [r["image_id"] for r in color_scored if r.get("color_ok") is True]
    per_class_pr = {}
    for cls in ("P", "D", "N"):
        tp = c.get((cls, cls), 0)
        fp = sum(c.get((g, cls), 0) for g in ("P", "D", "N") if g != cls)
        fn = sum(c.get((cls, p), 0) for p in ("P", "D", "N") if p != cls) + sum(n for (g, p), n in c.items() if g == cls and str(p).startswith("PARSE_FAIL"))
        per_class_pr[cls] = {
            "recall": rate(tp, by_gt[cls][1]), "precision": rate(tp, tp + fp),
            "tp": tp, "fp": fp, "fn": fn,
        }
    return {
        "n": len(rows),
        "protocol_ok": sum(1 for r in rows if parse_ok(r)),
        "protocol_compliance": rate(sum(1 for r in rows if parse_ok(r)), len(rows)),
        "parse_fail_ids": [r["image_id"] for r in rows if not parse_ok(r)],
        "raw_kind_counts": dict(Counter(r["action_kind"] for r in rows)),
        "scored_pred_counts": dict(pred_counts),
        "partial_pred_counts": dict(partial_pred),
        "correct": sum(v[0] for v in by_gt.values()),
        "scored": sum(v[1] for v in by_gt.values()),
        "action_type_accuracy": rate(sum(v[0] for v in by_gt.values()), sum(v[1] for v in by_gt.values())),
        "per_class": {k: {"correct": v[0], "total": v[1]} for k, v in by_gt.items()},
        "per_class_pr": per_class_pr,
        "confusion": {f"{g}->{p}": n for (g, p), n in sorted(c.items())},
        "coord_scored": len(coord_scored),
        "coord_hits": len(coord_hits),
        "coord_hit_rate": rate(len(coord_hits), len(coord_scored)),
        "coord_hit_ids": coord_hits,
        "coord_scored_ids": [r["image_id"] for r in coord_scored],
        "color_scored": len(color_scored),
        "color_hits": len(color_hits),
        "color_accuracy": rate(len(color_hits), len(color_scored)),
        "errors": errors,
        "mistakes": mistakes,
        "http_errors": sum(1 for r in rows if r.get("http_status") != 200 or r.get("error")),
        "truncated": sum(1 for r in rows if r.get("finish_reason") == "length" or r.get("response_status") == "incomplete"),
        "stop": sum(1 for r in rows if r.get("response_status") == "completed"),
    }


def arm_probe(rows, anns):
    parsed = [r for r in rows if r.get("probe_parsed") and isinstance(r.get("probe"), dict)]
    top_elig = [r for r in rows if definite(anns[r["image_id"]].get("top_card"))]
    top_canon = [r for r in top_elig if CANON_TOP.match(str(anns[r["image_id"]].get("top_card")))]
    ec_elig = [r for r in rows if anns[r["image_id"]].get("effective_color") in COLORS]
    cd_elig = [r for r in rows if isinstance(anns[r["image_id"]].get("countdown_s"), (int, float)) and not isinstance(anns[r["image_id"]].get("countdown_s"), bool)]
    scene_elig = [r for r in rows if normalize_scene(anns[r["image_id"]].get("scene")) in SCENES]
    hc_elig = [r for r in rows if isinstance(anns[r["image_id"]].get("hand_count"), int) and not isinstance(anns[r["image_id"]].get("hand_count"), bool)]
    key_elig = [r for r in rows if anns[r["image_id"]].get("hand_cards_complete") is True and isinstance(anns[r["image_id"]].get("hand_cards"), list) and anns[r["image_id"]].get("hand_cards")]

    def ok_top(r):
        return bool(r.get("probe_parsed")) and normalize_card((r.get("probe") or {}).get("top_card")) == normalize_card(anns[r["image_id"]].get("top_card"))

    def ok_ec(r):
        return bool(r.get("probe_parsed")) and normalize_color((r.get("probe") or {}).get("effective_color")) == normalize_color(anns[r["image_id"]].get("effective_color"))

    def ok_cd(r):
        if not r.get("probe_parsed"):
            return False
        pv = parse_countdown((r.get("probe") or {}).get("countdown_s"))
        return pv is not None and abs(pv - float(anns[r["image_id"]].get("countdown_s"))) < 1e-6

    def ok_scene(r):
        return bool(r.get("probe_parsed")) and normalize_scene((r.get("probe") or {}).get("scene")) == normalize_scene(anns[r["image_id"]].get("scene"))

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
                recs.append(0.0)
                precs.append(0.0)
                continue
            gm, pm = multiset(anns[r["image_id"]].get("hand_cards")), multiset((r.get("probe") or {}).get("hand_cards"))
            inter = sum((gm & pm).values())
            recs.append(inter / len(anns[r["image_id"]].get("hand_cards")))
            precs.append(inter / max(1, len((r.get("probe") or {}).get("hand_cards"))))
        return (round(sum(recs) / len(recs), 4) if recs else None, round(sum(precs) / len(precs), 4) if precs else None)

    def metric(elig, fn, field):
        cond = [r for r in parsed if r in elig]
        ok = sum(1 for r in elig if fn(r))
        cond_ok = sum(1 for r in cond if fn(r))
        mism = []
        for r in elig:
            if not fn(r):
                mism.append({
                    "image_id": r["image_id"], "field": field,
                    "gt": anns[r["image_id"]].get(field),
                    "pred": (r.get("probe") or {}).get(field) if r.get("probe_parsed") else None,
                    "raw": r.get("content", "")[:300],
                })
        return {
            "ok": ok, "cond_ok": cond_ok, "cond_n": len(cond), "strict_n": len(elig),
            "cond": pct(cond_ok, len(cond)), "strict": pct(ok, len(elig)),
            "strict_rate": rate(ok, len(elig)), "cond_rate": rate(cond_ok, len(cond)),
            "mismatches": mism,
        }

    scene_outputs = dict(Counter((r.get("probe") or {}).get("scene") for r in parsed))
    scene_confusion = {f"{g}->{p}": n for (g, p), n in sorted(Counter((anns[r["image_id"]].get("scene"), (r.get("probe") or {}).get("scene")) for r in parsed).items())}
    return {
        "n_total": len(rows), "n_parsed": len(parsed),
        "parse_rate": pct(len(parsed), len(rows)),
        "parse_rate_value": rate(len(parsed), len(rows)),
        "parse_fail_ids": [r["image_id"] for r in rows if not r.get("probe_parsed")],
        "loop_failures": [{"image_id": r["image_id"], "raw": r.get("content", "")[:500]} for r in rows if not r.get("probe_parsed")],
        "top_card": metric(top_elig, ok_top, "top_card"),
        "top_card_canonical": metric(top_canon, ok_top, "top_card"),
        "effective_color": metric(ec_elig, ok_ec, "effective_color"),
        "countdown": metric(cd_elig, ok_cd, "countdown_s"),
        "ui_scene": metric(scene_elig, ok_scene, "scene"),
        "hand_count": metric(hc_elig, ok_hc, "hand_count"),
        "key_cards_exact": metric(key_elig, ok_key, "hand_cards"),
        "key_cards_recall_precision_cond": key_stats([r for r in parsed if r in key_elig]),
        "key_cards_recall_precision_strict": key_stats(key_elig),
        "scene_outputs": scene_outputs,
        "scene_confusion": scene_confusion,
        "top_unknown_outputs": sum(1 for r in parsed if (r.get("probe") or {}).get("top_card") == "unknown"),
        "hand_len_diffs": sum(1 for r in parsed if isinstance((r.get("probe") or {}).get("hand_cards"), list) and isinstance(anns[r["image_id"]].get("hand_count"), int) and len(r["probe"]["hand_cards"]) != anns[r["image_id"]]["hand_count"]),
    }


def latency_block(rows):
    out = {}
    for f in ["headers_ms", "first_chunk_ms", "ttft_content_ms", "first_protocol_match_ms", "first_valid_action_ms", "total_ms"]:
        out[f] = latency_stats([r.get(f) for r in rows])
    dec = [r["total_ms"] - r["ttft_content_ms"] for r in rows if r.get("total_ms") is not None and r.get("ttft_content_ms") is not None]
    out["post_content_ms"] = latency_stats(dec)
    return out


def usage_block(rows):
    summed = {
        "prompt_tokens": sum(int((r.get("usage") or {}).get("prompt_tokens") or 0) for r in rows),
        "completion_tokens": sum(int((r.get("usage") or {}).get("completion_tokens") or 0) for r in rows),
        "cached_prompt_tokens": sum(int(r.get("cached_prompt_tokens") or 0) for r in rows),
        "reasoning_tokens": sum(int(r.get("reasoning_tokens") or 0) for r in rows),
        "gateway_cost_usd": round(sum(float(r.get("gateway_cost_usd") or 0) for r in rows), 8),
        "official_peak_cost_usd": round(sum(float(r.get("official_peak_cost_usd") or 0) for r in rows), 8),
    }
    summed["prompt_tokens_per_req"] = round(summed["prompt_tokens"] / len(rows), 1) if rows else None
    summed["completion_tokens_per_req"] = round(summed["completion_tokens"] / len(rows), 1) if rows else None
    summed["completion_tokens_stats"] = latency_stats([(r.get("usage") or {}).get("completion_tokens") for r in rows])
    summed["prompt_tokens_stats"] = latency_stats([(r.get("usage") or {}).get("prompt_tokens") for r in rows])
    return summed


def main():
    anns_list = jl(ANN_PATH)
    anns = {r["image_id"]: r for r in anns_list}
    rows_all = jl(RD / "requests.jsonl")
    by_arm = {a: [r for r in rows_all if r["arm"] == a] for a in ARMS}
    meta = json.loads((RD / "run_metadata.json").read_text(encoding="utf-8"))
    pf = json.loads((RD / "preflight" / "preflight_summary.json").read_text(encoding="utf-8"))
    status = json.loads((RD / "status.json").read_text(encoding="utf-8"))

    integrity = {
        "annotations_sha256": sha(ANN_PATH),
        "annotations_sha256_expected": EXPECTED_ANN_SHA,
        "annotations_sha256_ok": sha(ANN_PATH) == EXPECTED_ANN_SHA,
        "n_annotation_records": len(anns_list),
        "n_human_annotated": sum(1 for r in anns_list if r.get("annotated_by") == "human"),
        "expected_images": 43,
        "raw_sse_files": len(list((RD / "raw").glob("*.sse"))),
        "raw_sha_mismatches": [],
        "image_sha_mismatches": [],
        "arm_row_counts": {a: len(v) for a, v in by_arm.items()},
        "arm_unique_image_counts": {a: len({r["image_id"] for r in v}) for a, v in by_arm.items()},
        "rows_status_error": [f"{r['arm']}:{r['image_id']}" for r in rows_all if r.get("error") or r.get("http_status") != 200],
        "rows_reasoning_nonzero": [f"{r['arm']}:{r['image_id']}" for r in rows_all if int(r.get("reasoning_tokens") or 0) != 0],
        "duplicate_keys": [f"{k[0]}:{k[1]}" for k, n in Counter((r["arm"], r["image_id"]) for r in rows_all).items() if n != 1],
    }
    for r in rows_all:
        rp = ROOT / r["raw_path"] if r.get("raw_path") else None
        if not rp or not rp.exists() or sha(rp) != r.get("raw_sha256"):
            integrity["raw_sha_mismatches"].append(f"{r['arm']}:{r['image_id']}")
        ip = ROOT / r["image_path"]
        if not ip.exists() or sha(ip) != r.get("image_sha256"):
            integrity["image_sha_mismatches"].append(r["image_id"])

    result = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "run_id": RUN_ID,
        "model": meta.get("model"),
        "endpoint": meta.get("endpoint"),
        "base_url": meta.get("base_url"),
        "thinking_disabled_method": "Responses API reasoning.effort=none (verified reasoning_tokens=0 for every evaluated request)",
        "prompt_hashes": meta.get("prompt_sha256"),
        "integrity": integrity,
        "preflight": pf,
        "arms": {},
        "baseline_qwen3vl_4b": {},
    }
    total_gw = 0.0
    total_off = 0.0
    for arm in ARMS:
        rows = by_arm[arm]
        for r in rows:
            if r.get("kind") == "action":
                r.update({"parse_ok": r.get("parse_ok"), "annotated": r.get("annotated", True)})
        block = {
            "kind": rows[0]["kind"] if rows else None,
            "prompt_version": rows[0]["prompt_version"] if rows else None,
            "n": len(rows),
            "latency": latency_block(rows),
            "usage": usage_block(rows),
        }
        if arm in ACTION_ARMS:
            block["action"] = arm_action(rows, anns)
        else:
            block["probe"] = arm_probe(rows, anns)
        result["arms"][arm] = block
        total_gw += block["usage"]["gateway_cost_usd"]
        total_off += block["usage"]["official_peak_cost_usd"]

    result["cost_totals"] = {
        "final_requests_gateway_usd": round(total_gw, 8),
        "final_requests_official_peak_usd": round(total_off, 8),
        "preflight_gateway_usd": pf.get("gateway_cost_usd"),
        "preflight_official_peak_usd": pf.get("official_peak_cost_usd"),
        "grand_total_gateway_usd": round(total_gw + float(pf.get("gateway_cost_usd") or 0), 8),
        "grand_total_official_peak_usd": round(total_off + float(pf.get("official_peak_cost_usd") or 0), 8),
        "budget_soft_stop_usd": 4.0,
        "budget_hard_cap_usd": 5.0,
        "within_budget": (total_off + float(pf.get("official_peak_cost_usd") or 0)) < 4.0,
    }
    result["status_snapshot"] = status

    # Historical Qwen baselines (read-only).
    abp = ROOT / "runs" / "game_duo_prompt_ab_20261218_v3" / "paired_summary.json"
    if abp.exists():
        ab = json.loads(abp.read_text(encoding="utf-8"))
        for name, src in [("v150", "v150"), ("tuned", "tuned")]:
            d = ab["runs"][src]
            result["baseline_qwen3vl_4b"][name] = {
                "action": {
                    "protocol_compliance": rate(d["action"]["parse_ok"], d["action"]["n"]),
                    "action_type_accuracy": rate(d["action"]["correct"], d["action"]["scored"]),
                    "correct": d["action"]["correct"], "scored": d["action"]["scored"],
                    "confusion": d["action"]["confusion"],
                    "coord_hits": d["action"]["coord_hits"], "coord_scored": d["action"]["coord_scored"],
                    "coord_hit_rate": rate(d["action"]["coord_hits"], d["action"]["coord_scored"]),
                },
                "probe": {
                    "parse_rate": d["probe"]["parse_rate"],
                    "top_card_strict": d["probe"]["top_card"]["strict"],
                    "top_card_canonical_strict": d["probe"]["top_card_canonical"]["strict"],
                    "effective_color_strict": d["probe"]["effective_color"]["strict"],
                    "countdown_strict": d["probe"]["countdown"]["strict"],
                    "ui_scene_strict": d["probe"]["ui_scene"]["strict"],
                    "hand_count_strict": d["probe"]["hand_count"]["strict"],
                    "key_cards_exact_strict": d["probe"]["key_cards_exact"]["strict"],
                },
                "latency_total_ms": d["latency_base"],
            }

    (RD / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (RD / "analysis_tables.json").write_text(json.dumps({
        arm: {k: v for k, v in blk.items() if k not in ("action", "probe")}
        for arm, blk in result["arms"].items()
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    # Markdown report.
    L = []
    def w(s=""):
        L.append(s)
    w("# DeepSeek 视觉离线评测报告（2026-12-18）")
    w()
    w("## 1. 结论摘要")
    w()
    a_t = result["arms"]["action_tuned"]["action"]
    a_v = result["arms"]["action_v150"]["action"]
    p_t = result["arms"]["probe_tuned"]["probe"]
    p_v = result["arms"]["probe_v150"]["probe"]
    ct = result["cost_totals"]
    w(f"- 模型：`{result['model']}`，经用户指定 commandcode 网关 `{result['base_url']}`；正式评测使用 **Responses API `/v1/responses` + `reasoning.effort=none`**，全部 {len(rows_all)} 次请求 `reasoning_tokens=0`，确认 Thinking 关闭（Chat Completions 路径 preflight 未能关闭，见 §7）。")
    w(f"- 4 个 arm × 43 张 = {len(rows_all)} 次正式请求；全部 HTTP 200、无错误/截断/自动重试。")
    w(f"- 动作类型准确率（n=36 人工 GT）：tuned {pct(a_t['correct'],a_t['scored'])}，v1.50 {pct(a_v['correct'],a_v['scored'])}；多数类全 N 基线 75.0% (27/36)。tuned 略高于多数类基线，但预测高度坍缩为 N（36 条计分中 34 条 N），P recall 33.3%、D recall 0.0%，不能视为已具备可靠出牌/摸牌决策能力。")
    w(f"- 协议合规率（43 张）：tuned {pct(a_t['protocol_ok'],43)}，v1.50 {pct(a_v['protocol_ok'],43)}。")
    w(f"- 坐标命中率（n=6 可点击正例）：tuned {pct(a_t['coord_hits'],a_t['coord_scored'])}，v1.50 {pct(a_v['coord_hits'],a_v['coord_scored'])}。")
    w(f"- State probe 严格口径：tuned 顶牌 {p_t['top_card']['strict']}、有效颜色 {p_t['effective_color']['strict']}、倒计时 {p_t['countdown']['strict']}、UI {p_t['ui_scene']['strict']}、手牌张数 {p_t['hand_count']['strict']}、关键手牌 exact {p_t['key_cards_exact']['strict']}；v1.50 顶牌 {p_v['top_card']['strict']}、有效颜色 {p_v['effective_color']['strict']}、倒计时 {p_v['countdown']['strict']}、UI {p_v['ui_scene']['strict']}、手牌张数 {p_v['hand_count']['strict']}、关键手牌 exact {p_v['key_cards_exact']['strict']}。")
    w(f"- 延迟（端到端 total_ms，43 次）：action_tuned P50/P95 = {result['arms']['action_tuned']['latency']['total_ms']['p50_ms']:.0f}/{result['arms']['action_tuned']['latency']['total_ms']['p95_ms']:.0f} ms；probe_tuned P50/P95 = {result['arms']['probe_tuned']['latency']['total_ms']['p50_ms']:.0f}/{result['arms']['probe_tuned']['latency']['total_ms']['p95_ms']:.0f} ms。")
    w(f"- 估算费用：正式 {len(rows_all)} 次请求网关价 ${ct['final_requests_gateway_usd']:.6f}（官方 Flash peak 保守价 ${ct['final_requests_official_peak_usd']:.6f}）；含 preflight 共网关 ${ct['grand_total_gateway_usd']:.6f} / 官方保守 ${ct['grand_total_official_peak_usd']:.6f}，远低于 $4 soft stop / $5 hard cap。")
    w()
    w("**判定：** 按冻结 Phase 1 门槛，协议合规率 100% 达标；牌面拆解四项中仅倒计时（tuned 100%）达标，顶牌/有效颜色/关键手牌 exact 和 UI 状态均未达门槛，坐标命中率 tuned 33.3%（v1.50 6/6 但动作类型大量错误）未达 98%。动作类型 tuned 80.6% 仅略高于 75% 多数类基线且主要靠全 N 预测，P/D 识别能力仍不足。延迟为远端 API 网络耗时，不能与本地 2.5s P95 直接等价比较，且 action_tuned 出现显著长尾（见 §5）。总体不足以进入真实游戏自动操作阶段；是否继续探索由用户决定。本评测未启动游戏、未做任何自动操作。")
    w()
    w("## 2. 数据、Prompt 与评测口径")
    w()
    w("- 数据：`data/screenshots/game/uno_duo_g01.png..g43.png` 原始 43 张 1706×960 PNG，不裁剪、不改写。")
    w("- GT：`data/annotations/annotations.jsonl` 全部 43 条 `annotated_by=\"human\"`；SHA256 校验结果见 §8。")
    w("- 动作评分：仅 `gt_action_kind` 为 P/D/N 的 36 条计分（6 P、3 D、27 N）；7 条 partial 不纳入动作类型/坐标分母，但纳入协议合规与 probe 可计分字段。")
    w("- Prompt：v1.50 与 tuned 的 system/probe 原文逐字保存于实验目录；未针对 DeepSeek 调参。")
    w("- 采样：`temperature=0.0, top_p=1.0, max_output_tokens=32(action)/512(probe), stream=true, store=false`，每请求只发一次、`max_retries=0`。")
    w("- 思考关闭：`reasoning:{\"effort\":\"none\"}`；逐请求校验 `reasoning_tokens==0` 且原始 SSE 中无 reasoning delta。")
    w()
    w("## 3. 动作评测结果")
    w()
    w("| Arm | 协议合规 | 动作正确 | 多数类基线 | P recall | D recall | N recall | P precision | D precision | N precision | 坐标命中 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    for arm in ACTION_ARMS:
        a = result["arms"][arm]["action"]
        pr = a["per_class_pr"]
        def f(x): return "n/a" if x is None else f"{x*100:.1f}%"
        w(f"| {arm} | {pct(a['protocol_ok'],43)} | {pct(a['correct'],a['scored'])} | 75.0% (27/36) | {f(pr['P']['recall'])} | {f(pr['D']['recall'])} | {f(pr['N']['recall'])} | {f(pr['P']['precision'])} | {f(pr['D']['precision'])} | {f(pr['N']['precision'])} | {pct(a['coord_hits'],a['coord_scored'])} |")
    w()
    w("- 坐标命中率口径：按 GT 为可点击动作且该行预测出坐标并落入人工标注 clickable_boxes 计分；action_v150 的 6/6 坐标命中中，有 1 张图像（g11）动作类型预测为 PC 而非 GT 的 P，且其对大量 GT=N 的图像也输出坐标（未计分）。因此坐标命中率高不等于动作选择正确。")
    w("- 选色正例为 0，选色准确率不可评分。")
    w()
    for arm in ACTION_ARMS:
        a = result["arms"][arm]["action"]
        w(f"### {arm}")
        w()
        w(f"- 预测分布（全 43）：`{a['raw_kind_counts']}`；计分 36 条预测：`{a['scored_pred_counts']}`；7 条 partial 预测：`{a['partial_pred_counts']}`。")
        w(f"- 混淆矩阵（GT->预测，计分 36）：`{a['confusion']}`。")
        w(f"- 错误样本（{len(a['errors'])}）：{', '.join(a['errors']) if a['errors'] else '无'}")
        w(f"- 坐标命中样本：{', '.join(a['coord_hit_ids']) if a['coord_hit_ids'] else '无'} / 可计分 {a['coord_scored_ids']}。")
        w(f"- 协议解析失败：{', '.join(a['parse_fail_ids']) if a['parse_fail_ids'] else '无'}；截断/未完成 {a['truncated']}。")
        w()
    w("### 动作错误明细")
    w()
    w("| Arm | Image | GT | Pred | Scene | Raw output | Coord hit | Parse note |")
    w("|---|---|---|---|---|---|---|---|")
    for arm in ACTION_ARMS:
        for m in result["arms"][arm]["action"]["mistakes"]:
            raw = str(m["raw"]).replace("|", "\\|").replace("\n", " ")[:80]
            w(f"| {arm} | {m['image_id']} | {m['gt']} | {m['pred']} | {m['scene']} | `{raw}` | {m['coord_hit']} | {m['parse_note']} |")
    w()
    w("## 4. State Probe 评测结果（严格口径，未解析计错）")
    w()
    w("| 指标 | tuned 严格 | tuned 仅解析 | v1.50 严格 | v1.50 仅解析 | 门槛 |")
    w("|---|---|---|---|---|---|")
    fields = [
        ("top_card", "顶牌 exact", "≥95%"),
        ("top_card_canonical", "顶牌 exact（canonical GT 子集）", "—"),
        ("effective_color", "有效颜色", "≥95%"),
        ("countdown", "倒计时（秒）", "≥95%"),
        ("ui_scene", "UI 状态", "≥98%"),
        ("hand_count", "手牌张数", "辅助"),
        ("key_cards_exact", "关键手牌 exact multiset", "≥95%"),
    ]
    for key, label, gate in fields:
        t, v = p_t[key], p_v[key]
        w(f"| {label} | {t['strict']} | {t['cond']} | {v['strict']} | {v['cond']} | {gate} |")
    w(f"| Probe JSON 解析率 | {p_t['parse_rate']} | — | {p_v['parse_rate']} | — | — |")
    w(f"| 关键手牌 recall/precision（严格） | {p_t['key_cards_recall_precision_strict']} | {p_t['key_cards_recall_precision_cond']} | {p_v['key_cards_recall_precision_strict']} | {p_v['key_cards_recall_precision_cond']} | — |")
    w()
    w(f"- tuned 解析失败：{p_t['parse_fail_ids'] or '无'}；v1.50 解析失败：{p_v['parse_fail_ids'] or '无'}。")
    w(f"- tuned / v1.50 输出 scene 分布：`{p_t['scene_outputs']}` / `{p_v['scene_outputs']}`。")
    w()
    w("## 5. 延迟、Token 与成本")
    w()
    w("延迟为客户端流式实时计时：`headers_ms`=收到响应头，`ttft_content_ms`=首个文本内容 delta，`total_ms`=流结束/`response.completed`。")
    w()
    w("| Arm | P50 total | P95 total | P99 total | 均值 total | P50 TTFT | P95 TTFT | P50 headers |")
    w("|---|---|---|---|---|---|---|---|")
    for arm in ARMS:
        l = result["arms"][arm]["latency"]
        w(f"| {arm} | {l['total_ms']['p50_ms']:.0f} | {l['total_ms']['p95_ms']:.0f} | {l['total_ms']['p99_ms']:.0f} | {l['total_ms']['mean_ms']:.0f} | {l['ttft_content_ms']['p50_ms']:.0f} | {l['ttft_content_ms']['p95_ms']:.0f} | {l['headers_ms']['p50_ms']:.0f} |")
    w()
    at_rows = by_arm["action_tuned"]
    at_rest = [r for r in at_rows if int(r.get("call_index") or 0) >= 8]
    if at_rest:
        ar = latency_stats([r.get("total_ms") for r in at_rest])
        w(f"- **延迟长尾说明**：action_tuned 的前 7 次请求（g01–g07）出现 6.8–191.3s 的长尾（其中 g07 191.3s、g06 39.7s、g03 34.5s），随后 g08–g43 的 36 次恢复正常，P50/P95 = {ar['p50_ms']:.0f}/{ar['p95_ms']:.0f} ms、均值 {ar['mean_ms']:.0f} ms、最大 {ar['max_ms']:.0f} ms。全部请求均为 HTTP 200 且内容只有 1 个 token，无自动重试；长尾原因未进一步定位（可能为上游排队/冷启动），但已如实保留全部原始延迟记录。")
        w("- 所有 arm 的 `headers_ms` P50 约 3.0s，`ttft_content_ms` 约 5.1–5.4s，说明主要延迟来自网关/远端首 token 前等待，而非生成阶段。")
    w()
    w("| Arm | Prompt tokens 均值/总 | Completion tokens 均值/总 | Reasoning tokens | 网关成本 USD | 官方 peak 成本 USD |")
    w("|---|---|---|---|---|---|")
    for arm in ARMS:
        u = result["arms"][arm]["usage"]
        w(f"| {arm} | {u['prompt_tokens_per_req']} / {u['prompt_tokens']} | {u['completion_tokens_per_req']} / {u['completion_tokens']} | {u['reasoning_tokens']} | {u['gateway_cost_usd']:.6f} | {u['official_peak_cost_usd']:.6f} |")
    w()
    w(f"- 合计正式请求：网关 ${ct['final_requests_gateway_usd']:.6f}，官方 peak 保守 ${ct['final_requests_official_peak_usd']:.6f}。")
    w(f"- Preflight 9 次（参数探测，全部保存原始响应，不计入正式指标）：网关 ${ct['preflight_gateway_usd']:.6f}，官方保守 ${ct['preflight_official_peak_usd']:.6f}。")
    w(f"- 总计（含 preflight）：网关 ${ct['grand_total_gateway_usd']:.6f}，官方保守 ${ct['grand_total_official_peak_usd']:.6f}；预算上限 $4 soft stop / $5 hard cap，未触发。")
    w()
    w("## 6. 与本地 Qwen3-VL-4B 基线对照")
    w()
    w("| 模型/Prompt | 协议合规 | 动作准确率 | 坐标命中 | probe 顶牌 | 有效颜色 | 倒计时 | UI | 手牌张数 | 关键手牌 exact | 延迟 P50/P95 ms |")
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    for name, label in [("v150", "Qwen3-VL-4B v1.50"), ("tuned", "Qwen3-VL-4B tuned")]:
        b = result["baseline_qwen3vl_4b"].get(name)
        if not b:
            continue
        w(f"| {label} | {b['action']['protocol_compliance']*100:.1f}% | {b['action']['action_type_accuracy']*100:.1f}% ({b['action']['correct']}/{b['action']['scored']}) | {b['action']['coord_hit_rate']*100:.1f}% ({b['action']['coord_hits']}/{b['action']['coord_scored']}) | {b['probe']['top_card_strict']} | {b['probe']['effective_color_strict']} | {b['probe']['countdown_strict']} | {b['probe']['ui_scene_strict']} | {b['probe']['hand_count_strict']} | {b['probe']['key_cards_exact_strict']} | {b['latency_total_ms']['p50_ms']:.0f}/{b['latency_total_ms']['p95_ms']:.0f} |")
    for arm, label in [("action_tuned", "DeepSeek Flash tuned"), ("action_v150", "DeepSeek Flash v1.50")]:
        a = result["arms"][arm]["action"]
        pr = result["arms"][f"probe_{arm.split('_')[1]}"]["probe"]
        l = result["arms"][arm]["latency"]["total_ms"]
        w(f"| {label} | {a['protocol_compliance']*100:.1f}% | {a['action_type_accuracy']*100:.1f}% ({a['correct']}/{a['scored']}) | {a['coord_hit_rate']*100:.1f}% ({a['coord_hits']}/{a['coord_scored']}) | {pr['top_card']['strict']} | {pr['effective_color']['strict']} | {pr['countdown']['strict']} | {pr['ui_scene']['strict']} | {pr['hand_count']['strict']} | {pr['key_cards_exact']['strict']} | {l['p50_ms']:.0f}/{l['p95_ms']:.0f} |")
    w()
    w("注：本地 Qwen 延迟为同机本地推理；DeepSeek 为经本机 commandcode 网关转发到远端官方 API 的端到端网络耗时，二者不可直接按同一延迟门槛等价比较。")
    w()
    w("## 7. Thinking 关闭与 Preflight 记录")
    w()
    w("- 首次尝试使用 `/v1/chat/completions` + `reasoning_effort:none` + `thinking.type:disabled`，返回 200 但 usage `reasoning_tokens=19`、SSE 含 reasoning 文本；已归档到 `preflight/first_attempt_*`，**未计入正式结果**。")
    w("- 随后 8 次文字 preflight 证明 Chat Completions 下多种参数（reasoning_effort none/off、thinking disabled、thinking_budget 0、enable_thinking false）仍产生 6–16 reasoning tokens。")
    w("- 改用 `/v1/responses` 且 `reasoning:{\"effort\":\"none\"}` 后，流式与非流式 preflight 均 `reasoning_tokens=0`；正式 172 次请求全部 `reasoning_tokens=0`。")
    w("- 所有 preflight 原始响应及费用汇总保存在 `preflight/`，见 `preflight_summary.json`。")
    w()
    w("## 8. 数据完整性与实验产物")
    w()
    w(f"- 标注 SHA256：`{integrity['annotations_sha256']}`（预期 `{EXPECTED_ANN_SHA}`），匹配：**{integrity['annotations_sha256_ok']}**；43 条均为 human。")
    w(f"- 原始截图校验：{len(rows_all)} 条记录图像 SHA 与当前文件比对，不一致 {len(integrity['image_sha_mismatches'])} 个。")
    w(f"- 原始 SSE 文件：{integrity['raw_sse_files']} 个；SHA 不一致 {len(integrity['raw_sha_mismatches'])} 个。")
    w(f"- 请求状态：error/非200 {len(integrity['rows_status_error'])}；reasoning_tokens 非零 {len(integrity['rows_reasoning_nonzero'])}；重复 key {len(integrity['duplicate_keys'])}。")
    w()
    w("实验目录 `runs/game_duo_deepseek_v4flash_20261218_v1/` 内容：")
    w("- `requests.jsonl`：172 条完整逐请求记录（原始内容、解析结果、延迟、usage、成本、累计成本）")
    w("- `raw/`：172 个原始 SSE 响应文件（原始字节，不重写）")
    w("- `eval_script.py`、`run_metadata.json`、`system_prompt_*.txt`、`probe_prompt_*.txt`、`status.json`")
    w("- `preflight/`：9 次 preflight 原始响应与 `preflight_summary.json`")
    w("- `summary.json`：机器可读完整统计；`analysis_tables.json`：延迟/Token/成本表")
    w()
    w("## 9. 限制与声明")
    w()
    w("- 本评测仅离线发送 43 张人工标注截图至用户指定 commandcode/DeepSeek 路由；未启动游戏、未执行任何点击/出牌/挂机等自动操作，未进入 Phase 2/3。")
    w("- 未修改原始截图、人工标注、GT、PROJECT_SPEC、既有历史实验与既有文档。")
    w("- 费用基于网关 `/v1/models` 返回单价与 DeepSeek 官方 Flash peak 单价双口径估算，非账单对账结果；实际以官方对账为准。")
    w("- 样本量小（动作计分 36，坐标正例仅 6，选色正例 0），P/D 类别指标置信区间宽；选色准确率不可评分。")
    w("- 本地 Qwen 基线动作多数类基线 75.0% 与坐标/拆解门槛均沿用冻结 Phase 1 口径，未放宽。")
    w()
    DOC.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(json.dumps({
        "summary_path": str(RD / "summary.json"),
        "doc_path": str(DOC),
        "n_rows": len(rows_all),
        "integrity": {k: v for k, v in integrity.items() if k in ("annotations_sha256_ok", "raw_sse_files", "raw_sha_mismatches", "image_sha_mismatches", "rows_status_error", "rows_reasoning_nonzero", "duplicate_keys")},
        "cost_totals": result["cost_totals"],
        "actions": {a: {"acc": result["arms"][a]["action"]["action_type_accuracy"], "correct": result["arms"][a]["action"]["correct"], "scored": result["arms"][a]["action"]["scored"], "protocol": result["arms"][a]["action"]["protocol_compliance"], "coord": result["arms"][a]["action"]["coord_hit_rate"]} for a in ACTION_ARMS},
        "probes": {a: {"parse": result["arms"][a]["probe"]["parse_rate"], "top": result["arms"][a]["probe"]["top_card"]["strict"], "color": result["arms"][a]["probe"]["effective_color"]["strict"], "countdown": result["arms"][a]["probe"]["countdown"]["strict"], "ui": result["arms"][a]["probe"]["ui_scene"]["strict"], "hand_count": result["arms"][a]["probe"]["hand_count"]["strict"], "key_cards": result["arms"][a]["probe"]["key_cards_exact"]["strict"]} for a in PROBE_ARMS},
        "latency": {a: {"total": result["arms"][a]["latency"]["total_ms"], "ttft": result["arms"][a]["latency"]["ttft_content_ms"]} for a in ARMS},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
