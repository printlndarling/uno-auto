"""Structured game-state input for the deterministic UNO Decision engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .cards import Card, COLORS, normalize_color, parse_card

Box = tuple[int, int, int, int]  # x, y, w, h in 1706x960 canvas pixels


@dataclass
class HandCard:
    card: Card
    box: Optional[Box] = None
    raw: str = ""
    # Runtime auto-float cross-check: True = card is raised/selectable on the
    # current self turn, False = dropped/unplayable, None = legacy/offline
    # input without float information (keeps frozen Gold-43 benchmark intact).
    is_floated: Optional[bool] = None

    def as_dict(self) -> dict:
        d = {
            "card": self.card.raw or self.card.label(),
            "box": list(self.box) if self.box else None,
        }
        if self.is_floated is not None:
            d["is_floated"] = bool(self.is_floated)
        return d


@dataclass
class GameState:
    ui_state: str = "normal"            # scene: normal / animation / color_select / ...
    top_card: Any = None                # label string or Card
    active_color: Optional[str] = None  # R/B/G/Y effective colour
    hand_cards: list[Any] = field(default_factory=list)
    teammate_cards: list[Any] = field(default_factory=list)  # visible teammate hand in duo
    opponent_counts: list[int] = field(default_factory=list)  # remaining cards per opponent
    countdown_s: Optional[float] = None  # top-left total match timer in seconds
    game_mode: str = "duo"              # "duo" (2v2) | "solo"
    same_color_all_out: bool = False    # high-multiplier custom rule enabled
    turn_owner: Optional[str] = "self"  # self | teammate | opponent | unknown | None
    hand_cards_complete: bool = True
    color_choice: Optional[str] = None  # explicit colour choice for C / wild
    prefer_color: Optional[str] = None  # optional strategy colour preference
    # Tri-state +2 stack override: None/True = strict rule 3 (+2-only response),
    # False = visual/temporal evidence that the visible +2 is already settled
    # (normal playable turn); only then may base matching apply.
    plus2_stack_active: Optional[bool] = None
    # Real-device +2 rule: when attacked by +2 with no stackable +2 (or no
    # floated stackable card), the App auto-penalizes; output N (wait) instead
    # of D (never tap the draw pile).  Runtime default True; offline Gold-43
    # benchmark passes False to keep frozen v1.50 comparisons stable.
    auto_penalty_on_plus2: bool = True
    # Newly drawn card shown in the draw_result 「保留/打出」 popup (card label
    # or "unknown"), recognised by the reused classifiers in the pipeline.
    drawn_card: Optional[str] = None
    # Phase 6 runtime popup semantics: the real draw_result popup is only
    # shown when the drawn card is playable; top-card recognition is often
    # occluded by the popup, so a trusted drawn-card label may override a
    # mismatching occluded top read.  Offline/legacy default stays False.
    draw_result_popup_hint: bool = False
    draw_result_top_occluded: bool = False
    # ---- Phase 3 global table context (opt-in; offline legacy default False)
    table_context_present: bool = False
    active_seat: Optional[str] = None
    play_direction: str = "ccw"          # ccw default: self->right->top->left
    next_opponent: Optional[str] = None  # default from direction (right)
    prev_opponent: Optional[str] = None  # default from direction (left)
    opponent_counts_by_seat: dict[str, int] = field(default_factory=dict)
    opponent_lacks_color: dict[str, list[str]] = field(default_factory=dict)
    teammate_lacks_color: list[str] = field(default_factory=list)
    teammate_colors: list[str] = field(default_factory=list)
    prev_played_card: Optional[str] = None
    table_context: dict[str, Any] = field(default_factory=dict)
    # Phase 9: tri-state wild+4 penalty window.  None keeps legacy/offline
    # behavior (wait N on wild4 + zero floated); True means runtime confirmed
    # a genuine self +4 penalty window (badge/challenge/accept animation);
    # False means runtime confirmed an ordinary stable self turn.
    plus4_penalty_window: Optional[bool] = None
    # Phase 13: tri-state +2 penalty window, mirroring plus4_penalty_window.
    # None = offline/legacy conservative wait; True = genuine self +2 penalty
    # animation/badge; False = runtime confirmed stable ordinary self turn
    # (zero floated + top +2 => immediately emit D instead of waiting).
    plus2_penalty_window: Optional[bool] = None

    # ---- flexible constructors -------------------------------------------
    @classmethod
    def from_dict(cls, d: dict) -> "GameState":
        active = d.get("active_color", d.get("effective_color"))
        ui = d.get("ui_state", d.get("scene", "normal"))
        opp = d.get("opponent_counts") or d.get("opponents") or []
        if opp and isinstance(opp[0], dict):
            opp = [int(o.get("count", o.get("cards", 0))) for o in opp]
        teammate = d.get("teammate_cards") or []
        if isinstance(teammate, str):
            teammate = [x.strip() for x in teammate.replace("，", ",").split(",") if x.strip()]
        state = cls(
            ui_state=str(ui).strip().lower() if ui else "normal",
            top_card=d.get("top_card"),
            active_color=normalize_color(active),
            hand_cards=d.get("hand_cards") or [],
            teammate_cards=teammate,
            opponent_counts=[int(x) for x in opp if isinstance(x, (int, float))] if not isinstance(opp, (int, float)) else [],
            countdown_s=d.get("countdown_s"),
            game_mode=str(d.get("game_mode", "duo")).strip().lower(),
            same_color_all_out=bool(d.get("same_color_all_out", d.get("all_out_same_color", False))),
            turn_owner=d.get("turn_owner", "self"),
            hand_cards_complete=bool(d.get("hand_cards_complete", True)),
            color_choice=normalize_color(d.get("color_choice")),
            prefer_color=normalize_color(d.get("prefer_color")),
            plus2_stack_active=(
                None if d.get("plus2_stack_active") is None
                else bool(d.get("plus2_stack_active"))
            ),
            auto_penalty_on_plus2=bool(d.get("auto_penalty_on_plus2", True)),
            drawn_card=d.get("drawn_card"),
            draw_result_popup_hint=bool(d.get("draw_result_popup_hint", False)),
            draw_result_top_occluded=bool(d.get("draw_result_top_occluded", False)),
            table_context_present=bool(
                d.get("table_context_present", False)
                or (isinstance(d.get("table_context"), dict) and d.get("table_context"))
            ),
            active_seat=d.get("active_seat") or (d.get("table_context") or {}).get("active_seat"),
            play_direction=str(
                d.get("play_direction")
                or (d.get("table_context") or {}).get("play_direction")
                or "ccw"
            ),
            next_opponent=(
                d.get("next_opponent") or (d.get("table_context") or {}).get("next_opponent")
            ),
            prev_opponent=(
                d.get("prev_opponent") or (d.get("table_context") or {}).get("prev_opponent")
            ),
            opponent_counts_by_seat=dict(
                d.get("opponent_counts_by_seat")
                or (d.get("table_context") or {}).get("opponent_counts")
                or {}
            ),
            opponent_lacks_color=dict(
                d.get("opponent_lacks_color")
                or (d.get("table_context") or {}).get("lacks_color")
                or {}
            ),
            teammate_lacks_color=list(
                d.get("teammate_lacks_color")
                or (d.get("table_context") or {}).get("teammate_lacks_color")
                or []
            ),
            teammate_colors=list(
                d.get("teammate_colors")
                or (d.get("table_context") or {}).get("teammate_colors")
                or []
            ),
            prev_played_card=(
                d.get("prev_played_card") or (d.get("table_context") or {}).get("prev_played_card")
            ),
            table_context=dict(d.get("table_context") or {}),
            plus4_penalty_window=(
                None
                if d.get("plus4_penalty_window", (d.get("table_context") or {}).get("plus4_penalty_window")) is None
                else bool(d.get("plus4_penalty_window", (d.get("table_context") or {}).get("plus4_penalty_window")))
            ),
            plus2_penalty_window=(
                None
                if d.get("plus2_penalty_window", (d.get("table_context") or {}).get("plus2_penalty_window")) is None
                else bool(d.get("plus2_penalty_window", (d.get("table_context") or {}).get("plus2_penalty_window")))
            ),
        )
        # Clean numeric count mapping (ignore None / bad entries).
        cleaned_counts: dict[str, int] = {}
        for k, v in (state.opponent_counts_by_seat or {}).items():
            if v is None:
                continue
            try:
                cleaned_counts[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
        state.opponent_counts_by_seat = cleaned_counts
        # Normalize lacks-colour values to lists of valid colour codes.
        norm_lacks: dict[str, list[str]] = {}
        for seat, vals in (state.opponent_lacks_color or {}).items():
            if isinstance(vals, str):
                vals = [vals]
            norm_lacks[str(seat)] = [
                str(c).upper() for c in (vals or []) if str(c).upper() in COLORS
            ]
        state.opponent_lacks_color = norm_lacks
        state.teammate_lacks_color = [
            str(c).upper() for c in (state.teammate_lacks_color or [])
            if str(c).upper() in COLORS
        ]
        state.teammate_colors = [
            str(c).upper() for c in (state.teammate_colors or [])
            if str(c).upper() in ("R", "Y", "G", "B", "WILD")
        ]
        if state.opponent_counts and not state.opponent_counts_by_seat:
            # Back-compat positional counts remain available to legacy branch.
            if len(state.opponent_counts) >= 1:
                state.opponent_counts_by_seat.setdefault("right", int(state.opponent_counts[0]))
            if len(state.opponent_counts) >= 2:
                state.opponent_counts_by_seat.setdefault("left", int(state.opponent_counts[1]))
        if isinstance(d.get("countdown_s"), str):
            try:
                state.countdown_s = float(d["countdown_s"])
            except ValueError:
                state.countdown_s = None
        return state


def parse_hand(raw_cards: list[Any]) -> tuple[list[HandCard], list[str]]:
    """Parse flexible hand entries into HandCards; returns (parsed, bad_labels)."""
    parsed: list[HandCard] = []
    bad: list[str] = []
    for item in raw_cards or []:
        if isinstance(item, HandCard):
            parsed.append(item)
            continue
        box = None
        is_floated = None
        label: Any
        if isinstance(item, dict):
            label = item.get("card", item.get("label", item.get("name", item.get("text"))))
            b = item.get("box", item.get("bbox"))
            if b is not None:
                box = tuple(int(v) for v in b[:4])  # type: ignore[assignment]
            elif all(k in item for k in ("x", "y", "w", "h")):
                box = (int(item["x"]), int(item["y"]), int(item["w"]), int(item["h"]))
            fl = item.get("is_floated", item.get("floated"))
            if fl is not None:
                is_floated = bool(fl)
        else:
            label = item
        card = parse_card(label)
        if card is None:
            bad.append(str(label))
            continue
        parsed.append(HandCard(card=card, box=box, raw=str(label), is_floated=is_floated))
    return parsed, bad


def parse_deck(raw_cards: list[Any] | str | None) -> list[Card]:
    if not raw_cards:
        return []
    if isinstance(raw_cards, str):
        raw_cards = [x.strip() for x in raw_cards.replace("，", ",").split(",") if x.strip()]
    out: list[Card] = []
    for item in raw_cards:
        label = item.get("card", item.get("label")) if isinstance(item, dict) else item
        c = parse_card(label)
        if c is not None:
            out.append(c)
    return out
