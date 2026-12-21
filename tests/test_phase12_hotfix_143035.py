"""Phase 12 targeted hotfix tests for live run agent_auto_20261220_143035.

Covers:
  * [P0] m003 f902: two real 万能+4 cards misdetected as 3 nested boxes ->
    same-label post-classification dedup yields hand_count 2 and UPC (call
    UNO then play) instead of PC;
  * [P1] m003 f947 accept+4 / penalty-skip window: opponent (right 耳朵龙)
    绿禁止 is never attributed as 自己 出;
  * [P1] m001 f203 0-card closing endgame with a still-running countdown:
    any seat stably at 0 cards freezes D / regular play via endgame guard;
  * [P1/Strategy] conservative 3-minute Endgame Stall in the runner:
    f708-like trigger logs [压表], last-card / high-penalty-losing / modal /
    guard conditions never stall, --no-endgame-stall disables, and release is
    guaranteed at elapsed >= 2.6s or countdown_s <= 2.0s.
"""
from __future__ import annotations

import copy
from pathlib import Path

import numpy as np

from runtime.match_tracker import MatchTracker
from runtime.waydroid_executor import WaydroidExecutor
from tools.run_uno_agent_waydroid import (
    ENDGAME_STALL_MAX_DELAY_S,
    build_executor_config,
    build_parser,
    endgame_stall_eligibility,
    run_agent,
)
from tools.shadow_mode_waydroid import (
    _format_recommendation,
    build_predictor,
)
from track_a_v3.pipeline_v3 import dedupe_same_label_nested_hand_slots
from vision_gate.gate import load_rgb

ROOT = Path(__file__).resolve().parent.parent
RUN_143035 = ROOT / "runs/agent_auto_20261220_143035"
F902 = RUN_143035 / "frame_000902_rec.png"
F947 = RUN_143035 / "frame_000947_rec.png"
F203 = RUN_143035 / "frame_000203_rec.png"
F708 = RUN_143035 / "frame_000708_rec.png"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


class SeqPredictor:
    def __init__(self, seq: list[dict]) -> None:
        self.seq = seq
        self.i = 0

    def set_lifecycle_state(self, state: str) -> None:
        pass

    def set_frame_idx(self, idx: int) -> None:
        pass

    def predict_rgb(self, rgb, timings: bool = True) -> dict:
        idx = min(self.i, len(self.seq) - 1)
        self.i += 1
        return copy.deepcopy(self.seq[idx])


# ---------------------------------------------------------------------------
# 1) [P0] m003 f902: 2 wild4 dedup + UPC
# ---------------------------------------------------------------------------
def test_phase12_f902_two_wild4_dedup_and_upc_replay():
    # Exact f902 live detection boxes from shadow_events.jsonl: slot2 is a
    # 76px-wide box fully contained in the real 215px-wide right 万能+4 card
    # (same y/height), so the old height-ratio-only prefilter kept it.
    shadow_slots = [
        {
            "slot": 0,
            "visible_box": [777, 606, 84, 345],
            "clickable_box": [785, 606, 68, 345],
            "label": "万能+4",
            "confidence": 0.6277,
        },
        {
            "slot": 1,
            "visible_box": [860, 600, 215, 357],
            "clickable_box": [882, 600, 171, 352],
            "label": "万能+4",
            "confidence": 0.3208,
        },
        {
            "slot": 2,
            "visible_box": [861, 601, 76, 356],
            "clickable_box": [869, 601, 60, 351],
            "label": "万能+4",
            "confidence": 0.5621,
        },
    ]
    # Geometry audit: slot2 is 100% contained in slot1, IoU ~0.352; the
    # dedup must drop only the inner narrow duplicate and keep the left card.
    deduped = dedupe_same_label_nested_hand_slots(copy.deepcopy(shadow_slots))
    assert len(deduped) == 2
    assert [s["slot"] for s in deduped] == [0, 1]
    assert [s["visible_box"] for s in deduped] == [
        [777, 606, 84, 345],
        [860, 600, 215, 357],
    ]
    assert all(s["label"] == "万能+4" for s in deduped)

    # Different labels / low-confidence generic wild pair are not deduped
    # (protects Gold-43 g39 low-confidence 万能 pair and r02).
    gold_like = [
        {"slot": 0, "visible_box": [739, 731, 236, 222], "label": "万能", "confidence": 0.123},
        {"slot": 1, "visible_box": [739, 736, 71, 218], "label": "万能", "confidence": 0.132},
    ]
    assert len(dedupe_same_label_nested_hand_slots(copy.deepcopy(gold_like))) == 2
    diff_label = copy.deepcopy(shadow_slots[:2])
    diff_label[1]["label"] = "红禁止"
    assert len(dedupe_same_label_nested_hand_slots(diff_label)) == 2

    # Offline replay on the saved f902 trigger frame: stable count 2 and UPC
    # (UNO prefix first, then play 万能+4 -> B).
    pred = build_predictor("yolo", enable_table_context=True)
    for i in range(3):
        pred.reset_stream_state()
        r = pred.predict_rgb(load_rgb(F902), timings=True)
        assert r["hand_count"] == 2
        assert [
            h["card"] if isinstance(h, dict) else h for h in r["hand_cards"]
        ] == ["万能+4", "万能+4"]
        assert len(r["hand_slots"]) == 2
        assert r["action_kind"] == "UPC"
        assert r["decision"]["selected_card"] == "万能+4"
        assert r["color"] == "B"
        assert r["decision"]["flags"].get("uno_prefix") is True
        disp = _format_recommendation(r)
        assert disp.startswith("UPC 万能+4 -> B (")
        assert r["action_line"].startswith("UPC ")


