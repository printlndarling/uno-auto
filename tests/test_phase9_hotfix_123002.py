"""Phase 9 targeted hotfix tests for live run agent_auto_20261220_123002.

Covers:
  * P0 settled 万能+4 top + zero floated -> immediate D on stable self turn,
    while genuine self +4 penalty windows and legacy/213018 states still wait N;
  * P1 [战局] clockwise labels and opening pending direction display;
  * P1 real m002 LOSS settlement template without disturbing WIN samples;
  * P1 teammate wild / wild+4 excluded from concrete colour synergy/rationale;
  * P2 short post-action [战局] block debounce (f154 tail duplicate guard).
"""
from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
from PIL import Image

from runtime.ui_detectors import validate_result_leaderboard
from runtime.waydroid_executor import WaydroidExecutor
from tools.run_uno_agent_waydroid import (
    _turn_block_lines,
    build_executor_config,
    run_agent,
)
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import load_rgb

ROOT = Path(__file__).resolve().parent.parent
RUN_123002 = ROOT / "runs/agent_auto_20261220_123002"
RUN_114618 = ROOT / "runs/agent_auto_20261220_114618"
RUN_184805 = ROOT / "runs/agent_auto_20261219_184805"
UI = ROOT / "data/screenshots/ui"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))


def _rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


# ---------------------------------------------------------------------------
# P0: wild4 + zero floated wait converges to real self penalty window only
# ---------------------------------------------------------------------------
def test_p0_settled_wild4_zero_floated_draws_and_true_penalty_still_waits():
    hand = [
        {"card": "黄3", "box": (100, 750, 80, 200), "is_floated": False},
        {"card": "黄6", "box": (190, 750, 80, 200), "is_floated": False},
        {"card": "黄8", "box": (280, 750, 80, 200), "is_floated": False},
        {"card": "绿4", "box": (370, 750, 80, 200), "is_floated": False},
    ]
    base = dict(
        ui_state="normal", top_card="万能+4", active_color="R",
        turn_owner="self", hand_cards=hand, plus2_stack_active=False,
        auto_penalty_on_plus2=True, game_mode="duo",
        table_context_present=True, active_seat="self",
        play_direction="ccw", next_opponent="right", prev_opponent="left",
    )
    # m002 settled wild+4: stable self turn, no badge/challenge/animation.
    settled = decide(GameState(**{**base, "plus4_penalty_window": False}))
    assert settled.kind == "D"
    assert settled.reason in ("no_legal_play_draw", "no_legal_floated_draw")
    assert settled.flags.get("plus4_penalty_window") is False
    assert not settled.flags.get("plus4_effect_wait")

    # Genuine self +4 penalty window (badge / challenge / accept animation).
    penalty = decide(GameState(**{**base, "plus4_penalty_window": True}))
    assert penalty.kind == "N"
    assert penalty.reason == "plus4_effect_zero_floated_wait"
    assert penalty.flags.get("plus4_effect_wait") is True

    # Legacy/offline direct state (and historical 213018 real penalty audit
    # frames) has no explicit window -> keep the conservative safe N.
    legacy = decide(GameState(**{
        k: v for k, v in base.items()
        if k not in ("table_context_present", "active_seat")
    }))
    assert legacy.kind == "N"
    assert legacy.reason == "plus4_effect_zero_floated_wait"

    # Real m002 keyframe (countdown 01:57, active self yellow ring, 0 floated,
    # no red +4 badge) now yields immediate D instead of false N wait.
    kf = ROOT / "runs/phase9_hotfix_123002/keyframes/kf_0328_canvas.png"
    assert kf.exists()
    from tools.shadow_mode_waydroid import build_predictor
    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r = pred.predict_rgb(load_rgb(kf), timings=True)
    assert r["top_card_label"] == "万能+4"
    assert r["floated_count"] == 0
    assert (r.get("table_context") or {}).get("active_seat") == "self"
    assert r["decision"]["flags"]["plus4_penalty_window"] is False
    assert r["action_kind"] == "D"
    assert r["decision"]["reason"] != "plus4_effect_zero_floated_wait"

    # Existing real self +4 badge animation remains non-operable N and is
    # marked as a true penalty window.
    pred.reset_stream_state()
    badge = pred.predict_rgb(
        load_rgb(RUN_184805 / "frame_000257_rec.png"), timings=True
    )
    assert badge["scene"] == "animation" and badge["action_kind"] == "N"
    assert badge["gate"]["flags"]["self_plus4_effect"] is True
    assert badge["decision"]["flags"]["plus4_penalty_window"] is True


# ---------------------------------------------------------------------------
# P1: [战局] dynamic direction labels + pending display
# ---------------------------------------------------------------------------
def _res_for_block(ctx: dict) -> dict:
    return {
        "scene": "normal",
        "top_card_label": "绿5",
        "effective_color": "G",
        "hand_cards": ["红3", "蓝2"],
        "hand_slots": [
            {"card": "红3", "is_floated": True},
            {"card": "蓝2", "is_floated": False},
        ],
        "decision": {"kind": "P", "flags": {"floated_legal_cards": ["红3"]}},
        "table_context": ctx,
    }


