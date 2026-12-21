"""Deterministic UNO Duo rule & policy engine (pure Python, zero dependencies).

Output protocol is frozen phase1 v1.50:
    P x y | UP x y | PC x y C | UPC x y C | C color | D | N

Policy priority implemented (mirrors phase1/prompt.py rules 1-8):
  1. Protocol/fence safety: only bottom-hand clickable boxes are emitted;
     anything uncertain or unclickable degrades to N.
  2. Base matching: same colour, same number, or same standard action type
     (skip / reverse / +2 may cross colour).
  3. +2 stack override: when the top card is +2, only a +2 (any colour) may be
     stacked; no +2 -> D.  Wild/+4 and other cards are illegal in this state.
  4. +4 caution: prefer a non-wild play; when holding a card of the active
     colour, ordinary wild and +4 are de-prioritised (never chosen over it).
  5. Same-colour all-out (custom high-multiplier rooms, opt-in flag): if legal
     and >=2 cards of the active colour are held, prefer that colour group.
  6. Endgame order: play out immediately when winning (1 card) > block when an
     opponent has 1-2 cards (skip/reverse/+2/colour change) > same-colour all
     out > stop-loss high deduction cards when countdown <= 30s > default
     (keep high-value cards, prefer low-cost non-wild cards).
  7. UNO compound: with exactly 2 cards in hand, playing one prefixes UP/UPC;
     wild/+4 carry a chosen colour; an explicit color_select dialog emits C.
  8. Any unsupported scene/popup/unknown card/unknown top degrades to N.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from uno_engine.protocol import Action, parse_action

from .cards import COLORS, Card, normalize_color, parse_card
from .rois_bridge import box_center_norm  # tiny helper kept dependency-free
from .state import GameState, HandCard, parse_deck, parse_hand

ACTIONABLE_SCENES = {"normal", "uno_two_cards", "plus2_stack"}
# draw_result is handled as an explicit internal response scene (DRAW_PLAY /
# DRAW_KEEP); the frozen phase1 v1.50 protocol grammar is not modified.
UNSUPPORTED_SCENES = {"animation", "challenge_prompt", "round_end", "other", "partial", "unknown"}
FENCE_Y_MIN = 550  # phase1 v1.50 hard fence: y_norm >= 0.55 * 1000
DRAW_KEEP_NORM = (435, 651)
DRAW_PLAY_NORM = (570, 650)


@dataclass
class Decision:
    kind: str
    x_norm: Optional[int] = None
    y_norm: Optional[int] = None
    color: Optional[str] = None
    line: str = "N"
    reason: str = ""
    selected_card: Optional[str] = None
    legal_cards: list[str] = field(default_factory=list)
    flags: dict[str, Any] = field(default_factory=dict)
    strategy_reason: str = ""

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "x_norm": self.x_norm,
            "y_norm": self.y_norm,
            "color": self.color,
            "line": self.line,
            "reason": self.reason,
            "selected_card": self.selected_card,
            "legal_cards": self.legal_cards,
            "flags": self.flags,
            "strategy_reason": self.strategy_reason,
        }


@dataclass
class _Cand:
    hand: HandCard
    index: int
    is_wild: bool
    changes_color: bool
    blocking: bool
    wild_rank: int
    cost: int

    @property
    def label(self) -> str:
        return self.hand.raw or self.hand.card.label()


def _state_of(state: GameState | dict) -> GameState:
    return state if isinstance(state, GameState) else GameState.from_dict(state)


def _teammate_feed_color(state: GameState) -> Optional[str]:
    if state.game_mode != "duo":
        return None
    cards = parse_deck(state.teammate_cards)
    if not (1 <= len(cards) <= 2):
        return None
    counts = {c: 0 for c in COLORS}
    for c in cards:
        if c.color in counts:
            counts[c.color] += 1
    if not any(counts.values()):
        return None
    return max(COLORS, key=lambda k: (counts[k], -COLORS.index(k)))


COLOR_CN = {"R": "红", "Y": "黄", "G": "绿", "B": "蓝", "WILD": "万能"}
SEAT_CN = {"right": "右", "left": "左", "top": "队友", "self": "己"}


def _tactical_context(st: GameState) -> dict[str, Any]:
    """Normalize optional Phase 3 table context into scoring inputs."""
    direction = (st.play_direction or "ccw").lower()
    if direction not in ("ccw", "cw"):
        direction = "ccw"
    counts: dict[str, int] = {}
    for k, v in (st.opponent_counts_by_seat or {}).items():
        try:
            counts[str(k)] = int(v)
        except (TypeError, ValueError):
            pass
    if not counts and st.opponent_counts:
        valid = [int(n) for n in st.opponent_counts if isinstance(n, (int, float))]
        if valid:
            counts["right"] = valid[0]
        if len(valid) >= 2:
            counts["left"] = valid[1]
    next_opp = st.next_opponent or ("right" if direction == "ccw" else "left")
    prev_opp = st.prev_opponent or ("left" if direction == "ccw" else "right")
    tm_cards = parse_deck(st.teammate_cards)
    ctx_tm = st.table_context.get("teammate_count") if isinstance(st.table_context, dict) else None
    try:
        tm_ctx_n = int(ctx_tm) if ctx_tm is not None else 0
    except (TypeError, ValueError):
        tm_ctx_n = 0
    tm_count = len(tm_cards) or tm_ctx_n
    tm_colors: list[str] = []
    # Single authoritative teammate colour source.  Previously the list was
    # appended from teammate_colors + parsed teammate_cards + table_context,
    # tripling every colour and distorting wild colour scoring (213018 f55/f80).
    tm_color_src: Any = None
    if (isinstance(st.table_context, dict)
            and st.table_context.get("teammate_colors")):
        tm_color_src = st.table_context.get("teammate_colors")
    elif st.teammate_colors:
        tm_color_src = st.teammate_colors
    elif tm_cards:
        tm_color_src = [c.color for c in tm_cards]
    for c in tm_color_src or []:
        cu = str(c).upper()
        if cu in COLORS:
            tm_colors.append(cu)
    lacks: dict[str, list[str]] = {}
    raw_lacks = st.opponent_lacks_color or {}
    if isinstance(st.table_context, dict) and not raw_lacks:
        raw_lacks = st.table_context.get("lacks_color") or {}
    for seat, vals in (raw_lacks or {}).items():
        if isinstance(vals, str):
            vals = [vals]
        lacks[str(seat)] = [str(c).upper() for c in (vals or []) if str(c).upper() in COLORS]
    # Phase 6 belief ledger: when structured beliefs are provided, override
    # with only high-confidence entries (>=0.50).  Low-confidence/opening
    # evidence must never influence tactical decisions.
    if isinstance(st.table_context, dict):
        beliefs = (st.table_context.get("lacks_beliefs")
                   or st.table_context.get("beliefs") or {})
        if isinstance(beliefs, dict) and beliefs:
            for seat, bmap in beliefs.items():
                if not isinstance(bmap, dict):
                    continue
                high = []
                for col, ev in bmap.items():
                    cu = str(col).upper()
                    if cu not in COLORS or not isinstance(ev, dict):
                        continue
                    try:
                        conf = float(ev.get("confidence", 0.0))
                    except (TypeError, ValueError):
                        conf = 0.0
                    if conf >= 0.50:
                        high.append(cu)
                lacks[str(seat)] = high
    if "top" not in lacks and st.teammate_lacks_color:
        lacks["top"] = [str(c).upper() for c in st.teammate_lacks_color if str(c).upper() in COLORS]
    prev_played = parse_card(st.prev_played_card)
    return {
        "direction": direction,
        "counts": counts,
        "next_opponent": next_opp,
        "prev_opponent": prev_opp,
        "next_count": counts.get(next_opp),
        "prev_count": counts.get(prev_opp),
        "teammate_count": tm_count,
        "teammate_colors": tm_colors,
        "next_lacks": lacks.get(next_opp, []),
        "prev_lacks": lacks.get(prev_opp, []),
        "teammate_lacks": lacks.get("top", []),
        "lacks": lacks,
        "prev_played_card": prev_played,
        "prev_played_color": (prev_played.color if prev_played and not prev_played.is_wild else None),
    }


def _tactical_color_choice(
    st: GameState, remaining: list[HandCard], tc: dict[str, Any]
) -> tuple[str, str, dict[str, int], str]:
    counts = {c: 0 for c in COLORS}
    for h in remaining:
        if h.card.color in counts:
            counts[h.card.color] += 1
    if st.color_choice in COLORS:
        return st.color_choice, "explicit_color_choice", counts, f"显式指定颜色{COLOR_CN[st.color_choice]}"
    if st.prefer_color in COLORS:
        return st.prefer_color, "prefer_color", counts, f"偏好颜色{COLOR_CN[st.prefer_color]}"
    team_n = int(tc.get("teammate_count") or 0)
    team_cols = list(tc.get("teammate_colors") or [])
    next_lacks = list(tc.get("next_lacks") or [])
    next_threat = tc.get("next_count") is not None and int(tc["next_count"]) <= 2
    team_freq = {c: team_cols.count(c) for c in COLORS}
    team_major = max(COLORS, key=lambda k: (team_freq[k], -COLORS.index(k))) if team_cols else None

    # Priority 1 emergency: if next opponent lacks a known colour, switch to it.
    if next_threat and next_lacks:
        pool = [c for c in COLORS if c in next_lacks]
        chosen = max(pool, key=lambda k: (counts[k], team_freq[k], -COLORS.index(k)))
        return chosen, "tactical_next_missing_color", counts, (
            f"下家({SEAT_CN.get(tc['next_opponent'], tc['next_opponent'])}仅剩{tc['next_count']}张)"
            f"改缺色{COLOR_CN[chosen]}封锁出牌"
        )
    # Priority 2 teammate kill setup: feed the teammate's held colour.
    if 1 <= team_n <= 2 and team_cols:
        chosen = max(COLORS, key=lambda k: (team_freq[k], counts[k], -COLORS.index(k)))
        return chosen, "tactical_teammate_color", counts, (
            f"队友仅剩{team_n}张, 万能选{COLOR_CN[chosen]}助攻队友出牌"
        )
    # Midgame/other: own majority + teammate colours + next missing colour.
    def _score(c: str) -> tuple[int, int]:
        s = counts[c] * 2
        s += team_freq[c] * (6 if team_n <= 3 else 2)
        if c in next_lacks:
            s += 18
        if st.active_color in COLORS and c == st.active_color:
            s += 1
        return s, -COLORS.index(c)
    chosen = max(COLORS, key=_score)
    if team_freq[chosen] > 0 and team_n <= 3:
        reason = "tactical_color_balance"
        text = f"综合手牌/队友颜色选{COLOR_CN[chosen]}"
        if chosen in next_lacks:
            reason = "tactical_next_missing_color"
            text = f"综合手牌并封锁下家缺色{COLOR_CN[chosen]}"
        return chosen, reason, counts, text
    if chosen in next_lacks:
        return chosen, "tactical_next_missing_color", counts, f"封锁下家缺色{COLOR_CN[chosen]}"
    if counts[chosen] > 0:
        reason = "tactical_color_balance" if team_freq[chosen] > 0 else "hand_majority"
        text = (f"综合手牌/队友颜色选{COLOR_CN[chosen]}"
                if team_freq[chosen] > 0 else f"手牌多数色{COLOR_CN[chosen]}")
        return chosen, reason, counts, text
    # Midgame (team_n > 3) top score can be a teammate-held colour we have
    # zero cards of; do not fall through to the old active colour (green)
    # fallback when own cards exist.  Pick the best remaining own colour.
    if team_freq[chosen] > 0 and team_n > 3:
        own_colors = [c for c in COLORS if counts[c] > 0]
        if own_colors:
            alt = max(own_colors, key=_score)
            reason = ("tactical_color_balance" if team_freq[alt] > 0
                      else "hand_majority")
            text = (f"队友主色{COLOR_CN[chosen]}己方无牌,改选手牌多数色"
                    f"{COLOR_CN[alt]}")
            return alt, reason, counts, text
    if st.active_color in COLORS:
        return st.active_color, "active_color_fallback", counts, f"沿用当前有效色{COLOR_CN[st.active_color]}"
    return COLORS[0], "default_fallback", counts, f"默认颜色{COLOR_CN[COLORS[0]]}"


def _hand_float_truth(raw_cards: list[Any]) -> tuple[bool, bool, int]:
    """Inspect raw hand entries for official UI float info (independent of label parse)."""
    entries = 0
    with_info = 0
    any_floated = False
    for item in raw_cards or []:
        entries += 1
        val: Any = None
        if isinstance(item, HandCard):
            val = item.is_floated
        elif isinstance(item, dict):
            if "is_floated" in item:
                val = item.get("is_floated")
            elif "floated" in item:
                val = item.get("floated")
        if val is not None:
            with_info += 1
            if bool(val):
                any_floated = True
    return with_info > 0 and entries > 0, any_floated, entries


def choose_color_with_reason(state: GameState, remaining: list[HandCard]) -> tuple[str, str, dict[str, int]]:
    """Deterministic colour choice plus provenance/reason for explicit logs.

    Priority: explicit color_choice > prefer_color > teammate feed (duo when
    teammate has 1-2 cards) > own majority colour > active colour > R.
    Tie-break is deterministic COLORS order (R,B,G,Y).
    """
    counts = {c: 0 for c in COLORS}
    for h in remaining:
        if h.card.color in counts:
            counts[h.card.color] += 1
    if state.color_choice in COLORS:
        return state.color_choice, "explicit_color_choice", counts
    if state.prefer_color in COLORS:
        return state.prefer_color, "prefer_color", counts
    if state.table_context_present:
        tc = _tactical_context(state)
        c, why, cs, _txt = _tactical_color_choice(state, remaining, tc)
        return c, why, cs
    feed = _teammate_feed_color(state)
    if feed:
        return feed, "duo_teammate_feed", counts
    if any(counts.values()):
        return max(COLORS, key=lambda k: (counts[k], -COLORS.index(k))), "hand_majority", counts
    if state.active_color in COLORS:
        return state.active_color, "active_color_fallback", counts
    return COLORS[0], "default_fallback", counts


def choose_color(state: GameState, remaining: list[HandCard]) -> str:
    """Colour choice for wild/+4 or an independent C command."""
    return choose_color_with_reason(state, remaining)[0]


def _card_cn(card: Card) -> str:
    return card.label()


COMPONENT_KEYS = (
    "priority_tier", "win_bonus", "stop_loss_bonus", "block_next",
    "lack_color_switch", "avoid_feed", "teammate_synergy",
    "high_value_dump", "save_power_card", "deck_bias", "attack_value",
    "avoid_skip_teammate", "legality", "strategy_fit",
    "wild4_illegal_bluff_penalty",
)

# Phase 13 P0/strategy: illegal bluff 万能+4 penalty when the recognised hand
# still holds at least one non-wild playable card of the effective colour (so
# a challenge would succeed and the +4 play is illegal).  Stronger when the
# next opponent is at <=2 cards.  The <=30s stop-loss branch returns before
# this component, preserving the extreme endgame exception.
WILD4_ILLEGAL_BLUFF_PENALTY_BASE = -350.0
WILD4_ILLEGAL_BLUFF_PENALTY_THREAT = -600.0


def _blank_components() -> dict[str, float]:
    return {k: 0.0 for k in COMPONENT_KEYS}


def _round_components(comp: dict[str, float]) -> dict[str, float]:
    out: dict[str, float] = {}
    for k in COMPONENT_KEYS:
        v = float(comp.get(k, 0.0))
        out[k] = int(round(v)) if abs(v - round(v)) < 1e-9 else round(v, 2)
    return out


def _teammate_playable_after(
    played: Optional[Card], resulting_color: Optional[str], teammate_cards: list[Card]
) -> list[Card]:
    """Concrete teammate cards legally playable on the resulting top card."""
    if not teammate_cards or played is None:
        return []
    out: list[Card] = []
    for tc in teammate_cards:
        # Wild / wild+4 are colour-agnostic and therefore not evidence of a
        # concrete same-colour / same-face follow-up (Phase 9: avoid fake
        # "队友可接万能+4" synergy and rationale noise).
        if tc.is_wild:
            continue
        ok = False
        if resulting_color in COLORS and tc.color == resulting_color:
            ok = True
        elif (played.kind == "number" and tc.kind == "number"
              and played.value == tc.value):
            ok = True
        elif played.kind in ("skip", "reverse", "draw2") and tc.kind == played.kind:
            ok = True
        if ok:
            out.append(tc)
    return out


def _color_candidate_scores(
    st: GameState, remaining: list[HandCard], tc: dict[str, Any]
) -> list[dict[str, Any]]:
    """Transparent component scores for the four colour choices."""
    counts = {c: 0 for c in COLORS}
    for h in remaining:
        if h.card.color in counts:
            counts[h.card.color] += 1
    team_cols = list(tc.get("teammate_colors") or [])
    team_freq = {c: team_cols.count(c) for c in COLORS}
    next_lacks = set(tc.get("next_lacks") or [])
    team_n = int(tc.get("teammate_count") or 0)
    # Concrete teammate cards make colour synergy verifiable rather than
    # merely trusting a colour histogram.
    tm_concrete = parse_deck(st.teammate_cards)
    tm_concrete_cols = [c.color for c in tm_concrete if c.color in COLORS]
    rows: list[dict[str, Any]] = []
    for col in COLORS:
        comp = _blank_components()
        comp["deck_bias"] = counts[col] * 2.0
        if 1 <= team_n <= 2:
            if tm_concrete_cols:
                comp["teammate_synergy"] = tm_concrete_cols.count(col) * 8.0
            else:
                comp["teammate_synergy"] = team_freq[col] * 4.0
        else:
            comp["teammate_synergy"] = min(team_freq[col], 4) * 1.5
        if col in next_lacks:
            comp["lack_color_switch"] = 18.0 if (tc.get("next_count") is not None and int(tc["next_count"]) <= 2) else 6.0
        if st.active_color in COLORS and col == st.active_color:
            comp["deck_bias"] += 1.0
        # Own cards can actually be played in the chosen colour: real value,
        # not just raw count.
        own_playable = counts[col]
        comp["high_value_dump"] = own_playable * 1.0
        total = sum(comp.values())
        rows.append({
            "color": col,
            "total": round(total, 2),
            "components": _round_components(comp),
        })
    rows.sort(key=lambda r: (-float(r["total"]), COLORS.index(r["color"])))
    return rows


def _score_hand_candidate(
    st: GameState,
    top: Card,
    hand: list[HandCard],
    c: _Cand,
    active: str,
    tc: dict[str, Any],
    flags: dict[str, Any],
    *,
    win: bool,
    stop_loss: bool,
    next_threat: bool,
    teammate_setup: bool,
    plus2_resolved: bool,
) -> tuple[float, dict[str, float], str, str]:
    """Explainable component score for one floated playable card.

    Components are additive and exported verbatim to decision_trace logs:
      priority_tier, win_bonus, stop_loss_bonus, block_next,
      lack_color_switch, avoid_feed, teammate_synergy, high_value_dump,
      save_power_card, deck_bias, attack_value, avoid_skip_teammate,
      legality, strategy_fit.
    """
    card = c.hand.card
    kind = card.kind
    label = _card_cn(card)
    comp = _blank_components()
    next_opp = tc["next_opponent"]
    prev_opp = tc["prev_opponent"]
    next_n = tc["next_count"]
    prev_n = tc["prev_count"]
    team_n = int(tc["teammate_count"] or 0)
    team_cols = list(tc["teammate_colors"])
    team_set = set(team_cols)
    team_freq = {col: team_cols.count(col) for col in COLORS}
    next_lacks = set(tc["next_lacks"])
    prev_color = tc["prev_played_color"]
    avoid_wild4 = bool(flags.get("avoid_wild4"))
    own_counts = {col: 0 for col in COLORS}
    for h in hand:
        if h.card.color in own_counts:
            own_counts[h.card.color] += 1

    remaining = [h for i, h in enumerate(hand) if i != c.index]
    wild_color: Optional[str] = None
    wild_cn = ""
    if card.is_wild:
        wild_color, _wcode, _wcounts = choose_color_with_reason(st, remaining)
        if wild_color not in COLORS:
            wild_color = (next(iter(next_lacks), None) if next_threat else None) or active
        wild_cn = COLOR_CN.get(str(wild_color), str(wild_color))
    resulting_color = card.color if card.color in COLORS else (
        wild_color if wild_color in COLORS else active
    )
    # Phase 16: a wild only "changes colour" when its chosen colour really
    # leaves the current effective colour.  A same-colour wild has no colour
    # control effect and must not earn the full block_next bonus (G1 f178).
    if card.is_wild:
        changes_color = bool(wild_color in COLORS and wild_color != active)
    else:
        changes_color = bool(card.color in COLORS and card.color != active)
    is_attack = kind in ("draw2", "skip", "wild4", "reverse")
    concrete_tm = parse_deck(st.teammate_cards)
    playable_tm = _teammate_playable_after(card, resulting_color, concrete_tm)

    if win:
        comp["priority_tier"] = 1_000_000.0
        comp["win_bonus"] = 1000.0 + float(card.cost)
        return sum(comp.values()), _round_components(comp), "win", f"仅剩1张, 直接打出{label}获胜"

    if stop_loss:
        comp["priority_tier"] = 5000.0
        attack_tie = {"wild4": 4, "wild": 3, "draw2": 2, "skip": 1, "reverse": 1}
        comp["stop_loss_bonus"] = float(card.cost) * 30.0 + attack_tie.get(kind, 0) * 0.1
        comp["high_value_dump"] = float(card.cost) + ((card.value or 0) * 0.05 if kind == "number" else 0.0)
        if kind in ("wild", "wild4"):
            text = f"残局≤30秒, 优先挤出最高负分牌{label}(选{wild_cn})"
        else:
            text = f"残局≤30秒, 优先挤出最高负分牌{label}"
        return sum(comp.values()), _round_components(comp), "stop_loss_high_card", text

    # ---- shared situational components ---------------------------------
    if not (next_threat or teammate_setup):
        comp["priority_tier"] = 1000.0
    elif next_threat:
        comp["priority_tier"] = 3000.0
    else:
        comp["priority_tier"] = 2000.0

    nc = int(next_n) if next_n is not None else None
    # Phase 13: penalise illegal bluff 万能+4 when a same-effective-colour
    # non-wild card is held (challenge would succeed).  No penalty when the
    # hand truly lacks that colour (legal wild4, e.g. G3 f765) and never in
    # the <=30s stop-loss branch (returned above).
    if kind == "wild4":
        # Phase 14 P2 (m001 f299 黄0 misread as unfloated 绿0): only cards
        # that are actually legal/floated count as same-colour bluff proof.
        # Offline trace states carry is_floated=None so Gold-43 / r02 keep
        # identical scoring; runtime float info excludes unfloated misreads.
        float_info_present_hand = any(h.is_floated is not None for h in hand)
        same_color_nonwild = sorted({
            _card_cn(h.card) for h in hand
            if (not h.card.is_wild) and h.card.color == active
            and (not float_info_present_hand or h.is_floated is True)
        })
        if same_color_nonwild:
            comp["wild4_illegal_bluff_penalty"] = (
                WILD4_ILLEGAL_BLUFF_PENALTY_THREAT
                if (nc is not None and nc <= 2)
                else WILD4_ILLEGAL_BLUFF_PENALTY_BASE
            )
            flags["wild4_illegal_bluff_risk"] = True
            flags["wild4_illegal_bluff_same_color"] = same_color_nonwild
    if nc is not None and nc <= 4:
        if nc <= 2:
            if is_attack or changes_color or card.color in next_lacks:
                comp["block_next"] = 60.0
            if next_lacks:
                if card.is_wild and wild_color in next_lacks:
                    comp["lack_color_switch"] = 55.0 if wild_color != active else 15.0
                elif card.color in next_lacks:
                    comp["lack_color_switch"] = 55.0 if card.color != active else 15.0
            # Penalise feeding the opponent's playable colour when the active
            # colour is not one of their known missing colours.
            if (kind == "number" and card.color == active
                    and (not next_lacks or active not in next_lacks)):
                comp["avoid_feed"] = -25.0
            elif (card.color == active and not changes_color and not is_attack
                  and next_lacks and active not in next_lacks):
                comp["avoid_feed"] = -25.0
        else:  # 3-4 cards left: weaker but meaningful block incentive
            if is_attack or changes_color:
                # Phase 16 P1 (211859 m003 f672): next opponent at 3 cards is
                # one step from UNO; give attack/colour-change a light +16
                # (double the prior +8) while nc==4 keeps the old +8 tier.
                comp["block_next"] = 16.0 if nc == 3 else 8.0
            if next_lacks and card.color in next_lacks and card.color != active:
                comp["lack_color_switch"] = 15.0

    # Attack strength (keeps +2 > Skip > Wild4 > Reverse ordering).
    if next_threat:
        if kind == "draw2":
            comp["attack_value"] = 120.0 + (40.0 if nc == 1 else 0.0)
        elif kind == "skip":
            comp["attack_value"] = 100.0 + (30.0 if nc == 1 else 0.0)
        elif kind == "wild4":
            comp["attack_value"] = 80.0 + (20.0 if nc == 1 else 0.0)
            if avoid_wild4 and nc is not None and nc > 1:
                comp["save_power_card"] = -60.0
            elif avoid_wild4 and nc == 1:
                comp["save_power_card"] = -5.0
        elif kind == "reverse":
            comp["attack_value"] = 40.0 + (30.0 if prev_opp == "top" else 0.0)
            if prev_opp == "top":
                comp["avoid_skip_teammate"] = 0.0
            else:
                # Never claim "avoid their 1-card turn" when next holds 2+
                # (fixes 235122 f288 rationale hardcode).
                comp["block_next"] = max(comp["block_next"], 40.0)
    elif kind in ("draw2", "skip", "wild4"):
        # Midgame attack cards still carry a subtle control value only when
        # the opponent is close to going out; otherwise save_power dominates.
        if nc is not None and nc <= 4:
            comp["attack_value"] = 3.0 if kind == "draw2" else (2.0 if kind == "skip" else 1.0)

    # Teammate concrete-card synergy.
    if concrete_tm:
        if playable_tm:
            n_play = len(playable_tm)
            if 1 <= team_n <= 2:
                comp["teammate_synergy"] = 20.0 + min(8.0, 4.0 * (n_play - 1))
            else:
                comp["teammate_synergy"] = 8.0 + min(6.0, 2.0 * n_play)
        else:
            comp["teammate_synergy"] = 0.0
    elif team_cols:
        # Color-only fallback gets a deliberately smaller score than a
        # verified concrete playable teammate card.
        if resulting_color in team_set:
            comp["teammate_synergy"] = 6.0 if 1 <= team_n <= 2 else 2.0

    if 1 <= team_n <= 2 and team_set:
        # Feed their concrete colour when they are about to win.
        if concrete_tm:
            concrete_cols = {t.color for t in concrete_tm if t.color in COLORS}
            if resulting_color in concrete_cols and playable_tm:
                comp["teammate_synergy"] += 15.0
        elif resulting_color in team_set:
            comp["teammate_synergy"] += 8.0
        if active in team_set and c.changes_color and not playable_tm and concrete_tm:
            comp["avoid_feed"] = min(comp["avoid_feed"], -20.0)

    # Never Skip/Reverse the teammate's winning turn when next is teammate.
    if next_opp == "top":
        if kind == "skip":
            comp["avoid_skip_teammate"] = -120.0
        elif kind == "reverse":
            comp["avoid_skip_teammate"] = -80.0
    elif kind == "reverse" and prev_opp == "top":
        comp["teammate_synergy"] += 12.0

    # High-value shed / power-card savings.
    comp["high_value_dump"] = float(card.value or 0) if kind == "number" else 0.0
    if kind == "number":
        comp["save_power_card"] = 0.0
    elif card.is_wild:
        comp["save_power_card"] = -30.0 if kind == "wild4" else -25.0
    elif kind == "draw2":
        comp["save_power_card"] = -20.0
    elif kind == "skip":
        comp["save_power_card"] = -18.0
    elif kind == "reverse":
        comp["save_power_card"] = -12.0
    if next_threat and is_attack:
        comp["save_power_card"] *= 0.25
    # Phase 11 conservative endgame transition (30s < remaining <= 45s):
    # only for ordinary play (not emergency opponent block <=2 cards and not
    # teammate setup <=2 cards).  Gradually weaken save_power_card penalty and
    # slightly raise high_value_dump weight so costly -20/-50 function cards
    # are less likely to be hoarded until the <=30s stop-loss branch.  >45s
    # and <=30s paths are untouched.
    if (not next_threat and not teammate_setup
            and st.countdown_s is not None):
        try:
            cd_s = float(st.countdown_s)
        except Exception:
            cd_s = 0.0
        if 30.0 < cd_s <= 45.0:
            smooth = max(0.0, min(1.0, (45.0 - cd_s) / 15.0))
            if smooth > 0.0:
                comp["save_power_card"] *= (1.0 - 0.5 * smooth)
                if kind == "number":
                    comp["high_value_dump"] *= (1.0 + 0.3 * smooth)
                else:
                    comp["high_value_dump"] += (
                        0.35 * smooth * float(card.cost)
                    )
    if next_opp == "top" and kind in ("skip", "reverse"):
        # Skip/Reverse are already explicitly discouraged when next is ally.
        pass

    # Phase 16 P1 (211859 m002 f418): teammate is on 1 card with a sole
    # known wild / playable card and there is exactly one opponent between
    # self and the teammate.  Only Skip/+2 (or a non-bluffing wild+4) can
    # skip that opponent and hand the winning turn straight to the teammate.
    # Scoped to teammate_setup + team_n == 1 so Phase 9 wild exclusion for
    # teammate_count >= 2 is untouched.
    kill_setup = bool(
        teammate_setup
        and team_n == 1
        and len(concrete_tm) == 1
        and next_opp in ("left", "right")
        and prev_opp in ("left", "right")
        and (concrete_tm[0].is_wild or bool(playable_tm))
        and kind in ("skip", "draw2", "wild4")
        and float(comp.get("wild4_illegal_bluff_penalty", 0.0)) >= 0.0
    )
    if kill_setup:
        comp["strategy_fit"] += 40.0

    # Deck/own-colour bias.
    if card.color in own_counts:
        comp["deck_bias"] += own_counts[card.color] * 1.0
    if card.is_wild and wild_color in own_counts:
        comp["deck_bias"] += own_counts[wild_color] * 0.5
    if card.color == active:
        comp["deck_bias"] += 1.0
    if card.color in team_set:
        comp["deck_bias"] += min(team_n, 4) * 0.5
    if prev_color and card.color == prev_color:
        comp["deck_bias"] -= 8.0

    # If the legal play is not float-checked this branch is only reached for
    # floated legal cards; legality component stays 0.
    comp["legality"] = 0.0
    total = sum(comp.values())

    # ---- reason / rationale text (kept compatible with phase 3 tests) ---
    seat_txt = SEAT_CN.get(next_opp, next_opp)
    if next_threat:
        nc_i = int(next_n)
        if kind == "draw2":
            reason = "opponent_block"
            text = f"紧急阻击下家({seat_txt}仅剩{nc_i}张)优先出+2"
        elif kind == "skip":
            reason = "opponent_block"
            text = f"紧急阻击下家({seat_txt}仅剩{nc_i}张)优先出Skip"
        elif kind == "wild4":
            reason = "opponent_block"
            text = f"紧急阻击下家({seat_txt}仅剩{nc_i}张)用{label}(选{wild_cn})"
        elif kind == "reverse":
            reason = "opponent_block"
            if prev_opp == "top":
                text = f"下家({seat_txt})仅剩{nc_i}张, Reverse将回合交给队友(上家)"
            else:
                text = (
                    f"紧急阻击下家({seat_txt}仅剩{nc_i}张)用Reverse改变方向, "
                    f"阻止其立即出牌"
                )
        elif card.is_wild:
            if wild_color in next_lacks:
                reason = "tactical_next_missing_color"
                text = f"紧急阻击下家({seat_txt}仅剩{nc_i}张), 无攻击牌改用万能封锁缺色{wild_cn}"
            else:
                reason = "tactical_next_threat_caution"
                text = f"下家({seat_txt})仅剩{nc_i}张, 无攻击牌谨慎用{label}(选{wild_cn})"
        else:
            if card.color in next_lacks:
                reason = "tactical_next_missing_color"
                text = (
                    f"紧急阻击下家({seat_txt}仅剩{nc_i}张), 改出下家缺色"
                    f"{COLOR_CN.get(card.color, card.color)}牌{label}"
                )
            elif (changes_color and top.kind == "number" and kind == "number"
                  and top.value == card.value):
                reason = "tactical_cross_color_block"
                text = f"下家({seat_txt})仅剩{nc_i}张, 无攻击/缺色牌, 出异色同数字{label}换色"
            elif card.color == active:
                reason = "tactical_next_threat_caution"
                if kind == "number" and int(card.value or 0) <= 5:
                    text = f"下家({seat_txt})仅剩{nc_i}张, 无攻击/换色牌, 避免喂同色小牌仍须出{label}"
                else:
                    text = f"下家({seat_txt})仅剩{nc_i}张, 无攻击/换色牌, 出{label}尽量消耗高点数"
            else:
                reason = "tactical_next_threat_caution"
                text = f"下家({seat_txt})仅剩{nc_i}张, 出{label}控场"
        if comp["avoid_feed"] < 0 and "避免喂" not in text:
            text += f", 避免喂下家同色{COLOR_CN.get(active, active)}"
        if comp["lack_color_switch"] > 0 and "缺色" not in text:
            text += f", 主动改缺色{COLOR_CN.get(resulting_color, resulting_color)}封锁"
    elif teammate_setup:
        if kill_setup:
            reason = "tactical_teammate_kill_setup"
            text = (
                f"队友剩{team_n}张可接绝杀，出{label}跳过唯一对手"
                f"(下家{seat_txt})"
            )
        elif card.is_wild:
            reason = "tactical_teammate_setup"
            if wild_color in team_set or playable_tm:
                text = f"队友仅剩{team_n}张, {label}选{wild_cn}让队友可出牌"
            else:
                text = f"队友仅剩{team_n}张, {label}选{wild_cn}尽量控场"
        else:
            col_cn = COLOR_CN.get(card.color or "", card.color or "")
            if card.color in team_set or playable_tm:
                reason = "tactical_teammate_setup"
                text = f"队友仅剩{team_n}张, 优先出/改{col_cn}色牌{label}助攻队友"
            else:
                reason = "tactical_teammate_setup_other"
                text = f"队友仅剩{team_n}张, 无队友同色牌, 出{label}过渡"
            if next_opp == "top" and kind == "skip":
                reason = "tactical_avoid_skip_teammate"
                text = f"队友仅剩{team_n}张, 避免Skip跳过队友回合, 改出{label}"
            elif next_opp == "top" and kind == "reverse":
                reason = "tactical_avoid_reverse_teammate"
                text = f"队友仅剩{team_n}张, 避免Reverse跳过队友回合, 改出{label}"
            elif kind == "reverse" and prev_opp == "top":
                text = f"队友仅剩{team_n}张, Reverse把回合交给队友, 出{label}"
            elif (1 <= team_n <= 2 and active in team_set and c.changes_color
                  and card.color not in team_set):
                reason = "tactical_keep_teammate_color"
                text = f"队友仅剩{team_n}张, 避免破坏队友可出颜色, 改出{label}"
        if playable_tm:
            names = "/".join(t.label() for t in playable_tm[:3])
            if "队友可出牌" not in text and "可接" not in text:
                text += f", 队友可接{names}" if "助攻" in text or "让队友" in text else f", 队友可接{names}"
    else:
        if kind == "number":
            reason = "tactical_midgame_number"
            text = f"中期保留功能牌, 优先出普通数字牌{label}"
        elif kind == "reverse":
            reason = "tactical_midgame"
            text = f"中期保留强功能牌, 无更优数字时出{label}"
        elif kind == "skip":
            reason = "tactical_midgame"
            text = f"中期保留Skip等反击牌, 无更优数字时出{label}"
        elif kind == "draw2":
            reason = "tactical_midgame"
            text = f"中期保留+2等反击牌, 无更优数字时出{label}"
        elif kind == "wild":
            reason = "tactical_midgame"
            text = f"中期保留万能牌, 无普通数字可出时用{label}(选{wild_cn})"
        else:
            reason = "tactical_midgame"
            text = f"中期保留万能+4, 无普通数字可出时用{label}(选{wild_cn})"
        if card.is_wild:
            if wild_color in own_counts:
                text += f", 兼顾己方{COLOR_CN.get(wild_color, wild_color)}色"
            if wild_color in team_set:
                text += f", 同时照顾队友{COLOR_CN.get(wild_color, wild_color)}色"
            if wild_color in next_lacks:
                text += f", 命中下家缺色{COLOR_CN.get(wild_color, wild_color)}"
        elif card.color in own_counts:
            if card.color in team_set:
                text += f", 同时照顾队友{COLOR_CN.get(card.color, card.color)}色"
            if card.color in next_lacks:
                text += f", 命中下家缺色{COLOR_CN.get(card.color, card.color)}"
        if comp["teammate_synergy"] > 0 and "队友" not in text and playable_tm:
            names = "/".join(t.label() for t in playable_tm[:3])
            text += f", 队友可接{names}"
    if card.is_wild and card.kind in ("wild", "wild4") and playable_tm:
        # Ensure the wild colour choice is explicit in the rationale.
        if "选" not in text:
            text += f", 选{wild_cn}"
    if float(comp.get("wild4_illegal_bluff_penalty", 0.0)) < 0.0:
        col_cn = COLOR_CN.get(active, active)
        text += f", 非法虚张风险(手牌有同色{col_cn}牌可被质疑成功)"
    return total, _round_components(comp), reason, text


def _draw_option_scores(
    st: GameState,
    hand: list[HandCard],
    card: Card,
    top: Optional[Card],
    active: Optional[str],
    tc: dict[str, Any],
    *,
    playable: bool,
    hint_applied: bool,
    stop_loss: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Component scores for the draw_result PLAY vs KEEP candidates."""
    hand_count = len(hand)
    hand_abundant = hand_count >= 5
    next_opp = tc["next_opponent"]
    next_n = tc["next_count"]
    next_threat = next_n is not None and int(next_n) <= 2
    next_lacks = set(tc["next_lacks"])
    team_n = int(tc["teammate_count"] or 0)
    team_cols = set(tc["teammate_colors"])
    prev_color = tc["prev_played_color"]
    wild_color: Optional[str] = None
    if card.is_wild:
        wild_color, _c, _cnt = choose_color_with_reason(st, hand)
    resulting_color = card.color if card.color in COLORS else (
        wild_color if wild_color in COLORS else active
    )
    # Phase 16: keep DRAW_PLAY wild scoring aligned with hand scoring; only
    # a wild that actually switches away from the active colour blocks next.
    if card.is_wild:
        wild_changes_color = bool(wild_color in COLORS and wild_color != active)
    else:
        wild_changes_color = bool(card.color in COLORS and card.color != active)
    concrete_tm = parse_deck(st.teammate_cards)
    playable_tm = _teammate_playable_after(card, resulting_color, concrete_tm)
    own_counts = {col: 0 for col in COLORS}
    for h in hand:
        if h.card.color in own_counts:
            own_counts[h.card.color] += 1

    play_comp = _blank_components()
    keep_comp = _blank_components()
    play_comp["legality"] = 30.0 if playable else -500.0
    if hint_applied and playable:
        play_comp["strategy_fit"] = 20.0
    comp = play_comp
    if stop_loss:
        comp["stop_loss_bonus"] = 500.0 + float(card.cost) * 3.0
        comp["high_value_dump"] = float(card.cost)
    else:
        comp["high_value_dump"] = float(card.value or 0) if card.kind == "number" else 0.0
    if next_threat and playable:
        kind = card.kind
        changes = wild_changes_color
        if kind in ("draw2", "skip", "wild4", "reverse") or changes:
            comp["block_next"] = 60.0
        if card.color in next_lacks and card.color != active:
            comp["lack_color_switch"] = 55.0
        elif card.is_wild and wild_color in next_lacks and wild_color != active:
            comp["lack_color_switch"] = 55.0
        if card.kind == "number":
            # Full avoid_feed penalty only when playing the drawn card switches
            # the desktop colour to a dangerous feed colour (or clearly raises
            # feed risk vs KEEP).  If the desktop is already that colour and
            # KEEP cannot change it, apply only a mild shared-risk penalty.
            resulting_danger = bool(
                resulting_color in COLORS
                and (not next_lacks or resulting_color not in next_lacks)
            )
            active_danger = bool(
                active in COLORS
                and (not next_lacks or active not in next_lacks)
            )
            if changes and resulting_danger:
                comp["avoid_feed"] = -25.0
            elif (not changes and card.color == active and active_danger):
                comp["avoid_feed"] = -5.0
    elif next_n is not None and 3 <= int(next_n) <= 4 and playable:
        changes = wild_changes_color
        if card.kind in ("draw2", "skip", "wild4", "reverse") or changes:
            comp["block_next"] = 20.0

    if concrete_tm:
        if playable_tm:
            if 1 <= team_n <= 2:
                comp["teammate_synergy"] = 20.0 + min(8.0, 4.0 * (len(playable_tm) - 1))
            else:
                comp["teammate_synergy"] = 8.0 + min(6.0, 2.0 * len(playable_tm))
        if 1 <= team_n <= 2 and resulting_color in {t.color for t in concrete_tm} and playable_tm:
            comp["teammate_synergy"] += 15.0
    elif resulting_color in team_cols and 1 <= team_n <= 2:
        comp["teammate_synergy"] = 6.0
    if next_opp == "top" and card.kind in ("skip", "reverse") and playable:
        comp["avoid_skip_teammate"] = -120.0 if card.kind == "skip" else -80.0

    if card.kind in ("wild", "wild4") and hand_abundant and not stop_loss and not next_threat and not (1 <= team_n <= 2):
        play_comp["save_power_card"] = -40.0
        keep_comp["save_power_card"] = 40.0
    elif card.kind in ("skip", "draw2", "reverse") and card.color not in team_cols:
        play_comp["save_power_card"] = -5.0
    if card.color in own_counts:
        play_comp["deck_bias"] += own_counts[card.color] * 1.0
    if card.is_wild and wild_color in own_counts:
        play_comp["deck_bias"] += own_counts[wild_color] * 0.5
    if result_color_ok := (active in COLORS and (card.color == active or resulting_color == active)):
        play_comp["deck_bias"] += 1.0
    if prev_color and card.color == prev_color:
        play_comp["deck_bias"] -= 8.0
    if not playable and card.is_wild:
        # wild is always legal; this branch defensive
        keep_comp["save_power_card"] = 10.0
    keep_comp["high_value_dump"] = 0.0

    play_total = sum(play_comp.values())
    keep_total = sum(keep_comp.values())
    play_row = {
        "option": "PLAY", "card": card.label(), "total": round(play_total, 2),
        "components": _round_components(play_comp),
    }
    keep_row = {
        "option": "KEEP", "card": card.label(), "total": round(keep_total, 2),
        "components": _round_components(keep_comp),
    }
    return [play_row, keep_row], _color_candidate_scores(st, hand, tc) if card.is_wild else []


