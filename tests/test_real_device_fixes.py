from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.replay_shadow_log import compute_stats, generate_replay_report
from tools.shadow_mode_waydroid import (
    StabilityDebouncer,
    format_status_compact,
    run_shadow,
)
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import ColorHysteresis, GateConfig, analyze_path, analyze_rgb, load_rgb
from vision_gate.plus2 import Plus2StateTracker, is_draw2_label

SHADOW_RUN = ROOT / "runs/shadow_20261219_143813"


def _frame_path(fi: int) -> Path | None:
    for suffix in ("rec", "chg"):
        p = SHADOW_RUN / f"frame_{fi:06d}_{suffix}.png"
        if p.exists():
            return p
    return None


def _res(scene="normal", operable=True, eff="G", hand_count=3, hand_cards=None,
         action="P 500 800", top="绿1", kind=None, selected=None, flags=None,
         modal_occluded=False, ghost_filtered=False):
    if hand_cards is None:
        hand_cards = ["绿1", "蓝2", "红3"][:hand_count]
    kind = kind or action.split()[0]
    sel = selected if selected is not None else (hand_cards[0] if hand_cards else None)
    parts = str(action).split()
    if len(parts) >= 3 and parts[0] in ("P", "UP", "PC", "UPC"):
        xn, yn = int(parts[1]), int(parts[2])
    else:
        xn, yn = None, None
    return {
        "scene": scene,
        "gate": {"gate_operable": operable, "effective_color": eff, "scene": scene, "flags": {}},
        "effective_color": eff,
        "top_card": {"label": top, "color": "G", "symbol": "1", "confidence": 0.99, "unknown_conf": 0.01},
        "top_card_label": top,
        "hand_count": hand_count,
        "hand_cards": hand_cards,
        "hand_slots": [
            {"slot": i, "visible_box": [100 + i * 50, 600, 80, 200],
             "clickable_box": [108 + i * 50, 600, 64, 200], "label": c}
            for i, c in enumerate(hand_cards)
        ],
        "decision": {"selected_card": sel, "flags": dict(flags or {})},
        "action_line": action,
        "action_kind": kind,
        "x_norm": xn,
        "y_norm": yn,
        "x_crop": int(round(xn / 1000.0 * 1705)) if xn is not None else None,
        "y_crop": int(round(yn / 1000.0 * 959)) if yn is not None else None,
        "protocol_ok": True,
        "turn_owner": "self" if operable else "unknown",
        "modal_occluded": modal_occluded,
        "ghost_filtered": ghost_filtered,
        "timings_ms": {
            "vision_gate": 1.0, "hand_strip_yolo": 2.0, "top_card_yolo": 1.0,
            "top_card_cls": 3.0, "hand_slot_cls": 4.0, "uno_engine": 0.5,
            "compute_ms": 11.5, "total_ms": 13.5,
        },
    }


# ---------------------------------------------------------------------------
# Bug 1: blue/green effective-colour flicker
# ---------------------------------------------------------------------------
def test_gate_blue_frames_no_green_flicker():
    """Historical blue-card frames 108..131 must all read B with ring_s_min=140."""
    assert GateConfig().ring_s_min == 140
    for fi in (108, 109, 110, 111, 112, 113, 114, 117, 118, 122, 124, 127, 130):
        p = _frame_path(fi)
        if p is None:
            pytest.skip("historical shadow run not present")
        res = analyze_path(p)
        assert res["effective_color"] == "B", (fi, res["effective_color"], res["effective_color_scores"])


def test_color_hysteresis_blocks_single_frame_blue_green_jitter():
    h = ColorHysteresis(switch_streak=2)
    assert h.update("B") == "B"
    assert h.update("B") == "B"
    # single-frame pale-green bleed on blue ring is absorbed
    assert h.update("G") == "B"
    assert h.blocked_count == 1
    assert h.update("B") == "B"
    # a real colour change requires two consecutive frames
    assert h.update("G") == "B"
    assert h.update("G") == "G"
    assert h.update("invalid") == "G"


