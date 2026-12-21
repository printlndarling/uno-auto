"""Phase 11 minimal polish tests for live run agent_auto_20261220_135006.

Covers:
  * 4-person LOSS settlement card page: detector skip-text visibility, bounded
    lifecycle skip action (>=2 consecutive card frames, 2.5s cooldown, max 3,
    never counted in continue_clicks / never enters LEAVING_LEADERBOARD), and
    full runner replay proving skip tap does not finalize prematurely;
  * f453 opponent +4 challenge/fail animation: visual detector + runtime guard
    suppresses false D (returns N, reason plus4_challenge_guard);
  * f475 时间到 banner with no 0-card seat: visual banner detector + runtime
    endgame_timeup_guard suppresses D / play taps and UNO alerts;
  * 30s < countdown <= 45s ordinary-play dump smoothing: save_power_card
    penalty weakens, high_value_dump rises gradually, while >45s / <=30s and
    emergency-block / teammate-setup paths stay unchanged.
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
    POST_MATCH_RESULT,
    WAITING_IN_LOBBY,
    MatchLifecycle,
)
from runtime.match_tracker import MatchTracker
from runtime.ui_detectors import (
    detect_plus4_challenge_animation,
    detect_timeup_banner,
    validate_lobby_room,
    validate_result_leaderboard,
)
from runtime.waydroid_executor import WaydroidExecutor
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from tools.shadow_mode_waydroid import build_predictor
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import load_rgb

ROOT = Path(__file__).resolve().parent.parent
RUN_135006 = ROOT / "runs/agent_auto_20261220_135006"
RUN_130012 = ROOT / "runs/agent_auto_20261220_130012"
FRAMES10 = ROOT / "runs/phase10_postmatch_130012/frames"
UI = ROOT / "data/screenshots/ui"
GAME = ROOT / "data/screenshots/game"

CARD1 = RUN_135006 / "matches/match_001/frame_result.png"
CARD2 = RUN_135006 / "matches/match_002/frame_result.png"
CARD3 = RUN_135006 / "matches/match_003/frame_result.png"
CARD_P10 = FRAMES10 / "loss_m001_f129_cards.png"
LOADING_P10 = FRAMES10 / "loss_m001_f132_loading.png"
READY_P10 = FRAMES10 / "loss_m001_f135_ready.png"
LOBBY_IMG = UI / "uno_duo_u02_lobby_classic_duo.png"
GAME_IMG = GAME / "uno_duo_g09.png"
F453 = RUN_135006 / "frame_000453_rec.png"
F475 = RUN_135006 / "frame_000475_rec.png"
F1091 = RUN_130012 / "frame_001091_rec.png"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.now += float(dt)


# ---------------------------------------------------------------------------
# 1) 4-person settlement card page safe skip
# ---------------------------------------------------------------------------
def test_phase11_settlement_card_skip_detector_and_lifecycle_isolation():
    # Detector: real 4-person LOSS card pages expose visible 点击跳过; loading
    # and ready pages are never treated as card pages / skip targets.
    for p in (CARD1, CARD2, CARD3, CARD_P10):
        d = validate_result_leaderboard(load_rgb(p))
        assert d["outcome"] == "LOSS"
        assert d["leaderboard_phase"] == "cards"
        assert d["is_loss_cards"] is True
        assert d["is_settlement_card_page"] is True
        assert d["settlement_skip_visible"] is True
        assert d["settlement_skip_score"] >= 0.75
        assert d["continue_button_ready"] is False

    d_load = validate_result_leaderboard(load_rgb(LOADING_P10))
    assert d_load["outcome"] == "LOSS" and d_load["leaderboard_phase"] == "loading"
    assert d_load["is_settlement_card_page"] is False
    assert d_load["settlement_skip_visible"] is False
    assert d_load["continue_button_ready"] is False

    d_ready = validate_result_leaderboard(load_rgb(READY_P10))
    assert d_ready["outcome"] == "LOSS" and d_ready["leaderboard_phase"] == "ready"
    assert d_ready["continue_button_ready"] is True
    assert d_ready["is_settlement_card_page"] is False
    assert d_ready["settlement_skip_visible"] is False

    # Lobby/unknown pages never show skip.
    assert validate_result_leaderboard(load_rgb(LOBBY_IMG))["settlement_skip_visible"] is False
    assert validate_result_leaderboard(load_rgb(GAME_IMG))["is_settlement_card_page"] is False

    # Independent config/executor button whitelisting and coordinate calibration.
    cfg = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
    btn = cfg["buttons"]["settlement_skip_btn"]
    assert btn["verified"] is True and btn["x_norm"] == 500 and btn["y_norm"] == 914
    ex = WaydroidExecutor(
        build_executor_config("dry-run"),
        tap_fn=lambda x, y: None,
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=FakeClock(),
        sleep_fn=lambda dt: None,
    )
    assert ex.button_is_verified("settlement_skip_btn") is True
    plan = ex.tap_ui_button("settlement_skip_btn", frame_idx=1, reason="test")
    assert plan.status == "dry_run"
    step = plan.planned_steps[0]
    assert 776 <= step["x_px"] <= 931 and 859 <= step["y_px"] <= 895

    # Lifecycle: enter match -> POST_MATCH_RESULT, then card frames.
    det_cards = validate_result_leaderboard(load_rgb(CARD2))
    det_ready = validate_result_leaderboard(load_rgb(READY_P10))
    lc = MatchLifecycle(
        auto_start=True, auto_continue=True, auto_queue=True, max_games=5,
        leaderboard_confirm_frames=3, continue_retry_interval_s=1.8,
        continue_max_clicks=3, continue_leave_timeout_s=12.0,
        settlement_skip_confirm_frames=2, settlement_skip_cooldown_s=2.5,
        settlement_skip_max_clicks=3,
    )
    now = 100.0
    fi = 0
    for _ in range(3):
        fi += 1
        out = lc.update({
            "frame_idx": fi, "now": now, "ts": "2026-12-20T13:50:00",
            "scene": "lobby", "hand_count": 0, "top_card_label": "unknown",
            "lobby_room": {"is_lobby_room": True},
        })
    assert out["action"] == "click_lobby_start" and lc.state == MATCHMAKING
    for _ in range(3):
        fi += 1
        lc.update({
            "frame_idx": fi, "now": now, "ts": "2026-12-20T13:50:01",
            "scene": "normal", "hand_count": 5, "top_card_label": "绿1",
        })
    assert lc.state == IN_MATCH
    for _ in range(10):
        fi += 1
        out = lc.update({
            "frame_idx": fi, "now": now, "ts": "2026-12-20T13:50:02",
            "scene": "round_end", "hand_count": 0, "top_card_label": "unknown",
            "leaderboard": {"outcome": "UNKNOWN", "is_result_page": False},
        })
    assert out["action"] == "post_match_result" and lc.state == POST_MATCH_RESULT
    assert lc.continue_click_count == 0 and lc.results == []

    def card_frame(now_v: float) -> dict:
        nonlocal fi
        fi += 1
        return {
            "frame_idx": fi, "now": now_v, "ts": "2026-12-20T13:50:10",
            "scene": "settlement", "hand_count": 0, "top_card_label": "unknown",
            "leaderboard": det_cards, "outcome": det_cards.get("outcome"),
        }

    # First card frame: only streak 1 -> no skip yet.
    out = lc.update(card_frame(100.0))
    assert out["action"] == "continue"
    assert lc.settlement_cards_streak == 1 and lc.settlement_skip_click_count == 0
    assert lc.continue_click_count == 0 and lc.results == []

    # Second consecutive card frame: bounded skip action, state unchanged.
    out = lc.update(card_frame(100.5))
    assert out["action"] == "click_settlement_skip"
    assert out["click_button"] == "settlement_skip_btn"
    assert out["state"] == POST_MATCH_RESULT
    assert lc.state == POST_MATCH_RESULT
    assert lc.settlement_skip_click_count == 1
    assert lc.continue_click_count == 0 and lc.results == []

    # Cooldown blocks a second click at +1.0s.
    out = lc.update(card_frame(101.5))
    assert out["action"] != "click_settlement_skip"
    assert lc.settlement_skip_click_count == 1
    assert lc.state == POST_MATCH_RESULT

    # +2.5s cooldown allows bounded retries #2 and #3, then max cap.
    out = lc.update(card_frame(103.1))
    assert out["action"] == "click_settlement_skip"
    assert lc.settlement_skip_click_count == 2
    out = lc.update(card_frame(105.7))
    assert out["action"] == "click_settlement_skip"
    assert lc.settlement_skip_click_count == 3
    out = lc.update(card_frame(108.4))
    assert out["action"] != "click_settlement_skip"
    assert lc.settlement_skip_click_count == 3
    assert lc.continue_click_count == 0 and lc.results == []

    # Ready page: existing 3-frame confirm -> one continue click and leave state.
    for k in range(3):
        fi += 1
        out = lc.update({
            "frame_idx": fi, "now": 112.0 + k * 0.6,
            "ts": "2026-12-20T13:50:20", "scene": "settlement",
            "hand_count": 0, "top_card_label": "unknown",
            "leaderboard": det_ready, "outcome": det_ready.get("outcome"),
        })
    assert out["action"] == "click_leaderboard_continue"
    assert lc.state == LEAVING_LEADERBOARD
    assert lc.continue_click_count == 1
    assert lc.results == [{"match_index": 1, "outcome": "LOSS"}]
    assert lc.summary()["settlement_skip_click_count"] == 3


# ---------------------------------------------------------------------------
# 1b) Runner integration: skip tap is independent and does not finalize early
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


def test_phase11_runner_settlement_skip_no_premature_finalize(tmp_path):
    lobby_rgb = load_rgb(LOBBY_IMG)
    game_rgb = load_rgb(GAME_IMG)
    card_rgb = load_rgb(CARD2)
    ready_rgb = load_rgb(READY_P10)

    imgs = (
        [lobby_rgb] * 3 + [game_rgb] * 3
        + [game_rgb] * 10
        + [card_rgb] * 2 + [ready_rgb] * 3
    )
    res_seq = (
        [_res_lobby()] * 3 + [_res_match()] * 3
        + [_res_end()] * 10
        + [_res_end()] * 2 + [_res_end()] * 3
    )
    assert len(imgs) == len(res_seq)

    holder = {"i": 0}

    class _Seq(SeqPredictor):
        def predict_rgb(self, rgb, timings=True):
            idx = min(holder["i"], len(self.seq) - 1)
            holder["i"] += 1
            return copy.deepcopy(self.seq[idx])

    def cap() -> np.ndarray:
        return imgs[min(holder["i"], len(imgs) - 1)]

    clock = FakeClock()
    taps: list[dict] = []
    ex = WaydroidExecutor(
        build_executor_config("dry-run"),
        tap_fn=lambda x, y: taps.append({"x": x, "y": y}),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock,
        sleep_fn=clock.sleep,
    )
    printed: list[str] = []
    hist = tmp_path / "history.jsonl"
    out_dir = tmp_path / "skip_run"
    summary = run_agent(
        predictor=_Seq(res_seq),
        capture_fn=cap,
        executor=ex,
        mode="auto",
        out_dir=out_dir,
        max_frames=len(imgs) + 2,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=False,
        auto_queue=True,
        max_games=5,
        history_path=hist,
        matchmaking_timeout_s=100.0,
    )
    assert summary["settlement_skip_clicks"] == 1
    assert summary["lifecycle"]["settlement_skip_click_count"] == 1
    assert summary["lifecycle"]["continue_click_count"] == 1
    assert summary["ui_clicks"] == 3  # lobby start + 1 skip + 1 leaderboard continue
    assert summary["results_summary"]["games"] == 1
    assert summary["results_summary"]["losses"] == 1
    m1 = out_dir / "matches" / "match_001"
    rec = json.loads((m1 / "match_record.json").read_text(encoding="utf-8"))
    assert rec["outcome"] == "LOSS"
    evs = [
        json.loads(line)
        for line in (m1 / "match_events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    clicks = [e for e in evs if e.get("type") == "UI_CLICK"]
    buttons = [e.get("button") for e in clicks]
    assert buttons == [
        "lobby_start_btn", "settlement_skip_btn", "leaderboard_continue_btn"
    ]
    assert [t for t in evs if t.get("type") == "MATCH_ENDED"]


# ---------------------------------------------------------------------------
# 2) f453 opponent +4 challenge/fail animation: never false D
# ---------------------------------------------------------------------------
def test_phase11_plus4_challenge_animation_guard_blocks_false_d():
    f453_rgb = load_rgb(F453)
    d = detect_plus4_challenge_animation(f453_rgb)
    assert d["is_challenge_animation"] is True
    assert d["challenge_animation_score"] >= 0.72
    for neg in (F475, CARD_P10, GAME_IMG):
        assert detect_plus4_challenge_animation(load_rgb(neg))["is_challenge_animation"] is False

    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r = pred.predict_rgb(f453_rgb, timings=True)
    tc = r.get("table_context") or {}
    assert tc.get("plus4_challenge_animation") is True
    assert tc.get("plus4_challenge_guard") is True
    assert tc.get("plus4_challenge_score", 0.0) >= 0.72
    assert tc.get("countdown_s") == 8
    assert tc.get("countdown_text") == "00:08"
    assert r.get("action_kind") == "N"
    assert r.get("action_line") == "N"
    dec = r.get("decision") or {}
    assert dec.get("kind") == "N"
    assert dec.get("reason") == "plus4_challenge_guard"
    assert dec.get("line") == "N"
    assert (dec.get("flags") or {}).get("plus4_challenge_guard") is True
    assert not [
        e for e in (r.get("tracker_events") or [])
        if e.get("type") == "UNO_ALERT"
    ]


# ---------------------------------------------------------------------------
# 3) f475 时间到 banner with NO 0-card seat: suppress D / UNO
# ---------------------------------------------------------------------------
def test_phase11_timeup_banner_without_zero_seat_suppresses_draw_and_uno():
    f475_rgb = load_rgb(F475)
    td = detect_timeup_banner(f475_rgb)
    assert td["is_timeup_banner"] is True and td["timeup_banner_score"] >= 0.60
    assert detect_timeup_banner(load_rgb(F453))["is_timeup_banner"] is False
    assert detect_timeup_banner(load_rgb(GAME_IMG))["is_timeup_banner"] is False

    # f1091 (existing zero-seat frame) also matches the banner detector.
    td_old = detect_timeup_banner(load_rgb(F1091))
    assert td_old["is_timeup_banner"] is True

    pred = build_predictor("yolo", enable_table_context=True)
    pred.reset_stream_state()
    r = pred.predict_rgb(f475_rgb, timings=True)
    tc = r.get("table_context") or {}
    assert tc.get("endgame_timeup_guard") is True
    assert tc.get("timeup_banner") is True
    assert tc.get("timeup_banner_score", 0.0) >= 0.60
    assert tc.get("countdown_s") is None
    counts = [
        tc.get("left_opponent_count"),
        tc.get("right_opponent_count"),
        tc.get("teammate_count"),
    ]
    assert not any(v is not None and int(v) == 0 for v in counts)
    assert r.get("action_kind") == "N"
    assert r.get("action_line") == "N"
    dec = r.get("decision") or {}
    assert dec.get("kind") == "N"
    assert dec.get("reason") == "endgame_timeup_guard"
    assert dec.get("line") == "N"
    flags = dec.get("flags") or {}
    assert flags.get("endgame_timeup_guard") is True
    assert flags.get("float_gate_blocked") is True
    assert not [
        e for e in (r.get("tracker_events") or [])
        if e.get("type") == "UNO_ALERT"
    ]

    # Tracker defense in depth: guard suppresses UNO_ALERT even without any
    # zero-card seat and with stale side alert flags.
    warm = {
        "lifecycle_state": IN_MATCH, "scene": "normal",
        "active_seat": "self", "top_card_label": "蓝Reverse",
        "effective_color": "B", "hand_count": 3,
        "right_opponent_count": 2, "left_opponent_count": 1,
        "teammate_count": 10, "countdown_s": 60, "frame_idx": 1,
    }
    end_obs = {
        "lifecycle_state": IN_MATCH, "scene": "normal",
        "active_seat": "self", "top_card_label": "蓝Reverse",
        "effective_color": "B", "hand_count": 3,
        "right_opponent_count": 2, "left_opponent_count": 1,
        "teammate_count": 10, "countdown_s": None,
        "left_uno_alert": True, "right_uno_alert": True,
        "endgame_timeup_guard": True,
    }
    tr = MatchTracker()
    tr.update(warm)
    events: list[dict] = []
    for fi in range(2, 6):
        snap = tr.update({**end_obs, "frame_idx": fi})
        events.extend(snap.get("events") or [])
    assert not [e for e in events if e.get("type") == "UNO_ALERT"]


# ---------------------------------------------------------------------------
# 4) 30s-45s ordinary-play dump smoothing
# ---------------------------------------------------------------------------
def _smooth_state(cd, **overrides) -> GameState:
    base = dict(
        ui_state="normal", top_card="红5", active_color="R",
        hand_cards=[
            {"card": "红禁止", "box": (800, 650, 60, 200)},
            {"card": "红1", "box": (700, 650, 60, 200)},
        ],
        teammate_cards=["红2", "红3", "红4", "红5"],
        opponent_counts=[4, 4],
        countdown_s=cd, game_mode="duo", turn_owner="self",
        hand_cards_complete=True, table_context_present=True,
        active_seat="self", next_opponent="right", prev_opponent="left",
    )
    base.update(overrides)
    return GameState(**base)


def _row(dec, card: str) -> dict:
    return next(r for r in dec.flags["candidate_scores"] if r["card"] == card)


def test_phase11_endgame_30_45_dump_smoothing_weights_and_boundaries():
    d100 = decide(_smooth_state(100))
    d45 = decide(_smooth_state(45))
    d40 = decide(_smooth_state(40))
    d31 = decide(_smooth_state(31))
    d30 = decide(_smooth_state(30))

    # >45s and boundary 45s are byte-for-byte unchanged in components.
    assert _row(d100, "红禁止")["components"] == _row(d45, "红禁止")["components"]
    assert _row(d100, "红1")["components"] == _row(d45, "红1")["components"]
    r100_skip = _row(d100, "红禁止")["components"]
    r40_skip = _row(d40, "红禁止")["components"]
    r31_skip = _row(d31, "红禁止")["components"]
    assert r100_skip["save_power_card"] == -18
    assert r100_skip["high_value_dump"] == 0
    # save_power_card penalty weakens monotonically (still negative), while
    # high_value_dump rises slightly as remaining time decreases.
    assert -18 < r40_skip["save_power_card"] < r31_skip["save_power_card"] < 0
    assert 0 < r40_skip["high_value_dump"] < r31_skip["high_value_dump"]
    # Number high_value_dump weight also rises slightly in the transition.
    assert 1 < _row(d40, "红1")["components"]["high_value_dump"] < \
        _row(d31, "红1")["components"]["high_value_dump"]
    # Selection remains stable at >45s/40s (number preferred) and shifts toward
    # dumping the costly function card near the transition end (31s).
    assert d100.selected_card == "红1" and d45.selected_card == "红1"
    assert d40.selected_card == "红1"
    assert d31.selected_card == "红禁止"

    # <=30s stop-loss branch is untouched: no smoothing fields, high cost dump.
    assert d30.reason == "stop_loss_high_card"
    assert d30.flags.get("stop_loss") is True
    r30_skip = _row(d30, "红禁止")["components"]
    assert r30_skip["stop_loss_bonus"] > 0
    assert r30_skip["save_power_card"] == 0
    assert r30_skip["high_value_dump"] == 20

    # Emergency opponent block (<=2 cards) and teammate setup (<=2 cards) are
    # excluded from smoothing at 31s.
    d_threat = decide(_smooth_state(31, opponent_counts=[2, 4]))
    r_threat = _row(d_threat, "红禁止")["components"]
    assert r_threat["save_power_card"] == -4.5  # existing -18 * 0.25
    assert r_threat["high_value_dump"] == 0
    d_team = decide(_smooth_state(31, teammate_cards=["红2", "红3"]))
    r_team = _row(d_team, "红禁止")["components"]
    assert r_team["save_power_card"] == -18
    assert r_team["high_value_dump"] == 0