# ---------------------------------------------------------------------------
# 2) [P1] accept +4 / penalty skip must not attribute opponent card to self
# ---------------------------------------------------------------------------
def test_phase12_accept_plus4_skip_window_suppresses_false_self_play():
    # Real f947 frame is the challenge/accept prompt.
    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r947 = pred.predict_rgb(load_rgb(F947), timings=True)
    assert r947["scene"] == "challenge_prompt"
    assert r947["action_kind"] == "P"
    assert r947["decision"]["selected_card"] == "接受加牌"
    assert r947["decision"]["reason"] == "challenge_prompt_auto_decline"

    tr = MatchTracker(confirm_frames=1)
    # Warm: left opponent is active holding 2 cards (will play 万能+4).
    tr.update({
        "scene": "normal", "active_seat": "left",
        "top_card_label": "蓝3", "effective_color": "B",
        "hand_count": 3, "left_opponent_count": 2,
        "right_opponent_count": 4, "teammate_count": 2,
        "countdown_s": 130, "frame_idx": 1,
    })
    # Challenge prompt -> self accepts +4 (latch), while left's 万能+4 is
    # committed correctly as left's play and then self is skipped.
    snap = tr.update({
        "scene": "challenge_prompt", "active_seat": "self",
        "top_card_label": "万能+4", "effective_color": "G",
        "hand_count": 3, "left_opponent_count": 1,
        "right_opponent_count": 4, "teammate_count": 2,
        "countdown_s": 130, "frame_idx": 2,
    })
    assert tr._accept_plus4_skip_active is True
    left_plays = [
        e for e in snap["events"]
        if e.get("type") == "CARD_PLAYED" and e.get("seat") == "left"
    ]
    assert len(left_plays) == 1 and left_plays[0]["card"] == "万能+4"

    # Self is skipped and draws penalty cards (3 -> 7); no seat transition yet.
    for fi, hc in ((3, 4), (4, 5), (5, 6), (6, 7)):
        tr.update({
            "scene": "normal", "active_seat": "self",
            "top_card_label": "万能+4", "effective_color": "G",
            "hand_count": hc, "left_opponent_count": 1,
            "right_opponent_count": 4, "teammate_count": 2,
            "plus4_penalty_window": True,
            "countdown_s": 129, "frame_idx": fi,
        })

    # Right opponent 耳朵龙 now plays 绿禁止; old code recorded
    # `[事件] 自己 出 绿禁止 (己:8→7张)`.  Must be fully suppressed.
    for fi in (7, 8):
        snap = tr.update({
            "scene": "normal", "active_seat": "right",
            "top_card_label": "绿禁止", "effective_color": "G",
            "hand_count": 7, "left_opponent_count": 1,
            "right_opponent_count": 4, "teammate_count": 2,
            "countdown_s": 128, "frame_idx": fi,
        })
    events = snap["events"]
    self_plays = [
        e for e in events
        if e.get("type") == "CARD_PLAYED" and e.get("seat") == "self"
    ]
    assert self_plays == []
    assert not any(
        e.get("type") == "CARD_PLAYED" and e.get("card") == "绿禁止"
        for e in events
    )
    assert tr._accept_plus4_skip_active is False
    # Only the earlier genuine left wild4 play is counted.
    assert snap["played_counts"]["total"] == 1


