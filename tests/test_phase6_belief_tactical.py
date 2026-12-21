"""Phase 6 mandatory regression tests: belief ledger, tactical engine,
transparent logs/archives, controlled lobby/result auto-loop.

Offline only: no game launch, no real adb input tap, no external paid API.
All image fixtures are read-only reads of existing repo screenshots/runs.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from runtime.match_archive import MatchArchive, summarize_results
from runtime.match_lifecycle import (
    IN_MATCH,
    MATCH_ENDED,
    MATCHMAKING,
    POST_MATCH_RESULT,
    WAITING_FOR_MATCH,
    WAITING_IN_LOBBY,
    MatchLifecycle,
)
from runtime.match_tracker import MatchTracker
from runtime.ui_detectors import (
    detect_blocker_popup,
    validate_lobby_room,
    validate_result_leaderboard,
)
from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from uno_engine.engine import decide

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))
UI = ROOT / "data/screenshots/ui"
GAME = ROOT / "data/screenshots/game"
LOBBY_IMG = UI / "uno_duo_u02_lobby_classic_duo.png"
LEADERBOARD_IMG = UI / "uno_duo_u09_result_duo_stable.png"
POPUP_LIKE_IMG = UI / "uno_duo_u01_lobby_select.png"
NORMAL_GAME_IMG = GAME / "uno_duo_g09.png"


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


# ---------------------------------------------------------------------------
# Task 3: classic cross-colour block + explainable components
# ---------------------------------------------------------------------------
def test_classic_scene_picks_yellow2_with_component_scores():
    tc = {
        "active_seat": "self",
        "play_direction": "ccw",
        "next_opponent": "right",
        "prev_opponent": "left",
        "opponent_counts": {"right": 2, "left": 4},
        "opponent_lacks_color": {"right": ["Y"]},
        "lacks_beliefs": {
            "right": {
                "Y": {
                    "confidence": 0.80, "last_frame": 10,
                    "reason": "active_draw_color:Y", "evidence_count": 1,
                }
            }
        },
        "prev_played_card": "绿2",
        "teammate_count": 2,
        "teammate_colors": ["R"],
        "teammate_cards": ["红2"],
    }
    st = {
        "ui_state": "normal",
        "top_card": "绿2",
        "active_color": "G",
        "hand_cards": [hc("绿5"), hc("绿8"), hc("黄2")],
        "table_context_present": True,
        "table_context": tc,
        "teammate_cards": ["红2"],
        "opponent_counts": [2, 4],
        "play_direction": "ccw",
        "next_opponent": "right",
        "prev_opponent": "left",
        "opponent_counts_by_seat": {"right": 2, "left": 4},
        "opponent_lacks_color": {"right": ["Y"]},
        "prev_played_card": "绿2",
        "teammate_colors": ["R"],
    }
    d = decide(st)
    assert d.kind == "P" and d.selected_card == "黄2"
    rows = {r["label"]: r for r in d.flags["candidate_scores"]}
    assert set(rows) == {"黄2", "绿5", "绿8"}
    yellow = rows["黄2"]
    assert yellow["selected"] is True
    assert yellow["components"]["block_next"] == 60
    assert yellow["components"]["lack_color_switch"] == 55
    assert "缺色黄" in yellow["rationale"] or "缺色" in yellow["rationale"]
    # Green cards are the feed colour: explicit -25 avoid_feed component.
    for g in ("绿5", "绿8"):
        assert rows[g]["components"]["avoid_feed"] == -25
        assert rows[g]["selected"] is False
        assert rows[g]["total"] < yellow["total"]
    # Rationale must not hardcode the old wrong "避开其1张回合" wording.
    assert all("避开其1张" not in str(r.get("rationale", "")) for r in rows.values())
    assert "仅剩2张" in d.strategy_reason
    # Every floated playable card has a complete component dict.
    for r in d.flags["candidate_scores"]:
        assert isinstance(r["components"], dict)
        for k in ("block_next", "lack_color_switch", "avoid_feed",
                  "teammate_synergy", "high_value_dump", "save_power_card",
                  "deck_bias", "attack_value"):
            assert k in r["components"]
        assert abs(sum(r["components"].values()) - r["total"]) < 0.05


def test_teammate_concrete_card_synergy_beats_color_only():
    def _state(tm_cards: list[str]) -> dict:
        tc = {
            "active_seat": "self",
            "play_direction": "ccw",
            "next_opponent": "right",
            "prev_opponent": "left",
            "opponent_counts": {"right": 5, "left": 5},
            "teammate_count": 1,
            "teammate_colors": ["Y"],
        }
        if tm_cards:
            tc["teammate_cards"] = list(tm_cards)
        return {
            "ui_state": "normal",
            "top_card": "绿5",
            "active_color": "G",
            "hand_cards": [hc("绿7"), hc("黄5")],
            "table_context_present": True,
            "table_context": tc,
            "teammate_cards": list(tm_cards),
            "teammate_colors": ["Y"],
            "opponent_counts_by_seat": {"right": 5, "left": 5},
        }

    concrete = decide(_state(["黄9"]))
    color_only = decide(_state([]))
    assert concrete.kind == "UP" and concrete.selected_card == "黄5"
    assert concrete.selected_card == color_only.selected_card == "黄5"
    c_row = next(r for r in concrete.flags["candidate_scores"] if r["label"] == "黄5")
    o_row = next(r for r in color_only.flags["candidate_scores"] if r["label"] == "黄5")
    assert c_row["components"]["teammate_synergy"] == 35
    assert o_row["components"]["teammate_synergy"] == 14
    assert c_row["components"]["teammate_synergy"] > o_row["components"]["teammate_synergy"]
    assert c_row["total"] > o_row["total"]
    assert "黄9" in c_row["rationale"]


# ---------------------------------------------------------------------------
# Task 2: strict lifecycle tracker — opening anti-pollution, belief ledger,
# direction debounce
# ---------------------------------------------------------------------------
def _obs(seat="self", top="绿1", eff="G", self_c=5, right=3, left=3, topc=5,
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


def test_opening_anti_pollution_and_lack_belief_add_clear():
    tr = MatchTracker()
    fi = 0

    def feed(n: int, **kw) -> dict:
        nonlocal fi
        out = {}
        for _ in range(n):
            fi += 1
            out = tr.update(_obs(fi=fi, **kw))
        return out

    # Pre-match lobby/deal noise: strict gate must ignore it completely.
    for i in range(4):
        tr.update(_obs(lc=WAITING_FOR_MATCH, seat="right", top="蓝7", eff="B",
                       right=5, left=5, topc=5, fi=i))
    assert tr.snapshot()["last_event_id"] == 0
    assert tr.snapshot()["lacks_beliefs"] == {}

    # Entering IN_MATCH resets and runs an 8-frame opening stabilisation grace.
    # Simulated deal/count/top/active-seat noise must NOT create fake lacks.
    opening_noise = [
        dict(seat="right", top="蓝7", eff="B", right=5, left=4, topc=5),
        dict(seat="right", top="黄3", eff="Y", right=4, left=5, topc=4),
        dict(seat="left", top="绿9", eff="G", right=3, left=4, topc=5),
        dict(seat="self", top="绿1", eff="G", right=3, left=3, topc=5),
        dict(seat="self", top="黄2", eff="Y", right=4, left=3, topc=5),
        dict(seat="self", top="绿1", eff="G", right=3, left=3, topc=5),
        dict(seat="self", top="绿1", eff="G", right=3, left=3, topc=5),
        dict(seat="self", top="绿1", eff="G", right=3, left=3, topc=5),
    ]
    for idx, kw in enumerate(opening_noise):
        snap = feed(1, **kw)
        assert snap["opening"] is (idx < 7)  # 8th frame drains the grace counter
        assert snap["lacks_beliefs"] == {}
        # Phase 8: the system-flipped opening card is recorded once as
        # OPENING_CARD; no other event may leak during the grace window.
        assert [e["type"] for e in snap["events"]] == ["OPENING_CARD"]
        assert snap["events"][0]["card"] == "蓝7"
        assert snap["last_event_id"] == 1

    # First frame after opening is still clean (self turn, top 绿1).
    snap = feed(2, seat="self", top="绿1", eff="G", right=3, left=3, topc=5)
    assert snap["lacks_beliefs"] == {}
    assert snap["opening"] is False

    # self -> right, right actively draws while facing yellow.
    feed(2, seat="right", top="黄1", eff="Y", right=3, left=3, topc=5)
    assert tr.active_seat == "right"
    feed(2, seat="right", top="黄1", eff="Y", right=4, left=3, topc=5)
    assert tr._counts["right"] == 4
    snap = feed(2, seat="top", top="黄1", eff="Y", right=4, left=3, topc=5)
    events = [e for e in snap["events"] if e["type"] == "PLAYER_DREW"]
    assert len(events) == 1
    assert events[0]["seat"] == "right" and events[0]["delta"] == 1
    assert events[0]["effective_color"] == "Y"
    assert events[0]["from_count"] == 3 and events[0]["to_count"] == 4
    belief = snap["lacks_beliefs"]["right"]["Y"]
    assert belief["confidence"] == pytest.approx(0.80, abs=0.001)
    assert belief["evidence_count"] == 1
    assert "Y" in snap["lacks_color"]["right"]
    # Decay rule: consecutive draw on another colour decays/removes old evidence.
    tr._add_lack("right", "G")
    tr._turn_seq += 1
    tr._add_lack("right", "Y")
    assert tr.snapshot()["lacks_beliefs"]["right"]["G"]["confidence"] < 0.80
    tr._turn_seq += 1
    tr._add_lack("right", "B")
    assert "G" not in tr.snapshot()["lacks_beliefs"]["right"]

    # Cycle top -> left -> right; then right plays 黄2 -> lack yellow cleared.
    feed(2, seat="left", top="黄1", eff="Y", right=4, left=3, topc=5)
    assert tr.active_seat == "left"
    feed(2, seat="right", top="黄1", eff="Y", right=4, left=3, topc=5)
    assert tr.active_seat == "right"
    feed(2, seat="right", top="黄2", eff="Y", right=3, left=3, topc=5)
    snap = feed(2, seat="top", top="黄2", eff="Y", right=3, left=3, topc=5)
    played = [e for e in snap["events"] if e["type"] == "CARD_PLAYED"]
    assert played and played[-1]["seat"] == "right"
    assert played[-1]["card"] == "黄2" and played[-1]["effective_color"] == "Y"
    assert played[-1]["from_count"] == 4 and played[-1]["to_count"] == 3
    assert "Y" not in snap["lacks_color"].get("right", [])
    assert "Y" not in snap["lacks_beliefs"].get("right", {})
    assert snap["played_counts"]["total"] >= 1
    assert snap["played_counts"]["colors"]["Y"] >= 1
    assert snap["played_counts"]["numbers"] >= 1


def test_direction_debounce_single_frame_noise_vs_reverse_and_seat_mismatch():
    # --- single-frame noise + Reverse once ---
    tr = MatchTracker()
    fi = 0

    def feed(n: int, **kw) -> dict:
        nonlocal fi
        out = {}
        for _ in range(n):
            fi += 1
            out = tr.update(_obs(fi=fi, **kw))
        return out

    feed(8, seat="self", top="绿1", eff="G")
    feed(2, seat="self", top="绿1", eff="G")
    assert tr.play_direction == "ccw"
    feed(2, seat="right", top="绿1", eff="G")
    assert tr.active_seat == "right"
    # One noisy left frame does not even commit a seat, let alone flip direction.
    tr.update(_obs(fi=999, seat="left", top="绿1", eff="G"))
    assert tr.play_direction == "ccw"
    assert tr.active_seat == "right"
    assert not [e for e in tr.snapshot()["events"] if e["type"] == "DIRECTION_FLIPPED"]
    # Confirmed Reverse played by right on turn transition -> exactly one flip.
    snap = feed(2, seat="top", top="绿Reverse", eff="G")
    flips = [e for e in snap["events"] if e["type"] == "DIRECTION_FLIPPED"]
    assert len(flips) == 1
    f = flips[0]
    assert f["from_dir"] == "ccw" and f["to_dir"] == "cw"
    assert f["via_reverse_or_active"] == "reverse"
    assert f["trigger_seat"] == "right"
    assert tr.play_direction == "cw"
    # Reverse remains visible on top next turn: must NOT flip again.
    snap = feed(2, seat="right", top="绿Reverse", eff="G")
    assert tr.play_direction == "cw"
    assert len([e for e in snap["events"] if e["type"] == "DIRECTION_FLIPPED"]) == 1

    # --- consecutive committed seat-order mismatches flip via active_seat ---
    tr2 = MatchTracker()
    fi2 = 0

    def feed2(n: int, **kw) -> dict:
        nonlocal fi2
        out = {}
        for _ in range(n):
            fi2 += 1
            out = tr2.update(_obs(fi=fi2, **kw))
        return out

    feed2(8, seat="self", top="绿1", eff="G")
    feed2(2, seat="self", top="绿1", eff="G")
    feed2(2, seat="right", top="绿1", eff="G")
    # First wrong committed next seat (self instead of ccw top, i.e. cw order):
    # 1 mismatch only, no flip yet.
    snap = feed2(2, seat="self", top="绿1", eff="G")
    assert tr2.active_seat == "self"
    assert tr2.play_direction == "ccw"
    assert not [e for e in snap["events"] if e["type"] == "DIRECTION_FLIPPED"]
    # Second consecutive mismatch (left instead of ccw right): flips via active_seat.
    snap = feed2(2, seat="left", top="绿1", eff="G")
    flips = [e for e in snap["events"] if e["type"] == "DIRECTION_FLIPPED"]
    assert len(flips) == 1
    assert flips[0]["from_dir"] == "ccw" and flips[0]["to_dir"] == "cw"
    assert flips[0]["via_reverse_or_active"] == "active_seat"
    assert tr2.play_direction == "cw"


def test_tracker_uno_alert_and_color_selected_debounced():
    tr = MatchTracker()
    fi = 0

    def feed(n: int, **kw) -> dict:
        nonlocal fi
        out = {}
        for _ in range(n):
            fi += 1
            out = tr.update(_obs(fi=fi, **kw))
        return out

    feed(8, seat="self", top="绿1", eff="G")
    # Phase 7: UNO alert requires <=2 remaining cards; 3-5 card false alerts
    # (active timer ring) are suppressed.
    snap = feed(2, seat="self", top="绿1", eff="G", right_uno_alert=True, right=4)
    assert not [e for e in snap["events"] if e["type"] == "UNO_ALERT"]
    snap = feed(2, seat="self", top="绿1", eff="G", right_uno_alert=True, right=1)
    uno = [e for e in snap["events"] if e["type"] == "UNO_ALERT"]
    assert len(uno) == 1 and uno[0]["seat"] == "right"
    # Continuous flag does not re-emit.
    snap = feed(2, seat="self", top="绿1", eff="G", right_uno_alert=True, right=1)
    assert len([e for e in snap["events"] if e["type"] == "UNO_ALERT"]) == 1
    # Phase 8: color_select on a non-wild/green background must NOT emit
    # COLOR_SELECTED; only a stable wild desktop context may emit it.
    snap = feed(2, seat="self", top="绿1", eff="B", scene="color_select")
    assert not [e for e in snap["events"] if e["type"] == "COLOR_SELECTED"]
    snap = feed(2, seat="self", top="万能", eff="B", scene="color_select")
    cols = [e for e in snap["events"] if e["type"] == "COLOR_SELECTED"]
    assert len(cols) == 1 and cols[0]["color"] == "B"


# ---------------------------------------------------------------------------
# Task 5: popup fixes f538/f565 + historical topology preservation
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def predictor():
    from tools.shadow_mode_waydroid import build_predictor
    p = build_predictor("yolo", enable_table_context=True)
    p.reset_stream_state()
    yield p
    try:
        p.reset_stream_state()
    except Exception:
        pass


def _pred_frame(pred, path: Path) -> dict:
    from vision_gate.gate import load_rgb
    pred.reset_stream_state()
    return pred.predict_rgb(load_rgb(path), timings=True)


def test_draw_result_popup_f538_f565_fixed_and_topology_preserved(predictor):
    run448 = ROOT / "runs/agent_auto_20261219_234748"
    r538 = _pred_frame(predictor, run448 / "frame_000538_rec.png")
    assert r538["scene"] == "draw_result"
    assert r538["action_kind"] == "DRAW_PLAY", r538.get("decision")
    assert r538["drawn_card"] == "黄6"
    assert r538["draw_result_popup_hint"] is True
    flags538 = r538["decision"]["flags"]
    rows538 = flags538.get("draw_result_candidate_scores") or flags538.get("candidate_scores")
    assert rows538 and rows538[0]["option"] == "PLAY" and rows538[0]["selected"] is True
    assert rows538[0]["card"] == "黄6"
    assert rows538[0]["total"] > rows538[1]["total"]
    assert "弹窗可出提示生效" in r538["decision"].get("strategy_reason", "")

    r565 = _pred_frame(predictor, run448 / "frame_000565_rec.png")
    assert r565["scene"] == "draw_result"
    assert r565["action_kind"] == "DRAW_PLAY", r565.get("decision")
    assert r565["drawn_card"] == "红4"
    info565 = r565.get("drawn_card_info") or {}
    assert info565.get("pixel_color") == "R"
    assert (info565.get("pixel_color_fractions") or {}).get("R", 0) > 0.4

    # Topology fixes must remain intact.
    r391 = _pred_frame(predictor, ROOT / "runs/agent_auto_20261219_200804/frame_000391_rec.png")
    r454 = _pred_frame(predictor, ROOT / "runs/agent_auto_20261219_200804/frame_000454_rec.png")
    r577 = _pred_frame(predictor, ROOT / "runs/agent_auto_20261219_184805/frame_000577_rec.png")
    assert r391["drawn_card"] == "红8"
    assert r454["drawn_card"] == "红9"
    assert r577["drawn_card"] == "红6"
    for r in (r391, r454, r577):
        assert r["scene"] == "draw_result" and r["action_kind"] == "DRAW_PLAY"


# ---------------------------------------------------------------------------
# Task 4: transparent terminal logs + match_events.jsonl + decision_trace.jsonl
# ---------------------------------------------------------------------------
class SeqPredictor:
    def __init__(self, seq: list[dict]) -> None:
        self.seq = seq
        self.i = 0
        self.lifecycle_states: list[str] = []

    def set_lifecycle_state(self, state: str) -> None:
        self.lifecycle_states.append(str(state))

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


def _make_executor(mode="dry-run", taps=None, config_path=None, clock=None):
    clock = clock or FakeClock()
    cfg = build_executor_config(mode, config_path=config_path)
    ex = WaydroidExecutor(
        cfg,
        tap_fn=(lambda x, y: taps.append({"x": x, "y": y})) if taps is not None else (lambda x, y: None),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock,
        sleep_fn=clock.sleep,
    )
    return ex, clock


def test_terminal_and_jsonl_logs_are_transparent(tmp_path, monkeypatch):
    event = {
        "event_id": 1, "type": "PLAYER_DREW", "turn_seq": 4, "frame_idx": 10,
        "seat": "right", "delta": 1, "effective_color": "Y",
        "from_count": 2, "to_count": 3, "top_card": "绿2",
    }
    tc = {
        "active_seat": "self", "play_direction": "ccw",
        "next_opponent": "right", "prev_opponent": "left",
        "left_opponent_count": 4, "right_opponent_count": 2,
        "opponent_counts": {"left": 4, "right": 2},
        "teammate_count": 2, "teammate_cards": ["黄2", "红7"],
        "teammate_concrete_cards": ["黄2", "红7"],
        "teammate_colors": ["Y", "R"],
        "lacks_color": {"right": ["Y"], "left": []},
        "lacks_beliefs": {
            "right": {"Y": {"confidence": 0.80, "last_frame": 10,
                            "reason": "active_draw_color:Y", "evidence_count": 1}}
        },
        "countdown_s": 120,
        "played_counts": {"colors": {"R": 1, "Y": 1, "G": 2, "B": 0},
                          "actions": {"skip": 0, "reverse": 0, "draw2": 0, "wild": 0, "wild4": 0},
                          "numbers": 3, "total": 4},
        "card_counter": {"hand_counts": {"self": 3, "right": 2, "left": 4, "top": 2}},
    }
    cand_rows = [
        {"card": "黄2", "label": "黄2", "slot": 1, "index": 1, "total": 3138.0,
         "components": {"priority_tier": 3000, "block_next": 60, "lack_color_switch": 55,
                        "avoid_feed": 0, "teammate_synergy": 20, "high_value_dump": 2,
                        "deck_bias": 1},
         "reason": "tactical_block", "rationale": "紧急阻击下家(右仅剩2张), 改出下家缺色黄牌黄2",
         "selected": True},
        {"card": "绿5", "label": "绿5", "slot": 2, "index": 2, "total": 2975.0,
         "components": {"priority_tier": 3000, "block_next": 0, "lack_color_switch": 0,
                        "avoid_feed": -25, "high_value_dump": 5, "deck_bias": -5},
         "reason": "tactical_midgame", "rationale": "下家仅剩2张, 避免喂同色小牌",
         "selected": False},
    ]
    res = {
        "scene": "normal", "action_kind": "P", "action_line": "P 500 800",
        "x_norm": 500, "y_norm": 800, "hand_count": 3,
        "hand_cards": ["红3", "黄2", "绿5"],
        "hand_slots": [
            {"card": "红3", "is_floated": False},
            {"card": "黄2", "is_floated": True},
            {"card": "绿5", "is_floated": False},
        ],
        "top_card_label": "绿2", "effective_color": "G",
        "gate": {"scene": "normal", "gate_operable": True, "flags": {}},
        "decision": {
            "kind": "P", "selected_card": "黄2", "reason": "tactical_pick",
            "strategy_reason": "紧急阻击下家(右仅剩2张), 改出下家缺色黄牌黄2",
            "flags": {
                "target_slot": 1, "floated_legal_cards": ["黄2"],
                "candidate_scores": cand_rows,
            },
        },
        "table_context": tc,
        "tracker_events": [event],
    }
    rgb = _rgb(NORMAL_GAME_IMG)
    printed: list[str] = []
    hist = tmp_path / "history.jsonl"
    ex, clock = _make_executor("dry-run")
    summary = run_agent(
        predictor=SeqPredictor([res, copy.deepcopy(res)]),
        capture_fn=lambda: rgb,
        executor=ex,
        mode="dry-run",
        out_dir=tmp_path / "run",
        max_frames=2,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=True,
        lifecycle_enabled=False,
        history_path=hist,
    )
    text = "\n".join(printed)
    # Realtime event line with confidence.
    ev_line = next(l for l in printed if "[事件]" in l)
    assert "摸1张" in ev_line and "当时色:Y" in ev_line
    assert "右:2→3张" in ev_line and "缺黄" in ev_line and "conf=0.80" in ev_line
    # Own-turn block: top/effective, counts, lack evidence, teammate concrete,
    # own full hand + floated, candidate components, execution plan/reason.
    bf = next(l for l in printed if "[战局]" in l)
    assert "顶:绿2(色:G)" in bf
    assert "下家(右):2张" in bf and "缺:黄(conf=0.80)" in bf
    assert "队友(上):2张 具体:[黄2,红7]" in bf
    assert "已出:" in bf
    hand_line = next(l for l in printed if "[己方]" in l)
    assert "红3" in hand_line and "黄2(浮)" in hand_line and "绿5" in hand_line
    assert "浮起可出:[黄2]" in hand_line
    cand_line = next(l for l in printed if "[候选评分]" in l)
    assert "黄2" in cand_line and "total=3138" in cand_line
    assert "block_next=+60" in cand_line and "lack_color_switch=+55" in cand_line
    assert "绿5" in cand_line and "avoid_feed=-25" in cand_line
    exec_line = next(l for l in printed if "[执行]" in l)
    assert "动作:" in exec_line and "像素计划:" in exec_line and "理由:" in exec_line

    # JSONL: match_events carries complete event + belief/card-counter snapshot.
    ev_rows = [json.loads(l) for l in (tmp_path / "run/match_events.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert any(r.get("type") == "PLAYER_DREW" for r in ev_rows)
    first = next(r for r in ev_rows if r.get("type") == "PLAYER_DREW")
    assert first["seat"] == "right" and first["delta"] == 1 and first["from_count"] == 2
    assert first["lacks_beliefs"]["right"]["Y"]["confidence"] == pytest.approx(0.8)
    assert first["played_counts"]["total"] == 4
    assert first["card_counter"]["hand_counts"]["right"] == 2
    assert first["teammate_cards"] == ["黄2", "红7"]
    # JSONL: decision_trace includes own hand, teammate concrete, top, lacks,
    # full candidate scores and execution plan.
    dec_rows = [json.loads(l) for l in (tmp_path / "run/decision_trace.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(dec_rows) >= 1
    drow = dec_rows[0]
    assert drow["hand_cards"] == ["红3", "黄2", "绿5"]
    assert drow["top_card_label"] == "绿2" and drow["effective_color"] == "G"
    assert drow["table_context"]["teammate_cards"] == ["黄2", "红7"]
    assert drow["lacks_beliefs"]["right"]["Y"]["confidence"] == pytest.approx(0.8)
    assert drow["candidate_scores"][0]["card"] == "黄2"
    assert drow["candidate_scores"][0]["components"]["block_next"] == 60
    assert drow["candidate_scores"][0]["components"]["lack_color_switch"] == 55
    assert drow["candidate_scores"][1]["components"]["avoid_feed"] == -25
    assert drow["execution"]["status"] == "dry_run"
    assert "tap(" in drow["planned_text"] and "180ms" in drow["planned_text"]
    # Replay contact sheet stays compatible and includes new caption data.
    assert summary.get("replay_error") is None
    assert (tmp_path / "run/replay/summary_turns.png").exists()


# ---------------------------------------------------------------------------
# Task 6/7: detectors, archive/result, controlled auto-queue lifecycle
# ---------------------------------------------------------------------------
def test_ui_detectors_calibrated_and_unknown_never_guessed():
    # Config buttons are from real screenshots with verified=true.
    assert CFG["buttons"]["lobby_start_btn"]["verified"] is True
    assert CFG["buttons"]["leaderboard_continue_btn"]["verified"] is True
    assert (CFG["buttons"]["lobby_start_btn"]["x_norm"],
            CFG["buttons"]["lobby_start_btn"]["y_norm"]) == (500, 914)
    assert (CFG["buttons"]["leaderboard_continue_btn"]["x_norm"],
            CFG["buttons"]["leaderboard_continue_btn"]["y_norm"]) == (322, 921)

    lobby = validate_lobby_room(_rgb(LOBBY_IMG))
    assert lobby["is_lobby_room"] is True and lobby["is_legal_room"] is True
    assert validate_lobby_room(_rgb(POPUP_LIKE_IMG))["is_lobby_room"] is False
    assert validate_lobby_room(_rgb(NORMAL_GAME_IMG))["is_lobby_room"] is False
    assert validate_lobby_room(_rgb(LEADERBOARD_IMG))["is_lobby_room"] is False

    lb9 = validate_result_leaderboard(_rgb(LEADERBOARD_IMG))
    assert lb9["is_leaderboard"] is True and lb9["outcome"] == "WIN"
    assert lb9["template_score"] >= 0.80
    lb8 = validate_result_leaderboard(_rgb(UI / "uno_duo_u08_result_duo.png"))
    assert lb8["is_leaderboard"] is True and lb8["outcome"] == "WIN"
    # Uncertain numeric settlement fields are explicitly null, never guessed.
    for det in (lb9, lb8):
        st = det["settlement"]
        for k in ("own_final_score", "teammate_final_score", "opponent_final_scores",
                  "rank", "coin_delta"):
            assert st[k] is None
        assert st["outcome"] == "WIN"
        assert st["uncertain_fields"]
        assert st["extraction_source"] == "uncalibrated_no_ocr"
    assert lb9["loss_draw_template_available"] is False
    # No loss/draw screenshots exist: arbitrary/other screens -> UNKNOWN.
    for neg in (POPUP_LIKE_IMG, LOBBY_IMG, NORMAL_GAME_IMG):
        d = validate_result_leaderboard(_rgb(neg))
        assert d["is_leaderboard"] is False
        assert d["outcome"] == "UNKNOWN"
        assert d["settlement"]["own_final_score"] is None
    blank = np.zeros((960, 1706, 3), dtype=np.uint8)
    bd = validate_result_leaderboard(blank)
    assert bd["is_leaderboard"] is False and bd["outcome"] == "UNKNOWN"

    # Popup blocker: never guess coin_insufficient without a real screenshot;
    # normal game / lobby / leaderboard frames are not popup blockers.
    assert detect_blocker_popup(_rgb(NORMAL_GAME_IMG))["is_popup"] is False
    assert detect_blocker_popup(_rgb(LOBBY_IMG))["is_popup"] is False
    assert detect_blocker_popup(_rgb(LEADERBOARD_IMG))["is_popup"] is False
    pop = detect_blocker_popup(_rgb(POPUP_LIKE_IMG))
    assert pop["is_popup"] is True
    assert pop["kind"] == "unknown_popup" and pop["coin_insufficient"] is None


def test_match_archive_record_history_and_multi_isolation(tmp_path):
    # --- direct archive unit: record + history + result detector fields ---
    hist = tmp_path / "history.jsonl"
    clock = FakeClock()
    arch = MatchArchive(tmp_path / "single", multi_match=False,
                        history_path=hist, mode="auto", time_fn=clock)
    mdir = arch.start_match(frame_idx=0, ts="2026-12-20T00:00:00", trigger="run_start")
    assert mdir == tmp_path / "single"
    arch.append_event({"type": "MATCH_STARTED", "frame_idx": 0})
    arch.append_decision({"frame_idx": 1, "event": "decision", "action_kind": "P"})
    arch.append_tap({"frame_idx": 1, "x_px": 10, "y_px": 20})
    arch.note_frame(1)
    arch.note_action("P", executed=True, recommended=True)
    arch.note_action("UP", executed=True, recommended=True)
    arch.note_action("DRAW_PLAY", executed=True, recommended=True)
    arch.note_action("DRAW_KEEP", executed=True, recommended=True)
    arch.note_execution("timeout", "popup_timeout:test", retry=True)
    arch.note_execution("blocked", "test_blocked", retry=False)
    arch.note_exception("boom")
    rgb_lb = _rgb(LEADERBOARD_IMG)
    arch.save_frame("frame_result", rgb_lb)
    arch.save_frame("frame_leaderboard", rgb_lb)
    arch.update_settlement(validate_result_leaderboard(rgb_lb))
    clock.now = 12.5
    rec = arch.finalize_match(end_frame_idx=5, end_ts="2026-12-20T00:00:12")
    assert rec is not None
    assert rec["match_id"].endswith("_m001")
    assert rec["outcome"] == "WIN"
    assert rec["settlement"]["outcome"] == "WIN"
    for k in ("own_final_score", "teammate_final_score", "opponent_final_scores",
              "rank", "coin_delta"):
        assert rec["settlement"][k] is None
    assert rec["duration_s"] == pytest.approx(12.5)
    assert rec["total_turns"] == 0
    dist = rec["own_action_distribution"]
    for k in ("P", "UP", "PC", "UPC", "C", "D", "DRAW_PLAY", "DRAW_KEEP", "CHALLENGE_DECLINE"):
        assert k in dist
    assert dist["P"] == 1 and dist["UP"] == 1 and dist["DRAW_PLAY"] == 1 and dist["DRAW_KEEP"] == 1
    assert rec["popup_timeout"] == 1
    assert rec["retry_count"] == 1
    assert rec["exception_count"] == 1
    for k in ("match_events_jsonl", "decision_trace_jsonl", "taps_jsonl"):
        assert Path(rec[k]).exists()
    assert Path(rec["artifacts"]["match_record_json"]).exists()
    assert rec["artifacts"]["frame_result_png"] and Path(rec["artifacts"]["frame_result_png"]).exists()
    assert rec["artifacts"]["frame_leaderboard_png"] and Path(rec["artifacts"]["frame_leaderboard_png"]).exists()
    hist_rows = [json.loads(l) for l in hist.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(hist_rows) == 1 and hist_rows[0]["match_id"] == rec["match_id"]
    assert hist_rows[0]["outcome"] == "WIN"
    rs = summarize_results([rec])
    assert rs["games"] == 1 and rs["wins"] == 1 and rs["win_rate"] == 1.0
    assert rs["results_table"][0]["match_id"] == rec["match_id"]


def test_default_zero_click_lobby_silence(tmp_path):
    """No auto flags: never click lobby start, silently wait, zero taps."""
    img = _rgb(LOBBY_IMG)
    printed: list[str] = []
    taps: list[dict] = []
    hist = tmp_path / "history.jsonl"
    ex, clock = _make_executor("dry-run", taps=taps)
    summary = run_agent(
        predictor=SeqPredictor([_res_lobby() for _ in range(5)]),
        capture_fn=lambda: img,
        executor=ex,
        mode="auto",
        out_dir=tmp_path / "default_lobby",
        max_frames=5,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=False,
        history_path=hist,
    )
    assert summary["auto_start"] is False and summary["auto_continue"] is False
    assert summary["ui_clicks"] == 0 and summary["actual_taps"] == 0
    assert taps == []
    assert summary["lifecycle_state"] == WAITING_FOR_MATCH
    assert summary["lifecycle"]["games_started"] == 0
    assert not any("点击 lobby_start_btn" in p for p in printed)


def test_auto_queue_multi_match_isolation_start_continue_stop(tmp_path):
    """Full controlled loop: lobby -> match1 -> WIN leaderboard -> continue ->
    lobby -> match2 -> max_games=2 stop; per-match dirs & global history."""
    lobby_rgb = _rgb(LOBBY_IMG)
    game_rgb = _rgb(NORMAL_GAME_IMG)
    lb_rgb = _rgb(LEADERBOARD_IMG)
    imgs = [lobby_rgb] * 3 + [game_rgb] * 3 + [lb_rgb] * 10 + [lb_rgb] * 3 \
        + [lobby_rgb] * 3 + [game_rgb] * 3 + [lb_rgb] * 10
    res_sequence = [_res_lobby()] * 3 + [_res_match()] * 3 + [_res_end()] * 10 \
        + [_res_leaderboard()] * 3 + [_res_lobby()] * 3 + [_res_match()] * 3 + [_res_end()] * 10
    holder = {"i": 0}

    def cap() -> np.ndarray:
        return imgs[min(holder["i"], len(imgs) - 1)]

    class _Seq(SeqPredictor):
        def predict_rgb(self, rgb, timings=True):
            idx = min(holder["i"], len(self.seq) - 1)
            holder["i"] += 1
            return copy.deepcopy(self.seq[idx])

    hist = tmp_path / "history.jsonl"
    printed: list[str] = []
    taps: list[dict] = []
    ex, clock = _make_executor("dry-run", taps=taps)
    out_dir = tmp_path / "session"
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
        max_games=2,
        history_path=hist,
        matchmaking_timeout_s=100.0,
    )
    assert summary["auto_queue"] is True and summary["max_games"] == 2
    assert taps == [] and summary["actual_taps"] == 0  # dry-run UI taps never hit adb
    assert summary["ui_clicks"] == 3  # lobby start x2 + leaderboard continue x1
    assert summary["max_games_reached"] is True
    assert summary["round_end_auto_exit"] is True
    assert summary["lifecycle_state"] == MATCH_ENDED
    assert summary["lifecycle"]["games_started"] == 2
    assert summary["lifecycle"]["games_completed"] == 2
    rs = summary["results_summary"]
    assert rs["games"] == 2 and rs["wins"] == 2 and rs["losses"] == 0
    assert rs["win_rate"] == 1.0
    assert len(summary["matches"]) == 2
    assert any("[汇总]" in p for p in printed)
    assert any("[战绩]" in p and "outcome=WIN" in p for p in printed)

    # Isolated per-match directories.
    for idx in (1, 2):
        md = out_dir / "matches" / f"match_{idx:03d}"
        assert md.is_dir()
        for fname in ("match_record.json", "match_events.jsonl",
                      "decision_trace.jsonl", "taps.jsonl",
                      "frame_result.png", "frame_leaderboard.png"):
            assert (md / fname).exists(), (tmp_path, idx, fname)
        rec = json.loads((md / "match_record.json").read_text(encoding="utf-8"))
        assert rec["match_index"] == idx
        assert rec["outcome"] == "WIN"
        assert Path(rec["match_events_jsonl"]) == md / "match_events.jsonl"
        assert Path(rec["decision_trace_jsonl"]) == md / "decision_trace.jsonl"
        assert Path(rec["taps_jsonl"]) == md / "taps.jsonl"
        assert rec["settlement"]["outcome"] == "WIN"
        assert rec["settlement"]["own_final_score"] is None
        evs = [json.loads(l) for l in (md / "match_events.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        types = {e.get("type") for e in evs}
        assert "MATCH_STARTED" in types
        assert "OUTCOME_DETECTED" in types
        assert "MATCH_ENDED" in types
    hist_rows = [json.loads(l) for l in hist.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(hist_rows) == 2
    assert [r["match_index"] for r in hist_rows] == [1, 2]
    assert all(r["outcome"] == "WIN" for r in hist_rows)
    assert hist_rows[0]["match_dir"] != hist_rows[1]["match_dir"]


def test_popup_and_unverified_button_rejection(tmp_path):
    # --- lifecycle direct: unknown popup stops auto flow safely ---
    lc = MatchLifecycle(auto_start=True, max_games=2)
    assert lc.state == WAITING_IN_LOBBY
    for _ in range(3):
        info = lc.update({"frame_idx": 1, "now": 0.0,
                          "lobby_room": {"is_lobby_room": True}})
    assert info["action"] == "click_lobby_start" and lc.state == MATCHMAKING
    info = lc.update({"frame_idx": 2, "now": 0.1, "matchmaking": True,
                      "popup_blocker": {"is_popup": True, "kind": "unknown_popup",
                                        "coin_insufficient": None}})
    assert info["action"] == "stop_popup" and info["popup_blocked"] is True
    assert info["popup_kind"] == "unknown_popup"
    assert info["auto_exit"] is True and info["state"] == MATCH_ENDED

    # --- coin-insufficient explicit popup (kind passed, never fabricated) ---
    lc2 = MatchLifecycle(auto_start=True, max_games=2)
    for _ in range(3):
        lc2.update({"frame_idx": 1, "now": 0.0, "lobby_room": {"is_lobby_room": True}})
    info = lc2.update({"frame_idx": 2, "now": 0.1, "coin_insufficient": True})
    assert info["action"] == "stop_popup" and info["popup_kind"] == "coin_insufficient"
    assert info["auto_exit"] is True

    # --- unverified lobby button rejected without click ---
    lc3 = MatchLifecycle(auto_start=True, max_games=1, lobby_button_verified=False)
    for _ in range(3):
        info = lc3.update({"frame_idx": 1, "now": 0.0,
                           "lobby_room": {"is_lobby_room": True}})
    assert info["action"] == "unverified_button_blocked"
    assert info["unverified_button"] == "lobby_start_btn"
    assert info["auto_exit"] is True and lc3.games_started == 0

    # --- unverified leaderboard continue button rejected after result ---
    lc4 = MatchLifecycle(auto_start=True, auto_continue=True, max_games=3,
                         continue_button_verified=False)
    for _ in range(3):
        lc4.update({"frame_idx": 1, "now": 0.0, "lobby_room": {"is_lobby_room": True}})
    for i in range(3):
        lc4.update({"frame_idx": 2 + i, "now": 0.1, "scene": "normal",
                    "hand_count": 5, "top_card_label": "绿1"})
    assert lc4.state == IN_MATCH
    for i in range(10):
        info = lc4.update({"frame_idx": 10 + i, "now": 0.2, "scene": "round_end",
                           "hand_count": 0, "top_card_label": "unknown"})
    assert info["action"] == "post_match_result" and lc4.state == POST_MATCH_RESULT
    for i in range(3):
        info = lc4.update({"frame_idx": 30 + i, "now": 0.3,
                           "scene": "settlement", "hand_count": 0,
                           "top_card_label": "unknown",
                           "leaderboard": {"is_leaderboard": True, "outcome": "WIN"}})
    assert info["action"] == "unverified_button_blocked"
    assert info["unverified_button"] == "leaderboard_continue_btn"
    assert info["auto_exit"] is True

    # --- matchmaking timeout protection ---
    lc5 = MatchLifecycle(auto_start=True, max_games=1, matchmaking_timeout_s=5.0)
    for _ in range(3):
        lc5.update({"frame_idx": 1, "now": 100.0, "lobby_room": {"is_lobby_room": True}})
    assert lc5.state == MATCHMAKING
    info = lc5.update({"frame_idx": 2, "now": 104.0, "scene": "lobby",
                       "lobby_room": {"is_lobby_room": True}})
    assert info["action"] == "continue" and lc5.state == MATCHMAKING
    info = lc5.update({"frame_idx": 3, "now": 105.5, "scene": "lobby",
                       "lobby_room": {"is_lobby_room": True}})
    assert info["action"] == "matchmaking_timeout"
    assert info["auto_exit"] is True and lc5.state == MATCH_ENDED
    # frame-count timeout fallback
    lc6 = MatchLifecycle(auto_start=True, max_games=1,
                         matchmaking_timeout_s=0.0)
    for _ in range(3):
        lc6.update({"frame_idx": 1, "now": 0.0, "lobby_room": {"is_lobby_room": True}})
    info = lc6.update({"frame_idx": 2, "now": 0.1, "scene": "lobby"})
    assert info["action"] == "matchmaking_timeout" and info["auto_exit"] is True

    # --- executor code-level unverified/forbidden button block ---
    custom_cfg = copy.deepcopy(CFG)
    btn = custom_cfg["buttons"]["lobby_start_btn"]
    if "verified" in btn:
        btn["verified"] = False
    else:
        btn["verified"] = False
    cfg_path = tmp_path / "buttons_unverified.json"
    cfg_path.write_text(json.dumps(custom_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    taps_calls: list[tuple] = []
    ex = WaydroidExecutor(
        ExecutorConfig(dry_run=False, allow_taps=True, config_path=str(cfg_path)),
        tap_fn=lambda x, y: taps_calls.append((x, y)),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=FakeClock(), sleep_fn=lambda s: None,
    )
    res = ex.tap_ui_button("lobby_start_btn", frame_idx=0, reason="test")
    assert res.status == "blocked" and "not formally verified" in res.blocked_reason
    assert res.taps == [] and taps_calls == []
    res2 = ex.tap_ui_button("recharge_btn", frame_idx=0, reason="test")
    assert res2.status == "blocked" and res2.taps == [] and taps_calls == []


def test_runner_unknown_popup_and_unverified_button_stop_no_click(tmp_path):
    # Runner-level unknown popup: u01 frame safely stops and saves proof image.
    pop_rgb = _rgb(POPUP_LIKE_IMG)
    hist = tmp_path / "history.jsonl"
    printed: list[str] = []
    taps: list[dict] = []
    ex, clock = _make_executor("dry-run", taps=taps)
    summary = run_agent(
        predictor=SeqPredictor([_res_lobby() for _ in range(4)]),
        capture_fn=lambda: pop_rgb,
        executor=ex,
        mode="auto",
        out_dir=tmp_path / "popup_run",
        max_frames=4,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=False,
        history_path=hist,
        auto_start=True,
        max_games=1,
    )
    assert summary["popup_blocker_kind"] == "unknown_popup"
    assert summary["ui_clicks"] == 0 and summary["actual_taps"] == 0 and taps == []
    assert Path(summary["popup_blocker_frame"]).exists()
    assert summary["lifecycle_state"] == MATCH_ENDED
    assert any("检测到弹窗" in p for p in printed)

    # Runner-level unverified lobby button (config verified=false): zero click.
    custom_cfg = copy.deepcopy(CFG)
    custom_cfg["buttons"]["lobby_start_btn"]["verified"] = False
    cfg_path = tmp_path / "unverified.json"
    cfg_path.write_text(json.dumps(custom_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    lobby_rgb = _rgb(LOBBY_IMG)
    printed2: list[str] = []
    taps2: list[dict] = []
    ex2, clock2 = _make_executor("dry-run", taps=taps2, config_path=cfg_path)
    summary2 = run_agent(
        predictor=SeqPredictor([_res_lobby() for _ in range(5)]),
        capture_fn=lambda: lobby_rgb,
        executor=ex2,
        mode="auto",
        out_dir=tmp_path / "unverified_run",
        max_frames=5,
        print_fn=printed2.append,
        time_fn=clock2,
        sleep_fn=clock2.sleep,
        write_replay=False,
        history_path=hist,
        auto_start=True,
        max_games=1,
    )
    assert summary2["unverified_button_blocked"] == "lobby_start_btn"
    assert summary2["ui_clicks"] == 0 and summary2["actual_taps"] == 0 and taps2 == []
    assert summary2["lifecycle_state"] == MATCH_ENDED
    assert any("未验证按钮" in p for p in printed2)


def test_runner_matchmaking_timeout_protection(tmp_path):
    lobby_rgb = _rgb(LOBBY_IMG)
    printed: list[str] = []
    taps: list[dict] = []
    ex, clock = _make_executor("dry-run", taps=taps)
    summary = run_agent(
        predictor=SeqPredictor([_res_lobby() for _ in range(5)]),
        capture_fn=lambda: lobby_rgb,
        executor=ex,
        mode="auto",
        out_dir=tmp_path / "timeout_run",
        max_frames=6,
        print_fn=printed.append,
        time_fn=clock,
        sleep_fn=clock.sleep,
        write_replay=False,
        history_path=tmp_path / "history.jsonl",
        auto_start=True,
        max_games=1,
        matchmaking_timeout_s=0.0,
    )
    # One verified lobby-start click, then no further clicks; timeout stops.
    assert summary["ui_clicks"] == 1
    assert summary["matchmaking_timeout"] is True
    assert summary["lifecycle_state"] == MATCH_ENDED
    assert summary["actual_taps"] == 0 and taps == []
    assert any("匹配超时保护" in p for p in printed)