def _tactical_pick(
    st: GameState,
    top: Card,
    hand: list[HandCard],
    clickable: list[_Cand],
    active: str,
    flags: dict[str, Any],
    *,
    win: bool,
    plus2_resolved: bool,
) -> tuple[_Cand, str, str, list[dict[str, Any]]]:
    """Layered deterministic duo tactical scoring (context-present branch).

    Phase 6 makes every floored candidate fully explainable: each floated
    playable card is scored with the additive components exported in
    ``candidate_scores`` (block_next, lack_color_switch, avoid_feed,
    teammate_synergy, high_value_dump, save_power_card, deck_bias,
    attack_value, avoid_skip_teammate, ...).  Priority tiers remain:
      1. emergency block when next opponent <=2 cards;
      2. teammate kill setup (teammate 1-2 cards, next not critical);
      3. midgame colour control / save function cards;
      plus endgame <=30s high-deduction dump.
    Ties are resolved deterministically by (score, -wild_rank, -index).
    """
    tc = _tactical_context(st)
    next_n = tc["next_count"]
    team_n = int(tc["teammate_count"] or 0)
    next_threat = next_n is not None and int(next_n) <= 2
    teammate_setup = (not next_threat) and 1 <= team_n <= 2
    stop_loss = st.countdown_s is not None and float(st.countdown_s) <= 30.0

    best_c: _Cand | None = None
    best_score = -1e18
    best_why = "tactical_midgame"
    best_text = ""
    scored: list[dict[str, Any]] = []
    for c in clickable:
        score, comp, why, text = _score_hand_candidate(
            st, top, hand, c, active, tc, flags,
            win=win, stop_loss=stop_loss, next_threat=next_threat,
            teammate_setup=teammate_setup, plus2_resolved=plus2_resolved,
        )
        card = c.hand.card
        row = {
            "card": card.label(),
            "label": _card_cn(card),
            "slot": int(c.index),
            "index": int(c.index),
            "total": round(float(score), 2),
            "components": comp,
            "reason": why,
            "rationale": text,
            "text": text,
            "selected": False,
        }
        if float(comp.get("wild4_illegal_bluff_penalty", 0.0)) < 0.0:
            row["risk"] = "非法虚张风险"
            row["risk_flagged"] = True
        scored.append(row)
        key = (score, -c.wild_rank, -c.index)
        if best_c is None or key > (best_score, -best_c.wild_rank, -best_c.index):
            best_score = score
            best_c = c
            best_why = why
            best_text = text
    assert best_c is not None
    scored.sort(key=lambda r: (-float(r["total"]), int(r["slot"])))
    illegal_bluff_avoided = any(
        float((r.get("components") or {}).get("wild4_illegal_bluff_penalty", 0.0)) < 0.0
        and int(r.get("slot", -1)) != int(best_c.index)
        for r in scored
    )
    if illegal_bluff_avoided:
        flags["wild4_illegal_bluff_avoided"] = True
        if "非法虚张风险" not in best_text:
            best_text = (
                best_text
                + "；规避非法虚张风险(手牌有同色牌, 万能+4可被质疑成功)"
            )
            best_why = best_why or "tactical_avoid_illegal_wild4_bluff"
    for row in scored:
        if int(row["slot"]) == int(best_c.index):
            row["selected"] = True
            # Preserve the exact reason/text attached to the winner.
            row["reason"] = best_why
            row["rationale"] = best_text
            row["text"] = best_text
    flags["candidate_scores"] = scored
    return best_c, best_why, best_text, scored