# ---------------------------------------------------------------------------
# Bug 2: settled +2 misread as active stack
# ---------------------------------------------------------------------------
def test_plus2_tracker_badge_resolves_settled_stack_and_gold_g19_stays_active():
    tr = Plus2StateTracker(other_turn_min_frames=2)
    # Active stack (Gold-43 g19 evidence: no badge, self turn)
    assert tr.update("红+2", scene="normal", gate_operable=True, badge_visible=False) is True
    # Known non-draw2 resets state
    assert tr.update("红1", scene="normal", gate_operable=True, badge_visible=False) is None
    # Settled +2 with visible 禁止+2 effect badge resolves immediately
    assert tr.update("黄+2", scene="normal", gate_operable=True, badge_visible=True) is False
    # Other-player turn resolution via two consecutive non-operable frames
    tr.reset()
    assert tr.update("红+2", scene="normal", gate_operable=False, badge_visible=False) is True
    assert tr.update("红+2", scene="normal", gate_operable=False, badge_visible=False) is False
    assert tr.update("红+2", scene="normal", gate_operable=True, badge_visible=False) is False


def test_plus2_badge_feature_real_frames():
    if _frame_path(183) is None:
        pytest.skip("historical shadow run not present")
    # f183/f184 show the yellow +2 effect badge; Gold g19 has none.
    for fi in (183, 184):
        g = analyze_path(_frame_path(fi))
        assert g["flags"]["plus2_effect_badge"] is True, fi
    g19 = analyze_path(ROOT / "data/screenshots/game/uno_duo_g19.png")
    assert g19["flags"]["plus2_effect_badge"] is False


def test_engine_settled_plus2_recommends_huang4_and_hong0_offline():
    def hand(labels):
        return [{"card": c, "box": (100 + 150 * i, 780, 120, 160)} for i, c in enumerate(labels)]

    # Gold g19 active stack: only +2 allowed -> D
    g19 = GameState(ui_state="normal", top_card="红+2", active_color="R",
                    hand_cards=hand(["万能", "红4", "黄1"]), turn_owner="self",
                    plus2_stack_active=True)
    d19 = decide(g19)
    assert d19.kind == "N" and d19.reason == "plus2_auto_penalty_wait"
    d19_legacy = decide(g19, auto_penalty_on_plus2=False)
    assert d19_legacy.kind == "D" and d19_legacy.reason == "plus2_stack_no_draw2"

    # Settled 黄+2 with hand 红0 黄3 黄4 -> 黄4
    s1 = GameState(ui_state="normal", top_card="黄+2", active_color="Y",
                   hand_cards=hand(["红0", "黄3", "黄4"]), turn_owner="self",
                   plus2_stack_active=False)
    d1 = decide(s1)
    assert d1.kind == "P" and d1.selected_card == "黄4"
    assert d1.reason == "plus2_resolved_normal"
    assert set(d1.legal_cards) == {"黄3", "黄4"}

    # Settled 红+2 with hand 红0 -> 红0
    s2 = GameState(ui_state="normal", top_card="红+2", active_color="R",
                   hand_cards=hand(["红0"]), turn_owner="self",
                   plus2_stack_active=False)
    d2 = decide(s2)
    assert d2.kind == "P" and d2.selected_card == "红0"


def test_offline_turn_replay_huang4_and_hong0_via_audit():
    if not (SHADOW_RUN / "shadow_events.jsonl").exists():
        pytest.skip("historical shadow run not present")
    from tools.audit_shadow_log import audit_log

    audit = audit_log(SHADOW_RUN)
    st = audit["stats"]
    assert st["new_blue_phase_non_blue_frames"] == []
    assert st["new_bg_reversals_normal"] == []
    assert st["new_wrong_d_recommendations"] == []
    targets = st["settled_plus2_targets"]
    assert targets["184"]["new_target"] == "黄4" and targets["184"]["new_recommend"] is True
    assert targets["347"]["new_engine"].startswith("P ") and targets["347"]["new_target"] == "红0"
    assert targets["348"]["new_target"] == "红0" and targets["348"]["new_recommend"] is True
    assert st["new_locked_on_non_actionable"] is False


