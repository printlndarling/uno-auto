"""Realtime debounced event stream, belief ledger and card counter for UNO Duo.

Tracks:
  * play direction (default WeChat duo counter-clockwise
    ``self -> right -> top(teammate) -> left -> self``).  Direction only flips
    on a confirmed Reverse card play or on >=2 consecutive committed seat-order
    mismatches; single-frame active-seat noise never flips it.
  * per-seat hand-count ledger.  During runtime the tracker is lifecycle-gated:
    when entering ``IN_MATCH`` it resets pre-match deal noise and runs an
    opening stabilisation grace window in which draw/lack/direction evidence is
    strictly suppressed.  Draw events require a confirmed count transition of
    exactly +1 while the seat was actively taking its turn facing colour C
    (penalty draws are ignored).
  * confidence belief ledger ``seat -> colour -> {confidence,last_frame,
    reason,evidence_count}``.  An active draw while facing colour C adds lack-C
    evidence (initial confidence 0.80); playing colour C clears it immediately;
    repeated draws on one colour raise confidence, drawing while suspected of
    lacking another colour decays older evidence, and old turns decay/expire.
  * card counter ``played_counts`` (colour/action/number counts), remaining
    hand counts and the concrete visible teammate card list.
  * discrete events (with event_id): ``CARD_PLAYED(seat, card,
    effective_color)``, ``PLAYER_DREW(seat, delta, effective_color)``,
    ``DIRECTION_FLIPPED(from_dir, to_dir, trigger_seat,
    via_reverse_or_active)``, ``UNO_ALERT(seat)``, ``COLOR_SELECTED(seat,
    color)``.

Backward compatibility: when observations do not carry ``lifecycle_state``
(offline phase-3 unit feeds) the tracker behaves permissively like before while
still populating the richer belief/event/counter fields.  Runtime pipeline
observations always carry the lifecycle state, enabling strict mode.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from uno_engine.cards import COLORS, parse_card

SEATS = ("self", "right", "top", "left")
CCW_NEXT = {"self": "right", "right": "top", "top": "left", "left": "self"}
CW_NEXT = {"self": "left", "left": "top", "top": "right", "right": "self"}
LACK_CONF_THRESHOLD = 0.50
TOP_UNKNOWN = (None, "", "unknown", "None", "UNKNOWN")


def _card_color(label: Any) -> Optional[str]:
    c = parse_card(label)
    if c is None:
        return None
    if c.is_wild:
        return "WILD"
    return c.color if c.color in COLORS else None


def _is_wild_label(label: Any) -> bool:
    if not isinstance(label, str):
        return False
    low = label.lower()
    return ("万能" in label) or ("wild" in low)


def _is_reverse(label: Any) -> bool:
    if not isinstance(label, str):
        return False
    return ("Reverse" in label) or ("reverse" in label.lower()) or ("转向" in label)


def _is_wild4(label: Any) -> bool:
    c = parse_card(label)
    return bool(c is not None and c.kind == "wild4")


def _is_wild_card(label: Any) -> bool:
    c = parse_card(label)
    if c is not None:
        return c.kind in ("wild", "wild4")
    return _is_wild_label(label)


@dataclass
class MatchTracker:
    confirm_frames: int = 2
    lack_decay_turns: int = 10
    # Runtime strict-mode knobs (ignored for legacy no-lifecycle feeds).
    opening_stabilize_frames: int = 8
    count_confirm_frames: int = 2
    event_confirm_frames: int = 2
    direction_mismatch_frames: int = 2
    play_direction: str = "ccw"  # "ccw" default; "cw" inferred
    active_seat: str = "unknown"
    _pending_seat: Optional[str] = None
    _pending_streak: int = 0
    _last_committed_seat: Optional[str] = None
    _flip_votes: int = 0
    _turn_seq: int = 0
    _obs_seq: int = 0
    _counts: dict[str, Optional[int]] = field(default_factory=lambda: {s: None for s in SEATS})
    _count_pending: dict[str, tuple[int, int]] = field(default_factory=dict)  # seat -> (value, streak)
    _turn_start_counts: dict[str, Optional[int]] = field(default_factory=dict)
    _turn_start_color: Optional[str] = None
    _turn_start_top: Any = None
    _turn_reverse_seen: bool = False
    _last_top_card: Any = None
    _last_played_by_seat: dict[str, Any] = field(default_factory=dict)
    _lacks_color: dict[str, set[str]] = field(default_factory=lambda: {s: set() for s in SEATS})
    _lack_evidence: dict[str, dict[str, int]] = field(default_factory=lambda: {s: {} for s in SEATS})
    _lack_stamp: dict[str, dict[str, int]] = field(default_factory=lambda: {s: {} for s in SEATS})
    _beliefs: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=lambda: {s: {} for s in SEATS}
    )
    _draw_events: list[dict[str, Any]] = field(default_factory=list)
    _events: list[dict[str, Any]] = field(default_factory=list)
    _event_seq: int = 0
    _played_counts: dict[str, Any] = field(default_factory=lambda: {
        "colors": {c: 0 for c in COLORS},
        "actions": {"skip": 0, "reverse": 0, "draw2": 0, "wild": 0, "wild4": 0},
        "numbers": 0,
        "total": 0,
    })
    _teammate_cards: list[str] = field(default_factory=list)
    _teammate_colors: list[str] = field(default_factory=list)
    _last_countdown: Optional[int] = None
    _last_scene: str = ""
    _last_color_pending: Optional[str] = None
    _last_color_streak: int = 0
    _emitted_color: Optional[str] = None
    _alert_seen: dict[str, bool] = field(default_factory=lambda: {s: False for s in SEATS})
    _alert_pending: dict[str, int] = field(default_factory=lambda: {s: 0 for s in SEATS})
    _open_order_mismatch: int = 0
    _last_reverse_token: Any = None
    _consecutive_draws: dict[str, tuple[int, int]] = field(default_factory=dict)
    # Runtime lifecycle gate.
    _strict: bool = False
    _last_lifecycle: Optional[str] = None
    _in_match: bool = True
    _opening_remaining: int = 0
    _frame_idx: Optional[int] = None
    # P1-5: strict opening direction is pending until first stable seat
    # transition or Reverse evidence; legacy feeds keep known ccw default.
    _direction_status: str = "known"
    # P1-6 helpers: pending drawn-card label for self (draw_result popup) to
    # distinguish a real DRAW_PLAY from top-animation flicker after D, and a
    # challenge-prompt latch for failed +4/+6 penalty suppression.
    _self_drawn_pending: Optional[str] = None
    _challenge_seen: bool = False
    # Phase 12: after self accepts a +4 penalty / challenge prompt, self is
    # skipped while the penalty animation plays.  During that window the next
    # active seat (e.g. right 耳朵龙) plays a real card (m003 f947 绿禁止);
    # never attribute that top-card change to self.
    _accept_plus4_skip_active: bool = False
    # Phase 13 P1 (m003 f807): lightweight sanity debounce for opponent hand
    # counts right after self plays 万能+4 (opponent drew +4 or failed a
    # challenge and ate +6).  A dense ~10-card fan can collapse the visual
    # peak detector to 1; reject raw near-zero drops below a conservative
    # floor for a short window without touching the detector/model.
    penalty_count_guard_frames: int = 90
    _penalty_count_guards: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Phase 15: short window after a seat's confirmed wild / wild4 play in
    # which a hand-count bounce must not be treated as a truthful active draw.
    wild_draw_bounce_frames: int = 6
    _recent_wild_plays: dict[str, tuple[int, int]] = field(default_factory=dict)
    # Phase 8: first desktop card flipped by the game at IN_MATCH entry.
    _opening_card_emitted: bool = False
    _opening_initial_card: Any = None

    @property
    def direction_map(self) -> dict[str, str]:
        return CCW_NEXT if self.play_direction == "ccw" else CW_NEXT

    def _other_map(self) -> dict[str, str]:
        return CW_NEXT if self.play_direction == "ccw" else CCW_NEXT

    @property
    def next_opponent(self) -> str:
        return self.direction_map["self"]

    @property
    def prev_opponent(self) -> str:
        return self._other_map()["self"]

    def reset(self) -> None:
        self.play_direction = "ccw"
        self.active_seat = "unknown"
        self._pending_seat = None
        self._pending_streak = 0
        self._last_committed_seat = None
        self._flip_votes = 0
        self._turn_seq = 0
        self._counts = {s: None for s in SEATS}
        self._count_pending = {}
        self._turn_start_counts = {}
        self._turn_start_color = None
        self._turn_start_top = None
        self._turn_reverse_seen = False
        self._last_top_card = None
        self._last_played_by_seat = {}
        self._lacks_color = {s: set() for s in SEATS}
        self._lack_evidence = {s: {} for s in SEATS}
        self._lack_stamp = {s: {} for s in SEATS}
        self._beliefs = {s: {} for s in SEATS}
        self._draw_events = []
        self._events = []
        self._event_seq = 0
        self._played_counts = {
            "colors": {c: 0 for c in COLORS},
            "actions": {"skip": 0, "reverse": 0, "draw2": 0, "wild": 0, "wild4": 0},
            "numbers": 0, "total": 0,
        }
        self._teammate_cards = []
        self._teammate_colors = []
        self._last_countdown = None
        self._last_scene = ""
        self._last_color_pending = None
        self._last_color_streak = 0
        self._emitted_color = None
        self._alert_seen = {s: False for s in SEATS}
        self._alert_pending = {s: 0 for s in SEATS}
        self._open_order_mismatch = 0
        self._last_reverse_token = None
        self._consecutive_draws = {}
        self._opening_remaining = 0
        self._strict = False
        self._last_lifecycle = None
        self._in_match = True
        self._frame_idx = None
        self._direction_status = "known"
        self._self_drawn_pending = None
        self._challenge_seen = False
        self._accept_plus4_skip_active = False
        self._penalty_count_guards = {}
        self._recent_wild_plays = {}
        self._opening_card_emitted = False
        self._opening_initial_card = None

    # ------------------------------------------------------------- utilities
    def _event(self, etype: str, **fields: Any) -> dict[str, Any]:
        self._event_seq += 1
        ev = {
            "event_id": self._event_seq,
            "type": etype,
            "turn_seq": int(self._turn_seq),
            "frame_idx": self._frame_idx if self._frame_idx is not None else int(self._obs_seq),
            **fields,
        }
        self._events.append(ev)
        if len(self._events) > 1000:
            self._events = self._events[-800:]
        return ev

    def _count(self, seat: str) -> Optional[int]:
        v = self._counts.get(seat)
        return int(v) if v is not None else None

    def _current_frame(self) -> int:
        return int(self._frame_idx) if self._frame_idx is not None else int(self._obs_seq)

    def arm_penalty_count_guard(
        self,
        seat: str,
        *,
        baseline: Optional[int] = None,
        frame_idx: Optional[int] = None,
        reason: str = "post_wild4_penalty",
        pending_direction: bool = False,
    ) -> bool:
        """Arm a short anti-sudden-drop guard for an opponent after +4/+6.

        Only arms when the known pre-penalty hand count is >=2.  During the
        guard window raw side-detector counts below ``max(2, baseline-2)`` are
        ignored (logged as COUNT_ANOMALY_IGNORED), preventing a dense fan of
        ~10 cards from being misread as 1 and becoming a fake next_threat.
        """
        if seat not in SEATS:
            return False
        base = baseline
        if base is None:
            base = self._counts.get(seat)
        try:
            base_i = int(base) if base is not None else None
        except (TypeError, ValueError):
            base_i = None
        if base_i is None or base_i < 2:
            return False
        cur = self._current_frame() if frame_idx is None else int(frame_idx)
        floor = max(2, base_i - 2)
        self._penalty_count_guards[seat] = {
            "seat": seat,
            "baseline": int(base_i),
            "floor": int(floor),
            "armed_frame": int(cur),
            "until_frame": int(cur) + max(1, int(self.penalty_count_guard_frames)),
            "reason": str(reason),
            "pending_direction": bool(pending_direction),
            "ignored_values": {},
            "observed_max": base_i,
        }
        self._event(
            "PENALTY_COUNT_GUARD",
            seat=seat,
            baseline=int(base_i),
            floor=int(floor),
            armed_frame=int(cur),
            until_frame=int(cur) + max(1, int(self.penalty_count_guard_frames)),
            reason=str(reason),
            pending_direction=bool(pending_direction),
        )
        return True

    def _arm_pending_direction_penalty_guard(
        self,
        *,
        frame_idx: Optional[int] = None,
        reason: str = "self_wild4_penalty_draw",
    ) -> None:
        """Temporarily guard both possible next opponents while direction is pending."""
        candidates: list[str] = []
        for seat in (CW_NEXT.get("self"), CCW_NEXT.get("self")):
            if seat in SEATS and seat not in candidates:
                candidates.append(seat)
        for seat in candidates:
            base = self._turn_start_counts.get(seat)
            if base is None:
                base = self._counts.get(seat)
            self.arm_penalty_count_guard(
                seat,
                baseline=base,
                frame_idx=frame_idx,
                reason=reason,
                pending_direction=True,
            )

    def _resolve_pending_penalty_guards(self) -> None:
        """Converge provisional pending-direction guards onto the real next seat."""
        if self._direction_status != "known":
            return
        target = self.direction_map.get("self")
        for seat in list(self._penalty_count_guards.keys()):
            guard = self._penalty_count_guards.get(seat) or {}
            if not guard.get("pending_direction"):
                continue
            if seat == target:
                guard["pending_direction"] = False
                guard["resolved_from_pending"] = True
            else:
                self._penalty_count_guards.pop(seat, None)

    def _in_recent_wild_window(self, seat: str) -> bool:
        last = self._recent_wild_plays.get(seat)
        if not last:
            return False
        last_frame, last_turn = last
        frame_gap = abs(int(self._current_frame()) - int(last_frame))
        turn_gap = int(self._turn_seq) - int(last_turn)
        if turn_gap == 0:
            return True
        return bool(
            0 <= turn_gap <= 1
            and frame_gap <= max(1, int(self.wild_draw_bounce_frames))
        )

    def _update_counts(self, obs: dict[str, Any]) -> None:
        mapping = {
            "self": obs.get("self_count", obs.get("hand_count")),
            "right": obs.get("right_opponent_count", obs.get("right_count")),
            "left": obs.get("left_opponent_count", obs.get("left_count")),
            "top": obs.get("teammate_count"),
        }
        need = max(1, int(self.count_confirm_frames)) if self._strict else 1
        for seat, val in mapping.items():
            if val is None:
                continue
            try:
                v = max(0, int(val))
            except (TypeError, ValueError):
                continue
            guard = self._penalty_count_guards.get(seat)
            if guard:
                frame_now = self._current_frame()
                if frame_now > int(guard.get("until_frame", frame_now)):
                    self._penalty_count_guards.pop(seat, None)
                    guard = None
                elif v < int(guard.get("floor", 0)):
                    guarded = self._counts.get(seat)
                    self._count_pending.pop(seat, None)
                    seen = guard.setdefault("ignored_values", {})
                    if str(v) not in seen:
                        seen[str(v)] = 0
                    seen[str(v)] = int(seen[str(v)]) + 1
                    if int(seen[str(v)]) == 1:
                        self._event(
                            "COUNT_ANOMALY_IGNORED",
                            seat=seat,
                            raw_count=int(v),
                            guarded_count=(int(guarded) if guarded is not None else None),
                            floor=int(guard.get("floor", 0)),
                            baseline=int(guard.get("baseline", 0)),
                            armed_frame=int(guard.get("armed_frame", 0)),
                            until_frame=int(guard.get("until_frame", 0)),
                            reason=str(guard.get("reason") or "post_penalty_drop"),
                        )
                    continue
                else:
                    guard["observed_max"] = max(
                        int(guard.get("observed_max", 0)), int(v)
                    )
            cur = self._counts.get(seat)
            if cur is None or need <= 1:
                self._counts[seat] = v
                self._count_pending.pop(seat, None)
                continue
            if v == cur:
                self._count_pending.pop(seat, None)
                continue
            prev_v, streak = self._count_pending.get(seat, (v, 0))
            if prev_v == v:
                streak += 1
            else:
                prev_v, streak = v, 1
            if streak >= need:
                self._counts[seat] = v
                self._count_pending.pop(seat, None)
            else:
                self._count_pending[seat] = (v, streak)

    def _decay_belief(self, seat: str, color: str, amount: float, *, floor: float = 0.35) -> None:
        b = self._beliefs.get(seat, {}).get(color)
        if not b:
            return
        conf = max(0.0, float(b.get("confidence", 0.0)) - float(amount))
        if conf < floor:
            self._beliefs.get(seat, {}).pop(color, None)
            self._lacks_color.get(seat, set()).discard(color)
            self._lack_evidence.get(seat, {}).pop(color, None)
            self._lack_stamp.get(seat, {}).pop(color, None)
        else:
            b["confidence"] = round(conf, 4)

    def _clear_lack(self, seat: str, color: str) -> None:
        if color in self._lacks_color.get(seat, set()):
            self._lacks_color[seat].discard(color)
        self._lack_evidence.get(seat, {}).pop(color, None)
        self._lack_stamp.get(seat, {}).pop(color, None)
        self._beliefs.get(seat, {}).pop(color, None)

    def _add_lack(self, seat: str, color: str, *, reason: str = "active_draw_color") -> None:
        if color not in COLORS:
            return
        frame = self._frame_idx if self._frame_idx is not None else int(self._obs_seq)
        beliefs = self._beliefs.setdefault(seat, {})
        prev = beliefs.get(color)
        if prev:
            count = int(prev.get("evidence_count", 0)) + 1
            conf = min(0.95, float(prev.get("confidence", 0.80)) + 0.08)
        else:
            count = 1
            conf = 0.80
        beliefs[color] = {
            "confidence": round(conf, 4),
            "last_frame": int(frame),
            "reason": str(reason),
            "evidence_count": int(count),
        }
        self._lacks_color.setdefault(seat, set()).add(color)
        ev = self._lack_evidence.setdefault(seat, {})
        ev[color] = int(count)
        self._lack_stamp.setdefault(seat, {})[color] = int(self._turn_seq)
        # Consecutive-draw evidence refreshes one colour while older colour
        # beliefs for the same seat decay faster (stale lack evidence).
        last_turn, _ = self._consecutive_draws.get(seat, (-99, 0))
        consecutive = self._turn_seq - last_turn <= 1
        decay = 0.25 if consecutive else 0.10
        for other in list(beliefs.keys()):
            if other != color:
                self._decay_belief(seat, other, decay)
        self._consecutive_draws[seat] = (int(self._turn_seq), int(count))

    def _decay_lacks(self) -> None:
        for seat in SEATS:
            for color in list(self._beliefs.get(seat, {}).keys()):
                stamp = self._lack_stamp.get(seat, {}).get(color, self._turn_seq)
                if self._turn_seq - int(stamp) > int(self.lack_decay_turns):
                    self._clear_lack(seat, color)
                else:
                    self._decay_belief(seat, color, 0.02)

    def _record_play(self, seat: str, card_label: Any, effective_color: Optional[str]) -> None:
        self._last_played_by_seat[seat] = card_label
        c = parse_card(card_label)
        pc = _card_color(card_label)
        counts = self._played_counts
        counts["total"] = int(counts.get("total", 0)) + 1
        if c is not None:
            if c.color in COLORS:
                counts["colors"][c.color] = int(counts["colors"].get(c.color, 0)) + 1
            elif c.kind in ("wild", "wild4") and effective_color in COLORS:
                counts["colors"][effective_color] = int(counts["colors"].get(effective_color, 0)) + 1
            if c.kind in counts["actions"]:
                counts["actions"][c.kind] = int(counts["actions"][c.kind]) + 1
            if c.kind == "number":
                counts["numbers"] = int(counts.get("numbers", 0)) + 1
        if pc in COLORS:
            self._clear_lack(seat, pc)
        elif c is not None and c.is_wild and effective_color in COLORS:
            self._clear_lack(seat, str(effective_color))

    # ------------------------------------------------------- direction & turn
    def _set_known_direction(self, direction: str, trigger_seat: str, via: str) -> None:
        old = self.play_direction
        self.play_direction = direction
        self._direction_status = "known"
        self._open_order_mismatch = 0
        self._flip_votes = 0
        self._resolve_pending_penalty_guards()
        if via == "reverse":
            self._event(
                "DIRECTION_FLIPPED",
                from_dir=old if self._direction_status == "known" else "unknown",
                to_dir=direction, trigger_seat=trigger_seat,
                via_reverse_or_active="reverse",
            )

    def _infer_pending_direction(
        self, prev: str, seat: str, latest_top: Any, *, reverse_played: bool
    ) -> None:
        """Infer the real opening direction from the first stable transition.

        Real DUO matches can open clockwise (100707/replay: right 随陌 ->
        self 繁星) or counter-clockwise.  Never assume ccw unconditionally:
        the first confirmed prev->seat transition determines the active
        direction.  If the transition also carries a Reverse top, the card
        flipped the direction before this next turn, so the observed order is
        the post-Reverse direction.
        """
        if seat == CW_NEXT.get(prev):
            direction = "cw"
        elif seat == CCW_NEXT.get(prev):
            direction = "ccw"
        else:
            return
        old = self.play_direction
        self.play_direction = direction
        self._direction_status = "known"
        self._open_order_mismatch = 0
        self._flip_votes = 0
        self._resolve_pending_penalty_guards()
        if reverse_played:
            self._event(
                "DIRECTION_FLIPPED",
                from_dir="unknown", to_dir=direction, trigger_seat=prev,
                via_reverse_or_active="reverse",
            )

    @staticmethod
    def _is_penalty_top(label: Any) -> bool:
        c = parse_card(label)
        return bool(c is not None and c.kind in ("draw2", "wild4"))

    @staticmethod
    def _labels_match(a: Any, b: Any) -> bool:
        if not a or not b:
            return False
        if str(a) == str(b):
            return True
        ca, cb = parse_card(a), parse_card(b)
        if ca is None or cb is None:
            return False
        if ca.kind != cb.kind:
            return False
        if ca.kind == "number":
            return ca.color == cb.color and ca.value == cb.value
        return ca.color == cb.color

    def _flip_direction(self, trigger_seat: str, via: str, token: Any = None) -> None:
        old = self.play_direction
        new = "cw" if old == "ccw" else "ccw"
        self.play_direction = new
        self._direction_status = "known"
        if token is not None:
            self._last_reverse_token = token
        self._open_order_mismatch = 0
        self._flip_votes = 0
        self._event(
            "DIRECTION_FLIPPED",
            from_dir=old, to_dir=new, trigger_seat=trigger_seat,
            via_reverse_or_active=via,
        )

    def _commit_seat(
        self, seat: str, latest_top: Any, previous_effective: Optional[str]
    ) -> None:
        prev = self._last_committed_seat
        if seat == prev:
            self.active_seat = seat
            return
        self._turn_seq += 1
        self._decay_lacks()
        opening = self._strict and self._opening_remaining > 0

        if prev is not None and not opening:
            start_count = self._turn_start_counts.get(prev)
            end_count = self._counts.get(prev)
            top_changed = (
                latest_top is not None
                and latest_top != self._turn_start_top
                and str(latest_top) not in TOP_UNKNOWN
            )
            # Opening-card correction (114618 G2 f742/f747-like): before any
            # real play, a top-label change from the (possibly misread)
            # opening card while the previous committed seat was teammate top
            # and the new active seat is not a legal top successor is the
            # system-flipped opening card becoming readable, not a teammate
            # play.  Consume it without a CARD_PLAYED event.
            if (top_changed and prev == "top"
                    and int(self._played_counts.get("total", 0)) == 0
                    and self._opening_card_emitted
                    and latest_top != self._opening_initial_card
                    and seat not in (CCW_NEXT.get("top"), CW_NEXT.get("top"))):
                top_changed = False
                self._opening_initial_card = latest_top
            # Pseudo-play suppression: after own D draw the top card animation
            # flicker can change latest_top for one commit while own hand count
            # did not decrease.  A real self play with unchanged count is only
            # the just-drawn draw_result card (蓝0 / 红4 / 万能+4), which
            # matches the pending drawn_card label observed on the popup.
            # Phase 13 fix: a real self play decreases the hand count; the
            # old <= condition suppressed exactly that case and hid self
            # CARD_PLAYED events (m003 f765 万能+4).  Pseudo-play flicker has
            # end_count >= start_count (hand unchanged or grew), matching the
            # comment and Phase 12 test fixture (6->6).
            if (
                top_changed and prev == "self"
                and start_count is not None and end_count is not None
                and int(end_count) >= int(start_count)
                and not self._labels_match(self._self_drawn_pending, latest_top)
            ):
                top_changed = False
            # Phase 12 P1 (m003 f947): self accepted +4 and was skipped while
            # the right opponent played 绿禁止.  The active-seat transition
            # self -> right with a changed top is the opponent's play, NOT a
            # self play; suppress self CARD_PLAYED attribution for this window.
            suppress_self_penalty_play = bool(
                top_changed and prev == "self"
                and self._accept_plus4_skip_active
            )
            if suppress_self_penalty_play:
                top_changed = False
            eff_for_card = previous_effective if previous_effective in COLORS else None
            played_color: Optional[str] = None
            reverse_played = False
            if top_changed:
                self._record_play(prev, latest_top, eff_for_card)
                if _is_wild_card(latest_top) and prev in SEATS:
                    self._recent_wild_plays[prev] = (
                        int(self._current_frame()), int(self._turn_seq)
                    )
                played_color = _card_color(latest_top)
                if played_color not in COLORS and eff_for_card in COLORS:
                    played_color = eff_for_card
                self._event(
                    "CARD_PLAYED",
                    seat=prev, card=latest_top,
                    effective_color=eff_for_card or _card_color(latest_top),
                    hand_count=self._count(prev),
                    from_count=(
                        self._turn_start_counts.get(prev)
                        if (
                            self._turn_start_counts.get(prev) is not None
                            and (
                                self._count(prev) is None
                                or int(self._turn_start_counts[prev]) >= int(self._count(prev))
                            )
                        )
                        else (
                            int(self._count(prev)) + 1
                            if self._count(prev) is not None else None
                        )
                    ),
                    to_count=self._count(prev),
                )
                if _is_reverse(latest_top):
                    reverse_played = True
                    token = ("top", str(latest_top), int(self._turn_seq))
                    # Consume this visible Reverse play once; a Reverse that
                    # stays visible across subsequent turns must not flip
                    # direction again.
                    self._last_reverse_token = ("top", str(latest_top))
                    if self._direction_status == "known":
                        self._flip_direction(prev, "reverse", token=("top", str(latest_top)))

            # Hand grew during prev's turn => prev drew while facing colour C.
            # Suppress penalty draws (+2/+4 wild+4 and failed challenge +6) and
            # contradictory same-colour count bounces on a play transition.
            penalty_guard = bool(
                self._is_penalty_top(self._turn_start_top)
                or self._is_penalty_top(latest_top)
                or self._challenge_seen
            )
            same_color_play_draw = bool(
                self._strict and top_changed and played_color in COLORS
                and self._turn_start_color == played_color
            )
            wild_play_draw_bounce = bool(
                (top_changed and _is_wild_card(latest_top))
                or self._in_recent_wild_window(prev)
            )
            if (
                self._turn_start_color in COLORS
                and not penalty_guard
                and not same_color_play_draw
                and not wild_play_draw_bounce
                and start_count is not None and end_count is not None
                and int(end_count) > int(start_count)
            ):
                delta = int(end_count) - int(start_count)
                color = str(self._turn_start_color)
                if (not self._strict) or delta == 1:
                    self._draw_events.append({
                        "turn_seq": self._turn_seq, "seat": prev,
                        "color": color, "from": int(start_count), "to": int(end_count),
                        "delta": int(delta),
                    })
                    self._event(
                        "PLAYER_DREW",
                        seat=prev, delta=int(delta), effective_color=color,
                        from_count=int(start_count), to_count=int(end_count),
                        top_card=latest_top,
                    )
                    # Skip self belief (own hand is fully known) but keep the
                    # event stream complete.
                    if prev != "self":
                        self._add_lack(prev, color, reason=f"active_draw_color:{color}")
            self._challenge_seen = False

            # Direction inference: pending opening direction is resolved by the
            # first stable transition (or Reverse); once known, only a stable
            # Reverse top or >=2 consecutive committed mismatches may flip it.
            # A suppressed opponent play during self's +4 skip must not flip
            # direction as if it were a self Reverse.
            direction_top = self._turn_start_top if suppress_self_penalty_play else latest_top
            if self._direction_status == "pending":
                self._infer_pending_direction(
                    prev, seat, direction_top, reverse_played=reverse_played
                )
            elif prev in SEATS:
                expected = self.direction_map[prev]
                other = self._other_map()[prev]
                if seat == expected:
                    self._flip_votes = 0
                    self._open_order_mismatch = 0
                elif seat == other:
                    if _is_reverse(direction_top):
                        token = ("top", str(direction_top))
                        if self._last_reverse_token != token:
                            self._flip_direction(prev, "reverse", token=token)
                    else:
                        self._flip_votes += 1
                        self._open_order_mismatch += 1
                        needed = max(2, int(self.direction_mismatch_frames)) if self._strict else 2
                        if self._open_order_mismatch >= needed:
                            self._flip_direction(seat, "active_seat")
            # Phase 13 P1 / Phase 15: self played 万能+4; the next opponent
            # either draws +4 or fails a challenge and eats +6.  Arm short
            # count debounce for the real next opponent.  If opening direction
            # is still pending after inference, guard both candidate seats
            # provisionally and converge once direction becomes known instead
            # of hard-coding ccw -> right.
            if top_changed and prev == "self" and _is_wild4(latest_top):
                if self._direction_status == "known":
                    target = self.direction_map.get("self")
                    if target in SEATS:
                        base = self._turn_start_counts.get(target)
                        if base is None:
                            base = self._counts.get(target)
                        self.arm_penalty_count_guard(
                            target, baseline=base,
                            frame_idx=self._current_frame(),
                            reason="self_wild4_penalty_draw",
                        )
                else:
                    self._arm_pending_direction_penalty_guard(
                        frame_idx=self._current_frame(),
                        reason="self_wild4_penalty_draw",
                    )
            if prev == "self":
                self._self_drawn_pending = None
                if self._accept_plus4_skip_active and seat != "self":
                    self._accept_plus4_skip_active = False

        self._last_committed_seat = seat
        self.active_seat = seat
        self._turn_start_counts = dict(self._counts)
        self._turn_start_color = previous_effective
        self._turn_start_top = latest_top
        if not self._strict:
            self._turn_reverse_seen = bool(isinstance(latest_top, str) and "Reverse" in latest_top)
        elif _is_reverse(latest_top):
            self._turn_reverse_seen = True

    # --------------------------------------------------------------- public
    def update(self, obs: dict[str, Any]) -> dict[str, Any]:
        self._obs_seq += 1
        if obs.get("frame_idx") is not None:
            try:
                self._frame_idx = int(obs.get("frame_idx"))
            except (TypeError, ValueError):
                self._frame_idx = None
        else:
            self._frame_idx = None

        lifecycle = obs.get("lifecycle_state")
        self._strict = bool(obs.get("strict_mode")) or (lifecycle is not None)
        if lifecycle is not None:
            lifecycle = str(lifecycle)
            if lifecycle == "IN_MATCH" and self._last_lifecycle != "IN_MATCH":
                # Entering the real match: drop every pre-match deal artifact
                # and run a short opening stabilisation window.
                self._strict = True
                self.reset()
                self._in_match = True
                self._opening_remaining = max(0, int(self.opening_stabilize_frames))
                self._strict = True
                self._direction_status = "pending"
                self.play_direction = "ccw"  # fallback map only while pending
            elif lifecycle != "IN_MATCH":
                self._in_match = False
            self._last_lifecycle = lifecycle
        scene = str(obs.get("scene") or self._last_scene or "").lower()
        self._last_scene = scene
        cd = obs.get("countdown_s")
        try:
            cd_i = int(cd) if cd is not None else None
        except (TypeError, ValueError):
            cd_i = None
        if (not self._strict and (scene == "round_end" or obs.get("reset"))) or (
            self._strict and scene == "round_end"
        ):
            was_strict = self._strict
            last_lc = self._last_lifecycle
            self.reset()
            self._strict = was_strict
            if was_strict:
                self._direction_status = "pending"
                self.play_direction = "ccw"
            self._last_lifecycle = last_lc
            return self.snapshot()
        if obs.get("reset"):
            was_strict = self._strict
            last_lc = self._last_lifecycle
            self.reset()
            self._strict = was_strict
            if was_strict:
                self._direction_status = "pending"
                self.play_direction = "ccw"
            self._last_lifecycle = last_lc
            return self.snapshot()
        if (
            not self._strict
            and cd_i is not None and self._last_countdown is not None
            and cd_i > self._last_countdown + 60
        ):
            self.reset()
        if cd_i is not None:
            self._last_countdown = cd_i

        # Strict lifecycle gate: outside IN_MATCH only keep cached view, no
        # inference/events whatsoever.
        if self._strict and not self._in_match:
            self._in_match = True if lifecycle == "IN_MATCH" else self._in_match
            if lifecycle != "IN_MATCH":
                return self.snapshot()

        previous_effective = obs.get("effective_color")
        if previous_effective not in COLORS:
            previous_effective = None
        self._update_counts(obs)
        # Teammate concrete cards / colours (persist last known non-empty).
        tm_cards = obs.get("teammate_cards")
        if isinstance(tm_cards, (list, tuple)) and tm_cards:
            self._teammate_cards = [str(x) for x in tm_cards if x not in (None, "")]
        tm_cols = obs.get("teammate_colors")
        if isinstance(tm_cols, (list, tuple)) and tm_cols:
            self._teammate_colors = [str(x).upper() for x in tm_cols if x not in (None, "")]
        elif self._teammate_cards:
            self._teammate_colors = [
                _card_color(c) or "WILD" for c in self._teammate_cards
            ]

        latest_top = self._last_top_card
        top = obs.get("top_card_label")
        if top not in TOP_UNKNOWN:
            latest_top = top
            self._last_top_card = top

        opening = self._strict and self._opening_remaining > 0
        if opening:
            # Record the system-flipped opening desktop card once.  It is an
            # initial table card, never a CARD_PLAYED action by a seat.
            if (not self._opening_card_emitted
                    and latest_top not in TOP_UNKNOWN):
                self._opening_card_emitted = True
                self._opening_initial_card = latest_top
                c = _card_color(latest_top)
                self._event(
                    "OPENING_CARD",
                    card=latest_top,
                    top_card=latest_top,
                    effective_color=(c if c in COLORS else previous_effective),
                    color=(c if c in COLORS else None),
                )
            # Seed counts/active seat only; no draw/lack/direction/card events.
            raw_seat = str(obs.get("active_seat") or "unknown").lower()
            if raw_seat in SEATS:
                if raw_seat == self._pending_seat:
                    self._pending_streak += 1
                else:
                    self._pending_seat = raw_seat
                    self._pending_streak = 1
                if self._pending_streak >= max(1, int(self.confirm_frames)):
                    if self._last_committed_seat is None:
                        self._last_committed_seat = raw_seat
                    self.active_seat = raw_seat
            self._last_committed_seat = self.active_seat if self.active_seat in SEATS else self._last_committed_seat
            self._turn_start_counts = dict(self._counts)
            self._turn_start_color = previous_effective
            self._turn_start_top = latest_top
            self._opening_remaining -= 1
            return self.snapshot()

        if self.active_seat in SEATS and _is_reverse(latest_top) and not self._strict:
            self._turn_reverse_seen = True

        # Track challenge-prompt screen (failed +4 challenge => +6 penalty) and
        # the recognised drawn card of our own draw_result popup.
        if scene == "challenge_prompt":
            self._challenge_seen = True
            # Accepting +4 (auto-decline challenge prompt -> 接受加牌) starts
            # the penalty/skip window; keep suppressing self attribution until
            # the next non-self committed seat.  challenge_prompt is +4-specific
            # in UNO Duo, so latch even if top extraction is momentarily stale.
            self._accept_plus4_skip_active = True
        if obs.get("plus4_penalty_window") and self._challenge_seen:
            self._accept_plus4_skip_active = True
        drawn_now = obs.get("drawn_card")
        if (scene == "draw_result" and drawn_now not in TOP_UNKNOWN
                and str(drawn_now).lower() != "unknown"):
            self._self_drawn_pending = str(drawn_now)

        # UNO alerts (debounced rising edge) + color selection events.
        # Suppress false positives when the seat still holds 3+ cards (the
        # yellow active-timer ring mimics a banner in 100707 frames); a real
        # UNO alert only occurs at <=2 cards.
        # Endgame/settlement boundary (G3 f1091/f1115): countdown confirmed
        # gone (--:--/??:??) with a 0-card seat, or explicit transition guard
        # -> suppress side/top UNO alerts (stale animation frames otherwise
        # fake "top UNO" when teammate count is 0).
        _counts_now = [self._counts.get(k) for k in ("left", "right", "top")]
        _has_zero_seat = any(
            c is not None and int(c) == 0 for c in _counts_now
        )
        _cd_explicit_missing = bool("countdown_s" in obs and cd is None)
        _suppress_uno = bool(
            obs.get("endgame_timeup_guard") is True
            or scene in ("round_end", "lobby", "settlement")
            or _has_zero_seat
            or (_cd_explicit_missing and _has_zero_seat)
        )
        if not _suppress_uno:
            for seat, key in (("left", "left_uno_alert"), ("right", "right_uno_alert")):
                flag = bool(obs.get(key, False))
                seat_cnt = self._counts.get(seat)
                plausible = seat_cnt is None or int(seat_cnt) <= 2
                if flag:
                    # Count flag persistence even while counts are still being
                    # confirmed; emit only once the confirmed hand <=2 and the
                    # alert has stayed stable for confirm_frames.
                    self._alert_pending[seat] = self._alert_pending.get(seat, 0) + 1
                    if (plausible
                            and self._alert_pending[seat] >= max(1, int(self.confirm_frames))
                            and not self._alert_seen.get(seat)):
                        self._alert_seen[seat] = True
                        self._event("UNO_ALERT", seat=seat)
                else:
                    self._alert_pending[seat] = 0
                    self._alert_seen[seat] = False
            # Teammate (top) UNO inferred from confirmed hand count dropping to 1.
            top_cnt_now = self._counts.get("top")
            if top_cnt_now is not None and int(top_cnt_now) <= 1:
                if not self._alert_seen.get("top"):
                    self._alert_seen["top"] = True
                    self._event("UNO_ALERT", seat="top")
            elif top_cnt_now is not None and int(top_cnt_now) > 2:
                self._alert_seen["top"] = False
        # COLOR_SELECTED requires a stable wild / wild+4 desktop card in
        # context.  The green table background or wild fly-in transition can
        # be misread as color_select for a few frames (114618 f155/f826) and
        # emitted a bogus "选色 -> 绿(G)" seconds before the real 万能 play.
        wild_context = bool(
            _is_wild_label(latest_top) or _is_wild_label(self._last_top_card)
        )
        if (scene == "color_select" and previous_effective in COLORS
                and wild_context):
            if previous_effective == self._last_color_pending:
                self._last_color_streak += 1
            else:
                self._last_color_pending = previous_effective
                self._last_color_streak = 1
            if self._last_color_streak >= max(1, int(self.confirm_frames)) and previous_effective != self._emitted_color:
                seat = self.active_seat if self.active_seat in SEATS else (self._last_committed_seat or "self")
                self._emitted_color = previous_effective
                self._event("COLOR_SELECTED", seat=seat, color=previous_effective)
        else:
            self._last_color_pending = None
            self._last_color_streak = 0
            if scene != "color_select":
                self._emitted_color = None

        raw_seat = str(obs.get("active_seat") or "unknown").lower()
        if raw_seat in SEATS:
            if raw_seat == self._pending_seat:
                self._pending_streak += 1
            else:
                self._pending_seat = raw_seat
                self._pending_streak = 1
            needed = max(1, int(self.confirm_frames))
            if self._pending_streak >= needed:
                self._commit_seat(raw_seat, latest_top, previous_effective)
        elif self._strict and self.active_seat in SEATS:
            # Track seat hold without commit; top changes while the same seat
            # is still active are not attributed until a turn transition.
            pass
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        next_opp = self.next_opponent
        prev_opp = self.prev_opponent

        def _cnt(seat: str) -> Optional[int]:
            v = self._counts.get(seat)
            return int(v) if v is not None else None

        # Only beliefs with confidence above the decision threshold are
        # surfaced as lacks_color; the full ledger is always exported.
        beliefs_out: dict[str, dict[str, dict[str, Any]]] = {}
        lacks: dict[str, list[str]] = {}
        for s in ("left", "right", "top", "self"):
            seat_b: dict[str, dict[str, Any]] = {}
            seat_lacks: list[str] = []
            for color in COLORS:
                b = self._beliefs.get(s, {}).get(color)
                if not b:
                    continue
                seat_b[color] = {
                    "confidence": round(float(b.get("confidence", 0.0)), 4),
                    "last_frame": int(b.get("last_frame", 0)),
                    "reason": str(b.get("reason", "")),
                    "evidence_count": int(b.get("evidence_count", 0)),
                }
                if float(b.get("confidence", 0.0)) >= LACK_CONF_THRESHOLD:
                    seat_lacks.append(color)
            if seat_b:
                beliefs_out[s] = seat_b
            lacks[s] = seat_lacks
        # Keep legacy keys guarantees for left/right/top.
        for s in ("left", "right", "top"):
            lacks.setdefault(s, [])
        played = {
            "colors": dict(self._played_counts.get("colors", {})),
            "actions": dict(self._played_counts.get("actions", {})),
            "numbers": int(self._played_counts.get("numbers", 0)),
            "total": int(self._played_counts.get("total", 0)),
        }
        hand_counts = {s: _cnt(s) for s in SEATS}
        direction_pending = bool(self._strict and self._direction_status == "pending")
        return {
            "active_seat": self.active_seat,
            "play_direction": "unknown" if direction_pending else self.play_direction,
            "direction_status": self._direction_status,
            "direction_pending": direction_pending,
            "next_opponent": next_opp,
            "prev_opponent": prev_opp,
            "opponent_counts": {"left": _cnt("left"), "right": _cnt("right")},
            "self_count": _cnt("self"),
            "next_opponent_count": _cnt(next_opp),
            "prev_opponent_count": _cnt(prev_opp),
            "teammate_count": _cnt("top"),
            "lacks_color": lacks,
            "lacks_beliefs": beliefs_out,
            "beliefs": beliefs_out,
            "next_lacks_color": list(lacks.get(next_opp, [])),
            "prev_lacks_color": list(lacks.get(prev_opp, [])),
            "teammate_lacks_color": list(lacks.get("top", [])),
            "prev_played_card": self._last_played_by_seat.get(prev_opp),
            "last_played_by_seat": dict(self._last_played_by_seat),
            "draw_events": list(self._draw_events),
            "events": list(self._events),
            "last_event_id": int(self._event_seq),
            "played_counts": played,
            "card_counter": {
                "played": played,
                "hand_counts": hand_counts,
                "remaining": {k: v for k, v in hand_counts.items() if k != "self"},
            },
            "teammate_cards": list(self._teammate_cards),
            "teammate_concrete_cards": list(self._teammate_cards),
            "teammate_colors": list(self._teammate_colors),
            "turn_seq": self._turn_seq,
            "opening": bool(self._strict and self._opening_remaining > 0),
            "strict": bool(self._strict),
            "penalty_count_guards": {
                k: {
                    "baseline": int(g.get("baseline", 0)),
                    "floor": int(g.get("floor", 0)),
                    "armed_frame": int(g.get("armed_frame", 0)),
                    "until_frame": int(g.get("until_frame", 0)),
                    "ignored_values": dict(g.get("ignored_values") or {}),
                    "observed_max": int(g.get("observed_max", 0)),
                    "pending_direction": bool(g.get("pending_direction", False)),
                }
                for k, g in self._penalty_count_guards.items()
            },
        }