def _draw_result_tactical(
    st: GameState,
    hand: list[HandCard],
    flags: dict[str, Any],
    *,
    unknown_policy: str = "auto",
) -> Decision:
    """Context-aware DRAW_PLAY/DRAW_KEEP using the same tactical scoring."""
    raw = st.drawn_card
    card = parse_card(raw)
    flags = dict(flags)
    flags["drawn_card"] = str(raw) if raw is not None else "unknown"
    flags["tactical_draw_result"] = True
    flags["draw_result_popup_hint"] = bool(st.draw_result_popup_hint)
    flags["draw_result_top_occluded"] = bool(st.draw_result_top_occluded)
    tc = _tactical_context(st)
    next_opp = tc["next_opponent"]
    next_n = tc["next_count"]
    team_n = int(tc["teammate_count"] or 0)
    team_cols = set(tc["teammate_colors"])
    countdown = st.countdown_s
    stop_loss = countdown is not None and float(countdown) <= 30.0
    next_threat = next_n is not None and int(next_n) <= 2
    hand_count = len(hand)
    hand_abundant = hand_count >= 5
    flags.update({
        "countdown_s": countdown,
        "stop_loss": bool(stop_loss),
        "top_card": st.top_card,
        "active_color": normalize_color(st.active_color),
        "hand_count": hand_count,
        "hand_abundant": bool(hand_abundant),
        "next_opponent": next_opp,
        "next_opponent_count": next_n,
        "teammate_count": team_n,
    })
    min_conf = 0.5  # retained for log compatibility

    top_pre = parse_card(st.top_card)
    active_pre = normalize_color(st.active_color)
    if active_pre is None and top_pre is not None and top_pre.color in COLORS:
        active_pre = top_pre.color
    hint_context = bool(st.draw_result_popup_hint or st.draw_result_top_occluded)

    def _legality_pre() -> tuple[bool, bool]:
        if card is None:
            return False, False
        if card.kind in ("wild", "wild4"):
            return True, False
        if top_pre is None or active_pre is None:
            return False, False
        ok = False
        if card.color == active_pre:
            ok = True
        elif top_pre.kind == "number" and card.kind == "number" and top_pre.value == card.value:
            ok = True
        elif top_pre.kind in ("skip", "reverse", "draw2") and card.kind == top_pre.kind:
            ok = True
        if not ok and hint_context:
            # The client only shows the Play/Keep popup when the drawn card is
            # playable.  When the top card is misread/occluded behind the
            # popup, trust the popup affordance instead of the stale label
            # (234748 f538: 黄6 wrongly kept against misread 红8).
            return True, True
        return ok, False

    def _candidate_rows(
        selected_kind: str, selected_color: Optional[str], reason: str
    ) -> list[dict[str, Any]]:
        playable, hint_applied = _legality_pre()
        if card is None:
            rows = [
                {"option": "PLAY", "card": "unknown", "total": -500.0,
                 "components": {**_round_components(_blank_components()), "legality": -500},
                 "selected": selected_kind == "PLAY"},
                {"option": "KEEP", "card": "unknown", "total": 0.0,
                 "components": _round_components(_blank_components()),
                 "selected": selected_kind == "KEEP"},
            ]
            return rows
        rows, _cc = _draw_option_scores(
            st, hand, card, top_pre, active_pre, tc,
            playable=playable, hint_applied=hint_applied, stop_loss=stop_loss,
        )
        for row in rows:
            row["selected"] = (row.get("option") == selected_kind)
            row["reason"] = reason
        rows.sort(key=lambda r: (-float(r["total"]), 0 if r["option"] == selected_kind else 1))
        return rows

    def _color_rows(selected_color: Optional[str]) -> list[dict[str, Any]]:
        if card is None:
            return []
        rows = _color_candidate_scores(st, hand, tc)
        for row in rows:
            row["selected"] = (selected_color is not None and row.get("color") == selected_color)
        return rows

    def _mark_rows(rows: list[dict[str, Any]], selected: str, reason: str) -> list[dict[str, Any]]:
        for row in rows:
            row["selected"] = (row.get("option") == selected)
            row["reason"] = reason
        rows.sort(key=lambda r: (-float(r["total"]), 0 if r["option"] == selected else 1))
        return rows

    def _build_play(rows: list[dict[str, Any]], reason: str, text: str,
                    color: Optional[str] = None,
                    color_reason: Optional[str] = None,
                    color_counts: Optional[dict[str, int]] = None) -> Decision:
        x, y = DRAW_PLAY_NORM
        f = dict(flags)
        f["button"] = "draw_result_play_btn"
        if color is not None:
            f["color"] = color
            f["color_reason"] = color_reason
            f["selected_color"] = color
            if color_counts is not None:
                f["color_counts"] = color_counts
        f["candidate_scores"] = _mark_rows(rows, "PLAY", reason)
        f["draw_result_candidate_scores"] = f["candidate_scores"]
        if card is not None and card.is_wild:
            f["color_candidate_scores"] = _color_rows(color)
        return Decision(
            kind="DRAW_PLAY", x_norm=x, y_norm=y, color=color,
            line="DRAW_PLAY", reason=reason, selected_card=str(raw),
            legal_cards=[str(raw)], flags=f, strategy_reason=text,
        )

    def _build_keep(rows: list[dict[str, Any]], reason: str, text: str) -> Decision:
        x, y = DRAW_KEEP_NORM
        f = dict(flags)
        f["button"] = "draw_result_keep_btn"
        f["candidate_scores"] = _mark_rows(rows, "KEEP", reason)
        f["draw_result_candidate_scores"] = f["candidate_scores"]
        if card is not None and card.is_wild:
            f["color_candidate_scores"] = _color_rows(None)
        return Decision(
            kind="DRAW_KEEP", x_norm=x, y_norm=y, line="DRAW_KEEP",
            reason=reason, selected_card=str(raw), legal_cards=[], flags=f,
            strategy_reason=text,
        )

    def _rows_totals(rows: list[dict[str, Any]]) -> tuple[float, float]:
        totals = {str(r.get("option")): float(r.get("total", 0.0)) for r in rows}
        return totals.get("PLAY", -1e18), totals.get("KEEP", -1e18)

    def _play(reason: str, text: str, color: Optional[str] = None,
              color_reason: Optional[str] = None,
              color_counts: Optional[dict[str, int]] = None) -> Decision:
        rows = _candidate_rows("PLAY", color, reason)
        if card is not None:
            play_total, keep_total = _rows_totals(rows)
            # Always execute the option with the higher total score.  Rule
            # tiers propose an intent, but the additive score is authoritative
            # (frame381 蓝0: KEEP 0.0 > PLAY -2.0 must KEEP).
            if keep_total > play_total:
                keep_reason = "draw_result_tactical_keep_higher_total"
                keep_text = (
                    f"总分更高保留{_card_cn(card)} "
                    f"(保留{keep_total:.1f} > 打出{play_total:.1f})"
                )
                return _build_keep(rows, keep_reason, keep_text)
        return _build_play(rows, reason, text, color, color_reason, color_counts)

    def _keep(reason: str, text: str) -> Decision:
        rows = _candidate_rows("KEEP", None, reason)
        if card is not None:
            play_total, keep_total = _rows_totals(rows)
            if play_total > keep_total:
                color = None
                color_reason = None
                color_counts = None
                if card.is_wild:
                    color, color_reason, color_counts = choose_color_with_reason(st, hand)
                    flags["color_counts"] = color_counts
                play_reason = "draw_result_tactical_play_higher_total"
                play_text = (
                    f"总分更高打出{_card_cn(card)}"
                    + (f"并选{COLOR_CN.get(color, color)}" if color else "")
                    + f" (打出{play_total:.1f} > 保留{keep_total:.1f})"
                )
                return _build_play(rows, play_reason, play_text, color,
                                   color_reason, color_counts)
        return _build_keep(rows, reason, text)

    if card is None:
        policy = str(unknown_policy or st.table_context.get("unknown_draw_policy", "auto")).lower()
        if policy == "play":
            lean_play = True
        elif policy == "keep":
            lean_play = False
        else:
            lean_play = bool(stop_loss or hand_count >= 10 or (next_threat and hand_count >= 6))
        flags["unknown_draw_policy"] = policy
        if lean_play:
            color, color_reason, counts = choose_color_with_reason(st, hand)
            return _play(
                "draw_result_unknown_fallback_play",
                "抽牌识别极端遮挡, 按残局/多牌保底策略倾向打出",
                color, color_reason, counts,
            )
        return _keep(
            "draw_result_unknown_fallback_keep",
            "抽牌识别极端遮挡, 按保守策略保底保留",
        )

    if card.kind in ("wild", "wild4"):
        color, color_reason, counts = choose_color_with_reason(st, hand)
        flags["color_counts"] = counts
        color_cn = COLOR_CN.get(color, color)
        if stop_loss:
            return _play(
                "draw_result_tactical_stop_loss_wild",
                f"残局≤30秒, 打出高负分{_card_cn(card)}(选{color_cn})",
                color, color_reason, counts,
            )
        if next_threat and card.kind == "wild4":
            return _play(
                "draw_result_tactical_block_next",
                f"下家({SEAT_CN.get(next_opp, next_opp)}仅剩{next_n}张), 打出{_card_cn(card)}紧急阻击",
                color, color_reason, counts,
            )
        if 1 <= team_n <= 2 and color in team_cols:
            return _play(
                "draw_result_tactical_teammate_color",
                f"队友仅剩{team_n}张, {_card_cn(card)}选{color_cn}助攻队友",
                color, color_reason, counts,
            )
        if hand_abundant and (next_n is None or int(next_n) >= 3) and (team_n == 0 or team_n >= 3):
            return _keep(
                "draw_result_tactical_midgame_save_wild",
                f"中期手牌充足, 保留稀有{_card_cn(card)}留作反击",
            )
        return _play(
            "draw_result_tactical_wild_play",
            f"手牌较少/可推进, 打出{_card_cn(card)}并选{color_cn}",
            color, color_reason, counts,
        )

    if top_pre is None or active_pre is None:
        return _keep("draw_result_context_unknown_safe_keep", "顶牌/有效色未知, 保守保留")
    legal, hint_applied = _legality_pre()
    if not legal:
        return _keep(
            "draw_result_drawn_card_not_legal",
            f"抽到{_card_cn(card)}当前不可出, 保留",
        )
    hint_suffix = " (弹窗可出提示生效: 顶牌被遮挡/误读, 信任客户端可出态)" if hint_applied else ""
    if stop_loss:
        return _play(
            "draw_result_tactical_stop_loss_play",
            f"残局≤30秒, 打出高负分{_card_cn(card)}{hint_suffix}",
        )
    if next_threat and card.kind in ("draw2", "skip", "reverse"):
        return _play(
            "draw_result_tactical_block_next",
            f"下家({SEAT_CN.get(next_opp, next_opp)}仅剩{next_n}张), 打出{_card_cn(card)}阻击{hint_suffix}",
        )
    if 1 <= team_n <= 2 and card.color in team_cols:
        return _play(
            "draw_result_tactical_teammate_compatible",
            f"队友仅剩{team_n}张, 打出{_card_cn(card)}保持队友可出颜色{hint_suffix}",
        )
    if card.kind == "number":
        return _play(
            "draw_result_tactical_number_play",
            f"抽到可出的数字牌{_card_cn(card)}, 打出推进{hint_suffix}",
        )
    return _play(
        "draw_result_tactical_action_play",
        f"抽到可出的功能牌{_card_cn(card)}, 打出控场{hint_suffix}",
    )