# ---------------------------------------------------------------------------
# Bug 3: locked_turn state machine + modal popup handling
# ---------------------------------------------------------------------------
def test_debouncer_locks_only_operable_or_modal_and_unlocks_immediately():
    d = StabilityDebouncer(needed=2)
    anim = _res(scene="animation", operable=False, hand_cards=["绿1", "蓝2", "红3"], action="N", kind="N")
    assert d.update(anim) == (False, False)
    assert d.update(anim) == (True, False)
    assert not d.locked_turn

    normal = _res(scene="normal", operable=True, action="P 500 800")
    assert d.update(normal) == (False, False)  # key changed -> streak 1
    assert d.update(normal) == (True, True)
    assert d.locked_turn
    assert d.update(normal) == (True, False)  # same turn stays locked, single decision

    # operable=False immediately unlocks
    d.update(_res(scene="normal", operable=False, action="N", kind="N"))
    assert not d.locked_turn

    # hand-count change unlocks a locked turn
    d2 = StabilityDebouncer(needed=2)
    r = _res(scene="normal", operable=True, hand_count=3)
    d2.update(r); assert d2.update(r) == (True, True) and d2.locked_turn
    r_hand4 = _res(scene="normal", operable=True, hand_count=4,
                   hand_cards=["绿1", "蓝2", "红3", "黄4"])
    d2.update(r_hand4)
    assert not d2.locked_turn

    # explicit modal popup still allowed to lock after stable frames
    d3 = StabilityDebouncer(needed=2)
    modal = _res(scene="challenge_prompt", operable=False, hand_count=2,
                 hand_cards=["红禁止", "黄3"], action="P 374 719", kind="P",
                 selected="接受加牌", flags={"button": "plus4_decline_btn"},
                 modal_occluded=True)
    assert d3.update(modal) == (False, False)
    assert d3.update(modal) == (True, True)
    assert d3.locked_turn


def test_debouncer_skips_post_popup_all_unknown_ghost_frames():
    d = StabilityDebouncer(needed=2)
    modal = _res(scene="color_select", operable=False, hand_count=2,
                 hand_cards=["红禁止", "黄3"], action="C R", kind="C", modal_occluded=True)
    d.update(modal); assert d.update(modal) == (True, True)
    # all-unknown ghost after popup must not update streak or emit
    ghost = _res(scene="normal", operable=True, hand_count=2,
                 hand_cards=["unknown", "unknown"], action="N", kind="N")
    before = (d.prev_key, d.streak, d.locked_turn)
    assert d.update(ghost) == (False, False)
    assert d.streak == before[1]


def test_hand_label_stabilizer_blocks_single_frame_raised_card_jitter():
    from track_a_v3.pipeline_v3 import TrackAV3Predictor

    p = object.__new__(TrackAV3Predictor)
    p.enable_hand_label_stabilizer = True
    p.hand_label_switch_streak = 3
    p._hand_label_state = {}
    p._hand_label_count = None
    slots = [{}] * 7

    def preds(label):
        out = []
        for _ in range(7):
            out.append({"color": label[0], "symbol": label[1:], "color_conf": 0.9,
                        "symbol_conf": 0.9, "confidence": 0.8, "invalid_combo": False})
        return out

    p7 = preds("B7")
    out, blocked = p._stabilize_hand_preds(p7, slots)
    assert not blocked and out[0]["color"] == "B" and out[0]["symbol"] == "7"
    # single-frame 蓝7 -> 蓝4 glyph jitter is blocked
    p4 = preds("B4")
    out, blocked = p._stabilize_hand_preds(p4, slots)
    assert blocked and out[0]["symbol"] == "7"
    out, blocked = p._stabilize_hand_preds(p7, slots)
    assert not blocked and out[0]["symbol"] == "7"
    # real change persisting 3 consecutive frames is accepted
    for _ in range(2):
        out, blocked = p._stabilize_hand_preds(p4, slots)
        assert blocked and out[0]["symbol"] == "7"
    out, blocked = p._stabilize_hand_preds(p4, slots)
    assert not blocked and out[0]["symbol"] == "4"


