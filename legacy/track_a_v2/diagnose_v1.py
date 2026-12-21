#!/usr/bin/env python3
"""Read-only error attribution for Track A v1 predictions (Gold-43 + r02).

Reads existing v1 eval predictions and frozen annotations (never writes them),
writes a diagnostic JSON/Markdown under TRACK_A_V2_EVAL_DIR (default runs/eval_track_a_v2/).
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.report import normalize_card, normalize_color  # noqa: E402
from uno_engine.cards import parse_card  # noqa: E402

GOLD_ANN = ROOT / "data/annotations/annotations.jsonl"
V1_GOLD_PRED = ROOT / "runs/track_a_v1_eval_20261218/predictions_gold43.jsonl"
V1_R02_PRED = ROOT / "runs/track_a_v1_eval_20261218/predictions_r02.jsonl"
OUT_DIR = Path(os.environ["TRACK_A_V2_EVAL_DIR"]) if os.environ.get("TRACK_A_V2_EVAL_DIR") else (ROOT / "runs/eval_track_a_v2")

_COLOR_MAP = {"R": "R", "Y": "Y", "G": "G", "B": "B", None: "WILD"}


def parse_label(label: Any) -> tuple[str, str] | None:
    """Parse a Chinese/English card label into schema (color, symbol)."""
    if label is None:
        return None
    s = str(label).strip()
    if not s or s.lower() in ("unknown", "unknown（看不清）", "看不清"):
        return None
    c = parse_card(s)
    if c is None:
        return None
    if c.kind in ("wild", "wild4"):
        color = "WILD"
    else:
        color = getattr(c, "color", None)
        if color not in ("R", "Y", "G", "B"):
            return None
    if c.kind == "number":
        sym = str(c.value)
    elif c.kind in ("skip", "reverse", "draw2", "wild", "wild4"):
        sym = c.kind
    else:
        return None
    return color, sym


def confusion_top(counter: Counter, k: int = 10) -> list[dict]:
    return [{"pair": a, "count": n} for a, n in counter.most_common(k)]


def analyze_gold() -> dict:
    gts = [json.loads(l) for l in GOLD_ANN.read_text(encoding="utf-8").splitlines() if l.strip()]
    gt_by_id = {g["image_id"]: g for g in gts}
    preds = [json.loads(l) for l in V1_GOLD_PRED.read_text(encoding="utf-8").splitlines() if l.strip()]
    pred_by_id = {p["image_id"]: p["prediction"] for p in preds}

    top_n = top_color_ok = top_sym_ok = top_joint_ok = 0
    top_sym_conf = Counter()
    top_pair_conf = Counter()
    top_errors = []

    hand_n = hand_color_ok = hand_sym_ok = hand_joint_ok = 0
    hand_sym_conf = Counter()
    hand_pair_conf = Counter()
    hand_frames_scored = 0
    hand_errors_samples = []

    for g in gts:
        iid = g["image_id"]
        p = pred_by_id[iid]
        # ---------- top card ----------
        gtop = g.get("top_card")
        gp = parse_label(gtop)
        pred_top = p.get("top_card") or {}
        pcolor = pred_top.get("color", "UNKNOWN")
        psym = pred_top.get("symbol", "UNKNOWN")
        if gp is not None:
            top_n += 1
            gc, gs = gp
            c_ok = pcolor == gc
            s_ok = psym == gs
            j_ok = c_ok and s_ok
            top_color_ok += int(c_ok)
            top_sym_ok += int(s_ok)
            top_joint_ok += int(j_ok)
            if not s_ok:
                top_sym_conf[f"{gs}->{psym}"] += 1
            if not j_ok:
                top_pair_conf[f"{gc}{gs}->{pcolor}{psym}"] += 1
        if iid in {e["image_id"] for e in []}:
            pass

        # ---------- hand cards (position-wise for complete GT) ----------
        gt_cards = g.get("hand_cards")
        if g.get("hand_cards_complete") is True and isinstance(gt_cards, list) and gt_cards:
            slots = p.get("hand_slots") or []
            parsed_gt = [parse_label(x) for x in gt_cards]
            if len(slots) == len(gt_cards) and all(x is not None for x in parsed_gt):
                hand_frames_scored += 1
                for gtl, slot in zip(parsed_gt, slots):
                    gc, gs = gtl
                    pcolor = slot.get("color", "UNKNOWN")
                    psym = slot.get("symbol", "UNKNOWN")
                    c_ok = pcolor == gc
                    s_ok = psym == gs
                    hand_n += 1
                    hand_color_ok += int(c_ok)
                    hand_sym_ok += int(s_ok)
                    hand_joint_ok += int(c_ok and s_ok)
                    if not s_ok:
                        hand_sym_conf[f"{gs}->{psym}"] += 1
                    if not (c_ok and s_ok) and len(hand_errors_samples) < 25:
                        hand_errors_samples.append(
                            {
                                "image_id": iid,
                                "gt": f"{gc}{gs}",
                                "pred": f"{pcolor}{psym}",
                                "color_ok": c_ok,
                                "symbol_ok": s_ok,
                            }
                        )

    # Gold top error reason summary (all strict definite GT errors as in v1 report)
    for g in gts:
        iid = g["image_id"]
        gtop = g.get("top_card")
        if gtop is None or (isinstance(gtop, str) and (not gtop.strip() or gtop.strip().lower() == "unknown")):
            continue
        p = pred_by_id[iid]
        pred_label = p.get("top_card_label")
        if normalize_card(pred_label) == normalize_card(gtop):
            continue
        gp = parse_label(gtop)
        pp = parse_label(pred_label)
        pred_top = p.get("top_card") or {}
        if normalize_card(pred_label) == "unknown" or pred_top.get("color") == "UNKNOWN":
            cat = "pred_unknown_abstain"
        elif gp is None:
            cat = "gt_noncanonical_multicard_or_note"
        elif pp is None:
            cat = "pred_unparsed"
        elif gp == pp:
            cat = "text_normalization_only"
        elif gp[0] == pp[0]:
            cat = "color_ok_symbol_wrong"
        elif gp[1] == pp[1]:
            cat = "symbol_ok_color_wrong"
        else:
            cat = "color_and_symbol_wrong"
        top_errors.append(
            {
                "image_id": iid,
                "gt_top_card": gtop,
                "pred_top_card": pred_label,
                "pred_color": pred_top.get("color"),
                "pred_symbol": pred_top.get("symbol"),
                "confidence": round(float(pred_top.get("confidence", 0.0)), 4),
                "unknown_conf": round(float(pred_top.get("unknown_conf", 0.0)), 4),
                "category": cat,
                "gt_parsed": f"{gp[0]}{gp[1]}" if gp else None,
                "pred_parsed": f"{pp[0]}{pp[1]}" if pp else None,
                "scene": g.get("scene"),
                "pred_scene": p.get("scene"),
                "notes": g.get("notes", ""),
            }
        )

    action_errors = []
    for g in gts:
        iid = g["image_id"]
        if iid not in ("uno_duo_g05", "uno_duo_g09"):
            continue
        p = pred_by_id[iid]
        action_errors.append(
            {
                "image_id": iid,
                "gt_action_kind": g.get("gt_action_kind"),
                "pred_action_kind": p.get("action_kind"),
                "action_line": p.get("action_line"),
                "gt_scene": g.get("scene"),
                "pred_scene": p.get("scene"),
                "gt_top_card": g.get("top_card"),
                "pred_top_card": p.get("top_card_label"),
                "pred_top_color": (p.get("top_card") or {}).get("color"),
                "pred_top_symbol": (p.get("top_card") or {}).get("symbol"),
                "gt_effective_color": g.get("effective_color"),
                "pred_effective_color": p.get("effective_color"),
                "gt_hand_cards": g.get("hand_cards"),
                "pred_hand_cards": p.get("hand_cards"),
                "decision": p.get("decision"),
                "gt_notes": g.get("notes", ""),
            }
        )

    def rate(a: int, b: int) -> float | None:
        return round(a / b, 4) if b else None

    return {
        "top_card": {
            "n_parsed_single_card_gt": top_n,
            "color_accuracy": rate(top_color_ok, top_n),
            "symbol_accuracy": rate(top_sym_ok, top_n),
            "joint_accuracy": rate(top_joint_ok, top_n),
            "color_correct": top_color_ok,
            "symbol_correct": top_sym_ok,
            "joint_correct": top_joint_ok,
            "top10_symbol_confusions": confusion_top(top_sym_conf, 10),
            "top10_color_symbol_confusions": confusion_top(top_pair_conf, 10),
            "all_errors_22": top_errors,
            "error_category_counts": dict(Counter(e["category"] for e in top_errors)),
        },
        "hand_cards_positionwise_complete_gt": {
            "frames_scored": hand_frames_scored,
            "n_cards": hand_n,
            "color_accuracy": rate(hand_color_ok, hand_n),
            "symbol_accuracy": rate(hand_sym_ok, hand_n),
            "joint_accuracy": rate(hand_joint_ok, hand_n),
            "color_correct": hand_color_ok,
            "symbol_correct": hand_sym_ok,
            "joint_correct": hand_joint_ok,
            "top10_symbol_confusions": confusion_top(hand_sym_conf, 10),
            "top10_color_symbol_confusions": confusion_top(hand_pair_conf, 10),
            "error_samples_first25": hand_errors_samples,
        },
        "action_errors": action_errors,
    }


def analyze_r02() -> dict:
    rows = [json.loads(l) for l in V1_R02_PRED.read_text(encoding="utf-8").splitlines() if l.strip()]
    aligned = [r for r in rows if r["silver"].get("ds_aligned") and r["silver"].get("ds_hand_cards")]
    n = color_ok = sym_ok = joint_ok = 0
    sym_conf = Counter()
    pair_conf = Counter()
    unseen_examples = Counter()
    unseen_detail = []
    # Specific v1病灶 checks requested: DS labels involving 7 / 2 / Reverse
    target_labels = {"黄7", "红2", "红Reverse"}
    target_stats = {lab: {"total": 0, "predicted_correct": 0, "pred_top": Counter()} for lab in target_labels}
    for r in aligned:
        ds_labels = r["silver"]["ds_hand_cards"]
        slots = r["prediction"].get("hand_slots") or []
        if len(slots) != len(ds_labels):
            continue
        for dlab, slot in zip(ds_labels, slots):
            gp = parse_label(dlab)
            if gp is None:
                continue
            gc, gs = gp
            pcolor = slot.get("color", "UNKNOWN")
            psym = slot.get("symbol", "UNKNOWN")
            c_ok = pcolor == gc
            s_ok = psym == gs
            n += 1
            color_ok += int(c_ok)
            sym_ok += int(s_ok)
            joint_ok += int(c_ok and s_ok)
            if not s_ok:
                sym_conf[f"{gs}->{psym}"] += 1
            if not (c_ok and s_ok):
                pair_conf[f"{gc}{gs}->{pcolor}{psym}"] += 1
            if dlab in target_stats:
                ts = target_stats[dlab]
                ts["total"] += 1
                ts["predicted_correct"] += int(c_ok and s_ok)
                ts["pred_top"][f"{pcolor}{psym}"] += 1
            # color-symbol combo frequency in train dataset (filled by caller summary separately)
    # top card on r02 (v1 prediction has no top_card color/symbol? check)
    top_rows = [r for r in rows if r["silver"].get("fused_top_card")]
    top_color_ok = top_sym_ok = top_joint_ok = top_n = 0
    top_sym_conf = Counter()
    top_pair_conf = Counter()
    for r in top_rows:
        gp = parse_label(r["silver"]["fused_top_card"])
        if gp is None:
            continue
        tc = r["prediction"].get("top_card") or {}
        pcolor, psym = tc.get("color", "UNKNOWN"), tc.get("symbol", "UNKNOWN")
        gc, gs = gp
        c_ok, s_ok = pcolor == gc, psym == gs
        top_n += 1
        top_color_ok += int(c_ok)
        top_sym_ok += int(s_ok)
        top_joint_ok += int(c_ok and s_ok)
        if not s_ok:
            top_sym_conf[f"{gs}->{psym}"] += 1
        if not (c_ok and s_ok):
            top_pair_conf[f"{gc}{gs}->{pcolor}{psym}"] += 1
    for lab in target_stats:
        target_stats[lab]["pred_top"] = dict(target_stats[lab]["pred_top"])

    def rate(a: int, b: int) -> float | None:
        return round(a / b, 4) if b else None

    return {
        "aligned_key_hand_positionwise": {
            "n_frames": len(aligned),
            "n_cards": n,
            "color_accuracy": rate(color_ok, n),
            "symbol_accuracy": rate(sym_ok, n),
            "joint_accuracy": rate(joint_ok, n),
            "color_correct": color_ok,
            "symbol_correct": sym_ok,
            "joint_correct": joint_ok,
            "top10_symbol_confusions": confusion_top(sym_conf, 10),
            "top10_color_symbol_confusions": confusion_top(pair_conf, 10),
            "target_unseen_combo_check": target_stats,
            "target_stats": target_stats,
        },
        "top_card_vs_fused_silver": {
            "n": top_n,
            "color_accuracy": rate(top_color_ok, top_n),
            "symbol_accuracy": rate(top_sym_ok, top_n),
            "joint_accuracy": rate(top_joint_ok, top_n),
            "color_correct": top_color_ok,
            "symbol_correct": top_sym_ok,
            "joint_correct": top_joint_ok,
            "top10_symbol_confusions": confusion_top(top_sym_conf, 10),
            "top10_color_symbol_confusions": confusion_top(top_pair_conf, 10),
        },
    }


def render_md(diag: dict) -> str:
    g = diag["gold"]
    r = diag["r02"]
    gt = g["top_card"]
    gh = g["hand_cards_positionwise_complete_gt"]
    rt = r["top_card_vs_fused_silver"]
    rh = r["aligned_key_hand_positionwise"]
    lines = ["# Track A v1 误差归因（只读诊断）", ""]
    lines += [
        f"- Gold-43 顶牌（可解析单卡 GT n={gt['n_parsed_single_card_gt']}）："
        f"颜色准确率 {gt['color_accuracy']*100:.1f}%，符号准确率 {gt['symbol_accuracy']*100:.1f}%，联合 {gt['joint_accuracy']*100:.1f}%",
        f"- Gold-43 手牌（完整 GT 位置对齐 n={gh['n_cards']} 张）："
        f"颜色 {gh['color_accuracy']*100:.1f}%，符号 {gh['symbol_accuracy']*100:.1f}%，联合 {gh['joint_accuracy']*100:.1f}%",
        f"- r02 对齐手牌（位置对齐 n={rh['n_cards']} 张）："
        f"颜色 {rh['color_accuracy']*100:.1f}%，符号 {rh['symbol_accuracy']*100:.1f}%，联合 {rh['joint_accuracy']*100:.1f}%",
        f"- r02 顶牌（fused silver n={rt['n']}）："
        f"颜色 {rt['color_accuracy']*100:.1f}%，符号 {rt['symbol_accuracy']*100:.1f}%，联合 {rt['joint_accuracy']*100:.1f}%",
        "",
        "## Top-10 符号混淆（r02 对齐手牌）",
    ]
    for it in rh["top10_symbol_confusions"]:
        lines.append(f"- `{it['pair']}` × {it['count']}")
    lines += ["", "## Top-10 颜色-符号对混淆（r02 对齐手牌）"]
    for it in rh["top10_color_symbol_confusions"]:
        lines.append(f"- `{it['pair']}` × {it['count']}")
    lines += ["", "## r02 指定未见解组合核查（v1）"]
    for lab, st in rh["target_unseen_combo_check"].items():
        lines.append(f"- DS `{lab}`：total={st['total']}，v1 联合正确={st['predicted_correct']}，预测分布={st['pred_top']}")
    lines += ["", "## Gold-43 顶牌 22 错例归因摘要"]
    lines.append(f"- 类别计数：`{gt['error_category_counts']}`")
    for e in gt["all_errors_22"]:
        lines.append(
            f"- {e['image_id']} GT=`{e['gt_top_card']}` -> Pred=`{e['pred_top_card']}` "
            f"[{e['category']}] conf={e['confidence']:.2f} unk={e['unknown_conf']:.2f} scene={e['scene']}/{e['pred_scene']}"
        )
    lines += ["", "## Gold-43 动作错例 g05 / g09"]
    for a in g["action_errors"]:
        lines.append(
            f"- {a['image_id']}：GT={a['gt_action_kind']} -> Pred={a['pred_action_kind']} ({a['action_line']})；"
            f"GT scene={a['gt_scene']} Pred scene={a['pred_scene']}；GT top={a['gt_top_card']} "
            f"Pred top={a['pred_top_card']}；decision_reason={a['decision'].get('reason')}；"
            f"selected={a['decision'].get('selected_card')} legal={a['decision'].get('legal_cards')}"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    diag = {"gold": analyze_gold(), "r02": analyze_r02()}
    (OUT_DIR / "v1_error_attribution.json").write_text(
        json.dumps(diag, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = render_md(diag)
    (OUT_DIR / "v1_error_attribution.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