def _draw_result_decision(st: GameState, hand: list[HandCard], flags: dict[str, Any],
                          *, unknown_policy: str = "auto") -> Decision:
    """Deterministic post-draw 「保留/打出」 policy (draw_result popup).

    Rules:
      * Unknown/malformed drawn card, or non-wild drawn card when the top
        card / active colour context is unknown -> conservative DRAW_KEEP.
      * Number / skip / reverse / +2 drawn card: play when it is legal on the
        current top card + active colour; otherwise keep.  Action cards are
        blocking/high-value, so they are always played when legal; when
        countdown <= 30s high-deduction cards are preferred for stop-loss.
      * Wild / wild+4: countdown <= 30s -> play; duo teammate has 1-2 cards
        -> play (and pick the teammate-friendly colour); own hand abundant
        (>=5 existing cards) -> keep the flexible wild; otherwise play.
      * Every decision carries reason + colour provenance for audit logs.
    """
    if st.table_context_present:
        return _draw_result_tactical(st, hand, flags, unknown_policy=unknown_policy)
    raw = st.drawn_card
    card = parse_card(raw)
    flags = dict(flags)
    flags["drawn_card"] = str(raw) if raw is not None else "unknown"
    if card is None:
        x, y = DRAW_KEEP_NORM
        flags["button"] = "draw_result_keep_btn"
        return Decision(
            kind="DRAW_KEEP", x_norm=x, y_norm=y, line="DRAW_KEEP",
            reason="draw_result_drawn_card_unknown_safe_keep",
            selected_card=str(raw) if raw not in (None, "") else "unknown",
            legal_cards=[], flags=flags,
        )

    top = parse_card(st.top_card)
    active = normalize_color(st.active_color)
    if active is None and top is not None and top.color in COLORS:
        active = top.color
    countdown = st.countdown_s
    stop_loss = countdown is not None and float(countdown) <= 30.0
    flags["countdown_s"] = countdown
    flags["stop_loss"] = bool(stop_loss)
    flags["top_card"] = st.top_card
    flags["active_color"] = active

    hand_count = len(hand)
    teammate_cards = parse_deck(st.teammate_cards)
    teammate_threat = bool(
        st.game_mode == "duo" and 1 <= len(teammate_cards) <= 2
    )
    hand_abundant = hand_count >= 5
    flags.update({
        "hand_count": hand_count,
        "teammate_threat": teammate_threat,
        "hand_abundant": hand_abundant,
    })

    def _play(reason: str, color: Optional[str] = None, color_reason: Optional[str] = None) -> Decision:
        x, y = DRAW_PLAY_NORM
        f = dict(flags)
        f["button"] = "draw_result_play_btn"
        if color is not None:
            f["color"] = color
            f["color_reason"] = color_reason
        return Decision(
            kind="DRAW_PLAY", x_norm=x, y_norm=y, color=color,
            line="DRAW_PLAY", reason=reason, selected_card=str(raw),
            legal_cards=[str(raw)], flags=f,
        )

    def _keep(reason: str) -> Decision:
        x, y = DRAW_KEEP_NORM
        f = dict(flags)
        f["button"] = "draw_result_keep_btn"
        return Decision(
            kind="DRAW_KEEP", x_norm=x, y_norm=y, line="DRAW_KEEP",
            reason=reason, selected_card=str(raw), legal_cards=[], flags=f,
        )

    if card.kind in ("wild", "wild4"):
        color, color_reason, counts = choose_color_with_reason(st, hand)
        flags["color_counts"] = counts
        if stop_loss:
            return _play("draw_result_wild_stop_loss_play", color, color_reason)
        if teammate_threat:
            return _play("draw_result_wild_teammate_low_play", color, color_reason)
        if hand_abundant:
            return _keep("draw_result_wild_hand_abundant_keep")
        return _play("draw_result_wild_sparse_hand_play", color, color_reason)

    # Non-wild drawn card requires known legal context.
    if top is None or active is None:
        return _keep("draw_result_context_unknown_safe_keep")
    legal = False
    if card.color == active:
        legal = True
    elif top.kind == "number" and card.kind == "number" and top.value == card.value:
        legal = True
    elif top.kind in ("skip", "reverse", "draw2") and card.kind == top.kind:
        legal = True
    if not legal:
        return _keep("draw_result_drawn_card_not_legal")
    if stop_loss:
        return _play("draw_result_stop_loss_high_value_play")
    if card.kind in ("skip", "reverse", "draw2"):
        return _play("draw_result_action_card_play")
    return _play("draw_result_number_card_play")