def test_p1_turn_block_clockwise_and_pending_direction_labels():
    cw_ctx = {
        "play_direction": "cw",
        "play_direction_raw": "cw",
        "direction_status": "known",
        "direction_pending": False,
        "next_opponent": "left",
        "prev_opponent": "right",
        "opponent_counts": {"left": 4, "right": 2},
        "lacks_color": {},
        "teammate_count": 3,
        "countdown_s": 120,
    }
    line = _turn_block_lines(_res_for_block(cw_ctx), "2026-12-20T12:33:46")[0]
    assert line.startswith("[战局] 方向:顺时针")
    assert "下家(左):4张" in line and "上家(右):2张" in line
    assert "下家(右)" not in line and "上家(左)" not in line

    pending_ctx = {
        "play_direction": "ccw",          # safe fallback used only by engine
        "play_direction_raw": "unknown",  # actual MatchBelief state
        "direction_status": "pending",
        "direction_pending": True,
        "opponent_counts": {"left": 5, "right": 5},
        "lacks_color": {},
        "teammate_count": 7,
        "countdown_s": 120,
    }
    pline = _turn_block_lines(_res_for_block(pending_ctx), "2026-12-20T12:30:28")[0]
    assert "方向:待确认" in pline
    assert "左:5张" in pline and "右:5张" in pline
    assert "方向:逆时针" not in pline
    assert "下家(" not in pline

    # Existing counter-clockwise non-pending labels remain intact.
    ccw_ctx = {
        "play_direction": "ccw", "play_direction_raw": "ccw",
        "direction_status": "known", "direction_pending": False,
        "next_opponent": "right", "prev_opponent": "left",
        "opponent_counts": {"left": 6, "right": 3},
        "lacks_color": {}, "teammate_count": 4, "countdown_s": 90,
    }
    cline = _turn_block_lines(_res_for_block(ccw_ctx), "2026-12-20T12:32:51")[0]
    assert "方向:逆时针" in cline
    assert "下家(右):3张" in cline and "上家(左):6张" in cline


# ---------------------------------------------------------------------------
# P1: real m002 LOSS template + WIN samples untouched + DRAW UNKNOWN
# ---------------------------------------------------------------------------
def test_p1_loss_settlement_template_keeps_win_and_draw_unknown():
    loss_path = RUN_123002 / "matches/match_002/frame_result.png"
    loss = validate_result_leaderboard(_rgb(loss_path))
    assert loss["outcome"] == "LOSS"
    assert loss["is_result_page"] is True
    assert loss["is_leaderboard"] is True
    assert loss["is_victory_splash"] is False
    assert loss["loss_template_score"] >= 0.80
    assert loss["template_score"] >= 0.80
    assert loss["settlement"]["outcome"] == "LOSS"
    assert loss["template"] == "data/templates/result_loss_ribbon_1706x960.png"
    assert loss["loss_template_available"] is True
    assert loss["loss_draw_template_available"] is False
    assert any("123002/matches/match_002/frame_result.png" in s
               for s in loss["sources"])

    win_paths = [
        RUN_114618 / "matches/match_001/frame_result.png",
        RUN_114618 / "matches/match_002/frame_result.png",
        UI / "uno_duo_u08_result_duo.png",
        UI / "uno_duo_u09_result_duo_stable.png",
        RUN_123002 / "matches/match_001/frame_result.png",
        RUN_123002 / "matches/match_001/frame_leaderboard.png",
        ROOT / "runs/agent_auto_20261220_100707/frame_result.png",
    ]
    for p in win_paths:
        det = validate_result_leaderboard(_rgb(p))
        assert det["outcome"] == "WIN", p
        assert det["is_victory_splash"] is True or det["is_leaderboard"] is True
        assert det["loss_template_score"] < 0.80

    # Unseen DRAW (and any other non-template screen) must stay UNKNOWN:
    # masking the calibrated grey ribbon removes the LOSS evidence and must
    # not fall through to a guessed DRAW.
    masked = _rgb(loss_path).copy()
    masked[:190, :, :] = 0
    md = validate_result_leaderboard(masked)
    assert md["outcome"] == "UNKNOWN"
    assert md["is_result_page"] is False
    blank = np.zeros((960, 1706, 3), dtype=np.uint8)
    assert validate_result_leaderboard(blank)["outcome"] == "UNKNOWN"
    assert validate_result_leaderboard(_rgb(UI / "uno_duo_u01_lobby_select.png"))[
        "outcome"
    ] == "UNKNOWN"