# ---------------------------------------------------------------------------
# 3) [P1] any seat stable 0 cards freezes D even with countdown still valid
# ---------------------------------------------------------------------------
def test_phase12_f203_zero_seat_freezes_d_without_countdown_absent():
    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r = pred.predict_rgb(load_rgb(F203), timings=True)
    tc = r.get("table_context") or {}
    # Countdown is still 01:56 (not --:--), yet teammate already has 0 cards.
    assert tc.get("countdown_s") == 116
    assert tc.get("teammate_count") == 0
    assert tc.get("stable_zero_seat") is True
    assert tc.get("endgame_timeup_guard") is True
    assert r["action_kind"] == "N" and r["action_line"] == "N"
    dec = r["decision"]
    assert dec["kind"] == "N"
    assert dec["reason"] == "endgame_timeup_guard"
    assert dec["selected_card"] is None
    flags = dec["flags"]
    assert flags.get("endgame_timeup_guard") is True
    assert flags.get("float_gate_blocked") is True
    assert not [
        e for e in (r.get("tracker_events") or [])
        if e.get("type") == "UNO_ALERT"
    ]

    # Tracker defense in depth: a confirmed zero seat suppresses side UNO
    # alerts even when countdown is present and no explicit guard flag is set.
    tr = MatchTracker()
    tr.update({
        "scene": "normal", "active_seat": "top", "top_card_label": "红9",
        "effective_color": "R", "hand_count": 3, "left_opponent_count": 3,
        "right_opponent_count": 1, "teammate_count": 2, "countdown_s": 117,
        "frame_idx": 1,
    })
    snap = tr.update({
        "scene": "normal", "active_seat": "top", "top_card_label": "红9",
        "effective_color": "R", "hand_count": 3, "left_opponent_count": 3,
        "right_opponent_count": 1, "teammate_count": 0, "countdown_s": 116,
        "left_uno_alert": True, "right_uno_alert": True, "frame_idx": 2,
    })
    assert not [
        e for e in snap["events"] if e.get("type") == "UNO_ALERT"
    ]


# ---------------------------------------------------------------------------
# 4) Endgame Stall: trigger, prohibited conditions, release, CLI flag
# ---------------------------------------------------------------------------
def _stall_res(
    *,
    cd=5,
    hand_cards=None,
    hand_count=None,
    kind="P",
    selected="蓝5",
    teammate=1,
    left=3,
    right=4,
    next_opp="right",
    active="self",
    scene="normal",
    gate_operable=True,
):
    if hand_cards is None:
        hand_cards = ["红9", "黄2", "黄6", "蓝5"]
    if hand_count is None:
        hand_count = len(hand_cards)
    tc = {
        "active_seat": active,
        "countdown_s": cd,
        "teammate_count": teammate,
        "opponent_counts": {"left": left, "right": right},
        "next_opponent": next_opp,
        "turn_seq": 60,
        "card_counter": {
            "hand_counts": {
                "self": hand_count, "right": right, "top": teammate, "left": left,
            }
        },
    }
    return {
        "scene": scene,
        "action_kind": kind,
        "action_line": f"{kind} 500 800",
        "hand_count": hand_count,
        "hand_cards": [{"card": c} for c in hand_cards],
        "top_card_label": "蓝禁止",
        "effective_color": "B",
        "color": "B",
        "x_norm": 500,
        "y_norm": 800,
        "gate": {"scene": scene, "gate_operable": gate_operable, "flags": {}},
        "decision": {
            "kind": kind,
            "line": f"{kind} 500 800",
            "x_norm": 500,
            "y_norm": 800,
            "selected_card": selected,
            "reason": "normal_play",
            "flags": {},
        },
        "table_context": tc,
        "tracker_events": [],
        "protocol_ok": True,
    }


