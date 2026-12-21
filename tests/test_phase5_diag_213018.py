"""Phase 5 forensic regression tests built on real runs 212333/212805/213018.

Read-only over historical run artifacts and frozen fixtures; no device access.
Covers:
  * 213018 f144 万能+4 3D four-cube color selector (gate + executor inline poll
    + context-gated predictor promotion);
  * 213018 f55/f80/f144 wild color scoring (own majority Y vs green fallback);
  * six post-play false-D windows (212333/212805/213018) + legitimate D;
  * 212805 f229-260 +2 stack stall resolved by float truth;
  * 213018 f260-302 anemic hand unparsed stall (partial unknown with floats);
  * teammate hand box duplicate NMS / real dense-fan count preservation.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor, norm_to_pixel
from tools.shadow_mode_waydroid import StabilityDebouncer, build_predictor
from track_a_v3.pipeline_v3 import TrackAV3Predictor, resolve_plus2_by_float_truth
from uno_engine.engine import _tactical_context, choose_color_with_reason, decide
from uno_engine.state import GameState, parse_hand
from vision_gate.gate import GateConfig, analyze_rgb, load_rgb

ROOT = Path(__file__).resolve().parents[1]
RUNS = {
    "212333": ROOT / "runs/agent_auto_20261219_212333",
    "212805": ROOT / "runs/agent_auto_20261219_212805",
    "213018": ROOT / "runs/agent_auto_20261219_213018",
}
REC144 = RUNS["213018"] / "frame_000144_rec.png"
TIMEOUT144 = RUNS["213018"] / "frame_000144_timeout.png"
CAP312 = ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png"
CAP313 = ROOT / "data/captures_track_a_v1/frames/r20261218_04/cap_000313_f01.png"
CAP119 = ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000119_f02.png"
CAP120 = ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000120_f03.png"
CAP077 = ROOT / "data/captures_track_a_v1/frames/r20261218_02/cap_000077_f00.png"
G14 = ROOT / "data/screenshots/game/uno_duo_g14.png"
G42 = ROOT / "data/screenshots/game/uno_duo_g42.png"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))


@pytest.fixture(scope="module")
def predictor():
    pred = build_predictor("yolo", enable_table_context=True)
    yield pred
    try:
        pred.reset_stream_state()
    except Exception:
        pass


def _audit(run: str) -> list[dict]:
    p = RUNS[run] / "agent_audit.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def _events(run: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    p = RUNS[run] / "shadow_events.jsonl"
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        ev = json.loads(line)
        if ev.get("frame_idx") is not None:
            out[int(ev["frame_idx"])] = ev
    return out


def _taps(run: str) -> list[dict]:
    p = RUNS[run] / "taps.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def _box_iou(a: list[int], b: list[int]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix1, iy1 = max(ax, bx), max(ay, by)
    ix2, iy2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = float((ix2 - ix1) * (iy2 - iy1))
    return inter / float(aw * ah + bw * bh - inter)


# ---------------------------------------------------------------------------
# Task 1: 213018 f144 timeout frame is a 3D four-cube selector, not flat wheel
# ---------------------------------------------------------------------------
def test_f144_timeout_gate_measures_3d_cube_and_keeps_scene_clean():
    cfg = GateConfig(legacy_animation_draw_result=False)
    res = analyze_rgb(load_rgb(TIMEOUT144), cfg)
    f = res["features"]
    # Existing gate scene semantics stay untouched (offline r02/Gold-43 safe):
    # only the explicit candidate + context-gated consumers act on it.
    assert res["scene"] != "color_select"
    assert res["cube_color_select_candidate"] is True
    assert f["wheel_red_shape_ok"] is False          # old flat-fan check rejects
    assert f["wheel_cube_shape_ok"] is True
    assert abs(f["wheel_red_aspect"] - 1.867) < 0.01
    assert abs(f["wheel_red_solidity"] - 0.783) < 0.01
    assert f["wheel_red_area"] == 36067
    assert abs(f["wheel_red_cx"] - 872.7) < 0.5
    assert abs(f["wheel_red_cy"] - 563.1) < 0.5
    assert f["wheel_color_pixels"] == {"R": 36035, "Y": 23404, "G": 16086, "B": 35881}
    assert f["ring_strip_count"] == 816
    assert f["panel_count"] == 9554
    # Negatives stay animation: no self ring (g14) / flat obstruction (cap77).
    for path in (G14, CAP077):
        neg = analyze_rgb(load_rgb(path), cfg)
        assert neg["cube_color_select_candidate"] is False
    # Historical captures are cube-shaped candidates too, but scene remains
    # unchanged (standalone regression frames cap312/313, r02 cap119/120).
    for path in (CAP312, CAP313, CAP119, CAP120):
        r = analyze_rgb(load_rgb(path), cfg)
        assert r["scene"] != "color_select"
        assert r["cube_color_select_candidate"] is True


def test_f144_predictor_promotes_cube_only_when_armed_after_own_wild_play(predictor):
    predictor.reset_stream_state()
    rec = predictor.predict_rgb(load_rgb(REC144))
    assert rec["action_kind"] == "PC"
    assert rec["decision"]["selected_card"] == "万能+4"

    # Unarmed standalone cube frames (cap313) must remain non-color_select so
    # Gold-43 / r02 semantics do not change.
    predictor.reset_stream_state()
    neg = predictor.predict_rgb(load_rgb(CAP313))
    assert neg["scene"] != "color_select"
    assert neg["action_kind"] != "C"
    assert not (neg["decision"].get("flags") or {}).get("cube_color_selector_override")

    # Context-gated promotion: own PC 万能+4 recommendation then timeout frame.
    predictor.reset_stream_state()
    _ = predictor.predict_rgb(load_rgb(REC144))
    predictor.arm_color_select_expectation(frames=12)
    t = predictor.predict_rgb(load_rgb(TIMEOUT144))
    assert t["scene"] == "color_select"
    assert t["gate"]["gate_operable"] is True
    assert t["action_kind"] == "C"
    assert t["action_line"] == "C Y"
    assert t["color"] == "Y"
    assert (t["decision"].get("flags") or {}).get("cube_color_selector_override") is True
    assert (t["decision"].get("flags") or {}).get("color_reason") == "tactical_color_balance"
    assert t["hand_cards"] == ["黄3", "黄6", "黄8"]
    predictor.reset_stream_state()


def test_executor_inline_poll_recognizes_f144_cube_and_taps_color():
    clock = FakeClock()
    taps: list[tuple[int, int]] = []
    rgb = load_rgb(TIMEOUT144)
    normal_rgb = np.zeros_like(rgb)
    closed = {"v": False}
    cube_y_px = norm_to_pixel(572, 450)
    def _tap(x, y):
        taps.append((x, y))
        if (x, y) == cube_y_px:
            closed["v"] = True
    ex = WaydroidExecutor(
        ExecutorConfig(color_select_timeout_ms=120.0,
                       color_select_poll_interval_ms=40.0),
        tap_fn=_tap,
        capture_fn=lambda: normal_rgb if closed["v"] else rgb,
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    action = {
        "kind": "PC", "x_norm": 432, "y_norm": 821, "color": "Y",
        "line": "PC 432 821 Y", "flags": {"target_slot": 0},
        "selected_card": "万能+4", "scene": "normal", "gate_operable": True,
        "effective_color": "B", "hand_count": 4,
        "hand_cards": ["万能+4", "黄3", "黄6", "黄8"],
        "floated_count": 1, "top_card_label": "万能+4",
    }
    res = ex.execute(action, scene="normal")
    assert res.status == "ok", res.as_dict()
    assert res.blocked_reason == ""
    assert len(taps) == 3
    assert [t["role"] for t in res.taps] == ["hand_card", "hand_card", "color_Y"]
    # Phase 8: centered 3D cube Y face (572,450) -> pixel (975,432), not the
    # flat-wheel color_Y (951,505); flat wheel config remains unchanged.
    assert taps[-1] == cube_y_px
    assert clock.now < 1.0  # no 3.2s popup timeout wait


# ---------------------------------------------------------------------------
# Task 4: f55/f80/f144 color scoring + teammate count integrity
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("run,frame,expected", [
    ("213018", 55, "Y"),
    ("213018", 80, "Y"),
    ("213018", 144, "Y"),
    ("212805", 36, "B"),
])
def test_wild_color_scoring_uses_single_teammate_source_and_own_majority(run, frame, expected):
    ev = _events(run)[frame]
    tc_raw = copy.deepcopy(ev["table_context"])
    tc = copy.deepcopy(tc_raw)
    st = GameState.from_dict({
        "ui_state": "color_select",
        "top_card": ev["top_card_label"],
        "effective_color": ev["effective_color"],
        "hand_cards": ev["hand_cards"],
        "turn_owner": "self",
        "table_context_present": True,
        "table_context": tc,
    })
    hand, _bad = parse_hand(st.hand_cards)
    color, reason, counts = choose_color_with_reason(st, hand)
    assert color == expected
    assert reason == "tactical_color_balance"
    ctx = _tactical_context(st)
    # Previously teammate colors were appended 3x (21 entries); now exactly
    # the single authoritative table-context list.
    assert ctx["teammate_colors"] == tc_raw["teammate_colors"]
    assert len(ctx["teammate_colors"]) == len(tc_raw["teammate_colors"])
    if frame in (55, 80, 144):
        # Historical run evidence: old bug picked active green (f55/f80) or
        # blue (f144) via active_color_fallback although own hand was 3 yellow
        # / 0 green.
        assert ev["color"] == ("B" if frame == 144 else "G")
        assert ev["color_reason"] == "active_color_fallback"
        assert ev["color_counts"] == {"R": 0, "B": 0, "G": 0, "Y": 3}
        assert counts["Y"] == 3 and counts["G"] == 0


def test_teammate_box_dedupe_and_dense_fan_counts(predictor):
    # f144 event had 12 boxes with two duplicate/bridge detections.
    ev144 = _events("213018")[144]
    boxes144 = ev144["table_context"]["debug"]["teammate"]["boxes"]
    assert len(boxes144) == 12
    assert max(_box_iou(boxes144[i], boxes144[j])
               for i in range(len(boxes144)) for j in range(i + 1, len(boxes144))) >= 0.45
    ded144 = TrackAV3Predictor._dedupe_teammate_boxes([(b, 1.0) for b in boxes144])
    assert len(ded144) == 10
    assert max((_box_iou(ded144[i], ded144[j])
                for i in range(len(ded144)) for j in range(i + 1, len(ded144))),
               default=0.0) < 0.45

    # Raw timeout.png clean detector sees the raised leftmost card: 11 real.
    tc_timeout = predictor._classify_teammate_hand(load_rgb(TIMEOUT144))
    assert tc_timeout["count"] == 11
    assert tc_timeout["boxes"][0][0] == 793

    # Real dense fans (f348 15, f366 14, f420 18) must NOT be shrunk by NMS.
    for frame, n in ((348, 15), (366, 14), (420, 18)):
        ev = _events("213018")[frame]
        boxes = ev["table_context"]["debug"]["teammate"]["boxes"]
        assert len(boxes) == n
        assert ev["table_context"]["teammate_count"] == n
        max_iou = max(_box_iou(boxes[i], boxes[j])
                      for i in range(n) for j in range(i + 1, n))
        assert max_iou < 0.45  # real fan spacing, not duplicate boxes
        ded = TrackAV3Predictor._dedupe_teammate_boxes([(b, 1.0) for b in boxes])
        assert len(ded) == n

    # Frozen Gold-42 regression: 8/8 unchanged.
    g42 = predictor._classify_teammate_hand(load_rgb(G42))
    assert g42["count"] == 8


# ---------------------------------------------------------------------------
# Task 2: six post-play false-D windows + legitimate D preservation
# ---------------------------------------------------------------------------
def _row_to_res(row: dict, ev: dict | None, selected: str | None,
                color: str | None = None) -> dict:
    flags = {
        "floated_count": row["floated_count"],
        "plus2_stack_active": row["plus2_stack_active"],
    }
    return {
        "scene": row["scene"],
        "gate": {"gate_operable": row["gate_operable"], "scene": row["scene"]},
        "effective_color": row["effective_color"],
        "effective_color_raw": row.get("effective_color_raw", row["effective_color"]),
        "hand_count": row["hand_count"],
        "floated_count": row["floated_count"],
        "plus2_stack_active": row["plus2_stack_active"],
        "top_card_label": row["top_card_label"],
        "action_kind": row["action_kind"],
        "hand_cards": (ev or {}).get("hand_cards") or [],
        "color": color if row["action_kind"] == "C" else None,
        "decision": {
            "kind": row["action_kind"],
            "reason": row["reason"],
            "selected_card": selected,
            "flags": flags,
        },
        "ghost_filtered": False,
        "modal_occluded": False,
    }


def _replay_window(run: str, start: int, end: int, *, lead: int = 6,
                   guard_ms: float = 4500.0, cadence_s: float = 0.3) -> list[tuple[int, str]]:
    """Replay real audit rows through StabilityDebouncer with tap timings."""
    clock = FakeClock()
    deb = StabilityDebouncer(needed=2, clock=clock,
                             post_play_draw_guard_ms=guard_ms)
    rows = [r for r in _audit(run) if start - lead <= r["frame_idx"] <= end]
    events = _events(run)
    taps = _taps(run)
    recs: list[tuple[int, str]] = []
    carry_sel: str | None = None
    carry_color: str | None = None
    for i, row in enumerate(rows):
        if i:
            clock.sleep(cadence_s)
        ev = events.get(row["frame_idx"])
        if ev is not None:
            carry_sel = ev.get("target_card")
            carry_color = ev.get("color")
        kind = row["action_kind"]
        sel = carry_sel if kind in ("P", "UP", "PC", "UPC", "DRAW_PLAY") else None
        res = _row_to_res(row, ev, sel, carry_color if kind == "C" else None)
        _stable, rec = deb.update(res)
        in_window = start <= row["frame_idx"] <= end
        if rec and in_window:
            recs.append((row["frame_idx"], kind))
        if rec:
            frame_taps = [t for t in taps
                          if t.get("frame_idx") == row["frame_idx"]
                          and t.get("action_kind") == kind]
            if frame_taps and kind in ("P", "UP", "PC", "UPC", "DRAW_PLAY"):
                span = max(t["mono"] for t in frame_taps) - min(t["mono"] for t in frame_taps)
                if span > 0:
                    clock.sleep(span)
                deb.note_play_completed(res)
    return recs


@pytest.mark.parametrize("run,start,end,play_kind,allowed_d_frames", [
    ("212333", 115, 125, "P", []),
    ("212333", 208, 218, "UP", []),
    ("212805", 36, 48, "PC", []),
    ("212805", 308, 338, "P", [335]),  # legitimate no-legal D after top changed
    ("213018", 55, 68, "PC", []),
    ("213018", 80, 93, "PC", []),
])
def test_post_play_tail_never_emits_fake_d(run, start, end, play_kind, allowed_d_frames):
    recs = _replay_window(run, start, end)
    assert any(f == start and k == play_kind for f, k in recs), recs
    d_frames = [f for f, k in recs if k == "D"]
    assert d_frames == allowed_d_frames


def test_213018_f348_legitimate_d_not_blocked():
    recs = _replay_window("213018", 343, 352)
    assert [f for f, k in recs if k == "D"] == [348]


def test_guard_is_active_mechanism_and_true_d_fires_under_one_second():
    # Without guard the f122 tail D would re-emit; with default guard it does not.
    with_guard = _replay_window("212333", 115, 125)
    without = _replay_window("212333", 115, 125, guard_ms=0.0)
    assert 122 not in [f for f, k in with_guard if k == "D"]
    assert 122 in [f for f, k in without if k == "D"]

    # Ordinary no-legal-card D (guard inactive, top known, 0 floated) emits on
    # the second consecutive frame ~0.3s later, well inside 1s.
    clock = FakeClock()
    deb = StabilityDebouncer(needed=2, clock=clock)
    row = {
        "scene": "normal", "gate_operable": True,
        "effective_color": "Y", "effective_color_raw": "Y",
        "hand_count": 3, "floated_count": 0, "plus2_stack_active": None,
        "top_card_label": "红0", "action_kind": "D",
        "reason": "no_legal_play_draw",
    }
    res = _row_to_res(row, None, None)
    assert deb.update(res) == (False, False)
    clock.sleep(0.3)
    assert deb.update(res) == (True, True)
    assert clock.now < 1.0


# ---------------------------------------------------------------------------
# Task 3: true stalls — 212805 +2 float truth; 213018 partial unknown / +4 wait
# ---------------------------------------------------------------------------
def test_212805_plus2_stall_resolved_by_float_truth_and_plays_red4():
    rows = [r for r in _audit("212805") if 229 <= r["frame_idx"] <= 260]
    assert len(rows) == 32
    assert all(
        r["scene"] == "normal" and r["gate_operable"] is True
        and r["top_card_label"] == "红+2" and r["floated_count"] == 3
        and r["plus2_stack_active"] is True
        and r["reason"] == "plus2_auto_penalty_wait"
        for r in rows
    )
    labels = _events("212805")[265]["hand_cards"]
    assert labels == ["红1", "红4", "红4", "黄1", "绿Reverse", "蓝9", "蓝禁止"]
    slots = [
        {"label": label, "card": label, "box": [600 + i * 55, 780, 50, 150],
         "is_floated": i < 3}
        for i, label in enumerate(labels)
    ]
    active, resolved = resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=3, slots=slots,
    )
    assert (active, resolved) == (False, True)
    # Non-operable frames (f261-263) must not override; tracker settles itself.
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=False, gate_scene="normal",
        floated_count=3, slots=slots,
    ) == (True, False)
    # Zero floated evidence also must not override.
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=0, slots=[{**s, "is_floated": False} for s in slots],
    ) == (True, False)
    # Faithful engine state with resolved +2 plays a red floated card (not N).
    st = GameState(
        ui_state="normal", top_card="红+2", active_color="R",
        turn_owner="self", plus2_stack_active=active,
        auto_penalty_on_plus2=True, hand_cards=slots,
    )
    dec = decide(st)
    assert dec.kind == "P", dec
    assert dec.selected_card in ("红1", "红4")
    assert dec.reason == "plus2_resolved_normal"


def test_g19_plus2_stack_stays_strict_with_three_cards_or_floated_wild():
    # Gold g19 safeguard: 3-card hand / floated wild must keep strict wait.
    three = [
        {"label": "万能", "is_floated": True},
        {"label": "红4", "is_floated": True},
        {"label": "黄1", "is_floated": False},
    ]
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=three,
    ) == (True, False)
    four_wild = [
        {"label": "万能", "is_floated": True},
        {"label": "红4", "is_floated": True},
        {"label": "黄1", "is_floated": False},
        {"label": "蓝2", "is_floated": False},
    ]
    assert resolve_plus2_by_float_truth(
        True, "红+2", "draw2", gate_operable=True, gate_scene="normal",
        floated_count=2, slots=four_wild,
    ) == (True, False)


def test_213018_partial_unknown_hand_plays_known_floated_card_not_stall():
    rows = [r for r in _audit("213018") if 260 <= r["frame_idx"] <= 302]
    assert len(rows) == 43
    actionable = [r for r in rows if r["gate_operable"]]
    assert len(actionable) == 37  # 31 stable + 2 rec + 4 unstable self frames
    assert all(
        r["scene"] == "normal" and r["hand_count"] == 3
        and r["floated_count"] == 3 and r["top_card_label"] in ("黄7", "黄0")
        and r["effective_color"] == "Y"
        for r in rows
    )
    assert all(r["reason"] == "hand_card_unparsed:unknown" for r in actionable)

    hand = [
        {"card": "黄3", "box": [100, 700, 60, 150], "is_floated": True},
        {"card": "黄6", "box": [200, 700, 60, 150], "is_floated": True},
        {"card": "unknown", "box": [300, 700, 60, 150], "is_floated": True},
    ]
    st = GameState(
        ui_state="normal", top_card="黄7", active_color="Y",
        turn_owner="self", hand_cards=hand,
    )
    dec = decide(st)
    assert dec.kind == "P", dec
    assert dec.selected_card == "黄3"
    assert dec.flags.get("partial_hand_unparsed") == ["unknown"]
    # Without float truth a bad label still stays conservative N.
    st_no_float = GameState(
        ui_state="normal", top_card="黄7", active_color="Y",
        turn_owner="self", hand_cards=[{**h, "is_floated": None} for h in hand],
    )
    assert decide(st_no_float).kind == "N"


def test_213018_f174_plus4_effect_zero_floated_waits_safely():
    rows = [r for r in _audit("213018") if 174 <= r["frame_idx"] <= 184]
    assert rows
    assert all(r["top_card_label"] == "万能+4" and r["floated_count"] == 0 for r in rows)
    hold = [r for r in rows if r["gate_operable"]]
    assert hold and all(r["action_kind"] == "N"
                        and r["reason"] == "plus4_effect_zero_floated_wait"
                        for r in hold)
    st = GameState(
        ui_state="normal", top_card="万能+4", active_color="Y",
        turn_owner="self",
        hand_cards=[
            {"card": "黄3", "box": [100, 700, 60, 150], "is_floated": False},
            {"card": "黄6", "box": [200, 700, 60, 150], "is_floated": False},
            {"card": "黄8", "box": [300, 700, 60, 150], "is_floated": False},
        ],
    )
    dec = decide(st)
    assert dec.kind == "N"
    assert dec.reason == "plus4_effect_zero_floated_wait"
