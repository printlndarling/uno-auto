"""Phase 13 targeted regression tests (offline; no real adb taps / game launch).

Covers:
  1) settled ordinary +2 top with 0 floated cards -> D draw (real pending
     penalty window still waits N; Gold g19 conservative N);
  2) illegal bluff 万能+4 penalty: G1 f331 replay prefers legal 蓝Reverse
     (G3 f765 legal wild4 unchanged; <=30s stop-loss exception preserved);
  3) conservative EV/belief +4 challenge decision + verified challenge button
     coordinate/preview + pipeline/executor/logging CHALLENGE_CALL path;
  4) +6/+4 penalty short-window MatchTracker anti-sudden-drop guard (f807).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.challenge_policy import evaluate_plus4_challenge
from runtime.match_archive import ACTION_KEYS, MatchArchive
from runtime.match_tracker import MatchTracker
from runtime.waydroid_executor import (
    ExecutorConfig,
    ExecutorSafetyError,
    WaydroidExecutor,
    norm_to_pixel,
)
from tools.shadow_mode_waydroid import _format_recommendation, build_predictor
import track_a_v3.pipeline_v3 as pipeline_v3_module
from track_a_v3.pipeline_v3 import (
    resolve_plus2_penalty_window,
    update_plus4_challenge_history,
)
from uno_engine.engine import decide
from vision_gate.gate import load_rgb

CFG = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
RUN13 = ROOT / "runs/agent_auto_20261220_151229"
F891 = RUN13 / "frame_000891_rec.png"
M001 = RUN13 / "matches/match_001/decision_trace.jsonl"
M003 = RUN13 / "matches/match_003/decision_trace.jsonl"


def hc(label: str, i: int = 0, *, floated: bool = True) -> dict:
    return {
        "card": label,
        "box": (100 + i * 90, 750, 80, 200),
        "is_floated": floated,
    }


def _trace_state(path: Path, frame_idx: int, **overrides) -> dict:
    row = None
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if int(r.get("frame_idx", -1)) == int(frame_idx):
            row = r
            break
    assert row is not None, f"decision_trace frame {frame_idx} not found in {path}"
    tc = dict(row.get("table_context") or {})
    opp = dict(tc.get("opponent_counts") or {})
    hand = [
        hc(label, i, floated=True)
        for i, label in enumerate(row.get("hand_cards") or [])
    ]
    state = {
        "ui_state": row.get("scene") or "normal",
        "top_card": row.get("top_card_label"),
        "active_color": row.get("effective_color"),
        "hand_cards": hand,
        "teammate_cards": list(tc.get("teammate_cards") or []),
        "opponent_counts": [opp.get("right"), opp.get("left")],
        "countdown_s": tc.get("countdown_s") or 120,
        "game_mode": "duo",
        "same_color_all_out": False,
        "turn_owner": "self",
        "hand_cards_complete": True,
        "table_context_present": True,
        "active_seat": tc.get("active_seat"),
        "play_direction": tc.get("play_direction", "ccw"),
        "next_opponent": tc.get("next_opponent"),
        "prev_opponent": tc.get("prev_opponent"),
        "opponent_counts_by_seat": {
            k: int(v) for k, v in opp.items() if v is not None
        },
        "opponent_lacks_color": dict(tc.get("lacks_color") or {}),
        "teammate_lacks_color": list((tc.get("lacks_color") or {}).get("top") or []),
        "prev_played_card": tc.get("prev_played_card"),
        "table_context": tc,
    }
    state.update(overrides)
    return state


# ---------------------------------------------------------------------------
# 1) settled ordinary +2 top + 0 floated -> D, pending still N
# ---------------------------------------------------------------------------
def test_phase13_settled_plus2_zero_floated_outputs_draw_and_pending_waits():
    hand = [hc("红9", 0, floated=False), hc("黄0", 1, floated=False),
            hc("黄6", 2, floated=False), hc("绿1", 3, floated=False)]
    base = {
        "ui_state": "normal",
        "top_card": "蓝+2",
        "active_color": "B",
        "hand_cards": hand,
        "turn_owner": "self",
        "hand_cards_complete": True,
        "plus2_stack_active": True,
        "auto_penalty_on_plus2": True,
        "table_context_present": True,
        "active_seat": "self",
        "table_context": {"active_seat": "self"},
    }
    # Runtime confirmed stable ordinary self turn -> immediate D draw.
    d_ok = decide({**base, "plus2_penalty_window": False})
    assert d_ok.kind == "D"
    assert d_ok.flags.get("plus2_penalty_window") is False
    assert d_ok.flags.get("plus2_settled_ordinary_turn") is True

    # Offline/legacy None and real pending True (badge/animation) both wait N.
    for win in (None, True):
        d_wait = decide({**base, "plus2_penalty_window": win})
        assert d_wait.kind == "N"
        assert d_wait.reason == "plus2_auto_penalty_wait"
        assert d_wait.flags.get("auto_penalty_wait") is True

    # Window False alone is insufficient unless active_seat == self + table ctx.
    d_not_self = decide({
        **base, "active_seat": "left",
        "table_context": {"active_seat": "left"},
        "plus2_penalty_window": False,
    })
    assert d_not_self.kind == "N" and d_not_self.reason == "plus2_auto_penalty_wait"
    no_tc_state = dict(base)
    no_tc_state.pop("table_context", None)
    no_tc_state.update({"table_context_present": False,
                        "plus2_penalty_window": False})
    d_no_tc = decide(no_tc_state)
    assert d_no_tc.kind == "N" and d_no_tc.reason == "plus2_auto_penalty_wait"

    # Gold-43 g19-like real pending sample stays conservative N.
    g19 = decide({
        "ui_state": "normal", "top_card": "红+2", "active_color": "R",
        "hand_cards": [hc("万能", 0), hc("红4", 1), hc("黄1", 2)],
        "turn_owner": "self", "plus2_stack_active": True,
    })
    assert g19.kind == "N" and g19.reason == "plus2_auto_penalty_wait"


def test_phase13_plus2_window_pure_tri_state_transition():
    # m003 f852 first stable self frame -> None (still N); f853 -> False.
    streak, last, win1 = resolve_plus2_penalty_window(
        streak=0, last_window=None, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=0, badge_visible=False,
    )
    assert (streak, last, win1) == (1, None, None)
    streak, last, win2 = resolve_plus2_penalty_window(
        streak=streak, last_window=last, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=0, badge_visible=False,
    )
    assert (streak, last, win2) == (2, False, False)
    # Real penalty badge overrides even after streak -> True.
    _s, _l, win_badge = resolve_plus2_penalty_window(
        streak=streak, last_window=last, top_label="蓝+2", top_symbol="draw2",
        scene="normal", gate_operable=True, active_seat="self",
        floated_count=0, badge_visible=True,
    )
    assert win_badge is True
    # Animation frame -> True.
    _s, _l, win_anim = resolve_plus2_penalty_window(
        streak=0, last_window=None, top_label="unknown", top_symbol=None,
        scene="animation", gate_operable=False, active_seat="self",
        floated_count=0, badge_visible=False,
    )
    # unknown preserves last (None here) conservatively.
    assert win_anim is None


# ---------------------------------------------------------------------------
# 2) illegal bluff wild4 penalty: f331 vs f765
# ---------------------------------------------------------------------------
def test_phase13_f331_replay_prefers_legal_blue_reverse_over_illegal_wild4():
    state = _trace_state(M001, 331)
    d = decide(state)
    assert d.kind == "P"
    assert d.selected_card == "蓝Reverse"
    assert d.selected_card != "万能+4"
    rows = {r["label"]: r for r in d.flags["candidate_scores"]}
    wild4 = rows["万能+4"]
    rev = rows["蓝Reverse"]
    assert wild4["selected"] is False and rev["selected"] is True
    assert wild4["components"]["wild4_illegal_bluff_penalty"] <= -600.0
    assert wild4.get("risk") == "非法虚张风险"
    assert "非法虚张风险" in wild4["rationale"]
    assert rev["total"] > wild4["total"]
    assert "非法虚张风险" in d.strategy_reason
    assert d.flags.get("wild4_illegal_bluff_avoided") is True

    # <=30s extreme stop-loss path returns before shared components: no penalty.
    d_sl = decide(_trace_state(M001, 331, countdown_s=20))
    wild4_sl = next(r for r in d_sl.flags["candidate_scores"] if r["label"] == "万能+4")
    assert wild4_sl["components"]["wild4_illegal_bluff_penalty"] == 0.0
    assert "risk" not in wild4_sl


def test_phase13_f765_legal_wild4_unchanged():
    d = decide(_trace_state(M003, 765))
    assert d.kind == "PC"
    assert d.selected_card == "万能+4"
    assert d.color == "R"
    row = next(r for r in d.flags["candidate_scores"] if r["label"] == "万能+4")
    assert row["components"]["wild4_illegal_bluff_penalty"] == 0.0
    assert "risk" not in row
    assert "非法虚张风险" not in row["rationale"]
    assert "非法虚张风险" not in d.strategy_reason


# ---------------------------------------------------------------------------
# 3) conservative EV/belief +4 challenge decision + pipeline/executor/logging
# ---------------------------------------------------------------------------
def test_phase13_evaluate_plus4_challenge_cases():
    played = {"colors": {"R": 1, "B": 2, "G": 2, "Y": 1}, "total": 6}
    no_lack_belief = {"beliefs": {"left": {"B": {"confidence": 0.20}}}}

    # f891-like: left opponent 4 cards, no lack-blue evidence -> CHALLENGE_CALL.
    out = evaluate_plus4_challenge(no_lack_belief, "left", "蓝", played, hand_count=4)
    assert out["action"] == "CHALLENGE_CALL" and out["challenge"] is True
    assert out["selected_card"] == "质疑!" and out["action_cn"] == "质疑!"
    assert out["button"] == "plus4_challenge_btn"
    assert out["kind"] == "CHALLENGE_CALL"
    assert out["hand_count"] == 4 and out["queried_color"] == "B"
    assert out["p_success"] >= 0.42
    assert out["ev_challenge"] < out["ev_accept"] == 4.0
    assert out["explanation"]

    # Hand count inferred from belief/opponent_counts instead of explicit kwarg.
    out_infer = evaluate_plus4_challenge(
        {"opponent_counts": {"left": 4, "right": 3}, "beliefs": {}},
        "left", "B", played,
    )
    assert out_infer["action"] == "CHALLENGE_CALL" and out_infer["hand_count"] == 4

    # High-confidence lack_color evidence for queried colour -> accept.
    lack_belief = {"beliefs": {"left": {"B": {"confidence": 0.80, "reason": "active_draw_color:B"}}}}
    out_lack = evaluate_plus4_challenge(lack_belief, "left", "B", played, hand_count=5)
    assert out_lack["action"] == "CHALLENGE_DECLINE"
    assert out_lack["selected_card"] == "接受加牌"
    assert out_lack["button"] == "plus4_decline_btn"
    assert out_lack["reason"] == "lack_color_evidence"
    assert out_lack["lack_evidence"] is True

    # n <= 2 / n < 4 conservative accept.
    for n in (0, 1, 2, 3):
        o = evaluate_plus4_challenge(no_lack_belief, "left", "B", played, hand_count=n)
        assert o["action"] == "CHALLENGE_DECLINE" and o["challenge"] is False

    # Unreadable challenger / color / hand count / malformed payloads -> safe accept.
    o_seat = evaluate_plus4_challenge(no_lack_belief, None, "B", played, hand_count=5)
    assert o_seat["action"] == "CHALLENGE_DECLINE" and o_seat["reason"] == "missing_challenger"
    o_color = evaluate_plus4_challenge(no_lack_belief, "left", "紫色", played, hand_count=5)
    assert o_color["action"] == "CHALLENGE_DECLINE" and o_color["reason"] == "invalid_queried_color"
    o_count = evaluate_plus4_challenge(no_lack_belief, "left", "B", played)
    assert o_count["action"] == "CHALLENGE_DECLINE" and o_count["reason"] == "missing_hand_count"
    o_parse = evaluate_plus4_challenge(no_lack_belief, "left", "B", played,
                                       hand_count=5, parse_error=True)
    assert o_parse["action"] == "CHALLENGE_DECLINE" and o_parse["reason"] == "parse_error"
    o_bad = evaluate_plus4_challenge(no_lack_belief, "left", "B", ["not", "a", "dict"],
                                     hand_count=5)
    assert o_bad["action"] == "CHALLENGE_DECLINE" and o_bad["reason"] == "parse_error"

    # Conservative probability guard: all 25 blue already seen -> p=0 -> accept.
    o_low = evaluate_plus4_challenge(
        no_lack_belief, "left", "B",
        {"colors": {"B": 25, "R": 10}, "total": 60}, hand_count=4,
    )
    assert o_low["action"] == "CHALLENGE_DECLINE"
    assert o_low["reason"] == "low_success_probability"


def test_phase13_plus4_challenge_history_frozen_across_prompt_noise():
    q, seat = None, None
    # f878-880: left turn top 蓝+2 eff B.
    q, seat = update_plus4_challenge_history(
        scene="normal", top_label="蓝+2", top_symbol="draw2",
        effective_color="B", active_seat="left", query_color=q, player_seat=seat,
    )
    assert (q, seat) == ("B", None)
    # f886-889: left played 万能+4 (top wild4); query colour stays B.
    for scene in ("animation", "normal", "normal", "normal"):
        q, seat = update_plus4_challenge_history(
            scene=scene, top_label="万能+4", top_symbol="wild4",
            effective_color="G", active_seat="left", query_color=q, player_seat=seat,
        )
    assert (q, seat) == ("B", "left")
    # f890 noisy underlying OCR 绿Reverse / f891 unknown during prompt must
    # never overwrite query colour or challenger seat.
    q, seat = update_plus4_challenge_history(
        scene="challenge_prompt", top_label="绿Reverse", top_symbol="reverse",
        effective_color="G", active_seat="left", query_color=q, player_seat=seat,
    )
    assert (q, seat) == ("B", "left")
    q, seat = update_plus4_challenge_history(
        scene="challenge_prompt", top_label="unknown", top_symbol=None,
        effective_color="G", active_seat="self", query_color=q, player_seat=seat,
    )
    assert (q, seat) == ("B", "left")


def test_phase13_f891_pipeline_challenge_call_and_safe_single_frame_decline(monkeypatch):
    pred = build_predictor("yolo", enable_table_context=True)
    # Runtime history accumulated from f880 (蓝+2 eff B) and f887-889
    # (active left, top 万能+4).
    pred.reset_stream_state()
    pred.set_frame_idx(891)
    pred._plus4_player_seat = "left"
    pred._plus4_query_color = "B"
    r = pred.predict_rgb(load_rgb(F891), timings=True)
    assert r["scene"] == "challenge_prompt"
    assert r["action_kind"] == "CHALLENGE_CALL"
    assert r["decision"]["kind"] == "CHALLENGE_CALL"
    assert r["decision"]["selected_card"] == "质疑!"
    assert r["x_norm"] == 627 and r["y_norm"] == 721
    assert r["decision"]["flags"]["button"] == "plus4_challenge_btn"
    assert r["decision"]["flags"].get("challenge_authorized") is True
    assert r["decision"]["reason"] == "challenge_prompt_ev_call"
    assert r["protocol_ok"] is True
    assert r["recommendation_display"] == "CHALLENGE_CALL 质疑!"
    ev = r["challenge_evaluation"]
    assert ev["action"] == "CHALLENGE_CALL" and ev["hand_count"] == 4
    assert ev["queried_color"] == "B" and ev["challenger_seat"] == "left"
    assert _format_recommendation(r) == "CHALLENGE_CALL 质疑!"

    # Fresh single frame: no challenger/colour history -> safe accept fallback.
    pred.reset_stream_state()
    pred.set_frame_idx(891)
    r_fb = pred.predict_rgb(load_rgb(F891), timings=True)
    assert r_fb["action_kind"] == "P"
    assert r_fb["decision"]["selected_card"] == "接受加牌"
    assert r_fb["decision"]["reason"] == "challenge_prompt_auto_decline"
    assert r_fb["x_norm"] == 374 and r_fb["y_norm"] == 719

    # Even when the evaluation function raises (parse/state exception), the
    # pipeline safely falls back to accepting +4 with zero challenge call.
    def _boom(*_a, **_k):
        raise RuntimeError("simulated parse failure")

    monkeypatch.setattr(pipeline_v3_module, "evaluate_plus4_challenge", _boom)
    pred.reset_stream_state()
    pred.set_frame_idx(893)
    pred._plus4_player_seat = "left"
    pred._plus4_query_color = "B"
    r_err = pred.predict_rgb(load_rgb(F891), timings=True)
    assert r_err["action_kind"] == "P"
    assert r_err["decision"]["selected_card"] == "接受加牌"
    assert r_err["decision"]["reason"] == "challenge_prompt_auto_decline"
    assert r_err["challenge_evaluation"]["reason"] == "parse_error"
    assert r_err["decision"]["flags"]["challenge_call"] is False


def test_phase13_challenge_button_config_preview_and_executor_logging(tmp_path):
    cfg = CFG
    assert cfg["CHALLENGE_POLICY"] == "DO_NOT_CHALLENGE"  # legacy compatibility
    assert cfg["CHALLENGE_CALL_ENABLED"] is True
    assert cfg["CHALLENGE_DECISION_MODE"] == "CONSERVATIVE_EV"
    btn = cfg["buttons"]["plus4_challenge_btn"]
    assert (btn["x_norm"], btn["y_norm"]) == (627, 721)
    assert btn["verified"] is True
    assert norm_to_pixel(627, 721) == (1069, 691)
    preview = ROOT / "runs/phase13_hotfix_151229/challenge_button_preview.png"
    assert preview.exists() and preview.stat().st_size > 10000

    taps = []
    ex = WaydroidExecutor(
        ExecutorConfig(allow_taps=True, dry_run=False),
        tap_fn=lambda x, y: taps.append((x, y)),
        clock_fn=lambda: 0.0,
        sleep_fn=lambda _s: None,
    )
    # Legacy direct forbidden helper remains blocked.
    with pytest.raises(ExecutorSafetyError):
        ex._button_norm("plus4_challenge_btn")

    res = {
        "action_kind": "CHALLENGE_CALL",
        "x_norm": 627, "y_norm": 721, "line": "P 627 721",
        "scene": "challenge_prompt",
        "decision": {
            "kind": "CHALLENGE_CALL", "selected_card": "质疑!",
            "flags": {"button": "plus4_challenge_btn",
                      "challenge_authorized": True},
        },
    }
    er = ex.execute(res, scene="challenge_prompt")
    assert er.status == "ok" and taps == [(1069, 691)]
    assert er.planned_steps[0]["role"] == "plus4_challenge_btn"

    # Legacy P + challenge button in challenge scene stays blocked, zero extra tap.
    taps.clear()
    ex2 = WaydroidExecutor(
        ExecutorConfig(allow_taps=True, dry_run=False),
        tap_fn=lambda x, y: taps.append((x, y)),
        clock_fn=lambda: 0.0,
        sleep_fn=lambda _s: None,
    )
    legacy_bad = {
        "action_kind": "P", "x_norm": 625, "y_norm": 719,
        "line": "P 625 719", "scene": "challenge_prompt",
        "decision": {"kind": "P", "selected_card": "质疑",
                     "flags": {"button": "plus4_challenge_btn"}},
    }
    er_bad = ex2.execute(legacy_bad, scene="challenge_prompt")
    assert er_bad.status == "blocked" and taps == []

    # Independent logging/archive action distribution.
    assert "CHALLENGE_CALL" in ACTION_KEYS
    arch = MatchArchive(tmp_path / "match_archive_test", history_path=tmp_path / "hist.jsonl")
    arch.note_action("CHALLENGE_CALL", recommended=True, executed=True)
    rec = arch.current or {}
    cur = arch.ensure_current()
    assert cur["recommended_action_distribution"]["CHALLENGE_CALL"] >= 1
    assert cur["own_action_distribution"]["CHALLENGE_CALL"] >= 1


# ---------------------------------------------------------------------------
# 4) +6/+4 penalty short-window anti-sudden-drop guard (m003 f807)
# ---------------------------------------------------------------------------
def _strict_tracker() -> MatchTracker:
    return MatchTracker(
        confirm_frames=1,
        count_confirm_frames=1,
        opening_stabilize_frames=0,
    )


def _obs(**kw):
    base = {
        "scene": "normal",
        "lifecycle_state": "IN_MATCH",
        "top_card_label": "蓝Reverse",
        "effective_color": "B",
        "active_seat": "left",
        "hand_count": 7,
        "left_opponent_count": 4,
        "right_opponent_count": 5,
        "teammate_count": 7,
        "frame_idx": 100,
    }
    base.update(kw)
    return base


def test_phase13_tracker_penalty_guard_blocks_right_drop_to_one_after_wild4():
    tr = _strict_tracker()
    # left committed with right=5 baseline, then self active with same top.
    tr.update(_obs(frame_idx=100))
    snap = tr.update(_obs(frame_idx=101, active_seat="self"))
    assert snap["opponent_counts"]["right"] == 5
    # Self plays 万能+4 (hand 7->6), active transitions to right; tracker must
    # emit self CARD_PLAYED (old <= pseudo-play bug suppressed real plays).
    snap = tr.update(_obs(
        frame_idx=102, active_seat="right", top_card_label="万能+4",
        effective_color="R", hand_count=6,
    ))
    self_plays = [
        e for e in snap["events"]
        if e.get("type") == "CARD_PLAYED" and e.get("seat") == "self"
    ]
    assert len(self_plays) == 1 and self_plays[0]["card"] == "万能+4"
    assert "right" in snap["penalty_count_guards"]
    guard = snap["penalty_count_guards"]["right"]
    assert guard["baseline"] == 5 and guard["floor"] == 3
    assert guard["until_frame"] == 102 + tr.penalty_count_guard_frames
    assert any(e.get("type") == "PENALTY_COUNT_GUARD" for e in snap["events"])

    # Dense ~11-card fan raw detector output collapses to 1 for many frames;
    # guard rejects raw 1 and right count stays 5 (never a fake next_threat 1).
    for fi in range(103, 115):
        snap = tr.update(_obs(
            frame_idx=fi, active_seat="right", top_card_label="万能+4",
            effective_color="R", hand_count=6, right_opponent_count=1,
        ))
    assert snap["opponent_counts"]["right"] == 5
    anoms = [e for e in snap["events"] if e.get("type") == "COUNT_ANOMALY_IGNORED"]
    assert anoms and anoms[0]["seat"] == "right"
    assert anoms[0]["raw_count"] == 1 and anoms[0]["guarded_count"] == 5
    assert snap["penalty_count_guards"]["right"]["ignored_values"]["1"] >= 10

    # f807-like self active frame within window: next_opponent_count stays 5
    # (not 1), so engine cannot be told 下家(右):1张.
    snap = tr.update(_obs(
        frame_idx=150, active_seat="self", top_card_label="红禁止",
        effective_color="R", hand_count=6, right_opponent_count=1,
    ))
    assert snap["opponent_counts"]["right"] == 5
    assert snap["next_opponent_count"] == 5

    # After the short guard window expires the guard is dropped.
    snap = tr.update(_obs(
        frame_idx=102 + tr.penalty_count_guard_frames + 1,
        active_seat="self", top_card_label="红禁止", effective_color="R",
        hand_count=6, right_opponent_count=1,
    ))
    assert snap["penalty_count_guards"] == {}