def _no(kind: str, reason: str, legal: list[_Cand] | None = None,
        flags: dict | None = None) -> Decision:
    return Decision(
        kind=kind,
        line=kind,
        reason=reason,
        legal_cards=[c.label for c in (legal or [])],
        flags=flags or {},
    )


def _plus2_window_confirms_ordinary_self_turn(state: GameState) -> bool:
    """Phase 13: runtime-confirmed settled +2 ordinary self turn.

    Only when table context is present, tri-state plus2_penalty_window is
    explicitly False and the active seat is self.  Offline/legacy callers keep
    None and therefore preserve the historical conservative behavior.
    """
    return bool(
        state.table_context_present
        and state.plus2_penalty_window is False
        and str(state.active_seat or "").lower() == "self"
    )


def _legal_candidates(state: GameState, top: Card, hand: list[HandCard],
                      active_color: Optional[str]) -> list[_Cand]:
    out: list[_Cand] = []
    # Rule 3: +2 stack override — only any-colour +2 may respond to a +2 top.
    # Only apply when the +2 stack is active/unknown (strict default); when the
    # pipeline has visual/temporal evidence that the visible +2 is already
    # settled (plus2_stack_active is False, or Phase 13 tri-state
    # plus2_penalty_window is confirmed False on a stable self turn), fall
    # through to base matching.
    plus2_settled = bool(
        state.plus2_stack_active is False
        or _plus2_window_confirms_ordinary_self_turn(state)
    )
    if top.kind == "draw2" and not plus2_settled:
        for i, h in enumerate(hand):
            if h.card.kind == "draw2":
                out.append(_Cand(h, i, False, False, False, 0, h.card.cost))
        return out
    for i, h in enumerate(hand):
        c = h.card
        legal = False
        if c.kind in ("wild", "wild4"):
            legal = True
        elif active_color and c.color == active_color:
            legal = True
        elif top.kind == "number" and c.kind == "number" and top.value == c.value:
            legal = True
        elif top.kind in ("skip", "reverse", "draw2") and c.kind == top.kind:
            legal = True
        if not legal:
            continue
        is_wild = c.is_wild
        changes_color = is_wild or (c.color is not None and c.color != active_color)
        blocking = c.kind in ("skip", "reverse", "draw2") or changes_color
        out.append(_Cand(h, i, is_wild, changes_color, blocking, 0, c.cost))
    return out


