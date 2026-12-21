"""Phase 7 replay-audit regression tests (offline only).

No game launch, no adb input tap, no external API.  Image fixtures are
read-only reads of existing repo screenshots/runs; new outputs go to tmp_path.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from runtime.match_archive import MatchArchive
from runtime.match_lifecycle import IN_MATCH, MATCH_ENDED, POST_MATCH_RESULT, MatchLifecycle
from runtime.match_tracker import MatchTracker
from runtime.ui_detectors import validate_result_leaderboard
from runtime.waydroid_executor import (
    ExecutorConfig,
    ExecutorSafetyError,
    WaydroidExecutor,
)
from table_context.extractor import read_uno_alert
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from uno_engine.engine import decide
from uno_engine.state import GameState

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "runs/agent_auto_20261220_100707"
UI = ROOT / "data/screenshots/ui"


def _rgb(path: Path) -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"))


def hc(label: str, *, x: int = 100, y: int = 750, w: int = 80,
       h: int = 200, floated: bool | None = True) -> dict:
    d = {"card": label, "box": (x, y, w, h)}
    if floated is not None:
        d["is_floated"] = floated
    return d


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


def _obs(seat="self", top="绿1", eff="G", self_c=6, right=3, left=3, topc=5,
         scene="normal", lc=IN_MATCH, fi=0, **extra):
    d = {
        "lifecycle_state": lc, "scene": scene, "active_seat": seat,
        "top_card_label": top, "effective_color": eff,
        "hand_count": self_c, "right_opponent_count": right,
        "left_opponent_count": left, "teammate_count": topc,
        "frame_idx": fi,
    }
    d.update(extra)
    return d


def _ready_tracker(seat="self", top="绿0", eff="G", self_c=6,
                   right=3, left=3, topc=5):
    tr = MatchTracker()
    fi = 0
    for _ in range(8):
        fi += 1
        tr.update(_obs(fi=fi, seat=seat, top=top, eff=eff, self_c=self_c,
                       right=right, left=left, topc=topc))
    for _ in range(2):
        fi += 1
        tr.update(_obs(fi=fi, seat=seat, top=top, eff=eff, self_c=self_c,
                       right=right, left=left, topc=topc))
    return tr, fi


def _feed(tr, fi, n, **kw):
    out = {}
    for _ in range(n):
        fi += 1
        out = tr.update(_obs(fi=fi, **kw))
    return fi, out


def _events(snap, etype):
    return [e for e in snap.get("events", []) if e.get("type") == etype]


def _action_res(kind: str, *, color=None, selected=None, scene="normal",
                x=None, y=None, hand_count=4, flags=None) -> dict:
    if kind == "C":
        line = f"C {color}"
    elif kind in ("PC", "UPC"):
        line = f"{kind} {x} {y} {color}"
    elif kind == "DRAW_PLAY":
        line = "DRAW_PLAY"
    else:
        line = f"{kind} {x} {y}" if x is not None else kind
    dec = {
        "kind": kind, "color": color, "selected_card": selected,
        "x_norm": x, "y_norm": y, "line": line,
        "reason": "phase7_test", "strategy_reason": "test",
        "flags": dict(flags or {}),
    }
    return {
        "scene": scene, "action_kind": kind, "action_line": line,
        "color": color, "x_norm": x, "y_norm": y,
        "hand_count": hand_count, "hand_cards": ["红1", "红2", "红3"],
        "top_card_label": "绿1", "effective_color": "G",
        "gate": {"scene": scene, "gate_operable": scene == "normal"},
        "decision": dec, "strategy_reason": "test",
        "table_context": {},
    }


def _draw_result_res(card="蓝0", *, color=None, rows=None) -> dict:
    kind = "DRAW_PLAY" if card != "unknown" else "DRAW_KEEP"
    flags = {"button": "draw_result_play_btn" if kind == "DRAW_PLAY" else "draw_result_keep_btn"}
    if rows is None:
        rows = [
            {"option": "KEEP", "card": card, "total": 0.0,
             "components": {}, "selected": kind == "DRAW_KEEP"},
            {"option": "PLAY", "card": card, "total": -2.0,
             "components": {"avoid_feed": -25}, "selected": kind == "DRAW_PLAY"},
        ]
    flags["candidate_scores"] = rows
    flags["draw_result_candidate_scores"] = rows
    if kind == "DRAW_PLAY":
        flags["button"] = "draw_result_play_btn"
    dec = {
        "kind": kind, "color": color, "selected_card": card,
        "x_norm": None, "y_norm": None, "line": kind,
        "reason": "phase7_test", "strategy_reason": "test", "flags": flags,
    }
    return {
        "scene": "draw_result", "action_kind": kind, "action_line": kind,
        "color": color, "x_norm": None, "y_norm": None,
        "hand_count": 4, "hand_cards": ["红1", "红2", "红3"],
        "top_card_label": "蓝1", "effective_color": "B",
        "gate": {"scene": "draw_result", "gate_operable": False},
        "decision": dec, "strategy_reason": "test",
        "battlefield_line": "[战场] 旧行",
        "table_context": {"active_seat": "self", "turn_seq": 1,
                          "countdown_s": 100},
    }


# ---------------------------------------------------------------------------
# P0-1 DRAW_PLAY wild / wild+4 color-select chaining
# ---------------------------------------------------------------------------
def test_p0_1_draw_play_wild_and_wild4_plan_chains_color_select():
    ex = WaydroidExecutor(ExecutorConfig(dry_run=True, allow_taps=False))
    for card, col in (("万能", "R"), ("万能+4", "G")):
        res = _action_res("DRAW_PLAY", color=col, selected=card,
                          scene="draw_result", flags={"selected_color": col})
        steps = ex.plan_action(res)
        assert len(steps) == 2
        assert steps[0].role == "draw_result_play_btn"
        assert steps[1].role == f"color_{col}"
        assert steps[1].wait_for_popup == "color_select"
        assert steps[1].popup_timeout_ms == pytest.approx(
            ExecutorConfig().color_select_timeout_ms)
        planned = ex.format_plan_text(steps)
        assert "wait(color_select" in planned and "color_" in planned

    # Non-wild DRAW_PLAY stays a single tap.
    res = _action_res("DRAW_PLAY", selected="蓝7", scene="draw_result")
    assert len(ex.plan_action(res)) == 1

    # Wild without a valid colour fails closed instead of tapping a blind play.
    bad = _action_res("DRAW_PLAY", color=None, selected="万能",
                      scene="draw_result")
    with pytest.raises(ExecutorSafetyError):
        ex.plan_action(bad)


def test_p0_1_draw_play_wild_execute_waits_popup_then_colour_tap():
    clock, taps = FakeClock(), []
    cfg = ExecutorConfig(color_select_timeout_ms=300,
                         color_select_poll_interval_ms=20)
    probe_state = {"open": True}
    def _tap(x, y):
        taps.append((x, y, round(clock.now, 4)))
        # Selector closes once the colour tap is sent (real device behaviour);
        # the second tap is the color_G step after draw_result_play_btn.
        if len(taps) >= 2:
            probe_state["open"] = False
    def _probe():
        return {"scene": "color_select" if probe_state["open"] else "normal"}
    ex = WaydroidExecutor(
        cfg,
        tap_fn=_tap,
        probe_fn=_probe,
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    res = _action_res("DRAW_PLAY", color="G", selected="万能+4",
                      scene="draw_result", flags={"selected_color": "G"})
    r = ex.execute(res, scene="draw_result")
    assert r.status == "ok"
    assert [t["role"] for t in r.taps] == ["draw_result_play_btn", "color_G"]
    assert len(taps) == 2
    assert r.color_select_retry_count == 0


def test_p0_1_runner_arms_cube_color_expectation_for_wild_draw_play(tmp_path):
    class WildDPPredictor:
        def __init__(self):
            self.arm_calls = []

        def arm_color_select_expectation(self, frames=8):
            self.arm_calls.append(frames)

        def predict_rgb(self, rgb, timings=False):
            return _action_res(
                "DRAW_PLAY", color="G", selected="万能+4", scene="draw_result",
                flags={"color": "G", "selected_color": "G",
                       "drawn_card": "万能+4"},
            )

    pred = WildDPPredictor()
    ex = WaydroidExecutor(build_executor_config("dry-run"),
                          probe_fn=lambda: {"scene": "color_select"})
    printed: list[str] = []
    summary = run_agent(
        predictor=pred,
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=2,
        print_fn=printed.append, write_replay=False,
    )
    assert summary["dry_run_plans"] == 1
    assert pred.arm_calls and pred.arm_calls[0] == 12
    ev = json.loads((tmp_path / "shadow_events.jsonl").read_text().splitlines()[0])
    assert ev["action_kind"] == "DRAW_PLAY"
    planned = ev["execution"]["planned_steps"]
    assert len(planned) == 2
    assert planned[1]["wait_for_popup"] == "color_select"
    assert planned[1]["role"] == "color_G"


# ---------------------------------------------------------------------------
# P0-2 standalone C ownership precondition (never steal opponent colour wheel)
# ---------------------------------------------------------------------------
def test_p0_2_unowned_color_select_c_is_rejected_like_frame175(tmp_path):
    class OpponentWheelPredictor:
        def predict_rgb(self, rgb, timings=False):
            res = _action_res("C", color="R", scene="color_select",
                              hand_count=7)
            res["table_context"] = {"active_seat": "left", "turn_seq": 7}
            res["decision"]["reason"] = "color_select_dialog"
            return res

    ex = WaydroidExecutor(build_executor_config("dry-run"),
                          probe_fn=lambda: {"scene": "color_select"})
    printed: list[str] = []
    summary = run_agent(
        predictor=OpponentWheelPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=3,
        print_fn=printed.append, write_replay=False,
    )
    assert summary["dry_run_plans"] == 0 and summary["recommendations"] == 0
    assert not any("[执行]" in p for p in printed)
    trail = tmp_path / "shadow_events.jsonl"
    assert (not trail.exists()) or not trail.read_text().strip()


def test_p0_2_ownership_clears_after_one_color_click_and_ttl_expiry(tmp_path):
    # Armed by own PC -> first C executes once (dry-run), second C rejected.
    class OwnedSeqPredictor:
        def __init__(self, clock=None, expire_on_frame=None):
            self.i = 0
            self.clock = clock
            self.expire_on_frame = expire_on_frame

        def predict_rgb(self, rgb, timings=False):
            self.i += 1
            if self.clock is not None and self.i == self.expire_on_frame:
                self.clock.now += 10.0
            if self.i <= 2:
                return _action_res("PC", color="R", selected="万能",
                                   x=500, y=800,
                                   flags={"selected_color": "R"})
            return _action_res("C", color="R", scene="color_select")

    ex = WaydroidExecutor(build_executor_config("dry-run"),
                          probe_fn=lambda: {"scene": "color_select"})
    printed: list[str] = []
    summary = run_agent(
        predictor=OwnedSeqPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path / "once", max_frames=4,
        print_fn=printed.append, write_replay=False,
    )
    rows = [json.loads(l) for l in
            (tmp_path / "once/shadow_events.jsonl").read_text().splitlines()
            if l.strip()]
    assert sum(1 for r in rows if r.get("action_kind") == "C") == 1
    assert summary["dry_run_plans"] == 2  # PC + one C

    # TTL expiry (>6s) rejects a later color_select C.
    clock = FakeClock()
    ex2 = WaydroidExecutor(build_executor_config("dry-run"),
                           probe_fn=lambda: {"scene": "color_select"},
                           clock_fn=clock, sleep_fn=clock.sleep)
    p2 = OwnedSeqPredictor(clock=clock, expire_on_frame=3)
    s2 = run_agent(
        predictor=p2,
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex2, mode="dry-run", out_dir=tmp_path / "ttl", max_frames=4,
        print_fn=lambda _s: None, write_replay=False, time_fn=clock,
        sleep_fn=clock.sleep,
    )
    rows2 = [json.loads(l) for l in
             (tmp_path / "ttl/shadow_events.jsonl").read_text().splitlines()
             if l.strip()]
    assert not [r for r in rows2 if r.get("action_kind") == "C"]
    assert s2["dry_run_plans"] == 1


def test_p0_2_fresh_executor_standalone_c_unit_still_guarded_by_caller_tests():
    # Executor itself remains permissive for direct unit callers; ownership is
    # enforced by the runner main loop (verified above on frame175 pattern).
    clock, taps = FakeClock(), []
    ex = WaydroidExecutor(ExecutorConfig(), tap_fn=lambda x, y: taps.append((x, y)),
                          probe_fn=lambda: {"scene": "color_select"},
                          clock_fn=clock, sleep_fn=clock.sleep)
    r = ex.execute(_action_res("C", color="B", scene="color_select"),
                   scene="color_select")
    assert r.status == "ok" and len(taps) == 1


# ---------------------------------------------------------------------------
# P1-3 DRAW_PLAY / DRAW_KEEP tie to total score (frame381 蓝0)
# ---------------------------------------------------------------------------
def test_p1_3_frame381_blue0_keeps_higher_total_and_marks_selected_row():
    st = GameState(
        ui_state="draw_result", top_card="蓝1", active_color="B",
        turn_owner="self", table_context_present=True, active_seat="self",
        next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"right": 2, "left": 3},
        teammate_cards=["红1", "红8", "红7", "绿1"],
        teammate_colors=["R", "R", "R", "G"],
        countdown_s=102, prev_played_card="蓝2",
        hand_cards=[hc("红3", x=574), hc("黄5", x=737),
                    hc("黄禁止", x=819)],
        drawn_card="蓝0",
    )
    d = decide(st)
    # Phase 10 calibration: desktop is already the active dangerous colour and
    # KEEP cannot change it -> mild shared-risk avoid_feed (-5) instead of the
    # full cross-colour switch penalty (-25), so PLAY advances the hand.
    assert d.kind == "DRAW_PLAY"
    assert d.selected_card == "蓝0"
    rows = d.flags.get("draw_result_candidate_scores") or d.flags.get("candidate_scores")
    assert rows[0]["option"] == "PLAY" and rows[0]["selected"] is True
    assert rows[0]["total"] == 18.0 and rows[1]["total"] == 0.0
    assert rows[1]["selected"] is False
    play = next(r for r in rows if r["option"] == "PLAY")
    assert play["components"]["avoid_feed"] == -5


def test_p1_3_candidate_rows_deduplicated_in_terminal_block(tmp_path):
    rows = [
        {"option": "KEEP", "card": "蓝0", "total": 0.0,
         "components": {}, "selected": False},
        {"option": "PLAY", "card": "蓝0", "total": -2.0,
         "components": {"avoid_feed": -25}, "selected": True},
    ]

    class SeqPredictor:
        def predict_rgb(self, rgb, timings=False):
            return _draw_result_res("蓝0", rows=rows)

    ex = WaydroidExecutor(build_executor_config("dry-run"),
                          probe_fn=lambda: {"scene": "color_select"})
    printed: list[str] = []
    run_agent(
        predictor=SeqPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=2,
        print_fn=printed.append, write_replay=False,
    )
    cand_lines = [p for p in printed if p.startswith("[候选评分]")]
    assert cand_lines
    line = cand_lines[0]
    assert line.count("PLAY:蓝0") == 1
    # No duplicate bare-card row appended from candidate_scores.
    assert " || 蓝0" not in line and not line.startswith("[候选评分] 蓝0 ")


# ---------------------------------------------------------------------------
# P1-4 WIN victory splash calibration (live 100707 frame_result)
# ---------------------------------------------------------------------------
def test_p1_4_live_victory_splash_is_win_but_not_leaderboard():
    live = validate_result_leaderboard(_rgb(LIVE / "frame_result.png"))
    assert live["outcome"] == "WIN"
    assert live["is_result_page"] is True
    assert live["is_victory_splash"] is True
    assert live["is_leaderboard"] is False
    assert live["splash_template_score"] >= 0.72
    assert live["settlement"]["outcome"] == "WIN"
    assert live["settlement"]["own_final_score"] is None
    assert any("100707/frame_result.png" in s for s in live["sources"])
    # Victory animation frames u06/u07 also calibrate as WIN splash.
    for name in ("uno_duo_u06_victory_anim30.png", "uno_duo_u07_victory_anim40.png"):
        d = validate_result_leaderboard(_rgb(UI / name))
        assert d["outcome"] == "WIN" and d["is_victory_splash"] is True

    # Existing leaderboard template still wins; unseen negatives stay UNKNOWN.
    lb = validate_result_leaderboard(_rgb(UI / "uno_duo_u09_result_duo_stable.png"))
    assert lb["is_leaderboard"] is True and lb["outcome"] == "WIN"
    assert lb["is_victory_splash"] is False
    for name in ("uno_duo_u01_lobby_select.png",
                 "uno_duo_u02_lobby_classic_duo.png"):
        d = validate_result_leaderboard(_rgb(UI / name))
        assert d["outcome"] == "UNKNOWN" and d["is_leaderboard"] is False
    blank = np.zeros((960, 1706, 3), dtype=np.uint8)
    assert validate_result_leaderboard(blank)["outcome"] == "UNKNOWN"


def test_p1_4_victory_splash_updates_archive_and_does_not_click_continue(tmp_path):
    live = _rgb(LIVE / "frame_result.png")
    clock = FakeClock()
    arch = MatchArchive(tmp_path / "m", multi_match=False, mode="auto",
                        history_path=tmp_path / "history.jsonl",
                        time_fn=clock)
    arch.start_match(frame_idx=0, ts="2026-12-20T10:09:00", trigger="run_start")
    arch.update_settlement(validate_result_leaderboard(live))
    assert arch.current["outcome"] == "WIN"
    assert arch.current["settlement"]["outcome"] == "WIN"

    lc = MatchLifecycle(continuous=True, auto_continue=True, max_games=99)
    lc.state = POST_MATCH_RESULT
    lc.games_completed = 1
    lc.leaderboard_streak = 0
    det = validate_result_leaderboard(live)
    frame = {"frame_idx": 10, "ts": "2026-12-20T10:09:10",
             "scene": "round_end", "hand_count": 0, "top_card_label": "unknown",
             "leaderboard": det, "outcome": det["outcome"]}
    for _ in range(4):
        out = lc.update(frame)
        assert out["action"] not in ("click_leaderboard_continue",)
    assert lc.last_outcome == "WIN"


# ---------------------------------------------------------------------------
# P1-5 opening direction pending -> inferred clockwise from right->self
# ---------------------------------------------------------------------------
def test_p1_5_opening_direction_pending_inferred_cw_and_reverse_flips_once():
    tr = MatchTracker()
    fi = 0
    for _ in range(8):
        fi += 1
        snap = tr.update(_obs(fi=fi, seat="right", top="绿0", eff="G"))
    assert snap["opening"] is False
    assert snap["direction_pending"] is True
    assert snap["direction_status"] == "pending"
    assert snap["play_direction"] == "unknown"
    assert not _events(snap, "DIRECTION_FLIPPED")

    # Real opening: right 随陌 -> self 繁星 = clockwise.
    fi, snap = _feed(tr, fi, 2, seat="self", top="绿3", eff="G")
    assert snap["direction_status"] == "known"
    assert snap["play_direction"] == "cw"
    assert not _events(snap, "DIRECTION_FLIPPED")

    # Self plays 绿Reverse during own turn; next stable seat is right (ccw
    # after the flip).  Direction flips cw->ccw exactly once.
    fi, snap = _feed(tr, fi, 2, seat="self", top="绿Reverse", eff="G")
    fi, snap = _feed(tr, fi, 2, seat="right", top="绿Reverse", eff="G")
    flips = _events(snap, "DIRECTION_FLIPPED")
    assert len(flips) == 1
    assert flips[0]["from_dir"] == "cw" and flips[0]["to_dir"] == "ccw"
    assert flips[0]["via_reverse_or_active"] == "reverse"
    assert snap["play_direction"] == "ccw"

    # Stable ccw rotation right -> top -> left -> self must not produce the old
    # false active_seat flip (10:07:56) without any Reverse card.
    for seat, top in (("top", "绿2"), ("left", "绿5"), ("self", "红4")):
        fi, snap = _feed(tr, fi, 2, seat=seat, top=top, eff="G")
    assert len(_events(snap, "DIRECTION_FLIPPED")) == 1
    assert snap["play_direction"] == "ccw"


# ---------------------------------------------------------------------------
# P1-6 pseudo-play / contradictory lacks / penalty / fake UNO suppression
# ---------------------------------------------------------------------------
def test_p1_6_no_pseudo_self_play_after_draw_but_real_draw_play_allowed():
    tr, fi = _ready_tracker(top="绿0", eff="G", self_c=6)
    # Top-card animation flicker with unchanged self count and no drawn-card
    # popup evidence -> no fake CARD_PLAYED self.
    fi, snap = _feed(tr, fi, 2, seat="right", top="绿1", eff="G",
                     self_c=6, right=3, left=3, topc=5)
    assert not _events(snap, "CARD_PLAYED")
    assert snap["played_counts"]["total"] == 0

    # Real DRAW_PLAY after draw_result popup: drawn card label matches the new
    # top, self count unchanged (drew + played) -> event IS emitted.
    tr2, fi = _ready_tracker(top="蓝1", eff="B", self_c=6)
    fi += 1
    tr2.update(_obs(fi=fi, seat="self", top="蓝1", eff="B", self_c=6,
                    scene="draw_result", drawn_card="蓝0"))
    fi, snap = _feed(tr2, fi, 2, seat="right", top="蓝0", eff="B", self_c=6)
    played = _events(snap, "CARD_PLAYED")
    assert len(played) == 1 and played[0]["seat"] == "self"
    assert played[0]["card"] == "蓝0"


def test_p1_6_same_color_count_bounce_on_play_suppresses_lack():
    tr, fi = _ready_tracker(seat="self", top="黄3", eff="Y", right=3)
    fi, _ = _feed(tr, fi, 2, seat="right", top="黄3", eff="Y", right=3)
    # Count bounce right 3 -> 4 during right's turn facing Y.
    fi, _ = _feed(tr, fi, 2, seat="right", top="黄3", eff="Y", right=4)
    # Transition commits right having played yellow 黄1 with count still 4.
    fi, snap = _feed(tr, fi, 2, seat="top", top="黄1", eff="Y", right=4)
    assert not [e for e in _events(snap, "PLAYER_DREW") if e["seat"] == "right"]
    assert "Y" not in snap["lacks_color"].get("right", [])
    assert "Y" not in snap["lacks_beliefs"].get("right", {})
    played = _events(snap, "CARD_PLAYED")
    assert any(e["seat"] == "right" and e["card"] == "黄1" for e in played)


def test_p1_6_plus4_penalty_and_failed_challenge_do_not_add_lack():
    # Top 万能+4 at turn start: right count grows 2->3 -> penalty/challenge
    # settlement, not a normal active draw.
    tr, fi = _ready_tracker(seat="self", top="绿5", eff="G", right=2)
    fi, _ = _feed(tr, fi, 2, seat="right", top="万能+4", eff="G", right=2)
    fi, _ = _feed(tr, fi, 2, seat="right", top="万能+4", eff="G", right=3)
    fi, snap = _feed(tr, fi, 2, seat="top", top="万能+4", eff="G", right=3)
    assert not [e for e in _events(snap, "PLAYER_DREW") if e["seat"] == "right"]
    assert "G" not in snap["lacks_beliefs"].get("right", {})

    # Explicit challenge_prompt latch also suppresses the following +6.
    tr2, fi = _ready_tracker(seat="self", top="绿5", eff="G", right=3)
    fi, _ = _feed(tr2, fi, 2, seat="right", top="绿5", eff="G", right=3)
    fi += 1
    tr2.update(_obs(fi=fi, seat="right", top="绿5", eff="G", right=3,
                    scene="challenge_prompt"))
    fi, _ = _feed(tr2, fi, 2, seat="right", top="绿5", eff="G", right=4)
    fi, snap2 = _feed(tr2, fi, 2, seat="top", top="绿5", eff="G", right=4)
    assert not [e for e in _events(snap2, "PLAYER_DREW") if e["seat"] == "right"]
    assert "G" not in snap2["lacks_beliefs"].get("right", {})


def test_p1_6_uno_alert_suppressed_with_3_5_cards_and_extractor_false_ring():
    tr, fi = _ready_tracker(seat="self", top="绿1", eff="G", right=4, left=4)
    fi, snap = _feed(tr, fi, 3, seat="self", top="绿1", eff="G",
                     right=4, left=4, right_uno_alert=True)
    assert not _events(snap, "UNO_ALERT")
    fi, snap = _feed(tr, fi, 2, seat="self", top="绿1", eff="G",
                     right=1, left=4, right_uno_alert=True)
    uno = _events(snap, "UNO_ALERT")
    assert len(uno) == 1 and uno[0]["seat"] == "right"
    fi, snap = _feed(tr, fi, 2, seat="self", top="绿1", eff="G",
                     right=1, left=4, right_uno_alert=True)
    assert len(_events(snap, "UNO_ALERT")) == 1

    # Real frame extractor: live frame175 active timer ring is NOT UNO;
    # live frame489 has the real yellow UNO text on the left.
    assert read_uno_alert(_rgb(LIVE / "frame_000175_rec.png"), "left")[0] is False
    assert read_uno_alert(_rgb(LIVE / "frame_000489_rec.png"), "left")[0] is True
    g38 = np.asarray(__import__("PIL.Image", fromlist=["Image"]).open(
        ROOT / "data/screenshots/game/uno_duo_g38.png").convert("RGB"))
    assert read_uno_alert(g38, "left")[0] is True
    g09 = _rgb(ROOT / "data/screenshots/game/uno_duo_g09.png")
    assert read_uno_alert(g09, "left")[0] is False
    assert read_uno_alert(g09, "right")[0] is False


# ---------------------------------------------------------------------------
# P2-7 half-occluded 蓝Reverse popup recognition
# ---------------------------------------------------------------------------
def test_p2_7_frame455_occluded_blue_reverse_and_existing_draw_frames():
    from tools.shadow_mode_waydroid import build_predictor
    from vision_gate.gate import load_rgb

    p = build_predictor("yolo", enable_table_context=True)
    try:
        p.reset_stream_state()
        r455 = p.predict_rgb(load_rgb(LIVE / "frame_000455_rec.png"), timings=True)
        assert r455["scene"] == "draw_result"
        assert r455["drawn_card"] == "蓝Reverse"
        info = r455.get("drawn_card_info") or {}
        assert info.get("color") == "B" and info.get("symbol") == "reverse"
        assert info.get("mode") == "occluded_reverse_fallback"
        assert (info.get("occluded_reverse") or {}).get("detected") is True

        # Existing recognized popup results must remain unchanged.
        cases = [
            (ROOT / "runs/agent_auto_20261219_234748/frame_000538_rec.png", "黄6"),
            (ROOT / "runs/agent_auto_20261219_234748/frame_000565_rec.png", "红4"),
            (ROOT / "runs/agent_auto_20261219_200804/frame_000391_rec.png", "红8"),
            (ROOT / "runs/agent_auto_20261219_200804/frame_000454_rec.png", "红9"),
            (ROOT / "runs/agent_auto_20261219_184805/frame_000577_rec.png", "红6"),
            (LIVE / "frame_000381_rec.png", "蓝0"),
            (LIVE / "frame_000489_rec.png", "万能+4"),
        ]
        for path, expected in cases:
            p.reset_stream_state()
            r = p.predict_rgb(load_rgb(path), timings=True)
            assert r["scene"] == "draw_result"
            assert r["drawn_card"] == expected, (path.name, r.get("drawn_card"))
    finally:
        try:
            p.reset_stream_state()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# P2-9 terminal log de-duplication + decision block debounce
# ---------------------------------------------------------------------------
def test_p2_9_no_old_battlefield_auto_reason_duplicates_and_block_debounce(tmp_path):
    class FlickerPredictor:
        def __init__(self):
            self.i = 0

        def predict_rgb(self, rgb, timings=False):
            self.i += 1
            res = _action_res(
                "PC", color="R", selected="万能", x=500, y=800,
                flags={
                    "selected_color": "R",
                    "candidate_scores": [
                        {"option": "PLAY", "card": "万能", "total": 40.0,
                         "components": {"legality": 30}, "selected": True},
                    ],
                },
            )
            # Same turn/action flickers hand_count, forcing debouncer unlock
            # on frame 3 and a second pending action on frame 4 in the same
            # turn -> the [战局] block must stay debounced to one print.
            res["hand_count"] = 5 if self.i >= 3 else 4
            res["hand_cards"] = ["红1", "红2", "红3"]
            return res

    clock = FakeClock()
    ex = WaydroidExecutor(build_executor_config("dry-run"),
                          probe_fn=lambda: {"scene": "color_select"},
                          clock_fn=clock, sleep_fn=clock.sleep)
    printed: list[str] = []
    run_agent(
        predictor=FlickerPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=4,
        print_fn=printed.append, write_replay=False,
        time_fn=clock, sleep_fn=clock.sleep,
    )
    assert not any(p.startswith("[战场]") for p in printed)
    assert not any(p.startswith("[auto]") and "理由:" in p for p in printed)
    assert sum(1 for p in printed if p.startswith("[战局]")) == 1
    assert any(p.startswith("[候选评分]") for p in printed)
    exec_lines = [p for p in printed if "[执行]" in p]
    assert len(exec_lines) == 2

    # Auto mode has no old [auto] action/plan/reason duplicate line.
    class AutoPredictor:
        def __init__(self):
            self.i = 0

        def predict_rgb(self, rgb, timings=False):
            self.i += 1
            # Let auto lifecycle warmup enter IN_MATCH on N frames first.
            if self.i <= 3:
                return _action_res("N")
            return _action_res("PC", color="R", selected="万能", x=500, y=800,
                               flags={"selected_color": "R"})

    ex_auto = WaydroidExecutor(
        build_executor_config("auto"),
        tap_fn=lambda x, y: None,
        probe_fn=lambda: {"scene": "color_select"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    printed_auto: list[str] = []
    run_agent(
        predictor=AutoPredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex_auto, mode="auto", out_dir=tmp_path / "auto",
        max_frames=8, print_fn=printed_auto.append, write_replay=False,
        time_fn=clock, sleep_fn=clock.sleep,
    )
    assert not any(p.startswith("[战场]") for p in printed_auto)
    assert not any(p.startswith("[auto]") and "理由:" in p for p in printed_auto)
    assert not any(p.startswith("[auto]") and "执行 PC" in p for p in printed_auto)
    assert any("[执行]" in p for p in printed_auto)
