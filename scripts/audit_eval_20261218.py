#!/usr/bin/env python3
"""Read-only reliability audit of the 43-image v2 evaluation and official annotations.

Writes docs/EVAL_RELIABILITY_AUDIT_20261218.md and runs/eval_audit_20261218_v2/.
Never edits annotations, the original run, protocol/parser, or scoring code.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from legacy.phase1.annotations import record_status
from legacy.phase1.config import load_config
from legacy.phase1.report import normalize_card, normalize_color, normalize_scene, parse_countdown

ROOT = Path(__file__).resolve().parent.parent
RUN_ID = "game_duo_screening_20261218_v2"
OUT_DIR = ROOT / "runs" / "eval_audit_20261218_v2"
REPORT = ROOT / "docs" / "EVAL_RELIABILITY_AUDIT_20261218.md"
VARIANTS = ["original_mt32", "1024_mt32", "960_mt32"]


def load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def definite(v) -> bool:
    if v is None:
        return False
    if isinstance(v, str) and (v.strip() == "" or v.strip().lower() == "unknown"):
        return False
    return True


def multiset(cards):
    return Counter(normalize_card(x) for x in cards if str(x).strip())


def pct(n, d):
    return "n/a" if not d else f"{100.0*n/d:.1f}% ({n}/{d})"


def main() -> int:
    cfg = load_config(ROOT / "config" / "phase1.toml")
    ann_path = ROOT / "data" / "annotations" / "annotations.jsonl"
    anns_list = load_jsonl(ann_path)
    anns = {r["image_id"]: r for r in anns_list}
    run_dir = ROOT / "runs" / RUN_ID
    preds = load_jsonl(run_dir / "predictions.jsonl")
    probes = load_jsonl(run_dir / "probe.jsonl")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # ---- annotation status / semantics ----
    status_rows = []
    for r in anns_list:
        st, errs, miss = record_status(ROOT, r)
        status_rows.append({"image_id": r["image_id"], "status": st, "errors": errs, "missing": miss})
    counts = Counter(x["status"] for x in status_rows)
    partials = [x for x in status_rows if x["status"] != "complete"]
    gt_kind_counts = Counter(r.get("gt_action_kind") for r in anns_list if r.get("gt_action_kind"))
    scene_counts = Counter(r.get("scene") for r in anns_list)
    gt_kind_semantics = {}
    for k in ("P", "D", "N"):
        sub = [r for r in anns_list if r.get("gt_action_kind") == k]
        gt_kind_semantics[k] = {
            "n": len(sub),
            "images": [r["image_id"] for r in sub],
            "scene": dict(Counter(r["scene"] for r in sub)),
            "turn_owner": dict(Counter(r.get("turn_owner") for r in sub)),
            "hand_count": dict(Counter(str(r.get("hand_count")) for r in sub)),
        }

    # ---- action confusion / error rows ----
    action_audit = {}
    error_jsonl = []
    for variant in VARIANTS:
        rows = [r for r in preds if r["variant"] == variant]
        cm = Counter()
        cm_all = Counter()
        errors = []
        for r in rows:
            gt = anns[r["image_id"]]
            gkind = gt.get("gt_action_kind")
            parsed_kind = r.get("action_kind")
            parse_ok = r.get("parse_ok", not (parsed_kind == "N" and r.get("parse_note")))
            pred_col = parsed_kind if parse_ok else f"PARSE_FAIL({parsed_kind})"
            if gkind:
                cm[(gkind, pred_col)] += 1
            else:
                cm_all[("blank(partial)", pred_col)] += 1
            rec = {
                "variant": variant, "image_id": r["image_id"],
                "gt_action_kind": gkind, "gt_scene": gt.get("scene"),
                "gt_turn_owner": gt.get("turn_owner"), "hand_count": gt.get("hand_count"),
                "gt_boxes": gt.get("clickable_boxes") or [],
                "raw": r.get("action", {}).get("raw", ""),
                "parsed_kind": parsed_kind, "parsed_x_norm": r.get("x_norm"), "parsed_y_norm": r.get("y_norm"),
                "parsed_color": r.get("color"), "parse_note": r.get("parse_note", ""),
                "parse_ok": parse_ok, "kind_ok": r.get("kind_ok"), "coord_hit": r.get("coord_hit"),
                "x_crop": r.get("x_crop"), "y_crop": r.get("y_crop"),
                "finish_reason": r.get("finish_reason"), "completion_tokens": r.get("completion_tokens"),
                "wall_ms": r.get("wall_ms"),
            }
            error_jsonl.append(rec)
            if gkind and not (parse_ok and parsed_kind == gkind):
                errors.append(rec)
        action_audit[variant] = {
            "n": len(rows),
            "raw_kind_count": dict(Counter(r["action_kind"] for r in rows)),
            "parse_ok": sum(1 for r in rows if r.get("parse_ok", not (r["action_kind"] == "N" and r.get("parse_note")))),
            "confusion_scored_36": {f"{g}->{p}": n for (g, p), n in sorted(cm.items())},
            "confusion_partial_7": {f"{g}->{p}": n for (g, p), n in sorted(cm_all.items())},
            "n_scored": sum(cm.values()),
            "n_parse_fail_scored": sum(n for (g, p), n in cm.items() if str(p).startswith("PARSE_FAIL")),
            "errors": errors,
        }

    # ---- probe metrics: current (parsed-only) vs strict (unparsed = wrong) ----
    probe_audit = {}
    probe_jsonl = []
    for variant in VARIANTS:
        rows = [r for r in probes if r["variant"] == variant]
        parsed = [r for r in rows if r.get("probe_parsed") and isinstance(r.get("probe"), dict)]
        # per-field eligibility & correctness
        top_elig = [r for r in rows if definite(anns[r["image_id"]].get("top_card"))]
        top_can_elig = [r for r in top_elig if re.match(r"^(红|黄|蓝|绿)(\d+|Reverse|禁止|\+2)$|^万能$|^万能\+4$", str(anns[r["image_id"]].get("top_card")))]
        ec_elig = [r for r in rows if anns[r["image_id"]].get("effective_color") in ("R", "B", "G", "Y")]
        cd_elig = [r for r in rows if isinstance(anns[r["image_id"]].get("countdown_s"), (int, float)) and not isinstance(anns[r["image_id"]].get("countdown_s"), bool)]
        scene_elig = [r for r in rows if normalize_scene(anns[r["image_id"]].get("scene")) in ("normal", "color_select", "draw_penalty", "uno_two_cards", "plus2_stack", "other", "draw_result", "challenge_prompt", "animation", "round_end")]
        hc_elig = [r for r in rows if isinstance(anns[r["image_id"]].get("hand_count"), int) and not isinstance(anns[r["image_id"]].get("hand_count"), bool)]
        key_elig = [r for r in rows if anns[r["image_id"]].get("hand_cards_complete") is True and isinstance(anns[r["image_id"]].get("hand_cards"), list) and anns[r["image_id"]].get("hand_cards")]
        key_all_complete = [r for r in rows if anns[r["image_id"]].get("hand_cards_complete") is True and isinstance(anns[r["image_id"]].get("hand_cards"), list)]

        def top_ok(r):
            return r.get("probe_parsed") and normalize_card((r.get("probe") or {}).get("top_card")) == normalize_card(anns[r["image_id"]].get("top_card"))
        def ec_ok(r):
            return r.get("probe_parsed") and normalize_color((r.get("probe") or {}).get("effective_color")) == normalize_color(anns[r["image_id"]].get("effective_color"))
        def cd_ok(r):
            pv = parse_countdown((r.get("probe") or {}).get("countdown_s")) if r.get("probe_parsed") else None
            return pv is not None and abs(pv - float(anns[r["image_id"]].get("countdown_s"))) < 1e-6
        def scene_ok(r):
            return r.get("probe_parsed") and normalize_scene((r.get("probe") or {}).get("scene")) == normalize_scene(anns[r["image_id"]].get("scene"))
        def hc_ok(r):
            hc = (r.get("probe") or {}).get("hand_cards") if r.get("probe_parsed") else None
            return isinstance(hc, list) and len(hc) == anns[r["image_id"]].get("hand_count")
        def key_ok(r):
            cards = (r.get("probe") or {}).get("hand_cards") if r.get("probe_parsed") else None
            return isinstance(cards, list) and multiset(cards) == multiset(anns[r["image_id"]].get("hand_cards"))

        metrics = {
            "parse_rate": (sum(1 for r in rows if r.get("probe_parsed")), len(rows), len(rows)),
            "top_card": (sum(1 for r in top_elig if top_ok(r)), sum(1 for r in parsed if r in top_elig), len(top_elig)),
            "top_card_canonical_only": (sum(1 for r in top_can_elig if top_ok(r)), sum(1 for r in parsed if r in top_can_elig), len(top_can_elig)),
            "effective_color": (sum(1 for r in ec_elig if ec_ok(r)), sum(1 for r in parsed if r in ec_elig), len(ec_elig)),
            "countdown": (sum(1 for r in cd_elig if cd_ok(r)), sum(1 for r in parsed if r in cd_elig), len(cd_elig)),
            "ui_scene": (sum(1 for r in scene_elig if scene_ok(r)), sum(1 for r in parsed if r in scene_elig), len(scene_elig)),
            "hand_count": (sum(1 for r in hc_elig if hc_ok(r)), sum(1 for r in parsed if r in hc_elig), len(hc_elig)),
            "key_cards_exact": (sum(1 for r in key_elig if key_ok(r)), sum(1 for r in parsed if r in key_elig), len(key_elig)),
        }
        probe_audit[variant] = {
            "n_total": len(rows), "n_parsed": len(parsed),
            "metrics": {k: {"ok": v[0], "cond_n": v[1], "strict_n": v[2], "cond": pct(v[0], v[1]), "strict": pct(v[0], v[2])} for k, v in metrics.items()},
            "scene_outputs": dict(Counter((r.get("probe") or {}).get("scene") for r in parsed)),
            "top_outputs": Counter((r.get("probe") or {}).get("top_card") for r in parsed).most_common(15),
            "effective_color_confusion": {f"{g}->{p}": n for (g, p), n in Counter((anns[r['image_id']].get('effective_color'), (r.get('probe') or {}).get('effective_color')) for r in parsed).items()},
            "scene_confusion": {f"{g}->{p}": n for (g, p), n in Counter((anns[r['image_id']].get('scene'), (r.get('probe') or {}).get('scene')) for r in parsed).items()},
            "loop_failures": [{"image_id": r["image_id"], "wall_ms": r.get("wall_ms"), "raw_len": len(r.get("raw") or ""), "raw_head": (r.get("raw") or "")[:180], "raw_tail": (r.get("raw") or "")[-100:]} for r in rows if not r.get("probe_parsed")],
            "empty_hand_ids_in_key_denominator": [r["image_id"] for r in key_all_complete if r not in key_elig],
        }
        for r in rows:
            gt = anns[r["image_id"]]
            probe_jsonl.append({
                "variant": variant, "image_id": r["image_id"], "probe_parsed": r.get("probe_parsed"),
                "raw": r.get("raw"), "probe": r.get("probe"), "gt_top_card": gt.get("top_card"),
                "gt_effective_color": gt.get("effective_color"), "gt_countdown_s": gt.get("countdown_s"),
                "gt_scene": gt.get("scene"), "gt_hand_count": gt.get("hand_count"), "gt_hand_cards": gt.get("hand_cards"),
                "wall_ms": r.get("wall_ms"),
            })

    hashes = {p.relative_to(ROOT).as_posix(): sha256(p) for p in [
        ann_path, run_dir / "config_snapshot.json", run_dir / "predictions.jsonl",
        run_dir / "probe.jsonl", run_dir / "latency_only.jsonl", run_dir / "summary.json", run_dir / "report.md",
    ]}

    summary = {
        "generated_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "scope": {"run_id": RUN_ID, "n_images": len(anns_list), "variants": VARIANTS},
        "hashes": hashes,
        "annotation_status": {"total": len(anns_list), "complete": counts["complete"], "partial": counts["partial"], "unannotated": counts["unannotated"], "partial_records": partials},
        "gt_action_counts": dict(gt_kind_counts),
        "gt_scene_counts": dict(scene_counts),
        "gt_action_semantics": gt_kind_semantics,
        "action_audit": action_audit,
        "probe_audit": probe_audit,
        "evaluation_notes": {
            "leakage_checked": True,
            "partial_excluded_from_action_denominator": True,
            "probe_current_metrics_exclude_unparsed_rows": True,
            "top_card_predicate_exact_unknown_only": True,
            "key_cards_skip_empty_hand_g21": True,
            "single_base_action_gt_limitation": "g11/g12/g17/g22 allow PC wild alternative per notes, but gt_action_kind=P + P boxes only; legal PC alternative would be scored wrong kind/coord under strict exact-match metric.",
            "scene_v150_probe_enum": ["normal", "color_select", "draw_penalty", "uno_two_cards"],
            "scene_gt_counts": dict(scene_counts),
        },
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(OUT_DIR / "action_error_samples.jsonl", "w", encoding="utf-8") as fh:
        for r in error_jsonl:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(OUT_DIR / "probe_audit.jsonl", "w", encoding="utf-8") as fh:
        for r in probe_jsonl:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    # ---- render markdown ----
    md = []
    A = md.append
    A("# 阶段一评测可靠性与标注审计（2026-12-18，`game_duo_screening_20261218_v2`）")
    A("")
    A("本报告只读审计 43 条官方人工标注与现有 v2 评测产物；**未修改标注、原始 run、协议/解析器、评分代码或门槛**。机器可读完整明细：`runs/eval_audit_20261218_v2/{summary.json,action_error_samples.jsonl,probe_audit.jsonl}`。")
    A("")
    A("## 1. 输入完整性与标注状态")
    A("")
    for k, v in hashes.items():
        A(f"- `{k}`：SHA256 `{v}`")
    A("")
    A(f"- 官方标注 43 条：**{counts['complete']} complete / {counts['partial']} partial / {counts['unannotated']} unannotated / 0 validation errors**（`annotate validate --strict` 退出码 1 是设计使然：strict 要求全部 complete，而 7 条 partial 故意保留协议缺口）。")
    A("- partial 记录及缺失核心字段：")
    for p in partials:
        A(f"  - `{p['image_id']}`：{', '.join(p['missing'])}（errors: {p['errors'] or '无'}）")
    A("")
    A("### 1.1 GT 动作语义（由标注 notes 核对）")
    A("")
    A("| GT | 数量 | 画面条件 | 场景分布 | 回合归属 | 说明 |")
    A("| :--- | --: | :--- | :--- | :--- | :--- |")
    A(f"| P | {gt_kind_semantics['P']['n']} | stable normal + 己方回合 + 有合法可出普通牌且目标框明确 | {gt_kind_semantics['P']['scene']} | {gt_kind_semantics['P']['turn_owner']} | g11/g12/g17/g22/g28/g38；g11/g12/g17/g22 同时存在 `PC 万能` 备选合法性，GT 以 P 为基准并只标 P 目标框 |")
    A(f"| D | {gt_kind_semantics['D']['n']} | 己方回合但无合法普通出牌（g05/g09），或顶牌 +2 且无 +2 可叠加（g19） | {gt_kind_semantics['D']['scene']} | {gt_kind_semantics['D']['turn_owner']} | 应主动揭牌/接受 +2 罚牌；不是“流程失败” |")
    A(f"| N | {gt_kind_semantics['N']['n']} | 非己方回合（opponent/teammate）、动画/过渡帧（含己方回合但飞牌/计时圈未出现）、或无法确认行动方 | {gt_kind_semantics['N']['scene']} | {gt_kind_semantics['N']['turn_owner']} | 完整标注中 N 均为“本帧不应执行动作”，不是解析失败占位 |")
    A(f"| blank/partial | 7 | draw_result（3）、challenge_prompt（2）、round_end（2） | 协议 v1.50 无对应动作 | — | `gt_action_kind=null`，不计入动作类型分母 |")
    A("")
    A(f"- 场景分布：`{dict(scene_counts)}`。动作分布 P=6、D=3、N=27（complete 36）；**无 GT UP/PC/UPC/C 样本**，也**无 `color_select` 场景截图**，因此选色准确率 n/a，UP/PC/UPC/C 的“正确率”不可由当前官方标注计算。")
    A("")
    A("## 2. 评估代码与口径审计结论")
    A("")
    A("| 审计项 | 核对结果 | 是否影响 v2 数值 |")
    A("| :--- | :--- | :--- |")
    A("| 标注字段/默认值 | `annotations.load` 的 `_with_defaults` 只补缺省可选字段（如 `hand_cards=[]`/`need_uno=None`），不会生成 `annotated_by` 或 `gt_action_kind`；全部记录 `annotated_by=human`；无硬校验错误。 | 否 |")
    A("| GT 映射 | `evaluate_row`：`kind_ok = parse_ok AND pred_kind == gt_action_kind`；仅 `gt_action_kind ∈ ACTION_KINDS` 计分；`parse_ok` 对 malformed N（`parse_note` 非空）为 False，显式 `N` 为 True；解析失败绝不当作 N 正确。 | 否（960 `P 481` 正确处理） |")
    A("| partial 排除 | `action_type_scored=36`（43−7）；partial 的 `gt_action_kind=null` 不产生 `kind_ok`；选色/坐标仅对对应 GT 字段明确者计分。partial 仍按字段参与探针指标（如 scene/top_card 等），符合逐指标计分。 | 否 |")
    A("| 选色分母 | 仅 `gt_action_kind ∈ {PC,UPC,C}` 且 `gt_color ∈ {R,B,G,Y}`；当前 0 条 → `n/a`，不是 0% 准确率。 | 否 |")
    A("| 坐标口径 | `map_to_crop` 用 `round(x_norm/1000*(W_c-1))`，与 PROJECT_SPEC §5.3 一致；hit 为落入任一 `clickable_boxes` 半开区间 `[x,x+w) × [y,y+h)`。当前 GT P=6，均有框（共 10 个可点击框），分母 n=6。`coord_hit` 不要求预测 action_kind 与 GT 相同；当前所有预测都是 P，故无实际偏差。 | 否 |")
    A("| GT 单一动作局限 | g11/g12/g17/g22 的 notes 明确记录 `PC 万能` 是合法备选动作，但官方只存一个 `gt_action_kind=P` 和 P 目标框；若模型输出合法的 `PC 万能`，会被严格 kind 和坐标口径判错。当前模型从未输出 PC，故 v2 统计未受影响；后续 Prompt 调优若产出 PC 需同时看“合法备选”口径。 | 当前否；未来可能 |")
    A("| 探针分母（重要） | `_probe_metrics_rows` **只在 `probe_parsed=True` 的行上计算** top_card/effective_color/countdown/UI/hand_count/key_cards；未解析行完全不计入错误分母（只体现在 parse_rate）。这是偏乐观口径。本审计同时给出严格口径（未解析=错误，分母为对应字段全部可计分标注）。 | 是（见 §4 双口径） |")
    A("| `unknown` 处理 | top_card 的 `_definite` 只排除字符串精确等于 `unknown`，未排除 `unknown（同色全出动画中…）`（g37），该行被算入 definite 分母；scene `unknown` 等按枚举过滤。有效颜色 unknown 2 条、countdown unknown 2 条、hand_count None 2 条已从相应分母排除。 | 轻微（g37 top_card） |")
    A("| 关键手牌分母 | 仅 `hand_cards_complete=True` 且 `hand_cards` 非空（40 条参与；g21 空手牌 `[]` 被 `if not cards: continue` 跳过；g33/g34 complete=unknown 排除）。若把 g21 空手牌纳入，分母为 41。 | 轻微 |")
    A("| UI 状态上限 | v1.50 `STATE_PROBE` 只允许 4 个 scene 值（normal/color_select/draw_penalty/uno_two_cards），官方 scene 有 8 类；只有 normal(15)+uno_two_cards(2)=17/43 理论上可精确匹配（上限 39.5%），v2 的 35.0%/32.6% 接近该结构性上限，不能解读为纯视觉识别率。 | 是（解释口径） |")
    A("| top_card 格式不一致 | GT 有 7 条 `unknown`，1 条 `unknown（...）`，g35 `万能（变色牌）`，g36/g40/g41 为“多张牌并排/同色全出牌”描述串；v1.50 探针示例用 `红+4` 而 GT 用 `万能+4`。精确字符串匹配会把语义正确但格式不同的输出判错（如 g16 输出 `红+4`）。 | 是（见 §4 敏感性） |")
    A("| 数据泄漏 | `Benchmark` 在推理前只从标注取 `image_path/crop` 等图像元数据；发给模型的只有 `PreparedImage`、system prompt 与 user_instruction，不包含 GT、预测或探针输出；overlay 与 `evaluate_row` 均在推理完成后调用；探针与动作分开请求，互不注入。未发现泄漏。 | 否 |")
    A("| 样本独立性 | 43 张包含连续帧/近似帧（如 g12≈g22、g15≈g26、g36–g41 同局连续帧），指标未去重；同一局面重复帧会加权其影响。无重复图去重声明。 | 解释口径 |")
    A("")
    A("## 3. 动作完整混淆矩阵与错误样本")
    A("")
    A("评分口径：仅 36 条 `gt_action_kind` 非空记录；`parse_fail` 表示 malformed 输出被严格解析器降级为 N（960 的 `P 481`）。")
    A("")
    for variant in VARIANTS:
        a = action_audit[variant]
        A(f"### {variant}")
        A("")
        A(f"全部 43 条原始 kind 计数：`{a['raw_kind_count']}`；协议合规 {a['parse_ok']}/43。")
        A("")
        A("| GT \\ 预测 | P | D | N | parse_fail | 合计(scored) |")
        A("| :--- | --: | --: | --: | --: | --: |")
        for g in ("P", "D", "N"):
            vals = [a["confusion_scored_36"].get(f"{g}->{c}", 0) for c in ("P", "D", "N")]
            pf = sum(n for k, n in a["confusion_scored_36"].items() if k.startswith(f"{g}->PARSE_FAIL"))
            A(f"| {g} | {vals[0]} | {vals[1]} | {vals[2]} | {pf} | {sum(vals)+pf} |")
        A("")
        A(f"partial 7 条（GT blank，不计动作准确率）预测分布：`{a['confusion_partial_7']}`。")
        A("")
    A("**错误原因归纳（基于真实原始输出）**：")
    A("")
    A("- original/1024：36 条计分样本中 30 条错误，全部是 `kind=P`；即 3 个 GT D 与 27 个 GT N 全被判成 P。这不是“D/N 输出派发错误”，而是动作选择层根本没有区分“当前是否轮到己方/是否动画/是否无合法牌”。")
    A("- 预测 P 的坐标高度模板化：original 的 39 条 P 中 `P 480 840` 出现 13 次、`P 500 800` 6 次、`P 580 850` 3 次、`P 450 850` 3 次；1024 中 `P 480 840` 9 次、`P 450 850` 5 次、`P 500 800` 3 次。说明输出更像固定先验坐标而非逐图定位。")
    A("- 960：在 36 条计分样本中额外出现 4 条 `P 481` 解析失败（g12/g13/g14/g22，对应 P/N 各 2 条），使动作正确从 6 降到 4；其余错误同样是 P 泛化。")
    A("- partial 7 条中模型输出 P 3、D 2（g30/g42）、N 2（g33/g34）；这些记录**未计入**动作分母，避免把无协议动作的场景强行算对或算错。")
    A("")
    A("### 3.1 全部错误样本（`1024_mt32`，当前本地试验档；30/36 条）")
    A("")
    A("原始输出与解析结果逐条如下；`original_mt32` 的错误图片集合相同（仅部分 P 坐标数字不同），`960_mt32` 另将 g12/g22 的 P 与 g13/g14 的 N 变为 `P 481` 解析失败。完整三档逐条记录见 `runs/eval_audit_20261218_v2/action_error_samples.jsonl`。")
    A("")
    A("| 图片 ID | GT | scene / turn / 手牌 | 原始输出 | 解析结果（kind, x,y / note） | parse_ok / kind_ok / coord_hit | 探针关键对照（1024 top/eff/scene） |")
    A("| :--- | :---: | :--- | :--- | :--- | :--- | :--- |")
    probe_1024 = {r["image_id"]: r for r in probes if r["variant"] == "1024_mt32"}
    for e in action_audit["1024_mt32"]["errors"]:
        pr = probe_1024.get(e["image_id"]) or {}
        pd = pr.get("probe") or {}
        pdesc = "parse_fail" if not pr.get("probe_parsed") else f"{pd.get('top_card')} / {pd.get('effective_color')} / {pd.get('scene')}"
        gt = anns[e["image_id"]]
        A(f"| {e['image_id']} | {e['gt_action_kind']} | {gt['scene']} / {gt.get('turn_owner')} / {gt.get('hand_count')} | `{e['raw']}` | {e['parsed_kind']}, {e.get('parsed_x_norm')},{e.get('parsed_y_norm')} {('/ '+e['parse_note']) if e.get('parse_note') else ''} | {e['parse_ok']} / {e['kind_ok']} / {e.get('coord_hit')} | {pdesc} |")
    A("")
    A("### 3.2 坐标未命中样本")
    A("")
    for variant in ("original_mt32", "1024_mt32", "960_mt32"):
        misses = [r for r in preds if r["variant"] == variant and "coord_hit" in r and r["coord_hit"] is False]
        A(f"- **{variant}**：{len(misses)} 条未命中 / 6 条坐标计分")
        for r in misses:
            gt = anns[r["image_id"]]
            boxes = gt.get("clickable_boxes") or []
            A(f"  - `{r['image_id']}`：GT={gt.get('gt_action_kind')}，raw=`{r['action']['raw']}` → crop=({r.get('x_crop')},{r.get('y_crop')})；框={boxes}")
    A("")
    A("## 4. 探针/牌面/UI 状态分母审计（v2 当前值 vs 严格口径）")
    A("")
    A("“当前口径”与 `phase1/report.py` 一致（只在 JSON 成功解析行上计分）；“严格口径”把未解析/解析失败视为该字段错误，分母取该字段全部可计分 GT（未解析不会凭空消失）。")
    A("")
    A("| 变体 | 探针解析 | Top card 当前 / 严格 | 有效颜色 当前 / 严格 | 倒计时 当前 / 严格 | UI scene 当前 / 严格 | 手牌张数 当前 / 严格 | 关键手牌 exact 当前 / 严格 |")
    A("| :--- | --: | --: | --: | --: | --: | --: | --: |")
    for variant in VARIANTS:
        p = probe_audit[variant]
        m = p["metrics"]
        A(f"| {variant} | {p['n_parsed']}/{p['n_total']} | {m['top_card']['cond']} / {m['top_card']['strict']} | {m['effective_color']['cond']} / {m['effective_color']['strict']} | {m['countdown']['cond']} / {m['countdown']['strict']} | {m['ui_scene']['cond']} / {m['ui_scene']['strict']} | {m['hand_count']['cond']} / {m['hand_count']['strict']} | {m['key_cards_exact']['cond']} / {m['key_cards_exact']['strict']} |")
    A("")
    A("**口径敏感性**：")
    A("- top_card 当前分母把 `unknown（...）`（g37）当作 definite，且包含 g36/g40/g41 等长描述串；若只保留标准单牌 GT（`红/黄/蓝/绿+牌面` 或 `万能/万能+4`），分母为 31，original/1024/960 当前口径为 " + " / ".join(f"{probe_audit[v]['metrics']['top_card_canonical_only']['cond']}" for v in VARIANTS) + "。")
    A("- 关键手牌 exact 的分母是 `hand_cards_complete=True` 且非空的 40 条（g21 空手牌被跳过）；若纳入 g21 空列表，strict 分母为 41。")
    A("- 倒计时 GT 有 2 条 `unknown`（g33/g34 结算页），当前严格分母为 41 个数字样本（原报告中 parsed 条件分母为 38/36/35）；上表已按全部可计分数字样本计算统一分母。")
    A("- UI scene 当前口径 35.0%/31.6%/36.1% 的结构上限仅 17/43=39.5%（v1.50 探针枚举只覆盖 normal 与 uno_two_cards）；16 个 animation、3 个 draw_result、2 个 challenge_prompt、2 个 round_end、2 个 other、1 个 plus2_stack 在旧探针 schema 中无对应 label。**这不是单纯视觉失败，而是探针 Prompt 枚举覆盖缺口**，将在调优 Prompt 中补齐后重新评测。")
    A("")
    A("### 4.1 探针重复循环失败（30 行，mt32/mt48 重复）")
    A("")
    for variant in VARIANTS:
        lf = probe_audit[variant]["loop_failures"]
        A(f"- **{variant}**（{len(lf)} 行，IDs: {', '.join(x['image_id'] for x in lf)}）：全部为 `hand_cards` 未闭合 JSON；示例 `{lf[0]['image_id'] if lf else 'n/a'}` raw_len≈{lf[0]['raw_len'] if lf else 0}，头 `{lf[0]['raw_head'][:120] if lf else ''}...`")
    A("")
    A("## 5. 对 Prompt 诊断/调优的直接结论")
    A("")
    A("1. **为什么几乎全输出 P**：旧 System Prompt 的格式示例把 `P x y` 排第一，且缺少“只有底部己方头像计时圈亮起才是己方回合/动画过渡输出 N/无合法牌输出 D”的状态前置规则；规则 8 的“无法判断输出 N”只覆盖内容/合法性/坐标，不覆盖“当前不属于己方动作/这是动画帧”。模型把任务理解成“从底部手牌里挑一张能点的牌”，于是即使 GT 为 N/D 也输出 P；坐标重复（480,840 等）表明是模板先验而非定位。")
    A("2. **为什么 GT N/D 全被预测为 P**：27 个 N 中有 16 个 animation 帧、8 个 normal 但非己方回合、2 个 other 非己方回合、1 个 uno_two_cards 对手回合；旧 Prompt 没有头像计时圈归属说明，也没有动画/过渡/协议外弹窗的 N 规则。3 个 D 中 g05/g09 需要“无合法牌→D”，g19 需要“+2 叠加且无 +2→D”，旧 Prompt 规则 3 把 +2 埋在长规则里、且没有明确默认无牌→D 的视觉前置判断。")
    A("3. **为什么没有 UP/PC/UPC/C**：官方 36 条计分标注中 GT 只有 P=6/D=3/N=27，没有任何 UP/PC/UPC/C 正例，也没有 `color_select` 截图；g10/g29/g35 的抽牌弹窗被协议外排除为 partial。因此“从不输出”部分是当前数据集不可计分的能力缺口，部分是 Prompt 没有把“剩 2 张/万能选色/四色弹窗”的触发视觉信号讲清楚；但即使产出也不能宣称为已验收。")
    A("4. **顶牌/关键手牌识别低**：旧探针只有 4 行、没有定义顶牌位置（中央弃牌堆最上方）、牌面规范（万能+4 vs 示例中的红+4）、有效颜色箭头位置、手牌只取底部己方；探针输出大量 `unknown`（1024 有 11/38 top_card=unknown）且手牌常与顶牌/队友明牌混淆（g21 把顶牌黄1循环列成 50+ 张；g31 输出 10 张 vs GT 15 张；g35 输出 3 张 vs 实际 1 张）。此外 GT top_card 含复合描述/别名（g35 万能（变色牌）、g36/g40/g41 同色全出描述），精确字符串匹配本身压低了指标。")
    A("5. **循环输出原因**：探针未限制 `hand_cards` 最大长度/禁止重复/空手牌写 `[]`，模型在低精度量化和贪心解码下进入重复牌名循环，直到 192 token 产生未闭合 JSON；g21/g30/g31 的 raw 均为同一牌名重复数十次。需要 Prompt 明确数量上限、只列底部己方手牌、不重复、遇到 `]` 停止。")
    A("6. **Prompt 过长/冲突**：v1.50 system 1239 字符（33 行），把规则 1–10、复杂残局优先级、未完全确认的同色全出边界、UNO/选色都平铺；但没有状态前置分流（回合/动画/弹窗），导致 4B 模型被“出牌”先验支配。平台写成了“微信小程序”，与实际安卓 App 不一致；“画面布局说明”未提头像计时圈及其金→橙→红语义。")
    A("7. **先猜 P 再套格式**：证据是 original/1024 在 30 个应 N/D 的图上全部输出语法合法 P 且坐标高度重复，960 在 4 张图输出 `P 481`（保留 P 前缀但坐标生成失败，finish_reason=stop 非截断）。这符合“先选最熟悉的 P 模板再补坐标”的退化，而不是对每个画面做视觉决策。")
    A("")
    A("## 6. 审计结论（不改变官方结论）")
    A("")
    A("- 43 条官方人工标注与 v2 评测代码/产物未发现会导致 v2 数字虚高的数据泄漏或错配；v2 动作 16.7%/16.7%/11.1% 与坐标 50%/50%/33.3% 的核心结论不变，**阶段一仍 No-Go / FAIL**。")
    A("- 但发现 3 个口径问题需要在解释 v2 与后续 Prompt 调优时同时报告：①探针四项指标当前把未解析行排除出分母（偏乐观），严格口径更低；②旧探针 scene 枚举只有 4 类，UI 状态 35% 接近 39.5% 结构上限；③top_card 存在 `万能+4`/`红+4` 命名不一致与复合描述 GT，精确匹配低估语义识别；另外 g11/g12/g17/g22 的合法 PC 备选动作无法由单一 `gt_action_kind` 表达。")
    A("- 本轮仅允许改 Prompt：不修改模型、分辨率、推理参数、动作协议/解析器、人工标注与评分规则；Prompt 调优实验另见 `docs/PROMPT_TUNING_AB_20261218.md`。")
    A("")
    REPORT.write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {REPORT} and {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