def _sort_key(c: _Cand, *, win: bool, opp_threat: bool, same_color_rule: bool,
              stop_loss: bool, active_color: Optional[str]) -> tuple:
    if win:
        return (c.wild_rank, -c.cost, c.index)
    if opp_threat:
        return (c.wild_rank, 0 if c.blocking else 1, -c.cost, c.index)
    if same_color_rule:
        same = 0 if (not c.is_wild and c.hand.card.color == active_color) else 1
        return (c.wild_rank, same, -c.cost, c.index)
    if stop_loss:
        return (c.wild_rank, -c.cost, c.index)
    # Default: keep high-deduction cards back, play cheap non-wild cards first.
    return (c.wild_rank, c.cost, c.index)


def decide(
    state: GameState | dict,
    *,
    auto_penalty_on_plus2: Optional[bool] = None,
    unknown_draw_policy: str = "auto",
) -> Decision:
    st = _state_of(state)
    scene = (st.ui_state or "normal").strip().lower()
    auto_penalty = bool(st.auto_penalty_on_plus2) if auto_penalty_on_plus2 is None else bool(auto_penalty_on_plus2)
    flags: dict[str, Any] = {
        "scene": scene,
        "turn_owner": st.turn_owner,
        "game_mode": st.game_mode,
        "auto_penalty_on_plus2": auto_penalty,
    }

    if scene == "draw_result":
        if st.turn_owner not in (None, "self", "unknown"):
            return _no("N", f"not_self_turn:{st.turn_owner}", flags=flags)
        hand, _bad = parse_hand(st.hand_cards)
        return _draw_result_decision(
            st, hand, flags, unknown_policy=unknown_draw_policy
        )
    if st.turn_owner not in (None, "self"):
        return _no("N", f"not_self_turn:{st.turn_owner}", flags=flags)
    if scene in UNSUPPORTED_SCENES or scene not in ACTIONABLE_SCENES and scene != "color_select":
        return _no("N", f"unsupported_scene:{scene}", flags=flags)
    if scene == "color_select":
        remaining, _bad = parse_hand(st.hand_cards)
        color, color_reason, counts = choose_color_with_reason(st, remaining)
        line = f"C {color}"
        action = parse_action(line, fence=(0.0, 0.55, 1.0, 1.0))
        if action.kind != "C":
            return _no("N", f"protocol_reject:{action.note}", flags=flags)
        flags["color_select"] = True
        flags["color_reason"] = color_reason
        flags["color_counts"] = counts
        strat = ""
        tc = _tactical_context(st)
        if st.table_context_present:
            _c, _why, _cs, strat = _tactical_color_choice(st, remaining, tc)
        cc_rows = _color_candidate_scores(st, remaining, tc)
        for row in cc_rows:
            row["selected"] = (row.get("color") == color)
        flags["selected_color"] = color
        flags["color_candidate_scores"] = cc_rows
        return Decision("C", color=color, line=line, reason="color_select_dialog",
                        flags=flags, strategy_reason=strat)
    if not st.hand_cards_complete:
        return _no("N", "hand_cards_incomplete", flags=flags)

    top = parse_card(st.top_card)
    hand, bad = parse_hand(st.hand_cards)

    # Bug A / official-UI principle: on a confirmed self normal turn, the
    # raised ("floated") hand cards are the ground truth of playability.  When
    # zero cards are floated, no card can be played regardless of imperfect
    # label recognition; immediately emit D (tap draw pile) instead of waiting.
    # Exception: an unresolved +2 auto-penalty state waits for the system.
    float_info_present_raw, any_raw_floated, _entries = _hand_float_truth(st.hand_cards)
    # Top card is a wild +4: after playing / accepting +4 the turn-skip, draw
    # and challenge animations leave the hand lowered while the self avatar
    # carries a +4 effect badge that can mimic an active timer ring.  Zero
    # floated cards is NOT official "no playable card" truth in this transient;
    # wait for the turn to settle instead of firing a draw-pile tap (which the
    # client ignores when it is not our turn: 182914 f70, 184158 f229,
    # 184805 f102/f257/f418).
    if top is not None and top.kind == "wild4" and float_info_present_raw and not any_raw_floated:
        # Only wait when this is a genuine self +4 penalty window, or when the
        # state does not positively confirm an ordinary stable self turn.
        # Runtime pipeline supplies tri-state plus4_penalty_window; legacy /
        # offline callers leave it None and keep the historical safe N
        # (213018 f174-f184 real penalty wait stays N).  Once active_seat ==
        # self with penalty_window False and no badge/challenge/animation,
        # fall through to zero-floated truth and immediately emit D.
        plus4_window = st.plus4_penalty_window
        confirmed_ordinary_self_turn = bool(
            st.table_context_present
            and plus4_window is False
            and str(st.active_seat or "").lower() == "self"
        )
        if not confirmed_ordinary_self_turn:
            flags["plus4_effect_wait"] = True
            flags["plus4_penalty_window"] = plus4_window
            return _no("N", "plus4_effect_zero_floated_wait", flags=flags)
        flags["plus4_penalty_window"] = False
        flags["plus4_settled_ordinary_turn"] = True
    if float_info_present_raw and not any_raw_floated and st.hand_cards:
        plus2_window = st.plus2_penalty_window
        plus2_confirmed_ordinary = _plus2_window_confirms_ordinary_self_turn(st)
        if top is not None and top.kind == "draw2":
            flags["plus2_penalty_window"] = plus2_window
        if plus2_confirmed_ordinary:
            flags["plus2_settled_ordinary_turn"] = True
        plus2_unresolved = bool(
            top is not None and top.kind == "draw2"
            and st.plus2_stack_active is not False
            and not plus2_confirmed_ordinary
        )
        if plus2_unresolved:
            if any(h.card.kind == "draw2" for h in hand):
                if auto_penalty:
                    flags["auto_penalty_wait"] = True
                    return _no("N", "plus2_stack_no_floated_draw2", flags=flags)
                return _no("D", "plus2_stack_no_floated_draw2", flags=flags)
            if auto_penalty:
                flags["auto_penalty_wait"] = True
                return _no("N", "plus2_auto_penalty_wait", flags=flags)
            return _no("D", "plus2_stack_no_floated_draw2", flags=flags)
        flags["float_truth_zero_floated"] = True
        if not bad and hand and top is not None:
            active_pre = normalize_color(st.active_color)
            if active_pre is None and top.color in COLORS:
                active_pre = top.color
            if active_pre is not None:
                legal_pre = _legal_candidates(st, top, hand, active_pre)
                if not legal_pre:
                    d = _no("D", "no_legal_play_draw", flags=flags)
                    d.strategy_reason = "官方手牌上浮判定: 0张可出牌, 立即抽牌D"
                    return d
        d = _no("D", "no_legal_floated_draw", flags=flags)
        d.strategy_reason = "官方手牌上浮判定: 0张可出牌(识别存疑时仍以UI为准), 立即抽牌D"
        return d
    if top is None:
        return _no("N", "top_card_unparsed", flags=flags)
    partial_unknown = bool(bad)
    if bad:
        # With official float truth present and at least one recognizable
        # card, a single unparsed label must not freeze the whole hand
        # (213018 f260-f302: 3 floated yellow cards, one label unknown).
        # Unknown cards are skipped; only known floated legal cards are used.
        if not (float_info_present_raw and any_raw_floated and hand):
            return _no("N", "hand_card_unparsed:" + ",".join(bad[:3]), flags=flags)
        flags["partial_hand_unparsed"] = list(bad[:3])
    if not hand:
        return _no("N", "empty_hand", flags=flags)
    total_hand_count = len(hand) + (len(bad) if partial_unknown else 0)

    active = normalize_color(st.active_color)
    if active is None and top.color in COLORS:
        active = top.color
    if active is None:
        return _no("N", "effective_color_unknown", flags=flags)
    if top.color not in COLORS and top.kind == "number":
        return _no("N", "top_card_unparsed", flags=flags)
    flags["active_color"] = active

    plus2_resolved = bool(
        top.kind == "draw2"
        and (
            st.plus2_stack_active is False
            or _plus2_window_confirms_ordinary_self_turn(st)
        )
    )
    flags["plus2_stack_active"] = st.plus2_stack_active
    flags["plus2_penalty_window"] = st.plus2_penalty_window
    flags["plus2_resolved"] = plus2_resolved

    legal = _legal_candidates(st, top, hand, active)
    if not legal:
        if partial_unknown and any_raw_floated:
            return _no("N", "hand_card_unparsed_partial_floated", flags=flags)
        if top.kind == "draw2" and not plus2_resolved:
            if auto_penalty:
                # Real-device rule: system auto-penalizes; wait (N), never tap
                # the draw pile (do not emit D).
                flags["auto_penalty_wait"] = True
                return _no("N", "plus2_auto_penalty_wait", flags=flags)
            return _no("D", "plus2_stack_no_draw2", flags=flags)
        return _no("D", "no_legal_play_draw", flags=flags)

    # +4 caution: when holding any card of the active colour, rank +4 last.
    float_info_present_hand = any(h.is_floated is not None for h in hand)
    avoid_wild4 = any(
        (not h.card.is_wild) and h.card.color == active
        and (not float_info_present_hand or h.is_floated is True)
        for h in hand
    )
    for c in legal:
        if c.hand.card.kind == "wild4" and avoid_wild4:
            c.wild_rank = 2
        elif c.is_wild:
            c.wild_rank = 1
        else:
            c.wild_rank = 0

    win = total_hand_count == 1
    opp_counts = [n for n in st.opponent_counts if isinstance(n, int) and n >= 0]
    opp_threat = any(1 <= n <= 2 for n in opp_counts)
    stop_loss = st.countdown_s is not None and float(st.countdown_s) <= 30.0
    active_color_count = sum(1 for h in hand if (not h.card.is_wild) and h.card.color == active)
    same_color_rule = bool(
        st.same_color_all_out
        and not (top.kind == "draw2" and not plus2_resolved)
        and active_color_count >= 2
    )
    flags.update({
        "win": win,
        "opponent_threat": opp_threat,
        "stop_loss": stop_loss,
        "same_color_all_out": same_color_rule,
        "avoid_wild4": avoid_wild4,
        "hand_count": total_hand_count,
    })

    clickable = [c for c in legal if c.hand.box is not None]
    if not clickable:
        return _no("N", "missing_clickable_box", legal, flags)

    # Runtime auto-float cross-check: when the pipeline supplies is_floated,
    # constrain play actions to cards actually raised/selectable.  Never
    # blindly click an unfloated card; no floated legal card -> safe N (for
    # an active +2 stack this also waits for the system auto-penalty).
    float_info_present = any(c.hand.is_floated is not None for c in clickable)
    if float_info_present:
        floated = [c for c in clickable if c.hand.is_floated is True]
        flags["floated_legal_cards"] = [c.label for c in floated]
        flags["floated_legal_slots"] = [int(c.index) for c in floated]
        if not floated:
            if top.kind == "draw2" and not plus2_resolved:
                if auto_penalty:
                    flags["auto_penalty_wait"] = True
                    return _no("N", "plus2_stack_no_floated_draw2", legal, flags)
                return _no("D", "plus2_stack_no_floated_draw2", flags=flags)
            return _no("N", "no_floated_legal_card", legal, flags)
        clickable = floated
        flags["floated_only"] = True
    strategy_reason = ""
    if st.table_context_present:
        chosen, why, strategy_reason, candidate_scores = _tactical_pick(
            st, top, hand, clickable, active, flags,
            win=win, plus2_resolved=plus2_resolved,
        )
        flags["strategy_reason"] = strategy_reason
        flags["candidate_scores"] = candidate_scores
    elif plus2_resolved:
        # Resolved/settled +2 normal turn: base matching applies.  The operator
        # expectation for the held same-colour cards is to prioritise the
        # highest-value legal non-wild card (e.g. 黄+2 settled + 黄3/黄4 -> 黄4).
        chosen = min(clickable, key=lambda c: (c.wild_rank, -c.cost, c.index))
    else:
        chosen = min(clickable, key=lambda c: _sort_key(
            c, win=win, opp_threat=opp_threat, same_color_rule=same_color_rule,
            stop_loss=stop_loss, active_color=active,
        ))

    box = chosen.hand.box
    assert box is not None
    x_norm, y_norm = box_center_norm(box)
    if y_norm < FENCE_Y_MIN:
        return _no("N", "target_outside_bottom_fence", legal, flags)

    uno = total_hand_count == 2
    card = chosen.hand.card
    remaining_for_color = [h for i, h in enumerate(hand) if i != chosen.index]

    if card.kind in ("wild", "wild4"):
        color, color_reason, counts = choose_color_with_reason(st, remaining_for_color)
        flags["color_reason"] = color_reason
        flags["color_counts"] = counts
        cc_rows = _color_candidate_scores(
            st, remaining_for_color, _tactical_context(st)
        )
        for row in cc_rows:
            row["selected"] = (row.get("color") == color)
        flags["selected_color"] = color
        flags["color_candidate_scores"] = cc_rows
        kind = "UPC" if uno else "PC"
        line = f"{kind} {x_norm} {y_norm} {color}"
    else:
        color = None
        kind = "UP" if uno else "P"
        line = f"{kind} {x_norm} {y_norm}"

    action: Action = parse_action(line, fence=(0.0, 0.55, 1.0, 1.0))
    if action.kind != kind or action.x_norm != x_norm or action.y_norm != y_norm or action.color != color:
        return _no("N", f"protocol_reject:{action.note}", legal, flags)

    if not st.table_context_present:
        why = "win" if win else "opponent_block" if opp_threat and chosen.blocking else (
            "same_color_all_out" if same_color_rule and not chosen.is_wild and card.color == active else
            "stop_loss_high_card" if stop_loss else
            "plus2_resolved_normal" if plus2_resolved else "default_preference"
        )
    if st.table_context_present and card.kind in ("wild", "wild4") and strategy_reason:
        # Ensure wild colour choice appears in the strategy text.
        if color is not None and str(color) in COLOR_CN and "选" not in strategy_reason:
            strategy_reason += f", 选{COLOR_CN[color]}"
        flags["strategy_reason"] = strategy_reason
    flags["uno_prefix"] = uno
    flags["target_slot"] = int(chosen.index)
    flags["match"] = (
        "plus2_resolved" if plus2_resolved else
        "z+2_stack" if top.kind == "draw2" else "base_match"
    )
    return Decision(
        kind=kind,
        x_norm=x_norm,
        y_norm=y_norm,
        color=color,
        line=line,
        reason=why,
        selected_card=chosen.label,
        legal_cards=[c.label for c in legal],
        flags=flags,
        strategy_reason=strategy_reason,
    )