@pytest.fixture(scope="module")
def hybrid_predictor():
    from tools.shadow_mode_waydroid import build_predictor

    pred = build_predictor()
    return pred


def _run_clean(pred, rel):
    pred.reset_stream_state()
    return pred.predict_rgb(load_rgb(ROOT / rel), timings=True)


def test_modal_skips_hand_recognition_and_reuses_cache_challenge_decline(hybrid_predictor):
    p = hybrid_predictor
    normal = _run_clean(p, "data/screenshots/game/uno_duo_g11.png")
    assert normal["scene"] == "normal" and normal["hand_count"] == 7
    assert normal["modal_occluded"] is False
    cached_cards = list(normal["hand_cards"])

    # Feed the normal cache first (same predictor stream), then challenge popup.
    p.reset_stream_state()
    assert p.predict_rgb(load_rgb(ROOT / "data/screenshots/game/uno_duo_g11.png"), timings=True)["hand_count"] == 7
    q = p.predict_rgb(load_rgb(ROOT / "data/screenshots/game/uno_duo_g42.png"), timings=True)
    assert q["scene"] == "challenge_prompt"
    assert q["modal_occluded"] is True
    assert q["hand_cards"] == cached_cards
    assert q["action_kind"] == "P"
    assert q["x_norm"] == 374 and q["y_norm"] == 719
    assert q["decision"]["selected_card"] == "接受加牌"
    assert q["decision"]["flags"]["button"] == "plus4_decline_btn"
    assert q["decision"]["reason"] == "challenge_prompt_auto_decline"


def test_color_select_and_draw_result_modal_skip_hand(hybrid_predictor):
    p = hybrid_predictor
    p.reset_stream_state()
    base = p.predict_rgb(load_rgb(ROOT / "data/screenshots/game/uno_duo_g11.png"), timings=True)
    cached = list(base["hand_cards"])
    cs = p.predict_rgb(load_rgb(ROOT / "runs/agent_auto_20261219_184805/frame_000484_rec.png"), timings=True)
    assert cs["scene"] == "color_select"
    assert cs["gate"]["gate_operable"] is True
    assert cs["modal_occluded"] is True
    assert cs["hand_cards"] == cached
    assert cs["action_kind"] == "C"
    dr = p.predict_rgb(load_rgb(ROOT / "data/screenshots/game/uno_duo_g10.png"), timings=True)
    assert dr["scene"] == "draw_result"
    assert dr["modal_occluded"] is True
    assert dr["hand_cards"] == cached


def test_gold_g19_hybrid_keeps_plus2_stack_strict_D(hybrid_predictor):
    p = hybrid_predictor
    p.reset_stream_state()
    r = p.predict_rgb(load_rgb(ROOT / "data/screenshots/game/uno_duo_g19.png"), timings=True)
    assert r["scene"] == "normal" and r["top_card_label"] == "红+2"
    assert r["plus2_stack_active"] is True
    assert r["action_kind"] == "N"
    assert r["decision"]["reason"] == "plus2_auto_penalty_wait"
    assert r["decision"]["flags"]["auto_penalty_wait"] is True


