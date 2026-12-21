"""Phase 14 targeted regression tests (offline; no real adb taps / game launch).

Covers the four Phase 14 fixes derived from the 3-game real-device run
``runs/agent_auto_20261220_161424``:
  1) G2 m002 f671-f699 黄禁止 silent timeout: hand-label stabilizer now lets a
     persistent low-confidence label replace a stale transitional label;
     G3 m003 f1013-f1039 false color_select: runtime reclassifies to normal
     when the top card is a known coloured non-wild card;
  2) CHALLENGE_CALL post-challenge guard (f869/f981 stole P/D ~1s after tap);
  3) +4 challenge policy subtracts recognised visible cards and applies the
     Bayes bluff-odds posterior (f866 challenge / f979 accept);
  4) G1 f299 黄0 misread as unfloated 绿0 no longer triggers the illegal
     wild4 bluff penalty; genuine floated same-colour cards still penalise.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.challenge_policy import (
    CONSERVATIVE_P_MIN,
    DEFAULT_BLUFF_ODDS_RATIO,
    evaluate_plus4_challenge,
)
from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor
from tools.shadow_mode_waydroid import build_predictor
import track_a_v3.pipeline_v3 as pipeline_v3_module
from track_a_v3.pipeline_v3 import TrackAV3Predictor
from uno_engine.engine import decide

RUN14 = ROOT / "runs/agent_auto_20261220_161424"
M001_TRACE = RUN14 / "matches/match_001/decision_trace.jsonl"
G3_REPLAY_FRAME = ROOT / "runs/phase14_hotfix_161424/replay/g3_436_canvas.png"


def _hc(label: str, i: int = 0, *, floated: bool = True) -> dict:
    return {
        "card": label,
        "box": (100 + i * 90, 750, 80, 200),
        "is_floated": floated,
    }


def _pred(color: str, symbol: str, conf: float) -> dict:
    return {
        "color": color,
        "symbol": symbol,
        "color_conf": 0.9,
        "symbol_conf": 0.9,
        "confidence": float(conf),
        "invalid_combo": False,
    }


def _trace_state(path: Path, frame_idx: int) -> dict:
    row = None
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if int(r.get("frame_idx", -1)) == int(frame_idx):
            row = r
            break
    assert row is not None, f"frame {frame_idx} missing from {path}"
    tc = dict(row.get("table_context") or {})
    opp = dict(tc.get("opponent_counts") or {})
    hand = [
        _hc(label, i, floated=True)
        for i, label in enumerate(row.get("hand_cards") or [])
    ]
    return {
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
        "active_seat": tc.get("active_seat") or "self",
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


# ---------------------------------------------------------------------------
# 1) G2/G3 silent-timeout root causes
# ---------------------------------------------------------------------------
def _stabilizer():
    p = object.__new__(TrackAV3Predictor)
    p.enable_hand_label_stabilizer = True
    p.hand_label_switch_streak = 3
    p.hand_label_switch_min_conf = 0.55
    p._hand_label_state = {}
    p._hand_label_count = None
    return p


def test_phase14_g2_stabilizer_recovers_persistent_low_confidence_yellow_skip():
    # Replays the live G2 m002 hand-count 3->2 transition: the first frame
    # after the change was a transitional duplicate 红0 (or unknown), and the
    # real 黄禁止 card then persisted at conf ~0.38-0.44 (< min_conf 0.55).
    slots3 = [{}] * 3
    slots2 = [{}] * 2
    seq = [
        ([_pred("R", "0", 0.87), _pred("R", "reverse", 0.80),
          _pred("Y", "skip", 0.41)], slots3),
        # first frame after 3->2 (transitional duplicate 红0)
        ([_pred("R", "0", 0.89), _pred("R", "0", 0.69)], slots2),
    ]
    # transitional low-conf 红0 frame then sustained low-conf 黄禁止
    seq.append(([_pred("R", "0", 0.79), _pred("R", "0", 0.32)], slots2))
    for _ in range(5):
        seq.append(([_pred("R", "0", 0.79), _pred("Y", "skip", 0.41)], slots2))

    p = _stabilizer()
    out = None
    for preds, slots in seq:
        out, _blocked = p._stabilize_hand_preds(preds, slots)
    assert out is not None
    assert (out[0]["color"], out[0]["symbol"]) == ("R", "0")
    assert (out[1]["color"], out[1]["symbol"]) == ("Y", "skip")

    # Even if the first post-count-change frame was unknown, sustained
    # 黄禁止 must still replace it (old code dropped all low-conf candidates).
    p2 = _stabilizer()
    p2._stabilize_hand_preds(
        [_pred("R", "0", 0.87), _pred("R", "reverse", 0.80),
         _pred("Y", "skip", 0.41)], slots3,
    )
    out, _ = p2._stabilize_hand_preds(
        [_pred("R", "0", 0.89), _pred("U", "U", 0.0)], slots2,
    )
    for _ in range(5):
        out, _ = p2._stabilize_hand_preds(
            [_pred("R", "0", 0.79), _pred("Y", "skip", 0.41)], slots2,
        )
    assert (out[1]["color"], out[1]["symbol"]) == ("Y", "skip")

    # Single-frame low-confidence glyph jitter still does not switch.
    p3 = _stabilizer()
    p3._stabilize_hand_preds([_pred("R", "0", 0.9), _pred("R", "0", 0.9)], slots2)
    out, blocked = p3._stabilize_hand_preds(
        [_pred("R", "0", 0.9), _pred("Y", "skip", 0.42)], slots2
    )
    assert blocked is True
    assert (out[1]["color"], out[1]["symbol"]) == ("R", "0")

    # Engine decision on the live f699-like state now plays 黄禁止 (UP because
    # playing it leaves the final 红0 card -> UNO prefix).
    state = {
        "ui_state": "normal",
        "top_card": "万能",
        "active_color": "Y",
        "hand_cards": [
            _hc("红0", 0, floated=False),
            _hc("黄禁止", 1, floated=True),
        ],
        "teammate_cards": [],
        "opponent_counts": [5, 5],
        "countdown_s": 120,
        "game_mode": "duo",
        "same_color_all_out": False,
        "turn_owner": "self",
        "hand_cards_complete": True,
        "table_context_present": True,
        "active_seat": "self",
        "table_context": {"active_seat": "self"},
    }
    d = decide(state)
    assert d.kind in ("P", "UP")
    assert d.selected_card == "黄禁止"
    assert d.flags.get("floated_legal_cards") == ["黄禁止"]


def test_phase14_g3_false_color_select_reclassified_to_normal_and_plays_legal():
    assert G3_REPLAY_FRAME.exists(), G3_REPLAY_FRAME
    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    img = cv2.imread(str(G3_REPLAY_FRAME))
    assert img is not None and img.shape[:2] == (960, 1706)
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    res = pred.predict_rgb(rgb)
    assert res["scene"] == "normal"
    assert res.get("false_color_select_reclassified") is True or (
        (res.get("runtime_flags") or {}).get("false_color_select_reclassified") is True
    )
    assert res["top_card_label"] == "绿5"
    assert res["effective_color"] == "G"
    dec = res["decision"]
    assert dec["kind"] in ("P", "UP", "PC", "UPC")
    assert dec["kind"] != "C"
    assert dec.get("selected_card") in ("红5", "黄5", "绿2", "绿4", "蓝5")
    assert res["action_kind"] in ("P", "UP")
    # At least one floated card is green/red/yellow legal (not a C popup).
    floated = list((dec.get("flags") or {}).get("floated_legal_cards") or [])
    assert any(c in ("红5", "黄5", "绿2", "绿4") for c in floated)

    # A genuine color_select (top unknown) is NOT reclassified.
    def _fake_color_select_gate(_rgb, _cfg=None):
        return {
            "scene": "color_select",
            "gate_operable": True,
            "effective_color": "G",
            "flags": {
                "ring_self": True,
                "color_select": True,
                "wheel_red_shape_ok": True,
                "popup": False,
            },
        }

    saved = pipeline_v3_module.analyze_rgb
    saved_dec = pipeline_v3_module.decode_top_v2
    pipeline_v3_module.analyze_rgb = _fake_color_select_gate
    pipeline_v3_module.decode_top_v2 = lambda *_a, **_k: {
        "color": "UNKNOWN", "symbol": "UNKNOWN",
        "unknown_conf": 0.99, "confidence": 0.0,
        "raw_color": "UNKNOWN", "raw_symbol": "UNKNOWN",
        "wild_color_prob": 0.0, "color_conf": 0.0, "symbol_conf": 0.0,
    }
    try:
        pred2 = build_predictor("yolo", enable_table_context=True)
        pred2.reset_stream_state()
        res2 = pred2.predict_rgb(rgb)
    finally:
        pipeline_v3_module.analyze_rgb = saved
        pipeline_v3_module.decode_top_v2 = saved_dec
    assert res2["scene"] == "color_select"
    assert (res2.get("runtime_flags") or {}).get(
        "false_color_select_reclassified"
    ) is not True
    assert res2["action_kind"] == "C"


# ---------------------------------------------------------------------------
# 2) CHALLENGE_CALL post-challenge guard (f869 / f981)
# ---------------------------------------------------------------------------
class _Clock:
    def __init__(self, t: float = 100.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += float(s)


def _challenge_action() -> dict:
    return {
        "action_kind": "CHALLENGE_CALL",
        "x_norm": 627,
        "y_norm": 721,
        "line": "P 627 721",
        "scene": "challenge_prompt",
        "decision": {
            "kind": "CHALLENGE_CALL",
            "selected_card": "质疑!",
            "flags": {
                "button": "plus4_challenge_btn",
                "challenge_authorized": True,
            },
        },
    }


def _play_action(card: str = "绿9", slot: int = 2) -> dict:
    return {
        "action_kind": "P",
        "x_norm": 525,
        "y_norm": 819,
        "line": "P 525 819",
        "scene": "normal",
        "decision": {
            "kind": "P",
            "selected_card": card,
            "flags": {"button": "hand_slot", "target_slot": slot},
        },
    }


def _draw_action() -> dict:
    return {
        "action_kind": "D",
        "x_norm": 500,
        "y_norm": 500,
        "line": "D 500 500",
        "scene": "normal",
        "decision": {"kind": "D", "selected_card": None,
                     "flags": {"button": "draw_pile"}},
    }


def _executor():
    clock = _Clock()
    taps: list[tuple[int, int]] = []
    ex = WaydroidExecutor(
        ExecutorConfig(allow_taps=True, dry_run=False),
        tap_fn=lambda x, y: taps.append((x, y)),
        clock_fn=clock,
        sleep_fn=clock.sleep,
    )
    return ex, clock, taps


def test_phase14_post_challenge_guard_blocks_f869_play_and_f981_draw():
    # --- f869: challenge tapped at t0, P 绿9 offered 1.05s later ---
    ex, clock, taps = _executor()
    r = ex.execute(
        _challenge_action(),
        scene="challenge_prompt",
        observation={"scene": "challenge_prompt", "operable": True,
                     "hand_count": 5},
    )
    assert r.status == "ok" and len(taps) == 1
    assert ex.post_challenge_guard_state()["armed"] is True

    clock.t = 101.05
    # 1.05s later even if the replay scene looks normal, P must be blocked.
    r_block = ex.execute(
        _play_action("绿9"), scene="normal",
        observation={"scene": "normal", "operable": True, "hand_count": 5},
    )
    assert r_block.status == "blocked"
    assert r_block.blocked_reason == "post_challenge_guard"
    assert len(taps) == 1
    assert any(
        e.get("reason") == "post_challenge_guard"
        for e in ex.guard_events if e.get("event") == "blocked"
    )

    # Past the 2.2s window but still on challenge_prompt/animation -> blocked.
    clock.t = 102.21
    r_anim = ex.execute(
        _play_action("绿9"), scene="animation",
        observation={"scene": "animation", "operable": False, "hand_count": 5},
    )
    assert r_anim.status == "blocked"
    assert r_anim.blocked_reason == "post_challenge_guard"
    assert len(taps) == 1

    # Challenge success hands the turn back to self: once guard elapsed and
    # scene left animation, the legal play executes immediately (no timeout).
    clock.t = 102.25
    r_ok = ex.execute(
        _play_action("绿9"), scene="normal",
        observation={"scene": "normal", "operable": True, "hand_count": 5},
    )
    assert r_ok.status == "ok"
    assert len(taps) == 3  # select + confirm
    assert ex.post_challenge_guard_state()["armed"] is False

    # --- f981: failed challenge (+6) then D draw 1s later blocked ---
    ex2, clock2, taps2 = _executor()
    r2 = ex2.execute(
        _challenge_action(),
        scene="challenge_prompt",
        observation={"scene": "challenge_prompt", "operable": True,
                     "hand_count": 4},
    )
    assert r2.status == "ok" and len(taps2) == 1
    clock2.t = 101.05
    rd = ex2.execute(
        _draw_action(), scene="normal",
        observation={"scene": "normal", "operable": True, "hand_count": 4},
    )
    assert rd.status == "blocked"
    assert rd.blocked_reason == "post_challenge_guard"
    assert rd.post_challenge_guard_remaining_ms > 1000.0
    assert len(taps2) == 1
    # After the guard clears, D is allowed again.
    clock2.t = 102.3
    rd_ok = ex2.execute(
        _draw_action(), scene="normal",
        observation={"scene": "normal", "operable": True, "hand_count": 4},
    )
    assert rd_ok.status == "ok"
    assert len(taps2) == 2


# ---------------------------------------------------------------------------
# 3) Visible-card subtraction + Bayes bluff discount (f866 / f979)
# ---------------------------------------------------------------------------
def test_phase14_challenge_visible_cards_and_bayes_discount_f866_vs_f979():
    assert DEFAULT_BLUFF_ODDS_RATIO == pytest.approx(0.35)
    assert CONSERVATIVE_P_MIN == pytest.approx(0.38)

    # f866: right has 5 cards; red played only 1; visible red 5 (self 3 +
    # teammate 2), visible total 13 -> f=19/93, n=5.
    f866 = evaluate_plus4_challenge(
        {"beliefs": {}},
        "right",
        "R",
        {"colors": {"R": 1, "B": 0, "G": 1, "Y": 0}, "total": 2},
        hand_count=5,
        self_hand_cards=["红1", "红5", "红Reverse", "黄5", "绿2", "蓝4", "蓝5"],
        teammate_cards=["红0", "红8", "绿3", "黄2", "蓝1", "蓝4"],
    )
    assert f866["action"] == "CHALLENGE_CALL"
    assert f866["challenge"] is True
    assert f866["visible_total"] == 13
    assert f866["visible_queried_color"] == 5
    assert f866["unseen_total"] == 93
    assert f866["remaining_queried_color"] == 19
    assert f866["deck_color_fraction"] == pytest.approx(19 / 93, abs=1e-4)
    assert f866["p_raw"] == pytest.approx(0.6811, abs=1e-3)
    assert f866["p_post"] == pytest.approx(
        f866["p_raw"] * 0.35 / (f866["p_raw"] * 0.35 + (1 - f866["p_raw"])),
        abs=1e-3,
    )
    assert f866["p_post"] == pytest.approx(0.4277, abs=1e-3)
    assert f866["p_post"] >= 0.38
    assert f866["ev_challenge"] < f866["ev_accept"] == 4.0
    assert "p_raw" in f866["explanation"] and "p_post" in f866["explanation"]

    # f979: right has 4 cards; green played 11; no green visible (self 4 +
    # teammate 3 = 7 visible) -> f=14/86, n=4.
    f979 = evaluate_plus4_challenge(
        {"beliefs": {}},
        "right",
        "G",
        {"colors": {"R": 1, "B": 3, "G": 11, "Y": 0}, "total": 15},
        hand_count=4,
        self_hand_cards=["红1", "红5", "红Reverse", "蓝5"],
        teammate_cards=["红0", "红8", "黄6"],
    )
    assert f979["visible_total"] == 7
    assert f979["visible_queried_color"] == 0
    assert f979["unseen_total"] == 86
    assert f979["remaining_queried_color"] == 14
    assert f979["deck_color_fraction"] == pytest.approx(14 / 86, abs=1e-4)
    assert f979["p_raw"] == pytest.approx(0.5087, abs=1e-3)
    assert f979["p_post"] == pytest.approx(0.2660, abs=1e-3)
    assert f979["action"] == "CHALLENGE_DECLINE"
    assert f979["reason"] == "low_success_probability"
    assert f979["selected_card"] == "接受加牌"
    assert f979["ev_challenge"] > f979["ev_accept"]
    assert "p_raw" in f979["explanation"] and "p_post" in f979["explanation"]

    # Configurable odds ratio: r=1 degenerates to raw p, r=0 declines.
    full = evaluate_plus4_challenge(
        {"beliefs": {}}, "left", "B",
        {"colors": {"R": 1, "B": 2, "G": 2, "Y": 1}, "total": 6},
        hand_count=4, bluff_odds_ratio=1.0,
    )
    assert full["p_post"] == pytest.approx(full["p_raw"], abs=1e-4)
    assert full["action"] == "CHALLENGE_CALL"
    zero = evaluate_plus4_challenge(
        {"beliefs": {}}, "left", "B",
        {"colors": {"R": 1, "B": 2, "G": 2, "Y": 1}, "total": 6},
        hand_count=4, bluff_odds_ratio=0.0,
    )
    assert zero["p_post"] == 0.0 and zero["action"] == "CHALLENGE_DECLINE"


def test_phase14_visible_card_clamps_defend_against_misreads():
    # Absurd OCR counts must never create negative deck size or f/p > 1.
    out = evaluate_plus4_challenge(
        {"beliefs": {}}, "right", "B",
        {"colors": {"B": 80, "R": 80}, "total": 300},
        hand_count=8,
        self_hand_cards=["蓝1"] * 120,
        teammate_cards=["未知", "unknown", None, "蓝2"] * 30,
    )
    assert out["action"] in ("CHALLENGE_CALL", "CHALLENGE_DECLINE")
    assert 0.0 <= out["deck_color_fraction"] <= 1.0
    assert 0.0 <= out["p_raw"] <= 1.0
    assert 0.0 <= out["p_post"] <= 1.0
    assert out["unseen_total"] >= 1
    assert out["remaining_queried_color"] >= 0
    # 25 blue already played + visible blue cards -> no unseen blue left.
    assert out["remaining_queried_color"] == 0
    assert out["p_raw"] == 0.0 and out["p_post"] == 0.0
    assert out["action"] == "CHALLENGE_DECLINE"


# ---------------------------------------------------------------------------
# 4) G1 黄0->绿0 misread must not trigger illegal wild4 bluff penalty
# ---------------------------------------------------------------------------
def test_phase14_g1_f299_unfloated_green0_misread_not_counted_as_bluff_proof():
    state = _trace_state(M001_TRACE, 299)
    assert state["top_card"] == "绿7" and state["active_color"] == "G"
    # Live f299 floats only the two 万能+4; both 红4 and the misread 绿0
    # (actually 黄0) are unfloated.
    floats_by_label = {"万能+4": True, "红4": False, "绿0": False}
    labels = [str(h["card"]) for h in state["hand_cards"]]
    assert labels == ["万能+4", "万能+4", "红4", "绿0"]
    state["hand_cards"] = [
        _hc(label, i, floated=floats_by_label.get(label, False))
        for i, label in enumerate(labels)
    ]
    d = decide(state)
    rows = {r["label"]: r for r in (d.flags.get("candidate_scores") or [])}
    assert rows, d.flags
    for label, row in rows.items():
        if label == "万能+4":
            assert row["components"]["wild4_illegal_bluff_penalty"] == 0.0
            assert "risk" not in row
            assert "非法虚张风险" not in row["rationale"]
    assert "非法虚张风险" not in (d.strategy_reason or "")
    assert d.flags.get("wild4_illegal_bluff_risk") is not True

    # Positive control: a genuinely floated same-colour card still counts.
    state2 = dict(state)
    state2["hand_cards"] = [
        _hc("万能+4", 0, floated=True),
        _hc("绿5", 1, floated=True),
    ]
    d2 = decide(state2)
    rows2 = {r["label"]: r for r in (d2.flags.get("candidate_scores") or [])}
    wild4 = rows2.get("万能+4")
    assert wild4 is not None
    assert wild4["components"]["wild4_illegal_bluff_penalty"] < 0.0
    assert wild4.get("risk") == "非法虚张风险"
