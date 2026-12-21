"""Phase 4 D-destuck + popup_timeout evidence regression tests (offline)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from runtime.waydroid_executor import ExecutorConfig, WaydroidExecutor
from tools.run_uno_agent_waydroid import build_executor_config, run_agent
from tools.shadow_mode_waydroid import StabilityDebouncer


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))


class ListPredictor:
    def __init__(self, seq: list[dict]) -> None:
        self.seq = seq
        self.i = 0

    def predict_rgb(self, rgb, timings=False):
        res = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return res


def _result(kind="D", *, scene="normal", operable=True, eff="R", raw=None,
            hand_count=1, hand_cards=None, top="红2", reason="no_legal_floated_draw",
            floated_count=0, plus2=None, color=None, x=None, y=None,
            flags=None, modal_occluded=False, ghost_filtered=False):
    if hand_cards is None:
        hand_cards = ["unknown"] if kind == "D" else ["红3"]
    dec_flags = dict(flags or {})
    dec_flags.setdefault("floated_count", floated_count)
    dec_flags.setdefault("plus2_stack_active", plus2)
    if kind in ("P", "UP"):
        line = f"{kind} {x or 500} {y or 800}"
    elif kind in ("PC", "UPC"):
        line = f"{kind} {x or 500} {y or 800} {color or 'G'}"
    else:
        line = kind
    return {
        "scene": scene,
        "gate": {"gate_operable": operable, "scene": scene,
                 "effective_color": eff, "flags": {}},
        "effective_color": eff,
        "effective_color_raw": raw or eff,
        "color_jitter_blocked": bool(raw and raw != eff),
        "plus2_stack_active": plus2,
        "floated_count": floated_count,
        "any_floated": bool(floated_count),
        "top_card": {"label": top, "color": (top or "?")[0], "symbol": (top or "?")[1:]},
        "top_card_label": top,
        "hand_count": hand_count,
        "hand_cards": hand_cards,
        "hand_slots": [],
        "decision": {"kind": kind, "reason": reason, "selected_card": None,
                     "flags": dec_flags, "line": line, "color": color,
                     "x_norm": x, "y_norm": y},
        "action_line": line,
        "action_kind": kind,
        "x_norm": x,
        "y_norm": y,
        "color": color,
        "modal_occluded": modal_occluded,
        "ghost_filtered": ghost_filtered,
        "protocol_ok": True,
        "timings_ms": {"vision_gate": 1.0, "hand_strip_yolo": 1.0,
                       "top_card_yolo": 1.0, "top_card_cls": 1.0,
                       "hand_slot_cls": 1.0, "uno_engine": 1.0,
                       "compute_ms": 6.0, "total_ms": 7.0},
    }


def _entry(seq_n=3):
    return [_result("N", operable=False, hand_count=1, hand_cards=["红3"],
                    top="红2", reason="not_self_turn:waiting") for _ in range(seq_n)]


def test_d_stability_decoupled_from_effective_color_and_unknown_hand():
    d = StabilityDebouncer(needed=2)
    # Same D turn, effective colour alternates R<->Y and hand label is unknown.
    f1 = _result("D", eff="R", raw="R", hand_cards=["unknown"])
    f2 = _result("D", eff="Y", raw="Y", hand_cards=["unknown"])
    assert d.update(f1) == (False, False)
    assert d.update(f2) == (True, True)
    assert d.locked_turn
    # Even if colour keeps jumping, the same D turn is not re-emitted.
    for eff in ("R", "Y", "G", "B", "R"):
        stable, rec = d.update(_result("D", eff=eff, raw=eff, hand_cards=["unknown"]))
        assert stable is True and rec is False


def test_d_decoupling_requires_consecutive_confirmed_frames():
    d = StabilityDebouncer(needed=2)
    assert d.update(_result("D", eff="R"))[0] is False
    # An interleaved non-D frame resets the streak.
    assert d.update(_result("N", reason="not_self_turn"))[0] is False
    assert d.update(_result("D", eff="Y"))[0] is False
    assert d.update(_result("D", eff="R")) == (True, True)


def test_d_decoupling_excludes_penalty_wait_float_and_ghost():
    # +2 auto penalty / unresolved +2 stack is not ordinary D.
    for plus2, top in ((True, "红+2"), (None, "红+2")):
        d = StabilityDebouncer(needed=2)
        r = _result("D", top=top, plus2=plus2, eff="R")
        assert d.update(r) == (False, False)
        assert d.update(_result("D", top=top, plus2=plus2, eff="Y")) == (False, False)
    # +4 effect wait top card never qualifies even if marked D.
    d = StabilityDebouncer(needed=2)
    r4 = _result("D", top="万能+4", eff="R", reason="no_legal_floated_draw")
    assert d.update(r4) == (False, False)
    assert d.update(r4) == (False, False)
    # A floated card exists -> keep normal effective-colour coupling.
    d = StabilityDebouncer(needed=2)
    rfloat = _result("D", floated_count=1, eff="R")
    assert d.update(rfloat) == (False, False)
    assert d.update(_result("D", floated_count=1, eff="Y")) == (False, False)
    # Ghost/modal flags never qualify.
    d = StabilityDebouncer(needed=2)
    rg = _result("D", ghost_filtered=True, eff="R")
    assert d.update(rg) == (False, False)
    assert d.update(_result("D", ghost_filtered=True, eff="Y")) == (False, False)


def test_run_agent_d_triggers_within_one_second_and_audit_logs_color():
    clock = FakeClock()
    taps: list[dict] = []
    ex = WaydroidExecutor(
        build_executor_config("auto"),
        tap_fn=lambda x, y: taps.append((x, y, round(clock.now, 3))),
        probe_fn=lambda: {"scene": "normal"},
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    seq = [*_entry(), _result("D", eff="R", raw="R", hand_cards=["unknown"]),
           _result("D", eff="Y", raw="Y", hand_cards=["unknown"])]
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        summary = run_agent(
            predictor=ListPredictor(seq),
            capture_fn=lambda: np.zeros((960, 1706, 3), dtype=np.uint8),
            executor=ex, mode="auto", out_dir=out, max_frames=6,
            interval_s=0.46, time_fn=clock, sleep_fn=clock.sleep,
            write_replay=False, lifecycle_enabled=True,
            save_trigger_fn=lambda *_a: None, print_fn=lambda _s: None,
        )
        audit = [json.loads(l) for l in (out / "agent_audit.jsonl").read_text().splitlines() if l.strip()]
        # First D frame at t=1.38, second at t=1.84 executes (<1s from start).
        d_first = next(a for a in audit if a["action_kind"] == "D")
        d_exec = [a for a in audit if a.get("execution", {}).get("status") == "ok"]
        assert len(taps) == 1
        assert len(d_exec) == 1
        assert d_exec[0]["execution"]["taps"] == 1
        assert round(d_exec[0]["frame_idx"] - d_first["frame_idx"], 3) == 1.0
        # Elapsed from first D frame (index 3, t=1.38) to tap = 0.46s < 1s.
        assert taps[0][2] == 1.84
        assert abs(taps[0][2] - 1.38) < 1.0
        assert d_exec[0]["effective_color"] in ("R", "Y")
        assert "effective_color_raw" in d_exec[0]
        assert d_exec[0]["floated_count"] == 0
        assert summary["actual_taps"] == 1 and summary["executed"] == 1


def test_run_agent_saves_timeout_frame_on_popup_timeout():
    clock = FakeClock()
    taps: list[dict] = []
    fill = 42
    frame_rgb = np.full((960, 1706, 3), fill, dtype=np.uint8)
    ex = WaydroidExecutor(
        ExecutorConfig(serial="mock", allow_taps=True, dry_run=False,
                       color_select_timeout_ms=120.0,
                       color_select_poll_interval_ms=40.0),
        tap_fn=lambda x, y: taps.append((x, y)),
        capture_fn=lambda: frame_rgb,
        clock_fn=clock, sleep_fn=clock.sleep,
    )
    pc = _result("PC", operable=True, eff="G", hand_count=3,
                 hand_cards=["万能+4", "黄Reverse", "绿3"], top="蓝禁止",
                 reason="tactical_teammate_setup", color="G", x=455, y=819,
                 flags={"target_slot": 0})
    seq = [*_entry(), pc, pc]
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        summary = run_agent(
            predictor=ListPredictor(seq),
            capture_fn=lambda: frame_rgb,
            executor=ex, mode="auto", out_dir=out, max_frames=6,
            interval_s=0.46, time_fn=clock, sleep_fn=clock.sleep,
            write_replay=False, lifecycle_enabled=True,
            save_trigger_fn=lambda *_a: None, print_fn=lambda _s: None,
        )
        audit = [json.loads(l) for l in (out / "agent_audit.jsonl").read_text().splitlines() if l.strip()]
        timeout_row = next(a for a in audit
                           if a.get("execution", {}).get("blocked_reason")
                           == "popup_timeout:color_select")
        saved = out / f"frame_{timeout_row['frame_idx']:06d}_timeout.png"
        assert saved.exists()
        assert timeout_row["timeout_frame"] == str(saved)
        arr = np.asarray(Image.open(saved).convert("RGB"))
        assert arr.shape == (960, 1706, 3)
        assert int(arr[0, 0, 0]) == fill
        assert summary["timeouts"] == 1
    # No colour tap was sent after the timeout (only the two hand taps).
    assert len(taps) == 2