def _run_stall_case(tmp_path, seq, *, step=1.3, max_frames=7,
                    endgame_stall=True, name="stall"):
    clock = FakeClock()
    counter = {"n": 0}

    def capture():
        if counter["n"] > 0:
            clock.now += step
        counter["n"] += 1
        return np.zeros((960, 1706, 3), dtype=np.uint8)

    taps: list[dict] = []
    ex = WaydroidExecutor(
        build_executor_config("dry-run"),
        tap_fn=lambda x, y: taps.append({"x": x, "y": y}),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock,
        sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    out_dir = tmp_path / name
    summary = run_agent(
        predictor=SeqPredictor(seq),
        capture_fn=capture,
        executor=ex,
        mode="dry-run",
        out_dir=out_dir,
        max_frames=max_frames,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=False,
        history_path=tmp_path / f"{name}_history.jsonl",
        endgame_stall=endgame_stall,
    )
    return summary, printed, taps, out_dir


def test_phase12_endgame_stall_f708_trigger_and_safe_release(tmp_path):
    # Real G2 f708 frame: countdown 4s, teammate 1 card, 4-card hand penalty
    # 9+2+6+5=22 <= 30, selected 蓝5 -> eligible.
    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r708 = pred.predict_rgb(load_rgb(F708), timings=True)
    st = endgame_stall_eligibility(r708)
    assert st["eligible"] is True
    assert st["countdown_s"] == 4.0
    assert st["hand_penalty"] == 22
    assert st["teammate_count"] == 1
    assert st["selected_card"] == "蓝5"
    assert st["delay_s"] == 2.0

    # Constant countdown=5s: clock advances 1.3s/frame; must not execute
    # before elapsed >= 2.6s, then releases the original pending action.
    summary, printed, taps, out_dir = _run_stall_case(
        tmp_path, [_stall_res(cd=5)], step=1.3, max_frames=6, name="elapsed",
    )
    assert summary["endgame_stall_enabled"] is True
    assert summary["endgame_stall_count"] == 1
    assert summary["endgame_stall_released"] == 1
    assert summary["dry_run_plans"] == 1
    assert taps == []  # dry-run never taps
    log_line = "[压表] 残局余5s 延迟2.6s出牌 (防对手反打+4/逆转)"
    assert log_line in printed
    dry_lines = [
        ln for ln in printed
        if ln.startswith("[dry-run] frame=") and " | 计划:" in ln
    ]
    assert len(dry_lines) == 1
    # frame0 debounce, frame1 stall start, frame2 elapsed 1.3s wait,
    # frame3 elapsed 2.6s -> release & execute.
    assert "[dry-run] frame=3 " in dry_lines[0]
    assert (out_dir / "frame_000003_rec.png").exists()

    # Countdown reaches 2.0s before elapsed 2.6s: release immediately.
    seq_cd = [
        _stall_res(cd=5), _stall_res(cd=5), _stall_res(cd=2),
        _stall_res(cd=2),
    ]
    summary2, printed2, _, _ = _run_stall_case(
        tmp_path, seq_cd, step=0.3, max_frames=5, name="countdown",
    )
    assert summary2["endgame_stall_count"] == 1
    assert summary2["endgame_stall_released"] == 1
    assert summary2["dry_run_plans"] == 1
    dry2 = [
        ln for ln in printed2
        if ln.startswith("[dry-run] frame=") and " | 计划:" in ln
    ]
    # frame1 starts stall at 0.3s elapsed; frame2 countdown=2 -> release.
    assert len(dry2) == 1 and "[dry-run] frame=2 " in dry2[0]
    assert any(ln.startswith("[压表] 残局余5s") for ln in printed2)

    # --no-endgame-stall / endgame_stall=False disables the delay entirely.
    summary3, printed3, _, _ = _run_stall_case(
        tmp_path, [_stall_res(cd=5)], step=1.3, max_frames=5,
        endgame_stall=False, name="disabled",
    )
    assert summary3["endgame_stall_enabled"] is False
    assert summary3["endgame_stall_count"] == 0
    assert summary3["endgame_stall_released"] == 0
    assert not any("[压表]" in ln for ln in printed3)
    dry3 = [
        ln for ln in printed3
        if ln.startswith("[dry-run] frame=") and " | 计划:" in ln
    ]
    assert len(dry3) == 1 and "[dry-run] frame=1 " in dry3[0]

    parser = build_parser()
    assert parser.parse_args([]).endgame_stall is True
    assert parser.parse_args(["--no-endgame-stall"]).endgame_stall is False


def test_phase12_endgame_stall_prohibited_conditions(tmp_path):
    # Last 1 card / UP / winning hand: never stall.
    last_up = _stall_res(
        hand_count=1, hand_cards=["蓝5"], kind="UP", selected="蓝5",
    )
    st = endgame_stall_eligibility(last_up)
    assert st["eligible"] is False
    last_p = _stall_res(
        hand_count=1, hand_cards=["蓝5"], kind="P", selected="蓝5",
        teammate=1, right=1,
    )
    assert endgame_stall_eligibility(last_p)["eligible"] is False
    # Urgent wild4 dump: selected 万能+4 is excluded even if otherwise safe.
    urgent = _stall_res(
        hand_cards=["万能+4", "蓝5"], hand_count=2, selected="万能+4",
        teammate=1,
    )
    st_u = endgame_stall_eligibility(urgent)
    assert st_u["eligible"] is False and st_u["reason"] == "urgent_wild4_dump"
    # Large-negative losing situation: teammate > 2, own count behind next
    # opponent and estimated hand penalty 106 > 30 -> no stall.
    cards_losing = ["万能+4", "红9", "蓝9", "黄9", "绿9", "红+2"]
    losing = _stall_res(
        hand_cards=cards_losing, hand_count=6, selected="红9",
        teammate=4, left=4, right=2, next_opp="right",
    )
    st_l = endgame_stall_eligibility(losing)
    assert st_l["eligible"] is False
    assert st_l["hand_penalty"] == 106
    # Modal / non-ordinary scenes and runtime guards never stall.
    for bad_scene in ("challenge_prompt", "draw_result", "color_select", "animation"):
        bad = _stall_res(scene=bad_scene)
        assert endgame_stall_eligibility(bad)["eligible"] is False
    guarded = _stall_res(cd=5)
    guarded["table_context"]["plus4_challenge_guard"] = True
    assert endgame_stall_eligibility(guarded)["eligible"] is False
    non_operable = _stall_res(cd=5, gate_operable=False)
    assert endgame_stall_eligibility(non_operable)["eligible"] is False
    # Countdown boundaries: 2.0 and 8.0 are not strict interior eligible
    # values? 2 < cd <= 8 -> 8.0 allowed, 2.0/2.1? 2.0 not (>2); 8.1 not.
    assert endgame_stall_eligibility(_stall_res(cd=8))["eligible"] is True
    assert endgame_stall_eligibility(_stall_res(cd=2))["eligible"] is False
    assert endgame_stall_eligibility(_stall_res(cd=0))["eligible"] is False
    assert endgame_stall_eligibility(_stall_res(cd=9))["eligible"] is False

    # Runner: last-card and large-negative-losing frames execute immediately
    # with no [压表] log / no stall counters.
    for name, res in (("last", last_up), ("losing", losing)):
        summary, printed, _, _ = _run_stall_case(
            tmp_path, [res], step=1.3, max_frames=5,
            endgame_stall=True, name=name,
        )
        assert summary["endgame_stall_count"] == 0
        assert not any("[压表]" in ln for ln in printed)
        dry = [
            ln for ln in printed
            if ln.startswith("[dry-run] frame=") and " | 计划:" in ln
        ]
        assert len(dry) == 1 and "[dry-run] frame=1 " in dry[0]
        assert summary["dry_run_plans"] == 1
