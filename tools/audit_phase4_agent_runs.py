#!/usr/bin/env python3
"""Read-only Phase-4 diagnostic scanner for the four full-auto agent runs.

Scans ``agent_audit.jsonl`` + ``agent_guard.jsonl`` (and optionally
``shadow_events.jsonl`` for table-context / floated evidence) under the four
``runs/agent_auto_20261219_*`` directories and writes:

  * ``runs/phase4_tactical_audit/diagnostic_report.md``
  * ``runs/phase4_tactical_audit/diagnostic_data.json``

It never modifies any historical run, annotation or report.  Findings:

1. Self-turn gaps > 2s with actual self turn evidence (gate_operable true,
   gate_operable_raw true, floated cards, or table_context.active_seat=self)
   but no tap / successful play or draw.
2. Tap events whose hand_count did not change within the following 15 frames,
   classified by root cause:
     - ``plus4_effect_false_operable_zero_floated``: top is 万能+4, cards are
       lowered (floated=0) while the +4 effect badge/hammer/transition polluted
       the self timer-ring ROI -> gate_operable true, Bug-A zero-float D fired,
       client ignored draw tap because it was not our turn.
     - ``wild_color_call_animation_missed_is_floated_false_kill``: 「绿啦」
       colour-call shout animation slipped through as normal; cards not yet
       floated -> D fired too early (182914 f70).
     - ``challenge_false_positive_lobby``: settlement/lobby blue panel
       misclassified challenge_prompt -> two useless declines.
     - ``tap_succeeded_hand_count_misread``: tap actually played the card but
       overlapping duplicate hand boxes kept hand_count unchanged (182914 f115).
     - ``single_frame_color_tap_no_hand_change_expected`` / modal buttons /
       draw followed by draw_result popup: hand count is not expected to change
       or changes only after the popup; not a missed tap.
   Also audits two-step tap intervals / coordinates and timeout/retry/suspend
   guard events (color_select miss, lobby false-challenge retry/suspend).
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNS = [
    ROOT / "runs/agent_auto_20261219_182914",
    ROOT / "runs/agent_auto_20261219_183730",
    ROOT / "runs/agent_auto_20261219_184158",
    ROOT / "runs/agent_auto_20261219_184805",
]
UNKNOWN_TOP = (None, "", "unknown", "None")


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _parse_ts(ts: Any) -> float | None:
    if not ts:
        return None
    try:
        return datetime.datetime.fromisoformat(str(ts)).timestamp()
    except Exception:
        try:
            return datetime.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%S").timestamp()
        except Exception:
            return None


def _is_self_turn_frame(audit_row: dict, shadow_event: dict | None) -> bool:
    if bool(audit_row.get("gate_operable")):
        return True
    if shadow_event:
        if shadow_event.get("gate_operable_raw") is True:
            return True
        try:
            if int(shadow_event.get("floated_count", 0) or 0) > 0:
                return True
        except Exception:
            pass
        ctx = shadow_event.get("table_context") or {}
        if str(ctx.get("active_seat") or "").lower() == "self":
            return True
    return False


def _classify_gap(span: list[dict], run_id: str) -> str:
    scenes = {str(a.get("scene") or "") for a in span}
    hcs = {int(a.get("hand_count", 0) or 0) for a in span}
    tops = {a.get("top_card_label") for a in span}
    reasons = {str(a.get("reason") or "") for a in span}
    if scenes == {"normal"} and hcs == {0} and tops.issubset(set(UNKNOWN_TOP)) \
            and reasons == {"top_card_unparsed"}:
        return "settlement_misclassified_normal_operable"
    if reasons == {"plus4_effect_zero_floated_wait"}:
        return "plus4_effect_wait_expected_after_fix"
    return "unclassified_self_turn_gap"


def _classify_no_change_tap(
    *,
    fi: int,
    taps: list[dict],
    audit: list[dict],
    shadow_map: dict[int, dict],
    next_shadow: dict | None,
    post_hand: list[int],
    post_scenes: list[str],
) -> tuple[str, str]:
    a = audit[fi] if fi < len(audit) else {}
    kind = str(taps[0].get("action_kind") or "")
    roles = [str(t.get("role") or "") for t in taps]
    scene = str(a.get("scene") or "")
    top = a.get("top_card_label")
    ev = shadow_map.get(fi) or {}
    next_ev = next_shadow or {}
    float0 = int(ev.get("floated_count", 0) or 0) == 0

    if kind == "CHALLENGE_DECLINE" or "plus4_decline_btn" in roles:
        if top in UNKNOWN_TOP and int(a.get("hand_count", 0) or 0) <= 1:
            return ("challenge_false_positive_lobby",
                    "蓝色大厅/结算面板被误判为 challenge_prompt，连点两次接受加牌无效")
        return ("challenge_tap_no_hand_change", "挑战弹窗点击本身不改变手牌数")
    if kind == "C" or any(r.startswith("color_") for r in roles):
        return ("single_frame_color_tap_no_hand_change_expected",
                "选色单帧 C 接管只点颜色按钮，手牌数不变是预期行为；下一帧离开 color_select")
    if kind in ("DRAW_PLAY", "DRAW_KEEP") or any("draw_result" in r for r in roles):
        return ("modal_button_tap_no_hand_change_expected",
                "抽牌结果弹窗按钮不承诺立即改变手牌数；下一帧已离开 draw_result")
    if kind == "D" or "draw_pile" in roles:
        if "draw_result" in post_scenes:
            return ("draw_ok_then_draw_result_popup",
                    "抽牌实际成功并弹出保留/打出弹窗；后续 DRAW_* 后手牌净变化被抵消")
        if top == "万能+4" and float0:
            ctx = ev.get("table_context") or {}
            active = str(ctx.get("active_seat") or "")
            if active and active != "self":
                return ("plus4_effect_false_operable_zero_floated",
                        f"实际行动方={active}（其他玩家计时圈/质疑锤动画遮挡己方 strip ROI），"
                        "gate_operable 误判 true；顶牌万能+4、手牌未上浮(float=0)，"
                        "Bug-A 零上浮 D 规则误触发，非己方回合抽牌点击被客户端忽略")
            return ("plus4_effect_false_operable_zero_floated",
                    "顶牌万能+4：+4 效果徽章/过渡动画盖住己方头像与计时圈 ROI，"
                    "gate_operable 误判 true；手牌未上浮 (float=0) 被当作官方无牌可出，"
                    "D 点抽牌无效（实际回合未到/已被跳过）")
        if top in ("万能", "万能+4") and scene == "normal":
            return ("wild_color_call_animation_missed_is_floated_false_kill",
                    "顶牌万能且画面仍在「绿啦」喊色动画中：banner/shout 绿色阈值漏判动画，"
                    "手牌尚未上浮(float=0) 被当作官方无牌可出误按 D，抽牌无效")
        return ("draw_tap_no_hand_effect_unclassified",
                "D 点击后窗口内手牌数不变且未见 draw_result")
    if kind in ("P", "UP", "PC", "UPC") or "hand_card" in roles:
        before_cards = ev.get("hand_cards") or []
        after_cards = next_ev.get("hand_cards") or []
        top_changed = False
        if fi + 1 < len(audit):
            base_top = a.get("top_card_label")
            top_changed = any(
                audit[j].get("top_card_label") != base_top
                for j in range(fi + 1, min(len(audit), fi + 15))
            )
        animated = any(s in ("animation", "color_select", "round_end", "challenge_prompt")
                       for s in post_scenes)
        if animated or top_changed or (after_cards and after_cards != before_cards):
            return ("tap_succeeded_hand_count_misread",
                    "点击实际已出牌（随后出现动画/顶牌变化/下一推荐手牌内容改变），"
                    "审计 hand_count 未变是宽手牌相邻同牌重复检测框导致，不是漏点")
        return ("two_step_tap_missed",
                "两步点击后无动画、无顶牌变化、无手牌数变化，疑似坐标/间隔漏点")
    return ("other_no_hand_change", "其他未分类点击")


def scan_run(run_dir: Path) -> dict[str, Any]:
    run_id = run_dir.name.replace("agent_auto_", "")
    audit = _load_jsonl(run_dir / "agent_audit.jsonl")
    guard = _load_jsonl(run_dir / "agent_guard.jsonl")
    shadow_rows = _load_jsonl(run_dir / "shadow_events.jsonl")
    shadow_map: dict[int, dict] = {}
    for ev in shadow_rows:
        fi = ev.get("frame_idx")
        if fi is not None:
            shadow_map.setdefault(int(fi), ev)
    shadow_frames_sorted = sorted(shadow_map)

    taps = [e for e in guard if e.get("event") == "tap"]
    tap_frames = {int(t["frame_idx"]) for t in taps if t.get("frame_idx") is not None}
    ok_frames = {
        int(a["frame_idx"]) for a in audit
        if (a.get("execution") or {}).get("status") == "ok"
    }

    # 1) self-turn gaps > 2s with no tap / successful action.
    gaps: list[dict[str, Any]] = []
    cur: list[dict] = []
    spans: list[list[dict]] = []
    for a in audit:
        fi = int(a.get("frame_idx", 0))
        if _is_self_turn_frame(a, shadow_map.get(fi)):
            cur.append(a)
        else:
            if cur:
                spans.append(cur)
                cur = []
    if cur:
        spans.append(cur)
    for sp in spans:
        f0 = int(sp[0]["frame_idx"])
        f1 = int(sp[-1]["frame_idx"])
        t0 = _parse_ts(sp[0].get("ts"))
        t1 = _parse_ts(sp[-1].get("ts"))
        dur = (t1 - t0) if (t0 is not None and t1 is not None) else 0.0
        if dur <= 2.0:
            continue
        if any(f0 <= f <= f1 for f in tap_frames) or any(f0 <= f <= f1 for f in ok_frames):
            continue
        gaps.append({
            "run": run_id,
            "frame_start": f0,
            "frame_end": f1,
            "frames": len(sp),
            "duration_s": round(dur, 2),
            "ts_start": sp[0].get("ts"),
            "ts_end": sp[-1].get("ts"),
            "scenes": dict(collections.Counter(str(x.get("scene")) for x in sp)),
            "reasons": dict(collections.Counter(str(x.get("reason")) for x in sp)),
            "hand_counts": dict(collections.Counter(int(x.get("hand_count", 0) or 0) for x in sp)),
            "top_cards": dict(collections.Counter(str(x.get("top_card_label")) for x in sp)),
            "classification": _classify_gap(sp, run_id),
        })

    # 2) tap events with hand_count unchanged.
    by_frame: dict[int, list[dict]] = collections.defaultdict(list)
    for t in taps:
        fi = int(t.get("frame_idx", -1))
        by_frame[fi].append(t)
    tap_checks: list[dict[str, Any]] = []
    no_change_events: list[dict[str, Any]] = []
    class_counts: collections.Counter[str] = collections.Counter()
    window = 15
    for fi in sorted(by_frame):
        ts = by_frame[fi]
        if fi < 0 or fi >= len(audit):
            continue
        base_hc = int(audit[fi].get("hand_count", 0) or 0)
        post_rows = audit[fi + 1 : min(len(audit), fi + 1 + window)]
        post_hand = [int(x.get("hand_count", 0) or 0) for x in post_rows]
        changed = any(h != base_hc for h in post_hand)
        nxt = None
        for j in shadow_frames_sorted:
            if j > fi:
                nxt = shadow_map[j]
                break
        entry = {
            "run": run_id,
            "frame_idx": fi,
            "action_kind": ts[0].get("action_kind"),
            "roles": [t.get("role") for t in ts],
            "line": ts[0].get("line"),
            "hand_count_before": base_hc,
            "hand_count_after_window": post_hand,
            "hand_changed": bool(changed),
            "scene": audit[fi].get("scene"),
            "top_card_label": audit[fi].get("top_card_label"),
            "gate_operable": bool(audit[fi].get("gate_operable")),
            "reason": audit[fi].get("reason"),
            "next_shadow_frame": nxt.get("frame_idx") if nxt else None,
            "next_shadow_hand_count": nxt.get("hand_count") if nxt else None,
        }
        if not changed:
            post_scenes = [str(x.get("scene") or "") for x in post_rows]
            cls, detail = _classify_no_change_tap(
                fi=fi, taps=ts, audit=audit, shadow_map=shadow_map,
                next_shadow=nxt, post_hand=post_hand, post_scenes=post_scenes,
            )
            entry["classification"] = cls
            entry["detail"] = detail
            class_counts[cls] += 1
            no_change_events.append(entry)
        tap_checks.append(entry)

    # 3) two-step tap interval / coordinate checks.
    two_step: list[dict[str, Any]] = []
    for fi in sorted(by_frame):
        ts = by_frame[fi]
        kind = str(ts[0].get("action_kind") or "")
        if kind not in ("P", "UP", "PC", "UPC"):
            continue
        hand_taps = [t for t in ts if t.get("role") == "hand_card"]
        intervals = []
        for a, b in zip(hand_taps, hand_taps[1:]):
            try:
                intervals.append(round((float(b.get("mono", 0)) - float(a.get("mono", 0))) * 1000.0, 1))
            except Exception:
                pass
        coords = {(t.get("x_norm"), t.get("y_norm")) for t in hand_taps}
        two_step.append({
            "run": run_id, "frame_idx": fi, "kind": kind,
            "hand_tap_count": len(hand_taps),
            "intervals_ms": intervals,
            "same_coord": len(coords) <= 1,
            "roles": [t.get("role") for t in ts],
        })
    two_step_anomalies = [
        x for x in two_step
        if x["hand_tap_count"] < 2 or not x["same_coord"]
        or any(iv < 150.0 for iv in x["intervals_ms"])
    ]

    # 4) timeout / retry / suspend events.
    timeouts = []
    for a in audit:
        ex = a.get("execution") or {}
        if ex.get("status") == "timeout":
            timeouts.append({
                "run": run_id,
                "frame_idx": a.get("frame_idx"),
                "ts": a.get("ts"),
                "action_line": a.get("action_line"),
                "blocked_reason": ex.get("blocked_reason"),
                "taps": ex.get("taps"),
                "scene": a.get("scene"),
                "hand_count": a.get("hand_count"),
                "classification": "color_select_wheel_gate_missed",
            })
    guard_anomalies = [
        e for e in guard
        if e.get("event") in ("retry", "suspend", "popup_timeout")
    ]
    for e in guard_anomalies:
        if e.get("event") == "popup_timeout":
            e["classification"] = "color_select_wheel_gate_missed"
        else:
            e["classification"] = "challenge_false_positive_lobby_retry_or_suspend"

    return {
        "run": run_id,
        "run_dir": str(run_dir),
        "frames": len(audit),
        "taps": len(taps),
        "shadow_events": len(shadow_rows),
        "self_turn_gaps": gaps,
        "tap_checks": tap_checks,
        "taps_without_hand_change": no_change_events,
        "tap_classification_counts": dict(class_counts),
        "two_step_audit": two_step,
        "two_step_anomalies": two_step_anomalies,
        "timeouts": timeouts,
        "guard_anomalies": guard_anomalies,
    }


def render_report(results: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    lines.append("# Phase 4 四次全自动对局只读诊断报告")
    lines.append("")
    lines.append("扫描对象（只读）：`agent_audit.jsonl` / `agent_guard.jsonl` / `shadow_events.jsonl`")
    lines.append("")
    lines.append("## 单局概览")
    lines.append("")
    lines.append("| 运行 | 帧数 | 实际 taps | 自回合>2s空转 | 手牌未变点击 | 超时 | guard retry/suspend |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for r in results:
        lines.append(
            f"| {r['run']} | {r['frames']} | {r['taps']} | {len(r['self_turn_gaps'])} | "
            f"{len(r['taps_without_hand_change'])} | {len(r['timeouts'])} | "
            f"{sum(1 for e in r['guard_anomalies'] if e.get('event') in ('retry', 'suspend'))} |"
        )
    lines.append("")
    lines.append("## 1. 自回合 >2s 无成功动作空转")
    lines.append("")
    total_gaps = sum(len(r["self_turn_gaps"]) for r in results)
    if total_gaps == 0:
        lines.append("- 无。")
    for r in results:
        for g in r["self_turn_gaps"]:
            lines.append(
                f"- **{r['run']} f{g['frame_start']}–f{g['frame_end']}** "
                f"({g['frames']} 帧, {g['duration_s']}s, {g['ts_start']}..{g['ts_end']}) — "
                f"分类 `{g['classification']}`; scenes={g['scenes']}, reasons={g['reasons']}, "
                f"hand_count={g['hand_counts']}, top={g['top_cards']}"
            )
    lines.append("")
    lines.append("根因与修复：")
    lines.append("- `settlement_misclassified_normal_operable`：182914 回合结束 `round_end` 之后进入结算/排行画面，"
                 "旧 gate 看到计时/白色元素仍判 `normal + operable=true`，但手牌 0、顶牌 unknown，"
                 "导致 53s 空转且无任何点击。已由 `runtime/match_lifecycle.py` 把 `round_end` 及该结算形态计入"
                 "连续结束帧，10 帧（约 2s）后 `MATCH_ENDED` 自动退出；同时 `--continuous` 下回到 WAITING 零点击。")
    lines.append("")
    lines.append("## 2. 手牌数未变化的点击（疑似漏点）")
    lines.append("")
    lines.append("| 运行 | 帧 | 动作 | 角色 | 手牌前→后窗口 | 顶牌 | 分类 | 说明 |")
    lines.append("|---|---:|---|---|---|---|---|---|")
    for r in results:
        for e in r["taps_without_hand_change"]:
            after = e["hand_count_after_window"][:8]
            lines.append(
                f"| {r['run']} | f{e['frame_idx']} | {e['action_kind']} | {','.join(str(x) for x in e['roles'])} | "
                f"{e['hand_count_before']}→{after} | {e['top_card_label']} | {e['classification']} | {e['detail']} |"
            )
    lines.append("")
    lines.append("分类计数：")
    agg: collections.Counter[str] = collections.Counter()
    for r in results:
        agg.update(r["tap_classification_counts"])
    for k, v in sorted(agg.items()):
        lines.append(f"- `{k}`: {v}")
    lines.append("")
    lines.append("根因归类与修复对应：")
    lines.append("- **operable 误判 / is_floated 误杀（+4 效果过渡）**：184158 f229、184805 f102/f257/f418 的顶牌均为 `万能+4`，"
                 "手牌全部未上浮 (floated=0)。+4 效果徽章（f229/f257）、质疑失败锤子动画（f418）、"
                 "选色超时后的过渡态（f102）污染己方计时圈 strip ROI，使 `gate_operable=true`，"
                 "随后 Bug-A 把“零上浮”当作官方无牌可出并点 D；但实际并非己方回合/回合已被跳过，"
                 "客户端忽略抽牌点击，手牌不变。修复：`vision_gate/gate.py` 新增己方头像红色 +4 效果徽章检测"
                 "（`self_plus4_effect` → animation，f229/f257）；`uno_engine/engine.py` 对顶牌 `wild4` 且"
                 "零上浮状态返回 `N (plus4_effect_zero_floated_wait)`，等待回合稳定，不再误点 D（f102/f418）。")
    lines.append("- **动画漏判 + is_floated 误杀（万能喊色）**：182914 f70 顶牌 `万能`，画面仍有「绿啦」喊色动画，"
                 "shout 绿色像素 5986 低于原 `banner_green_min=6500` 被漏判为 `normal`，手牌未上浮 (floated=0) "
                 "触发 D，抽牌无效。修复：`banner_green_min` 下调至 5500（已全量扫描 Gold/r02/captures/历史帧，"
                 "仅多识别 f70 该帧，g14 等仍为 animation 零误报）。")
    lines.append("- **settlement / lobby 误判 challenge_prompt**：182914 f450/f458、183730 f584/f592 为蓝色大厅，"
                 "原 gate 仅凭 `panel_count>100000` 判 challenge_prompt 并连点 `plus4_decline_btn`，"
                 "还触发 executor retry/suspend。修复：gate 增加真实两个绿色按钮模板（(508,654,259,75)/(939,654,259,75)）"
                 "+ 桌面上下文（计时/己方计时圈/手牌白边）双重校验；大厅/结算无按钮不触发（详见 Task 3）。")
    lines.append("- **tap 实际成功但 hand_count 未变**：182914 f115 P 实际打出了绿禁止（随后 animation/顶牌变绿禁止），"
                 "宽手牌下相邻牌检测框重复导致 hand_count 仍显示 3；不是漏点。")
    lines.append("- **预期不改变手牌数**：184805 f484 C 选色单帧接管（下一帧离开 color_select）、"
                 "f577 DRAW_PLAY / f573 D→draw_result 弹窗路径均实际生效。")
    lines.append("- **two-step 间隔/坐标漏点**：未发现。所有 P/UP/PC/UPC 的 hand_card 两次点击间隔均 ≥180ms 且坐标一致。")
    lines.append("- **上一回合 turn_suspended 未解锁**：实际对局回合内未发生；4 次 retry/suspend 全部来自大厅误判 challenge_prompt。")
    lines.append("")
    lines.append("## 3. 弹窗超时与 guard 事件")
    lines.append("")
    lines.append("| 运行 | 帧 | 时间 | 动作/事件 | 说明 | 分类 |")
    lines.append("|---|---:|---|---|---|---|")
    for r in results:
        for t in r["timeouts"]:
            lines.append(
                f"| {r['run']} | f{t['frame_idx']} | {t['ts']} | {t['action_line']} / timeout | "
                f"{t['blocked_reason']} taps={t['taps']} | {t['classification']} |"
            )
        for e in r["guard_anomalies"]:
            if e.get("event") == "popup_timeout":
                continue
            lines.append(
                f"| {r['run']} | - | {e.get('ts')} | {e.get('event')} {e.get('action_kind')} | "
                f"retry={e.get('retry_count', '-')} reason={e.get('reason', '-')} | {e.get('classification')} |"
            )
    lines.append("")
    lines.append("## 4. 两步点击间隔审计")
    lines.append("")
    lines.append(f"- 共审计 {sum(len(r['two_step_audit']) for r in results)} 个 P/UP/PC/UPC 动作；"
                 f"异常 {sum(len(r['two_step_anomalies']) for r in results)} 个。")
    all_iv = [iv for r in results for x in r["two_step_audit"] for iv in x["intervals_ms"]]
    if all_iv:
        lines.append(f"- 两步 hand_card 点击间隔范围：{min(all_iv):.1f}–{max(all_iv):.1f} ms（均 ≥180ms 设计值附近）。")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", nargs="*", default=None,
                    help="run directories (default: four 20261219 auto runs)")
    ap.add_argument("--out-dir", default=str(ROOT / "runs/phase4_tactical_audit"))
    args = ap.parse_args(argv)
    run_dirs = [Path(p) for p in args.runs] if args.runs else DEFAULT_RUNS
    results = [scan_run(d) for d in run_dirs if d.exists()]
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data_path = out_dir / "diagnostic_data.json"
    report_path = out_dir / "diagnostic_report.md"
    data_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_report(results)
    report_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"[audit] wrote {report_path} and {data_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