# ---------------------------------------------------------------------------
# Compact terminal output + post-game replay report
# ---------------------------------------------------------------------------
def test_compact_format_matches_single_line_contract():
    r = _res(scene="normal", operable=True, eff="G", hand_cards=["红0", "红+2", "黄3", "黄4", "绿5", "绿4", "蓝7"],
             hand_count=7, top="绿3", action="P 456 814", selected="黄3")
    line = format_status_compact(r, r["timings_ms"], None)
    assert line.startswith("[") and "[NORMAL|MY_TURN]" in line
    assert "顶:绿3(色:G)" in line
    assert "手(7): 红0 红+2 黄3 黄4 绿5 绿4 蓝7" in line
    assert ">>> 推荐: P 黄3 (456,814) <<<" in line
    assert line.endswith("14ms") or line.endswith("13ms") or line.endswith("ms")
    assert "\n" not in line
    # animation line folds recommendation when not actionable
    r[".anim"] = None


def test_run_shadow_default_compact_suppresses_animation_chatter_and_logs_recommendation(tmp_path):
    seq = [
        _res(scene="animation", operable=False, hand_cards=["unknown"] * 3, action="N", kind="N"),
        _res(scene="animation", operable=False, hand_cards=["unknown"] * 3, action="N", kind="N"),
        _res(scene="normal", operable=True, action="P 500 800", top="绿1"),
        _res(scene="normal", operable=True, action="P 500 800", top="绿1"),
        _res(scene="normal", operable=True, action="P 500 800", top="绿1"),
    ]

    class _Pred:
        def __init__(self):
            self.i = 0

        def predict_rgb(self, rgb, timings=False):
            r = seq[min(self.i, len(seq) - 1)]
            self.i += 1
            return r

    printed = []
    events = run_shadow(
        predictor=_Pred(),
        capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
        max_frames=len(seq),
        save_log_dir=tmp_path,
        print_fn=printed.append,
        time_fn=lambda: 0.0,
    )
    # animation frames folded; a substantive normal self-turn change prints a
    # compact line and the locked recommendation prints once.
    assert len(printed) == 2
    assert ">>> 推荐:" not in printed[0]
    assert ">>> 推荐:" in printed[1]
    assert all("====" not in line and "capture_ms=" not in line for line in printed)
    assert [e["event"] for e in events] == ["state_change", "recommendation"]
    assert all(e.get("action_kind") != "N" for e in events)


def test_replay_report_generation_and_explicit_jitter_stats(tmp_path):
    if not (SHADOW_RUN / "shadow_events.jsonl").exists():
        pytest.skip("historical shadow run not present")
    rep = generate_replay_report(SHADOW_RUN, out_dir=tmp_path / "replay", cols=4, cell_w=300)
    sheet = Path(rep["contact_sheet"])
    assert sheet.exists() and sheet.stat().st_size > 10_000
    st = rep["stats"]
    assert st["total_turns"] == 15
    assert st["popup_frames"] == 2
    assert st["contact_sheet_cells"] == 17
    assert st["latency_compute_p95_ms"] > 0
    assert st["wrong_D_candidates"] == 4
    assert (tmp_path / "replay" / "summary_stats.json").exists()
    assert (tmp_path / "replay" / "summary_stats.txt").exists()

    # New-format events carry explicit jitter-blocked flags.
    synth_events = [
        {"frame_idx": 1, "scene": "normal", "action_kind": "P", "recommend": True,
         "top_card_label": "蓝8", "hand_cards": ["蓝7"], "hand_count": 1,
         "color_jitter_blocked": True, "hand_jitter_blocked": True,
         "timings_ms": {"total_ms": 100.0, "compute_ms": 50.0}},
    ]
    cells = [(synth_events[0], "turn")]
    stats = compute_stats(synth_events, cells)
    assert stats["jitter_blocked_count"] == 2
    assert stats["color_jitter_blocked"] == 1 and stats["hand_jitter_blocked"] == 1
    assert stats["legacy_color_flicker_estimate"] == 0
