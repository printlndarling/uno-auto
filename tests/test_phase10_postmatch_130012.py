"""Phase 10 targeted tests for live run agent_auto_20261220_130012.

Covers:
  * P0 multi-stage settlement state machine: outcome (WIN/LOSS) strictly
    decoupled from bottom ready-button clickability; LOSS 4-stage replay never
    clicks on 4-person cards / 点击跳过... loading pages, clicks only after
    3 ready frames, retries with cooldown when still on leaderboard (max 3),
    and enters WAITING_IN_LOBBY only after a legal 2v2 lobby frame;
  * P0 m003 WIN replay: splash / 恭喜! loading / 恭喜! ready stages reliably
    judge WIN and max_games=3 triggers clean automatic exit (0 extra clicks);
  * P1 endgame boundary guard: 余:--:-- + 0-card seat suppresses D and fake
    top/side UNO_ALERT;
  * P2 DRAW_PLAY avoid_feed: same-colour mild -5 vs cross-colour dangerous
    switch full -25, safe active colour no penalty.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
from PIL import Image

from runtime.match_lifecycle import (
    IN_MATCH,
    LEAVING_LEADERBOARD,
    MATCHMAKING,
    MATCH_ENDED,
    POST_MATCH_RESULT,
    WAITING_IN_LOBBY,
    MatchLifecycle,
)
from runtime.match_tracker import MatchTracker
from runtime.ui_detectors import validate_lobby_room, validate_result_leaderboard
from runtime.waydroid_executor import WaydroidExecutor
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from tools.shadow_mode_waydroid import build_predictor
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import load_rgb

ROOT = Path(__file__).resolve().parent.parent
RUN_130012 = ROOT / "runs/agent_auto_20261220_130012"
RUN_100707 = ROOT / "runs/agent_auto_20261220_100707"
FRAMES = ROOT / "runs/phase10_postmatch_130012/frames"
UI = ROOT / "data/screenshots/ui"
GAME = ROOT / "data/screenshots/game"

LOSS_CARDS = FRAMES / "loss_m001_f129_cards.png"
LOSS_LOADING = FRAMES / "loss_m001_f132_loading.png"
LOSS_READY = FRAMES / "loss_m001_f135_ready.png"
LOSS2_READY = FRAMES / "loss_m002_f239_ready.png"
WIN_SPLASH = FRAMES / "win_m003_f452_splash.png"
WIN_LOADING = FRAMES / "win_m003_f456_loading.png"
WIN_READY = FRAMES / "win_m003_f462_ready.png"
LOBBY_IMG = UI / "uno_duo_u02_lobby_classic_duo.png"
GAME_IMG = GAME / "uno_duo_g09.png"
WIN_READY_IMG = UI / "uno_duo_u09_result_duo_stable.png"


def _rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


# ---------------------------------------------------------------------------
# P0-a detector: outcome and ready-button decoupling on real live frames
# ---------------------------------------------------------------------------
def test_phase10_detector_decouples_loss_win_stages_from_ready_button():
    d_cards = validate_result_leaderboard(_rgb(LOSS_CARDS))
    assert d_cards["outcome"] == "LOSS" and d_cards["is_result_page"] is True
    assert d_cards["is_leaderboard"] is True and d_cards["is_loss_cards"] is True
    assert d_cards["continue_button_ready"] is False
    assert d_cards["leaderboard_phase"] == "cards"

    d_loading = validate_result_leaderboard(_rgb(LOSS_LOADING))
    assert d_loading["outcome"] == "LOSS" and d_loading["is_result_page"] is True
    assert d_loading["is_leaderboard"] is True
    assert d_loading["continue_button_ready"] is False
    assert d_loading["is_leaderboard_loading"] is True
    assert d_loading["leaderboard_phase"] == "loading"

    d_ready = validate_result_leaderboard(_rgb(LOSS_READY))
    assert d_ready["outcome"] == "LOSS"
    assert d_ready["continue_button_ready"] is True
    assert d_ready["leaderboard_phase"] == "ready"

    d_splash = validate_result_leaderboard(_rgb(WIN_SPLASH))
    assert d_splash["outcome"] == "WIN" and d_splash["is_victory_splash"] is True
    assert d_splash["is_leaderboard"] is False
    assert d_splash["continue_button_ready"] is False
    assert d_splash["leaderboard_phase"] == "splash"

    d_wloading = validate_result_leaderboard(_rgb(WIN_LOADING))
    assert d_wloading["outcome"] == "WIN" and d_wloading["is_result_page"] is True
    assert d_wloading["is_leaderboard"] is True
    assert d_wloading["continue_button_ready"] is False
    assert d_wloading["is_leaderboard_loading"] is True
    assert d_wloading["leaderboard_phase"] == "loading"

    d_wready = validate_result_leaderboard(_rgb(WIN_READY))
    assert d_wready["outcome"] == "WIN"
    assert d_wready["is_leaderboard"] is True
    assert d_wready["continue_button_ready"] is True
    assert d_wready["leaderboard_phase"] == "ready"

    # Historical stable invariants: m001/m002 LOSS, u09 WIN, legacy splash WIN,
    # unseen DRAW/lobby remains UNKNOWN, and frozen m002 card page never ready.
    d_m1 = validate_result_leaderboard(_rgb(
        RUN_130012 / "matches/match_001/frame_result.png"))
    d_m2 = validate_result_leaderboard(_rgb(
        RUN_130012 / "matches/match_002/frame_result.png"))
    assert d_m1["outcome"] == "LOSS" and not d_m1["continue_button_ready"]
    assert d_m2["outcome"] == "LOSS" and not d_m2["continue_button_ready"]
    d_u09 = validate_result_leaderboard(_rgb(WIN_READY_IMG))
    assert d_u09["outcome"] == "WIN" and d_u09["continue_button_ready"] is True
    d_old_splash = validate_result_leaderboard(_rgb(RUN_100707 / "frame_result.png"))
    assert d_old_splash["outcome"] == "WIN"
    assert d_old_splash["is_victory_splash"] is True
    assert not d_old_splash["continue_button_ready"]
    d_lobby = validate_result_leaderboard(_rgb(LOBBY_IMG))
    assert d_lobby["outcome"] == "UNKNOWN" and not d_lobby["is_result_page"]
    assert not d_lobby["continue_button_ready"]


# ---------------------------------------------------------------------------
# P0-b LOSS 4-stage replay: no early clicks, ready click, retry, lobby confirm
# ---------------------------------------------------------------------------
def _loss_frame(det: dict, fi: int, now: float, scene: str = "animation") -> dict:
    return {
        "frame_idx": fi,
        "now": now,
        "ts": f"2026-12-20T13:02:{fi % 60:02d}",
        "scene": scene,
        "hand_count": 0,
        "top_card_label": "unknown",
        "leaderboard": det,
        "outcome": det.get("outcome"),
    }


def test_phase10_loss_four_stage_replay_no_early_click_retry_and_room_confirm():
    det_cards = validate_result_leaderboard(_rgb(LOSS_CARDS))
    det_loading = validate_result_leaderboard(_rgb(LOSS_LOADING))
    det_ready = validate_result_leaderboard(_rgb(LOSS_READY))
    det_lobby = validate_lobby_room(_rgb(LOBBY_IMG))
    assert det_lobby["is_lobby_room"] is True

    lc = MatchLifecycle(
        auto_start=True, auto_continue=True, auto_queue=True, max_games=5,
        leaderboard_confirm_frames=3, continue_retry_interval_s=1.8,
        continue_max_clicks=3, continue_leave_timeout_s=12.0,
    )
    # Enter match legitimately: lobby 3 frames -> lobby_start -> match 3 -> IN_MATCH.
    now = 100.0
    fi = 0
    for _ in range(3):
        fi += 1
        out = lc.update({
            "frame_idx": fi, "now": now, "ts": "2026-12-20T13:02:00",
            "scene": "lobby", "hand_count": 0, "top_card_label": "unknown",
            "lobby_room": {"is_lobby_room": True},
        })
    assert out["action"] == "click_lobby_start" and lc.state == MATCHMAKING
    for _ in range(3):
        fi += 1
        lc.update({
            "frame_idx": fi, "now": now, "ts": "2026-12-20T13:02:01",
            "scene": "normal", "hand_count": 5, "top_card_label": "绿1",
        })
    assert lc.state == IN_MATCH

    # 10 table score/round_end frames -> POST_MATCH_RESULT (score stage not LOSS yet).
    for _ in range(10):
        fi += 1
        out = lc.update({
            "frame_idx": fi, "now": now, "ts": "2026-12-20T13:02:02",
            "scene": "round_end", "hand_count": 0, "top_card_label": "unknown",
            "leaderboard": {"outcome": "UNKNOWN", "is_result_page": False},
        })
    assert out["action"] == "post_match_result" and lc.state == POST_MATCH_RESULT

    # Stage 1: 4-person cards page -> LOSS recorded, never clickable.
    for _ in range(5):
        fi += 1
        out = lc.update(_loss_frame(det_cards, fi, now, scene="settlement"))
        assert out["action"] not in ("click_leaderboard_continue",)
        assert lc.leaderboard_streak == 0
    assert lc.state == POST_MATCH_RESULT and lc.last_outcome == "LOSS"

    # Stage 2: 点击跳过... loading page (no buttons) -> never clickable.
    for _ in range(5):
        fi += 1
        out = lc.update(_loss_frame(det_loading, fi, now, scene="settlement"))
        assert out["action"] not in ("click_leaderboard_continue",)
        assert lc.leaderboard_streak == 0
    assert lc.state == POST_MATCH_RESULT and lc.last_outcome == "LOSS"

    # Stage 3: ready page -> need 3 consecutive ready frames before clicking.
    fi += 1
    out1 = lc.update(_loss_frame(det_ready, fi, now, scene="settlement"))
    assert out1["action"] == "continue" and lc.leaderboard_streak == 1
    assert lc.state == POST_MATCH_RESULT
    fi += 1
    out2 = lc.update(_loss_frame(det_ready, fi, now, scene="settlement"))
    assert out2["action"] == "continue" and lc.leaderboard_streak == 2
    assert lc.state == POST_MATCH_RESULT
    fi += 1
    click_now = 200.0
    out3 = lc.update(_loss_frame(det_ready, fi, click_now, scene="settlement"))
    assert out3["action"] == "click_leaderboard_continue"
    assert out3["continue_retry"] is False
    assert out3["continue_click_count"] == 1
    assert out3["outcome"] == "LOSS"
    assert lc.state == LEAVING_LEADERBOARD
    assert lc.results[-1] == {"match_index": 1, "outcome": "LOSS"}

    # Still on ready leaderboard after tap: cooldown blocks early retry at +1.0s.
    fi += 1
    out = lc.update(_loss_frame(det_ready, fi, click_now + 1.0, scene="settlement"))
    assert out["action"] == "continue" and lc.state == LEAVING_LEADERBOARD
    assert lc.continue_click_count == 1

    # At +1.9s still ready -> cooldown-protected retry #2.
    fi += 1
    out = lc.update(_loss_frame(det_ready, fi, click_now + 1.9, scene="settlement"))
    assert out["action"] == "click_leaderboard_continue"
    assert out["continue_retry"] is True and out["continue_click_count"] == 2
    assert lc.state == LEAVING_LEADERBOARD

    # At +3.8s still ready -> retry #3 (max total 3 clicks).
    fi += 1
    out = lc.update(_loss_frame(det_ready, fi, click_now + 3.8, scene="settlement"))
    assert out["action"] == "click_leaderboard_continue"
    assert out["continue_retry"] is True and out["continue_click_count"] == 3

    # At +5.7s still ready -> max-click cap prevents a 4th click.
    fi += 1
    out = lc.update(_loss_frame(det_ready, fi, click_now + 5.7, scene="settlement"))
    assert out["action"] != "click_leaderboard_continue"
    assert lc.continue_click_count == 3 and lc.state == LEAVING_LEADERBOARD

    # Lobby actually appears: only now enters WAITING_IN_LOBBY; 3 legal lobby
    # frames then trigger lobby_start_btn (carried first confirm frame).
    fi += 1
    lobby_frame = {
        "frame_idx": fi, "now": click_now + 6.0, "ts": "2026-12-20T13:02:30",
        "scene": "lobby", "hand_count": 0, "top_card_label": "unknown",
        "lobby_room": det_lobby,
    }
    out = lc.update(lobby_frame)
    assert out["lobby_confirmed"] is True
    assert lc.state == WAITING_IN_LOBBY and lc.lobby_streak == 1
    fi += 1
    lobby_frame.update({"frame_idx": fi, "now": click_now + 6.4})
    out = lc.update(lobby_frame)
    assert out["action"] == "continue" and lc.lobby_streak == 2
    fi += 1
    lobby_frame.update({"frame_idx": fi, "now": click_now + 6.8})
    out = lc.update(lobby_frame)
    assert out["action"] == "click_lobby_start"
    assert lc.state == MATCHMAKING and lc.games_started == 2


# ---------------------------------------------------------------------------
# P0-c WIN 3-stage m003 replay + max_games=3 full runner automatic exit
# ---------------------------------------------------------------------------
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


def _res_lobby() -> dict:
    return {
        "scene": "lobby", "action_kind": "N", "action_line": "N",
        "hand_count": 0, "hand_cards": [], "top_card_label": "unknown",
        "effective_color": None,
        "gate": {"scene": "lobby", "gate_operable": False, "flags": {}},
        "decision": {"kind": "N", "reason": "lobby_wait", "flags": {}},
        "table_context": {}, "tracker_events": [],
    }


def _res_match() -> dict:
    return {
        "scene": "normal", "action_kind": "N", "action_line": "N",
        "hand_count": 5, "hand_cards": ["红3", "黄2", "绿5", "蓝7", "红9"],
        "top_card_label": "绿2", "effective_color": "G",
        "gate": {"scene": "normal", "gate_operable": False, "flags": {}},
        "decision": {"kind": "N", "reason": "wait", "flags": {}},
        "table_context": {}, "tracker_events": [],
    }


def _res_end() -> dict:
    return {
        "scene": "round_end", "action_kind": "N", "action_line": "N",
        "hand_count": 0, "hand_cards": [], "top_card_label": "unknown",
        "effective_color": None,
        "gate": {"scene": "round_end", "gate_operable": False, "flags": {}},
        "decision": {"kind": "N", "reason": "round_end", "flags": {}},
        "table_context": {}, "tracker_events": [],
    }


def _res_leaderboard() -> dict:
    r = _res_end()
    r["scene"] = "settlement"
    return r


def test_phase10_win_m003_replay_reaches_max_games3_and_auto_exits(tmp_path):
    # Verify three-stage WIN judgments on the real m003 frames first.
    splash = validate_result_leaderboard(_rgb(WIN_SPLASH))
    loading = validate_result_leaderboard(_rgb(WIN_LOADING))
    ready = validate_result_leaderboard(_rgb(WIN_READY))
    assert splash["outcome"] == "WIN" and splash["is_victory_splash"] is True
    assert loading["outcome"] == "WIN" and loading["is_leaderboard_loading"] is True
    assert loading["continue_button_ready"] is False
    assert ready["outcome"] == "WIN" and ready["continue_button_ready"] is True

    # Full runner replay with max_games=3: two LOSS matches then m003 WIN.
    lobby_rgb = _rgb(LOBBY_IMG)
    game_rgb = _rgb(GAME_IMG)
    loss1_rgb = _rgb(LOSS_READY)
    loss2_rgb = _rgb(LOSS2_READY)
    m3_score_rgb = _rgb(FRAMES / "win_m003_f446_score.png")
    m3_loading_rgb = _rgb(WIN_LOADING)

    imgs = (
        [lobby_rgb] * 3 + [game_rgb] * 3
        + [loss1_rgb] * 10 + [loss1_rgb] * 3
        + [lobby_rgb] * 3 + [game_rgb] * 3
        + [loss2_rgb] * 10 + [loss2_rgb] * 3
        + [lobby_rgb] * 3 + [game_rgb] * 3
        + [m3_score_rgb] * 9 + [m3_loading_rgb]
    )
    res_sequence = (
        [_res_lobby()] * 3 + [_res_match()] * 3
        + [_res_end()] * 10 + [_res_leaderboard()] * 3
        + [_res_lobby()] * 3 + [_res_match()] * 3
        + [_res_end()] * 10 + [_res_leaderboard()] * 3
        + [_res_lobby()] * 3 + [_res_match()] * 3
        + [_res_end()] * 10
    )
    assert len(imgs) == len(res_sequence)
    holder = {"i": 0}

    def cap() -> np.ndarray:
        return imgs[min(holder["i"], len(imgs) - 1)]

    class _Seq(SeqPredictor):
        def predict_rgb(self, rgb, timings=True):
            idx = min(holder["i"], len(self.seq) - 1)
            holder["i"] += 1
            return copy.deepcopy(self.seq[idx])

    clock = FakeClock()
    taps: list[dict] = []
    cfg = build_executor_config("dry-run")
    ex = WaydroidExecutor(
        cfg,
        tap_fn=lambda x, y: taps.append({"x": x, "y": y}),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock,
        sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    hist = tmp_path / "history.jsonl"
    out_dir = tmp_path / "m003_run"
    summary = run_agent(
        predictor=_Seq(res_sequence),
        capture_fn=cap,
        executor=ex,
        mode="auto",
        out_dir=out_dir,
        max_frames=len(imgs) + 5,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=False,
        auto_queue=True,
        max_games=3,
        history_path=hist,
        matchmaking_timeout_s=100.0,
    )
    # 3 lobby starts + 2 leaderboard continues; third match auto exits on WIN.
    assert summary["ui_clicks"] == 5
    assert summary["max_games_reached"] is True
    assert summary["round_end_auto_exit"] is True
    assert summary["lifecycle_state"] == MATCH_ENDED
    assert summary["lifecycle"]["games_started"] == 3
    assert summary["lifecycle"]["games_completed"] == 3
    rs = summary["results_summary"]
    assert rs["games"] == 3 and rs["wins"] == 1 and rs["losses"] == 2
    assert [m["outcome"] for m in summary["matches"]] == ["LOSS", "LOSS", "WIN"]
    assert any("达到最大局数" in p and "outcome=WIN" in p for p in printed)
    m3 = out_dir / "matches" / "match_003"
    rec3 = json.loads((m3 / "match_record.json").read_text(encoding="utf-8"))
    assert rec3["outcome"] == "WIN"
    assert rec3["settlement"]["outcome"] == "WIN"
    evs3 = [
        json.loads(line)
        for line in (m3 / "match_events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    types = [e.get("type") for e in evs3]
    assert "OUTCOME_DETECTED" in types and "MATCH_ENDED" in types
    od = [e for e in evs3 if e.get("type") == "OUTCOME_DETECTED"]
    assert od and od[-1]["outcome"] == "WIN"


# ---------------------------------------------------------------------------
# P1 endgame boundary guard: --:-- + 0 cards suppresses D and UNO_ALERT
# ---------------------------------------------------------------------------
def test_phase10_endgame_timeup_boundary_suppresses_d_and_uno_alert():
    # Real G3 f1091 time-up frame through the runtime predictor.
    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r = pred.predict_rgb(load_rgb(RUN_130012 / "frame_001091_rec.png"), timings=True)
    tc = r.get("table_context") or {}
    assert tc.get("endgame_timeup_guard") is True
    assert tc.get("countdown_s") is None
    assert tc.get("right_opponent_count") == 0
    assert r.get("action_kind") == "N"
    dec = r.get("decision") or {}
    assert dec.get("kind") == "N"
    assert dec.get("reason") == "endgame_timeup_guard"
    assert dec.get("line") == "N"
    assert (dec.get("flags") or {}).get("endgame_timeup_guard") is True
    assert not [
        e for e in (r.get("tracker_events") or [])
        if e.get("type") == "UNO_ALERT"
    ]

    # Tracker-level guard: countdown disappears + zero seat + guard flag (and
    # the fallback without explicit flag) never emit fake UNO_ALERT even if a
    # stale side alert flag is present or top count drops to 0.
    warm = {
        "lifecycle_state": IN_MATCH, "scene": "normal",
        "active_seat": "self", "top_card_label": "绿1",
        "effective_color": "G", "hand_count": 1,
        "right_opponent_count": 1, "left_opponent_count": 1,
        "teammate_count": 1, "countdown_s": 100, "frame_idx": 1,
    }
    end_obs = {
        "lifecycle_state": IN_MATCH, "scene": "animation",
        "active_seat": "self", "top_card_label": "绿1",
        "effective_color": "G", "hand_count": 0,
        "right_opponent_count": 0, "left_opponent_count": 1,
        "teammate_count": 0, "countdown_s": None,
        "left_uno_alert": True, "right_uno_alert": True,
        "endgame_timeup_guard": True,
    }
    tr = MatchTracker()
    tr.update(warm)
    events = []
    for fi in range(2, 6):
        snap = tr.update({**end_obs, "frame_idx": fi})
        events.extend(snap.get("events") or [])
    assert not [e for e in events if e.get("type") == "UNO_ALERT"]

    # Defense in depth: even without the explicit flag, countdown_s=None + a
    # zero-card seat suppresses the top/side alert heuristic.
    tr2 = MatchTracker()
    tr2.update(warm)
    obs2 = dict(end_obs)
    obs2.pop("endgame_timeup_guard")
    events2 = []
    for fi in range(2, 6):
        snap = tr2.update({**obs2, "frame_idx": fi})
        events2.extend(snap.get("events") or [])
    assert not [e for e in events2 if e.get("type") == "UNO_ALERT"]


# ---------------------------------------------------------------------------
# P2 DRAW_PLAY avoid_feed: same-colour mild vs cross-colour dangerous switch
# ---------------------------------------------------------------------------
def _hc(raw: str, x: int = 100) -> dict:
    return {"card": raw, "box": (x, 750, 80, 200), "is_floated": False}


def _draw_state(*, drawn: str, top: str, active: str, prev: str,
                lacks: dict | None = None) -> GameState:
    return GameState(
        ui_state="draw_result", top_card=top, active_color=active,
        turn_owner="self", table_context_present=True, active_seat="self",
        next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"right": 2, "left": 3},
        teammate_cards=["红1", "红8", "绿1"], teammate_colors=["R", "R", "G"],
        opponent_lacks_color=lacks or {},
        countdown_s=102, prev_played_card=prev,
        hand_cards=[_hc("红3", 574), _hc("黄5", 737), _hc("黄禁止", 819)],
        drawn_card=drawn,
    )


def test_phase10_draw_play_avoid_feed_same_colour_mild_cross_colour_full():
    # Same colour already active + KEEP cannot change it -> mild -5 only.
    d_same = decide(_draw_state(drawn="蓝0", top="蓝1", active="B", prev="蓝2"))
    assert d_same.kind == "DRAW_PLAY"
    rows = d_same.flags.get("draw_result_candidate_scores") or d_same.flags.get("candidate_scores")
    play = next(r for r in rows if r["option"] == "PLAY")
    assert play["components"]["avoid_feed"] == -5
    assert play["selected"] is True

    # Cross-colour switch to a dangerous (not lacked by next) colour -> full -25.
    # Same-number cross-colour is legal (UNO same-value rule): switching from
    # active G to dangerous Y (next only lacks B) incurs the full -25.
    d_cross = decide(_draw_state(
        drawn="黄7", top="绿7", active="G", prev="黄2",
        lacks={"right": ["B"]},
    ))
    rows2 = d_cross.flags.get("draw_result_candidate_scores") or d_cross.flags.get("candidate_scores")
    play2 = next(r for r in rows2 if r["option"] == "PLAY")
    assert play2["components"]["avoid_feed"] == -25
    assert play2["components"]["block_next"] == 60

    # Same active colour that next actually lacks (safe) -> no avoid_feed.
    d_safe = decide(_draw_state(
        drawn="蓝0", top="蓝1", active="B", prev="蓝2",
        lacks={"right": ["B"]},
    ))
    rows3 = d_safe.flags.get("draw_result_candidate_scores") or d_safe.flags.get("candidate_scores")
    play3 = next(r for r in rows3 if r["option"] == "PLAY")
    assert play3["components"]["avoid_feed"] == 0