# ---------------------------------------------------------------------------
# P1: exclude wild / wild+4 from teammate concrete-colour synergy
# ---------------------------------------------------------------------------
def test_p1_teammate_wild_excluded_from_color_synergy_and_rationale():
    hand = [
        {"card": "红5", "box": (100, 700, 80, 200), "is_floated": True},
        {"card": "红6", "box": (200, 700, 80, 200), "is_floated": True},
        {"card": "万能+4", "box": (300, 700, 80, 200), "is_floated": True},
    ]
    common = dict(
        ui_state="normal", top_card="红3", active_color="R",
        hand_cards=hand, game_mode="duo", turn_owner="self",
        table_context_present=True, active_seat="self",
        play_direction="ccw", next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"left": 4, "right": 4},
    )
    wild_state = GameState(
        **common, teammate_cards=["万能+4"],
        table_context={"teammate_count": 1, "teammate_colors": ["WILD"],
                       "lacks_beliefs": {}},
    )
    wild_dec = decide(wild_state)
    assert "队友可接万能+4" not in wild_dec.strategy_reason
    assert "队友可接万能" not in wild_dec.strategy_reason
    rows = wild_dec.flags.get("candidate_scores") or []
    assert rows
    for row in rows:
        assert float((row.get("components") or {}).get("teammate_synergy") or 0) == 0.0
        assert "队友可接万能" not in str(row.get("rationale") or "")
        assert "队友可接万能" not in str(row.get("text") or "")

    # Concrete same-colour teammate card still earns synergy (behaviour kept).
    concrete_state = GameState(
        **common, teammate_cards=["红4"],
        table_context={"teammate_count": 1, "teammate_colors": ["R"],
                       "lacks_beliefs": {}},
    )
    concrete_dec = decide(concrete_state)
    concrete_rows = concrete_dec.flags.get("candidate_scores") or []
    assert any(
        float((r.get("components") or {}).get("teammate_synergy") or 0) > 0
        for r in concrete_rows
    )
    assert "队友可接红4" in concrete_dec.strategy_reason


# ---------------------------------------------------------------------------
# P2: post-play tail frame must not immediately duplicate [战局]
# ---------------------------------------------------------------------------
def _block_res(top: str, selected: str, slot: int, hand_count: int = 5) -> dict:
    return {
        "scene": "normal",
        "gate": {"gate_operable": True, "scene": "normal", "flags": {}},
        "effective_color": "G",
        "top_card_label": top,
        "hand_count": hand_count,
        "hand_cards": ["红3", "蓝2", "绿1"],
        "hand_slots": [
            {"slot": i, "card": c,
             "visible_box": [100 + i * 80, 600, 80, 210],
             "clickable_box": [108 + i * 80, 600, 64, 210],
             "is_floated": True}
            for i, c in enumerate(["红3", "蓝2", "绿1"])
        ],
        "decision": {
            "kind": "P", "x_norm": 140 + slot * 25, "y_norm": 820,
            "color": None, "line": f"P {140 + slot * 25} 820",
            "reason": "test", "selected_card": selected,
            "flags": {"target_slot": slot, "floated_legal_cards": [selected]},
        },
        "action_kind": "P",
        "action_line": f"P {140 + slot * 25} 820",
        "x_norm": 140 + slot * 25,
        "y_norm": 820,
        "color": None,
        "drawn_card": None,
        "table_context": {
            "play_direction": "cw", "play_direction_raw": "cw",
            "direction_status": "known", "direction_pending": False,
            "next_opponent": "left", "prev_opponent": "right",
            "opponent_counts": {"left": 3, "right": 2},
            "lacks_color": {}, "teammate_count": 4, "countdown_s": 100,
        },
    }


def test_p2_post_play_tail_frame_does_not_duplicate_turn_block(tmp_path):
    # Frames 0-1: first actionable play (top 绿1).
    # Frames 2-3: immediate tail-frame recommendation (top 红1, 0.4s later)
    #             must be suppressed by the short gap debounce.
    # Frame 4+:   genuinely later recommendation (top 蓝2, >1.0s after print)
    #             prints normally again.
    seq = [
        _block_res("绿1", "红3", 0),
        _block_res("绿1", "红3", 0),
        _block_res("红1", "蓝2", 1),
        _block_res("红1", "蓝2", 1),
        _block_res("蓝2", "绿1", 2),
        _block_res("蓝2", "绿1", 2),
    ]

    class SeqPredictor:
        def __init__(self):
            self.i = 0

        def predict_rgb(self, rgb, timings=False):
            r = copy.deepcopy(seq[min(self.i, len(seq) - 1)])
            self.i += 1
            return r

    clock = FakeClock()
    ex = WaydroidExecutor(
        build_executor_config("dry-run"),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    run_agent(
        predictor=SeqPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=6,
        interval_s=0.4, print_fn=printed.append,
        write_replay=False, time_fn=clock, sleep_fn=clock.sleep,
        lifecycle_enabled=False,
    )
    bf = [p for p in printed if p.startswith("[战局]")]
    assert len(bf) == 2
    assert any("顶:绿1" in p for p in bf)
    assert any("顶:蓝2" in p for p in bf)
    assert not any("顶:红1" in p for p in bf)
