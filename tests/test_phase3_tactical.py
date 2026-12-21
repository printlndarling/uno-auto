"""Phase 3 tests: table context, match tracker, tactical engine, bug fixes."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.match_tracker import MatchTracker
from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from table_context import extract_table_context, format_battlefield_line
from table_context.extractor import (
    read_active_seat,
    read_countdown,
    read_side_count,
    read_uno_alert,
)
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import GateConfig, analyze_rgb

CFG = json.loads((ROOT / "config/waydroid_buttons_1706x960.json").read_text(encoding="utf-8"))


def _rgb(path: Path) -> np.ndarray:
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"))


def hc(label: str | None, *, x: int = 100, y: int = 750, w: int = 80,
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


def _action_res(kind: str, *, x=None, y=None, color=None, selected="红3",
                scene="normal", selected_slot=0, hand_count=5) -> dict:
    if kind in ("P", "UP"):
        line = f"{kind} {x} {y}"
    elif kind in ("PC", "UPC"):
        line = f"{kind} {x} {y} {color}"
    elif kind == "C":
        line = f"C {color}"
    else:
        line = kind
    return {
        "scene": scene, "action_kind": kind, "action_line": line,
        "color": color, "x_norm": x, "y_norm": y,
        "hand_count": hand_count, "hand_cards": ["红3", "万能"],
        "top_card_label": "绿1", "effective_color": "G",
        "gate": {"scene": scene, "gate_operable": scene == "normal"},
        "decision": {"kind": kind, "color": color, "selected_card": selected,
                     "reason": "test", "flags": {"target_slot": selected_slot}},
    }


# ---------------------------------------------------------------------------
# Task 2: lightweight table context perception
# ---------------------------------------------------------------------------
def test_table_context_countdown_matches_all_gold43():
    rows = [json.loads(x) for x in
            (ROOT / "data/annotations/annotations.jsonl").read_text(encoding="utf-8").splitlines()
            if x.strip()]
    assert len(rows) == 43
    exact = 0
    for row in rows:
        rgb = _rgb(ROOT / row["image_path"])
        sec, text, dbg = read_countdown(rgb)
        truth = row.get("countdown_s")
        if truth in (None, "unknown"):
            assert sec is None
        else:
            assert sec is not None and text is not None, (row["image_id"], sec, truth, dbg)
            assert int(round(sec)) == int(truth), (row["image_id"], sec, truth, dbg)
            exact += 1
    assert exact == 41


def test_table_context_active_seat_and_side_counts_and_alerts():
    game = ROOT / "data/screenshots/game"
    expected_active = {"g06": "top", "g08": "right", "g09": "self",
                       "g31": "left", "g41": "left", "g43": "left"}
    for g, seat in expected_active.items():
        assert read_active_seat(_rgb(game / f"uno_duo_{g}.png"))[0] == seat
    # danger zone side opponent counts
    g38 = _rgb(game / "uno_duo_g38.png")
    assert read_side_count(g38, "left")[0] == 1
    assert read_side_count(g38, "right")[0] == 4
    f344 = _rgb(ROOT / "runs/agent_supervised_20261219_165642/frame_000344_rec.png")
    assert read_side_count(f344, "right")[0] == 1
    assert read_side_count(f344, "left")[0] == 3
    # UNO alert heuristic on/off
    assert read_uno_alert(g38, "left")[0] is True
    assert read_uno_alert(_rgb(game / "uno_duo_g09.png"), "left")[0] is False
    assert read_uno_alert(_rgb(game / "uno_duo_g09.png"), "right")[0] is False


@pytest.fixture(scope="module")
def tc_predictor():
    from tools.shadow_mode_waydroid import build_predictor
    return build_predictor("yolo", enable_table_context=True)


def test_teammate_hand_counts_gold_annotated(tc_predictor):
    game = ROOT / "data/screenshots/game"
    expected = {"g29": 6, "g30": 3, "g35": 3, "g38": 8,
                "g40": 5, "g41": 5, "g42": 8, "g43": 8}
    for g, n in expected.items():
        tm = tc_predictor._classify_teammate_hand(_rgb(game / f"uno_duo_{g}.png"))
        assert tm["count"] == n, (g, tm)
        assert len(tm["colors"]) == n
        assert all(c in ("R", "Y", "G", "B", "WILD") for c in tm["colors"])


def test_extract_table_context_full_shape_and_battlefield_line():
    rgb = _rgb(ROOT / "runs/agent_supervised_20261219_165642/frame_000256_rec.png")
    ctx = extract_table_context(rgb)
    for key in ("teammate_count", "teammate_cards", "teammate_colors",
                "left_opponent_count", "right_opponent_count",
                "left_uno_alert", "right_uno_alert", "active_seat",
                "countdown_s", "countdown_text"):
        assert key in ctx
    assert ctx["right_opponent_count"] == 1
    assert ctx["countdown_text"] == "01:46"
    line = format_battlefield_line({
        **ctx, "play_direction": "ccw", "next_opponent": "right",
        "prev_opponent": "left", "opponent_counts": {
            "left": ctx["left_opponent_count"], "right": ctx["right_opponent_count"]},
    })
    assert line.startswith("[战场] 逆时针") and "下家(右):1张!" in line and "余:01:46" in line


# ---------------------------------------------------------------------------
# Task 3: match tracker
# ---------------------------------------------------------------------------
def _feed(t: MatchTracker, seat: str, **kw):
    base = {"scene": "normal", "active_seat": seat, "right_count": 2,
            "left_count": 4, "teammate_count": 5, "hand_count": 3,
            "effective_color": "R", "top_card_label": "红5"}
    base.update(kw)
    return t.update(base)


def test_match_tracker_default_direction_and_antijitter():
    t = MatchTracker(confirm_frames=2)
    snap = t.snapshot()
    assert snap["play_direction"] == "ccw"
    assert snap["next_opponent"] == "right" and snap["prev_opponent"] == "left"
    # Single frame seat observation never commits (anti-jitter).
    _feed(t, "right")
    assert t.snapshot()["active_seat"] == "unknown"
    # Switching candidate resets streak; two consecutive frames commit.
    _feed(t, "left")
    _feed(t, "right")
    assert t.snapshot()["active_seat"] == "unknown"
    _feed(t, "right")
    assert t.snapshot()["active_seat"] == "right"
    assert t.snapshot()["turn_seq"] == 1


def test_match_tracker_lacks_color_inference_clear_and_reset():
    t = MatchTracker(confirm_frames=2)
    _feed(t, "self"); _feed(t, "self")
    _feed(t, "right"); _feed(t, "right")
    # right hand grows while facing colour R
    _feed(t, "right", right_count=3)
    _feed(t, "top", right_count=3); _feed(t, "top", right_count=3)
    snap = t.snapshot()
    assert snap["lacks_color"]["right"] == ["R"]
    assert snap["next_lacks_color"] == ["R"]
    assert snap["draw_events"] and snap["draw_events"][-1]["seat"] == "right"
    # right later plays a red card during its own turn -> evidence cleared
    _feed(t, "right", right_count=3)  # pending 1
    _feed(t, "right", right_count=3)  # commit right turn facing red
    _feed(t, "right", right_count=2, top_card_label="红7")  # plays red on its turn
    _feed(t, "top", right_count=2, top_card_label="红7")
    _feed(t, "top", right_count=2, top_card_label="红7")
    assert t.snapshot()["lacks_color"]["right"] == []
    # teammate draw inference & round_end reset
    _feed(t, "top", top_card_label="红8", teammate_count=6)
    _feed(t, "self", top_card_label="红8", teammate_count=6)
    _feed(t, "self", top_card_label="红8", teammate_count=6)
    assert t.snapshot()["teammate_lacks_color"] == ["R"]
    t.update({"scene": "round_end"})
    assert t.snapshot()["turn_seq"] == 0
    assert t.snapshot()["lacks_color"]["right"] == []


def test_match_tracker_reverse_direction_inference():
    t = MatchTracker(confirm_frames=2)
    for _ in range(2):
        _feed(t, "self", top_card_label="蓝Reverse", effective_color="B")
    for _ in range(2):
        _feed(t, "left", top_card_label="蓝Reverse", effective_color="B")
    snap = t.snapshot()
    assert snap["play_direction"] == "cw"
    assert snap["next_opponent"] == "left" and snap["prev_opponent"] == "right"


# ---------------------------------------------------------------------------
# Task 4: tactical scoring + Bug A float truth
# ---------------------------------------------------------------------------
def _base_state(**kw) -> GameState:
    d = dict(
        ui_state="normal", top_card="绿5", active_color="G", turn_owner="self",
        table_context_present=True, active_seat="self", play_direction="ccw",
        next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"right": 4, "left": 4},
        teammate_cards=["红1", "红2", "红3", "红4"], teammate_colors=["R", "R", "R", "R"], countdown_s=95,
    )
    d.update(kw)
    return GameState(**d)


def test_engine_float_truth_zero_floated_emits_D_even_for_legal_visual_card():
    st = GameState(
        ui_state="normal", top_card="绿5", active_color="G", turn_owner="self",
        hand_cards=[hc("绿7", floated=False), hc("红3", floated=False)],
    )
    d = decide(st)
    assert d.kind == "D" and d.reason == "no_legal_floated_draw"
    assert "官方手牌上浮" in d.strategy_reason
    # unresolved +2 auto-penalty remains wait N (system resolves), never draw D
    st2 = GameState(
        ui_state="normal", top_card="蓝+2", active_color="B", turn_owner="self",
        hand_cards=[hc("unknown", floated=False)],
        plus2_stack_active=None, auto_penalty_on_plus2=True,
    )
    d2 = decide(st2)
    assert d2.kind == "N" and d2.reason == "plus2_auto_penalty_wait"
    # settled +2 normal turn with zero floats -> D
    st3 = GameState(
        ui_state="normal", top_card="蓝+2", active_color="B", turn_owner="self",
        hand_cards=[hc("unknown", floated=False)], plus2_stack_active=False,
    )
    assert decide(st3).kind == "D"


def test_tactical_priority1_block_next_with_plus2_and_skip_order():
    st = _base_state(
        top_card="绿5", active_color="G",
        opponent_counts_by_seat={"right": 1, "left": 4},
        hand_cards=[hc("绿7", x=100), hc("绿+2", x=200),
                    hc("绿禁止", x=300), hc("万能+4", x=400)],
    )
    d = decide(st)
    assert d.selected_card == "绿+2" and d.reason == "opponent_block"
    assert "紧急阻击" in d.strategy_reason and "+2" in d.strategy_reason
    # without +2: Skip preferred over wild+4
    st2 = _base_state(
        top_card="绿5", active_color="G",
        opponent_counts_by_seat={"right": 1, "left": 4},
        hand_cards=[hc("绿7", x=100), hc("绿禁止", x=300), hc("万能+4", x=400)],
    )
    d2 = decide(st2)
    assert d2.selected_card == "绿禁止" and d2.reason == "opponent_block"


def test_tactical_next_missing_color_and_cross_color_block():
    st = _base_state(
        top_card="蓝5", active_color="B", opponent_counts_by_seat={"right": 1, "left": 4},
        opponent_lacks_color={"right": ["R"]},
        hand_cards=[hc("蓝9", x=100), hc("红5", x=200)],
    )
    d = decide(st)
    assert d.selected_card == "红5"
    assert d.reason == "tactical_next_missing_color"
    assert "缺色" in d.strategy_reason
    # no missing-colour card: different-colour same-number block
    st2 = _base_state(
        top_card="蓝5", active_color="B", opponent_counts_by_seat={"right": 1, "left": 4},
        hand_cards=[hc("蓝9", x=100), hc("红5", x=200)],
    )
    d2 = decide(st2)
    assert d2.selected_card == "红5" and d2.reason == "tactical_cross_color_block"


def test_tactical_priority2_teammate_setup_and_skip_avoid():
    st = _base_state(
        top_card="蓝5", active_color="B", opponent_counts_by_seat={"right": 4, "left": 4},
        teammate_cards=["黄1", "黄3"], teammate_colors=["Y", "Y"],
        hand_cards=[hc("蓝7", x=100), hc("万能", x=200)],
    )
    d = decide(st)
    assert d.kind in ("PC", "UPC") and d.selected_card == "万能" and d.color == "Y"
    assert "队友仅剩2张" in d.strategy_reason and "选黄" in d.strategy_reason
    # active colour already matches teammate majority: keep colour with number, save wild
    st_same = _base_state(
        top_card="黄5", active_color="Y", opponent_counts_by_seat={"right": 4, "left": 4},
        teammate_cards=["黄1", "黄3"], teammate_colors=["Y", "Y"],
        hand_cards=[hc("黄7", x=100), hc("万能", x=200), hc("黄9", x=300)],
    )
    ds = decide(st_same)
    assert ds.selected_card.startswith("黄")
    # explicit teammate colour via standalone C
    cs = _base_state(
        ui_state="color_select",
        teammate_cards=["黄1", "黄3"], teammate_colors=["Y", "Y"],
        hand_cards=[hc("红2", x=100, floated=None), hc("红3", x=200, floated=None)],
    )
    dc = decide(cs)
    assert dc.kind == "C" and dc.color == "Y"
    # avoid Skip when next_opponent is the teammate about to win
    st2 = _base_state(
        top_card="蓝5", active_color="B", next_opponent="top",
        opponent_counts_by_seat={"right": 4, "left": 4},
        teammate_cards=["红1", "红3"], teammate_colors=["R", "R"],
        hand_cards=[hc("蓝禁止", x=100), hc("蓝7", x=200)],
    )
    d2 = decide(st2)
    assert d2.selected_card == "蓝7"


def test_tactical_midgame_saves_functions_and_endgame_dumps_high_cards():
    st = _base_state(
        top_card="绿5", active_color="G",
        hand_cards=[hc("绿7", x=100), hc("绿+2", x=200),
                    hc("绿禁止", x=300), hc("万能", x=400)],
    )
    d = decide(st)
    assert d.selected_card == "绿7" and d.reason == "tactical_midgame_number"
    assert "保留功能牌" in d.strategy_reason
    end = _base_state(
        top_card="绿5", active_color="G", countdown_s=20,
        hand_cards=[hc("绿7", x=100), hc("绿+2", x=200), hc("万能", x=400)],
    )
    de = decide(end)
    assert de.selected_card == "万能" and de.reason == "stop_loss_high_card"
    assert "残局≤30秒" in de.strategy_reason
    # only floated legal cards are scored
    st3 = _base_state(
        top_card="绿5", active_color="G",
        hand_cards=[hc("绿9", x=100, floated=False), hc("绿7", x=200, floated=True)],
    )
    d3 = decide(st3)
    assert d3.selected_card == "绿7" and d3.flags.get("floated_only") is True


def test_tactical_draw_result_play_keep_unknown_and_wild():
    base = dict(
        ui_state="draw_result", top_card="红5", active_color="R",
        turn_owner="unknown", table_context_present=True, active_seat="self",
        next_opponent="right", prev_opponent="left",
        opponent_counts_by_seat={"right": 4, "left": 4},
        teammate_cards=["蓝1", "蓝2", "蓝3", "蓝4"], teammate_colors=["B", "B", "B", "B"], countdown_s=95,
    )
    hand = [hc("蓝2", x=100, floated=None), hc("绿3", x=200, floated=None),
            hc("红9", x=300, floated=None), hc("黄4", x=400, floated=None)]
    # legal number -> PLAY
    d = decide(GameState(**base, hand_cards=hand, drawn_card="红7"))
    assert d.kind == "DRAW_PLAY" and d.reason == "draw_result_tactical_number_play"
    assert d.strategy_reason
    # illegal number -> KEEP
    dk = decide(GameState(**{**base, "active_color": "B", "top_card": "蓝5"},
                          hand_cards=hand, drawn_card="红7"))
    assert dk.kind == "DRAW_KEEP" and dk.reason == "draw_result_drawn_card_not_legal"
    # unknown card fallback policies (auto/keep/play) configurable
    da = decide(GameState(**base, hand_cards=hand, drawn_card="unknown"))
    assert da.kind == "DRAW_KEEP" and da.reason == "draw_result_unknown_fallback_keep"
    dp = decide(GameState(**base, hand_cards=hand, drawn_card="unknown"),
                unknown_draw_policy="play")
    assert dp.kind == "DRAW_PLAY" and dp.reason == "draw_result_unknown_fallback_play"
    # endgame unknown leans play
    de = decide(GameState(**{**base, "countdown_s": 20}, hand_cards=hand,
                          drawn_card="unknown"))
    assert de.kind == "DRAW_PLAY"
    # wild drawn: endgame play; midgame abundant keep; teammate 1-2 feed colour
    dw = decide(GameState(**{**base, "countdown_s": 20}, hand_cards=hand,
                          drawn_card="万能"))
    assert dw.kind == "DRAW_PLAY" and dw.reason == "draw_result_tactical_stop_loss_wild"
    hand5 = hand + [hc("黄5", x=500, floated=None)]
    dk2 = decide(GameState(**base, hand_cards=hand5, drawn_card="万能"))
    assert dk2.kind == "DRAW_KEEP" and dk2.reason == "draw_result_tactical_midgame_save_wild"
    dt = decide(GameState(**{**base, "teammate_cards": ["蓝1", "蓝2"], "teammate_colors": ["B", "B"]},
                          hand_cards=hand, drawn_card="万能"))
    assert dt.kind == "DRAW_PLAY" and dt.reason == "draw_result_tactical_teammate_color"
    assert dt.color == "B"


# ---------------------------------------------------------------------------
# Task 1 Bug B/C + Task 5 runtime integration
# ---------------------------------------------------------------------------
def test_vision_gate_color_select_guards_real_frames():
    cfg = GateConfig(legacy_animation_draw_result=False)
    wheel = ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000505_f01.png"
    assert analyze_rgb(_rgb(wheel), cfg)["scene"] == "color_select"
    # 3D cube animation / high-panel card effect overlay must not become color_select
    for bad in (
        ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png",
        ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000137_f00.png",
    ):
        assert analyze_rgb(_rgb(bad), cfg)["scene"] != "color_select"


def test_executor_color_poll_defaults_and_standalone_c_takeover():
    cfg = ExecutorConfig()
    assert cfg.color_select_timeout_ms >= 2200.0
    assert cfg.color_select_poll_interval_ms <= 50.0

    clock, taps = FakeClock(), []
    ex = WaydroidExecutor(
        ExecutorConfig(color_select_timeout_ms=300, color_select_poll_interval_ms=40),
        tap_fn=lambda x, y: taps.append((x, y, round(clock.now, 4))),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    r = ex.execute(_action_res("PC", x=500, y=800, color="R", selected="万能"),
                   scene="normal", observation={"scene": "normal", "operable": True,
                                                "hand_count": 2, "top_card_label": "绿1"})
    assert r.status == "timeout" and r.blocked_reason == "popup_timeout:color_select"
    assert len(taps) == 2
    # Later single-frame color_select must immediately tap target colour despite
    # timeout lock / cooldown (independent C takeover).
    rc = ex.execute(_action_res("C", color="R", scene="color_select"),
                    scene="color_select")
    assert rc.status == "ok"
    rx, ry = norm_to_pixel(CFG["buttons"]["color_R"]["x_norm"],
                           CFG["buttons"]["color_R"]["y_norm"])
    assert (taps[-1][0], taps[-1][1]) == (rx, ry)

    # standalone C also bypasses post-action cooldown from a previous normal tap
    clock2, taps2 = FakeClock(), []
    ex2 = WaydroidExecutor(
        ExecutorConfig(), tap_fn=lambda x, y: taps2.append((x, y)),
        probe_fn=lambda: {"scene": "color_select"}, clock_fn=clock2,
        sleep_fn=clock2.sleep,
    )
    rp = ex2.execute(_action_res("P", x=500, y=800), scene="normal",
                     observation={"scene": "normal", "operable": True,
                                  "hand_count": 4, "top_card_label": "绿1"})
    assert rp.status == "ok"
    before = len(taps2)
    rc2 = ex2.execute(_action_res("C", color="B", scene="color_select"),
                      scene="color_select")
    assert rc2.status == "ok" and len(taps2) == before + 1


def test_agent_single_frame_color_select_c_takeover_dryrun(tmp_path):
    # Phase 7 P0-2: standalone C is only allowed inside the ownership window
    # armed by our own wild play (PC/UPC/DRAW_PLAY 万能/万能+4).
    def _base():
        return {
            "hand_count": 5, "hand_cards": ["红2", "红3"],
            "top_card_label": "蓝1", "effective_color": "B",
            "battlefield_line": "[战场] 逆时针 | 下家(右):4张 | 队友:5张[红2] | 上家(左):4张 | 余:02:00",
            "table_context": {},
        }

    class TwoFramePredictor:
        def __init__(self):
            self.i = 0

        def predict_rgb(self, rgb, timings=False):
            self.i += 1
            if self.i <= 2:
                return {
                    **_base(),
                    "scene": "normal", "action_kind": "PC",
                    "action_line": "PC 500 800", "color": "R",
                    "x_norm": 500, "y_norm": 800,
                    "gate": {"scene": "normal", "gate_operable": True},
                    "decision": {
                        "kind": "PC", "color": "R", "selected_card": "万能",
                        "x_norm": 500, "y_norm": 800,
                        "reason": "tactical_teammate_color",
                        "strategy_reason": "队友剩2张, 万能选红",
                        "flags": {"selected_color": "R"},
                    },
                    "strategy_reason": "队友剩2张, 万能选红",
                }
            return {
                **_base(),
                "scene": "color_select", "action_kind": "C", "action_line": "C R",
                "color": "R", "x_norm": None, "y_norm": None,
                "gate": {"scene": "color_select", "gate_operable": True},
                "decision": {
                    "kind": "C", "color": "R", "selected_card": None,
                    "reason": "color_select_dialog", "strategy_reason": "选红",
                    "flags": {},
                },
                "strategy_reason": "选红",
            }

    ex = WaydroidExecutor(build_executor_config("dry-run"),
                          probe_fn=lambda: {"scene": "color_select"})
    printed: list[str] = []
    summary = run_agent(
        predictor=TwoFramePredictor(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        executor=ex, mode="dry-run", out_dir=tmp_path, max_frames=3,
        print_fn=printed.append, write_replay=False,
    )
    assert summary["frames"] == 3
    assert summary["actual_taps"] == 0
    assert summary["recommendations"] >= 1 and summary["dry_run_plans"] == 2
    evs = [json.loads(x) for x in (tmp_path / "shadow_events.jsonl").read_text().splitlines()
           if x.strip()]
    cevs = [e for e in evs if e.get("action_kind") == "C"]
    assert cevs and cevs[0]["strategy_reason"] == "选红"
    # C without a prior self wild trigger must not execute (P0-2 rejection path).
    assert any("[战局]" in p for p in printed)
    assert any("[dry-run]" in p and "理由:" in p for p in printed)


def test_runtime_pipeline_phase3_fixes_on_real_saved_frames(tc_predictor):
    # Bug A: 170848 saved normal frame with zero floated cards -> D
    p434 = ROOT / "runs/agent_auto_20261219_170848/frame_000434_rec.png"
    tc_predictor.reset_stream_state()
    r = tc_predictor.predict_rgb(_rgb(p434), timings=True)
    assert r["scene"] == "normal" and r["action_kind"] == "D"
    assert r["float_gate_blocked"] is False
    assert r["strategy_reason"] and "官方手牌上浮" in r["strategy_reason"]
    assert r["battlefield_line"].startswith("[战场]")
    # 165642 f256: right=1 and +2 block
    p256 = ROOT / "runs/agent_supervised_20261219_165642/frame_000256_rec.png"
    tc_predictor.reset_stream_state()
    rt = tc_predictor.predict_rgb(_rgb(p256), timings=True)
    assert rt["table_context"]["right_opponent_count"] == 1
    assert rt["action_kind"] in ("P", "UP")
    assert "+2" in rt["decision"]["selected_card"]
    assert "阻击" in rt["strategy_reason"]
    assert rt["table_context"]["teammate_count"] == 4
    assert rt["table_context"]["countdown_s"] == 106
    # Bug B: real color_select wheel -> C command
    wheel = ROOT / "data/captures_track_a_v1/frames/r20261218_05/cap_000505_f01.png"
    tc_predictor.reset_stream_state()
    rw = tc_predictor.predict_rgb(_rgb(wheel), timings=True)
    assert rw["scene"] == "color_select" and rw["action_kind"] == "C"
    assert rw["color"] in ("R", "Y", "G", "B")
    # Bug C: all four real draw_result popup frames recognize non-unknown card
    cases = [
        ("agent_supervised_20261219_165642", 206, "红7"),
        ("agent_supervised_20261219_165642", 399, "红8"),
        ("agent_auto_20261219_170642", 58, "红7"),
        ("agent_auto_20261219_170848", 436, "黄8"),
    ]
    for run, fr, truth in cases:
        p = ROOT / "runs" / run / f"frame_{fr:06d}_rec.png"
        tc_predictor.reset_stream_state()
        rd = tc_predictor.predict_rgb(_rgb(p), timings=True)
        assert rd["scene"] == "draw_result"
        assert rd["drawn_card"] == truth
        assert rd["drawn_card_info"]["mode"] in ("synthetic_glyph", "tight_synthetic_glyph")
        assert rd["action_kind"] in ("DRAW_PLAY", "DRAW_KEEP")
        assert rd["decision"]["reason"].startswith("draw_result_tactical")
        assert rd["strategy_reason"]
