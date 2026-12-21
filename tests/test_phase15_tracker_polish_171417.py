"""Phase 15 small MatchTracker polish regression tests (offline only).

No game launch, no adb input tap, no external API.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.match_tracker import MatchTracker


def _tracker() -> MatchTracker:
    return MatchTracker(
        confirm_frames=1,
        count_confirm_frames=1,
        opening_stabilize_frames=0,
    )


def _obs(**kw):
    base = {
        "scene": "normal",
        "lifecycle_state": "IN_MATCH",
        "top_card_label": "蓝9",
        "effective_color": "B",
        "active_seat": "right",
        "hand_count": 5,
        "left_opponent_count": 5,
        "right_opponent_count": 4,
        "teammate_count": 3,
        "frame_idx": 250,
    }
    base.update(kw)
    return base


def _events(snap, etype):
    return [e for e in snap.get("events", []) if e.get("type") == etype]


def _pending_self_tracker():
    """Opening pending direction with self active (top -> self does not resolve it)."""
    tr = _tracker()
    tr.update(_obs(
        frame_idx=650, active_seat="top", top_card_label="红禁止",
        effective_color="R", hand_count=6, left_opponent_count=5,
        right_opponent_count=5, teammate_count=6,
    ))
    snap = tr.update(_obs(
        frame_idx=661, active_seat="self", top_card_label="红禁止",
        effective_color="R", hand_count=6, left_opponent_count=5,
        right_opponent_count=5, teammate_count=6,
    ))
    assert snap["direction_pending"] is True
    assert snap["direction_status"] == "pending"
    return tr


# ---------------------------------------------------------------------------
# 1) pending-direction self wild+4 penalty guard binds the real next seat
# ---------------------------------------------------------------------------
def test_phase15_pending_wild4_guard_migrates_to_left_when_cw_m003_f662_f711():
    tr = _pending_self_tracker()
    snap = tr.update(_obs(
        frame_idx=662, active_seat="left", top_card_label="万能+4",
        effective_color="G", hand_count=5, left_opponent_count=5,
        right_opponent_count=5, teammate_count=6,
    ))
    assert snap["direction_status"] == "known"
    assert snap["play_direction"] == "cw"
    assert snap["next_opponent"] == "left"
    assert set(snap["penalty_count_guards"]) == {"left"}
    guard = snap["penalty_count_guards"]["left"]
    assert guard["baseline"] == 5 and guard["floor"] == 3
    assert guard["pending_direction"] is False
    assert "right" not in snap["penalty_count_guards"]

    # Raw left collapse during the dense fan must be ignored on the real eater,
    # never logged against right.
    snap = tr.update(_obs(
        frame_idx=711, active_seat="left", top_card_label="万能+4",
        effective_color="G", hand_count=5, left_opponent_count=2,
        right_opponent_count=5, teammate_count=6,
    ))
    assert snap["opponent_counts"]["left"] == 5
    anoms = _events(snap, "COUNT_ANOMALY_IGNORED")
    assert [a["seat"] for a in anoms] == ["left"]
    assert anoms[0]["raw_count"] == 2 and anoms[0]["guarded_count"] == 5
    assert not [a for a in anoms if a["seat"] == "right"]


def test_phase15_pending_wild4_guard_binds_right_when_ccw():
    tr = _pending_self_tracker()
    snap = tr.update(_obs(
        frame_idx=662, active_seat="right", top_card_label="万能+4",
        effective_color="G", hand_count=5, left_opponent_count=5,
        right_opponent_count=5, teammate_count=6,
    ))
    assert snap["direction_status"] == "known"
    assert snap["play_direction"] == "ccw"
    assert snap["next_opponent"] == "right"
    assert set(snap["penalty_count_guards"]) == {"right"}
    assert snap["penalty_count_guards"]["right"]["baseline"] == 5
    assert snap["penalty_count_guards"]["right"]["pending_direction"] is False

    snap = tr.update(_obs(
        frame_idx=711, active_seat="right", top_card_label="万能+4",
        effective_color="G", hand_count=5, left_opponent_count=5,
        right_opponent_count=2, teammate_count=6,
    ))
    anoms = _events(snap, "COUNT_ANOMALY_IGNORED")
    assert [a["seat"] for a in anoms] == ["right"]
    assert snap["opponent_counts"]["right"] == 5


def test_phase15_unresolved_pending_guard_protects_both_then_converges():
    tr = _pending_self_tracker()
    # self -> top does not identify cw/ccw: arm provisional guards on both
    # candidate seats instead of hard-coding right.
    snap = tr.update(_obs(
        frame_idx=662, active_seat="top", top_card_label="万能+4",
        effective_color="G", hand_count=5, left_opponent_count=5,
        right_opponent_count=5, teammate_count=6,
    ))
    assert snap["direction_pending"] is True
    assert set(snap["penalty_count_guards"]) == {"left", "right"}
    assert all(
        g["pending_direction"] is True
        for g in snap["penalty_count_guards"].values()
    )
    # First real transition top -> right confirms clockwise: keep left only.
    snap = tr.update(_obs(
        frame_idx=663, active_seat="right", top_card_label="万能+4",
        effective_color="G", hand_count=5, left_opponent_count=5,
        right_opponent_count=5, teammate_count=6,
    ))
    assert snap["direction_status"] == "known"
    assert snap["play_direction"] == "cw"
    assert set(snap["penalty_count_guards"]) == {"left"}
    assert snap["penalty_count_guards"]["left"]["pending_direction"] is False


# ---------------------------------------------------------------------------
# 2) opponent wild / wild4 same-second count bounce must not fake a draw lack
# ---------------------------------------------------------------------------
def _wild_bounce_commit(top_label: str, eff: str):
    tr = _tracker()
    tr.update(_obs(frame_idx=250, active_seat="right", right_opponent_count=4))
    tr.update(_obs(frame_idx=251, active_seat="right", right_opponent_count=4))
    tr.update(_obs(
        frame_idx=252, active_seat="right", top_card_label=top_label,
        effective_color=eff, right_opponent_count=5,
    ))
    # Commit right's play on the transition right -> left.  Count bounced
    # 4 -> 5 while the play event itself reports 6 -> 5.
    return tr.update(_obs(
        frame_idx=260, active_seat="left", top_card_label=top_label,
        effective_color=eff, right_opponent_count=5,
    ))


def test_phase15_wild_and_wild4_count_bounce_no_fake_draw_or_previous_color_lack():
    for label, eff in (("万能", "R"), ("万能+4", "G")):
        snap = _wild_bounce_commit(label, eff)
        played = _events(snap, "CARD_PLAYED")
        assert any(
            e["seat"] == "right" and e["card"] == label
            and e["from_count"] == 6 and e["to_count"] == 5
            for e in played
        )
        assert not [
            e for e in _events(snap, "PLAYER_DREW") if e["seat"] == "right"
        ]
        assert "B" not in snap["lacks_color"].get("right", [])
        assert "B" not in snap["lacks_beliefs"].get("right", {})


def test_phase15_normal_independent_draw_still_records_lack_color():
    tr = _tracker()
    tr.update(_obs(frame_idx=250, active_seat="right", right_opponent_count=4))
    tr.update(_obs(frame_idx=251, active_seat="right", right_opponent_count=4))
    tr.update(_obs(
        frame_idx=259, active_seat="right", top_card_label="蓝9",
        effective_color="B", right_opponent_count=5,
    ))
    snap = tr.update(_obs(
        frame_idx=260, active_seat="left", top_card_label="蓝9",
        effective_color="B", right_opponent_count=5,
    ))
    draws = [
        e for e in _events(snap, "PLAYER_DREW") if e["seat"] == "right"
    ]
    assert len(draws) == 1
    assert draws[0]["effective_color"] == "B"
    assert draws[0]["from_count"] == 4 and draws[0]["to_count"] == 5
    assert "B" in snap["lacks_color"].get("right", [])
    belief = snap["lacks_beliefs"]["right"]["B"]
    assert belief["confidence"] == 0.8 and belief["evidence_count"] == 1


def test_phase15_wild_bounce_does_not_overwrite_existing_higher_lack():
    tr = _tracker()
    steps = [
        dict(frame_idx=250, active_seat="right", right_opponent_count=3),
        dict(frame_idx=251, active_seat="right", right_opponent_count=4),
        dict(frame_idx=252, active_seat="top", right_opponent_count=4),
        dict(frame_idx=253, active_seat="self", right_opponent_count=4),
        dict(frame_idx=254, active_seat="right", right_opponent_count=4),
        dict(frame_idx=255, active_seat="right", right_opponent_count=5),
        dict(frame_idx=256, active_seat="top", right_opponent_count=5),
        dict(frame_idx=257, active_seat="self", right_opponent_count=5),
        dict(frame_idx=258, active_seat="right", right_opponent_count=5),
        dict(
            frame_idx=259, active_seat="right", top_card_label="万能",
            effective_color="R", right_opponent_count=6,
        ),
        dict(
            frame_idx=260, active_seat="left", top_card_label="万能",
            effective_color="R", right_opponent_count=6,
        ),
    ]
    snap = None
    for kw in steps:
        snap = tr.update(_obs(**kw))
        if kw["frame_idx"] == 256:
            prev = snap["lacks_beliefs"]["right"]["B"]
            assert prev["confidence"] > 0.80 and prev["evidence_count"] == 2
            assert prev["last_frame"] == 256
    assert snap is not None
    assert not [
        e for e in _events(snap, "PLAYER_DREW")
        if e["seat"] == "right" and e.get("frame_idx") == 260
    ]
    belief = snap["lacks_beliefs"]["right"]["B"]
    assert belief["evidence_count"] == 2
    assert belief["last_frame"] == 256
    assert "B" in snap["lacks_color"].get("right", [])
