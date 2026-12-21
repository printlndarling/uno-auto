"""Phase 13: conservative EV/belief decision for the +4 challenge prompt.

Payoff model (UNO Duo +4 challenge popup):
  * accept   : always take +4 cards          -> loss 4
  * challenge: success (opponent actually lacks queried colour, opponent
               eats +4)                        -> loss 0
               failure (opponent has colour)   -> self eats +6
  Break-even bluff rate is p > 1/3 because (1-p)*6 < 4.

The decision is deliberately conservative:
  * if the target opponent has high-confidence ``lack_color`` evidence for the
    queried colour, the +4 play was legal -> accept (challenge would fail);
  * if the challenger / queried colour / remaining hand count cannot be parsed
    reliably, or parsing raises, safely fall back to accept (+4);
  * only when n >= 4 cards, no lack-colour evidence, and a conservative
    unseen-deck probability p >= 0.42 (EV challenge < accept) do we call
    CHALLENGE!.
"""
from __future__ import annotations

from typing import Any, Optional

STANDARD_DECK_SIZE = 108
CARDS_PER_COLOR = 25
ACCEPT_LOSS = 4.0
CHALLENGE_FAIL_LOSS = 6.0
CHALLENGE_SUCCESS_LOSS = 0.0
BREAK_EVEN_P = 1.0 / 3.0
# Phase 14 P1: Bayes discount for voluntary +4 bluffing.  Even when an
# opponent still holds a card of the queried colour, they may legally play
# 万能+4; the likelihood ratio r = P(+4 | has colour) / P(+4 | lacks colour)
# is well below 1, so the posterior success probability is
#   p_post = p_raw * r / (p_raw * r + (1 - p_raw))
# Using p_post (not raw hypergeometric p) keeps the EV challenge conservative.
DEFAULT_BLUFF_ODDS_RATIO = 0.35
CONSERVATIVE_P_MIN = 0.38
MIN_CHALLENGE_CARDS = 4
LACK_CONFIDENCE_THRESHOLD = 0.50

COLOR_ALIASES = {
    "R": "R", "RED": "R", "红": "R", "红色": "R", "红牌": "R",
    "B": "B", "BLUE": "B", "蓝": "B", "蓝色": "B", "蓝牌": "B",
    "G": "G", "GREEN": "G", "绿": "G", "绿色": "G", "绿牌": "G",
    "Y": "Y", "YELLOW": "Y", "黄": "Y", "黄色": "Y", "黄牌": "Y",
}
SEATS = ("left", "right", "top")
SEAT_ALIASES = {
    "left": "left", "左": "left", "左家": "left", "上家": "left",
    "right": "right", "右": "right", "右家": "right", "下家": "right",
    "top": "top", "teammate": "top", "队友": "top", "对家": "top", "上边": "top",
}


def normalize_color(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip().upper()
    if not s:
        return None
    if s in COLOR_ALIASES:
        return COLOR_ALIASES[s]
    # Handle labels such as "蓝色牌", "蓝+2" or Chinese uppercase variants.
    raw = str(value).strip()
    for key, col in (("蓝", "B"), ("红", "R"), ("绿", "G"), ("黄", "Y")):
        if key in raw:
            return col
    if s.startswith("BLUE"):
        return "B"
    if s.startswith("RED"):
        return "R"
    if s.startswith("GREEN"):
        return "G"
    if s.startswith("YELLOW"):
        return "Y"
    return None


def normalize_seat(value: Any) -> Optional[str]:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    low = raw.lower()
    if low in ("", "unknown", "none", "null", "self", "me"):
        return None
    if low in SEATS:
        return low
    return SEAT_ALIASES.get(raw) or SEAT_ALIASES.get(low)


def _safe_accept(
    reason: str,
    *,
    challenger_seat: Optional[str] = None,
    queried_color: Optional[str] = None,
    hand_count: Optional[int] = None,
    p_success: Optional[float] = None,
    p_raw: Optional[float] = None,
    p_post: Optional[float] = None,
    deck_fraction: Optional[float] = None,
    lack_evidence: bool = False,
    lack_confidence: Optional[float] = None,
    explanation: str = "",
    bluff_odds_ratio: float = DEFAULT_BLUFF_ODDS_RATIO,
    conservative_p_min: float = CONSERVATIVE_P_MIN,
    visible_total: int = 0,
    visible_queried_color: int = 0,
    unseen_total: Optional[int] = None,
    remaining_queried_color: Optional[int] = None,
) -> dict[str, Any]:
    raw_val = p_raw if p_raw is not None else p_success
    post_val = p_post if p_post is not None else p_success
    raw_out = round(float(raw_val), 4) if raw_val is not None else None
    post_out = round(float(post_val), 4) if post_val is not None else None
    ev_challenge = (
        round((1.0 - float(post_val)) * CHALLENGE_FAIL_LOSS, 3)
        if post_val is not None else None
    )
    return {
        "action": "CHALLENGE_DECLINE",
        "decision": "ACCEPT",
        "should_challenge": False,
        "challenge": False,
        "challenge_call": False,
        "action_cn": "接受加牌",
        "kind": "P",
        "action_kind": "P",
        "selected": "接受加牌",
        "selected_card": "接受加牌",
        "button": "plus4_decline_btn",
        "reason": reason,
        "challenger_seat": challenger_seat,
        "queried_color": queried_color,
        "hand_count": hand_count,
        # Legacy field kept as raw hypergeometric p for backward compatibility;
        # p_post is the Bayes-discounted decision probability used for EV.
        "p_success": raw_out,
        "p": raw_out,
        "p_raw": raw_out,
        "p_post": post_out,
        "bluff_odds_ratio": round(float(bluff_odds_ratio), 4),
        "ev_challenge": ev_challenge,
        "ev_accept": ACCEPT_LOSS,
        "break_even_p": round(BREAK_EVEN_P, 4),
        "conservative_p_min": round(float(conservative_p_min), 4),
        "deck_color_fraction": (
            round(float(deck_fraction), 4) if deck_fraction is not None else None
        ),
        "visible_total": int(visible_total),
        "visible_queried_color": int(visible_queried_color),
        "unseen_total": int(unseen_total) if unseen_total is not None else None,
        "remaining_queried_color": (
            int(remaining_queried_color) if remaining_queried_color is not None else None
        ),
        "lack_evidence": bool(lack_evidence),
        "lack_confidence": (
            round(float(lack_confidence), 4) if lack_confidence is not None else None
        ),
        "safe_fallback": True,
        "explanation": explanation or reason,
    }


def _visible_label_info(item: Any) -> tuple[bool, Optional[str]]:
    """Parse one visible hand/teammate card -> (recognised, colour|None)."""
    if item is None:
        return False, None
    if isinstance(item, dict):
        raw_color = item.get("color")
        label = str(item.get("label") or item.get("card") or "").strip()
        col = normalize_color(raw_color) if raw_color is not None else None
        if col is not None:
            return True, col
        if raw_color is not None and str(raw_color).strip().upper() in ("WILD", "万能", "WILDCARD"):
            return True, None
        if label:
            return _visible_label_info(label)
        return False, None
    s = str(item).strip()
    if not s or s.lower() in ("unknown", "none", "null", "?"):
        return False, None
    low = s.lower()
    if "万能" in s or "wild" in low:
        return True, None
    col = normalize_color(s)
    if col in ("R", "B", "G", "Y"):
        return True, col
    up = s.upper()
    if up and up[0] in ("R", "B", "G", "Y") and not up.startswith(
        ("RED", "BLUE", "GREEN", "YELLOW")
    ):
        return True, up[0]
    return False, None


def _count_visible_items(items: Any, queried_color: Optional[str]) -> tuple[int, int]:
    total = 0
    queried = 0
    if items is None:
        return 0, 0
    if isinstance(items, str):
        items = [items]
    if isinstance(items, dict):
        # Support {"self": [...], "teammate": [...]} or {"cards": [...]}.
        cards = items.get("cards")
        if isinstance(cards, (list, tuple, set)):
            items = cards
        else:
            for key in ("self", "self_hand", "self_cards", "teammate", "top", "teammate_cards"):
                if key in items:
                    t, q = _count_visible_items(items.get(key), queried_color)
                    total += t
                    queried += q
            return total, queried
    if not isinstance(items, (list, tuple, set)):
        return 0, 0
    for it in items:
        recognized, col = _visible_label_info(it)
        if not recognized:
            continue
        total += 1
        if queried_color is not None and col == queried_color:
            queried += 1
    return total, queried


def _auto_visible_sources(belief: Any) -> tuple[Any, Any]:
    """Best-effort visible-card sources embedded in a snapshot/belief."""
    self_src = None
    tm_src = None
    if not isinstance(belief, dict):
        return self_src, tm_src
    for key in ("self_hand_cards", "hand_cards", "self_cards", "hand"):
        v = belief.get(key)
        if isinstance(v, (list, tuple, set)):
            self_src = v
            break
    for key in ("teammate_cards", "teammate_concrete_cards"):
        v = belief.get(key)
        if isinstance(v, (list, tuple, set)):
            tm_src = v
            break
    nested = belief.get("table_context")
    if isinstance(nested, dict):
        if self_src is None:
            for key in ("self_hand_cards", "hand_cards", "self_cards", "hand"):
                v = nested.get(key)
                if isinstance(v, (list, tuple, set)):
                    self_src = v
                    break
        if tm_src is None:
            for key in ("teammate_cards", "teammate_concrete_cards"):
                v = nested.get(key)
                if isinstance(v, (list, tuple, set)):
                    tm_src = v
                    break
    return self_src, tm_src


def _extract_visible_counts(
    belief: Any,
    queried_color: Optional[str],
    *,
    visible_cards: Any = None,
    self_hand_cards: Any = None,
    teammate_cards: Any = None,
) -> tuple[int, int]:
    auto_self, auto_tm = _auto_visible_sources(belief)
    sources: list[Any] = []
    if visible_cards is not None:
        sources.append(visible_cards)
        if self_hand_cards is not None:
            sources.append(self_hand_cards)
        if teammate_cards is not None:
            sources.append(teammate_cards)
    elif self_hand_cards is not None or teammate_cards is not None:
        if self_hand_cards is not None:
            sources.append(self_hand_cards)
        if teammate_cards is not None:
            sources.append(teammate_cards)
    else:
        if auto_self is not None:
            sources.append(auto_self)
        if auto_tm is not None:
            sources.append(auto_tm)
    total = 0
    queried = 0
    for src in sources:
        t, q = _count_visible_items(src, queried_color)
        total += t
        queried += q
    return total, queried


def _bayes_bluff_posterior(p_raw: float, bluff_odds_ratio: float) -> float:
    """p_post = p_raw*r / (p_raw*r + (1-p_raw)), clamped to [0,1]."""
    p_raw = max(0.0, min(1.0, float(p_raw)))
    r = max(0.0, min(1.0, float(bluff_odds_ratio)))
    num = p_raw * r
    den = num + (1.0 - p_raw)
    if den <= 0.0:
        return 0.0
    return max(0.0, min(1.0, num / den))


def _belief_ledger_candidates(belief: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(belief, dict):
        return out
    for key in ("beliefs", "lacks_beliefs", "_beliefs"):
        v = belief.get(key)
        if isinstance(v, dict):
            out.append(v)
    for nested_key in ("table_context", "tracker_snapshot", "snapshot"):
        nested = belief.get(nested_key)
        if isinstance(nested, dict):
            for key in ("beliefs", "lacks_beliefs", "_beliefs"):
                v = nested.get(key)
                if isinstance(v, dict):
                    out.append(v)
    # The caller may pass a per-seat ledger directly, or a full snapshot with
    # seat keys at top level.
    lower_map = {str(k).lower(): v for k, v in belief.items()}
    if any(s in lower_map for s in SEATS):
        out.append(lower_map)
    # Direct colour ledger e.g. {"B": {"confidence": 0.8}}.
    if belief and all(
        normalize_color(k) is not None or str(k).lower() in ("total", "actions", "colors")
        for k in belief.keys()
    ):
        out.append(belief)
    return out


def _extract_lack_evidence(
    belief: Any, seat: str, color: str
) -> tuple[bool, Optional[float]]:
    if not isinstance(belief, dict):
        return False, None
    # List-style lacks_color maps: {"left": ["B"]} or {"lacks_color": {...}}.
    lack_maps = []
    if isinstance(belief.get("lacks_color"), dict):
        lack_maps.append(belief["lacks_color"])
    for nested_key in ("table_context", "tracker_snapshot", "snapshot"):
        nested = belief.get(nested_key)
        if isinstance(nested, dict) and isinstance(nested.get("lacks_color"), dict):
            lack_maps.append(nested["lacks_color"])
    if seat in belief and isinstance(belief.get(seat), (list, tuple, set)):
        lack_maps.append({seat: belief[seat]})
    for m in lack_maps:
        vals = m.get(seat)
        if vals is None:
            continue
        if isinstance(vals, (list, tuple, set)):
            if any(normalize_color(v) == color for v in vals):
                return True, 0.80
    # Ledger-style beliefs: seat -> color -> {confidence, ...}.
    for ledger in _belief_ledger_candidates(belief):
        seat_entry = None
        for k, v in ledger.items():
            if str(k).lower() == seat:
                seat_entry = v
                break
        if seat_entry is None and normalize_color(color) in {
            normalize_color(k) for k in ledger.keys()
        }:
            # Direct colour ledger passed for this seat.
            seat_entry = ledger
        if seat_entry is None:
            continue
        if isinstance(seat_entry, (list, tuple, set)):
            if any(normalize_color(v) == color for v in seat_entry):
                return True, 0.80
            continue
        if not isinstance(seat_entry, dict):
            continue
        entry = None
        for k, v in seat_entry.items():
            if normalize_color(k) == color:
                entry = v
                break
        if entry is None:
            # Nested lacks_color in seat dict.
            nested = seat_entry.get("lacks_color")
            if isinstance(nested, (list, tuple, set)):
                if any(normalize_color(v) == color for v in nested):
                    return True, 0.80
            continue
        if entry is True:
            return True, 0.80
        if isinstance(entry, dict):
            conf = entry.get("confidence", entry.get("conf"))
            try:
                conf_f = float(conf) if conf is not None else None
            except (TypeError, ValueError):
                conf_f = None
            if conf_f is None:
                if bool(entry.get("lack") or entry.get("lacks")):
                    return True, LACK_CONFIDENCE_THRESHOLD
                continue
            if conf_f >= LACK_CONFIDENCE_THRESHOLD and bool(
                entry.get("lack", True) or "lack" in str(entry.get("reason", ""))
            ):
                return True, conf_f
        elif isinstance(entry, (int, float)):
            try:
                conf_f = float(entry)
            except (TypeError, ValueError):
                continue
            if conf_f >= LACK_CONFIDENCE_THRESHOLD:
                return True, conf_f
    return False, None


def _extract_hand_count(
    belief: Any, seat: str, explicit: Optional[int] = None
) -> Optional[int]:
    if explicit is not None:
        try:
            v = int(explicit)
            return v if v >= 0 else None
        except (TypeError, ValueError):
            return None
    if not isinstance(belief, dict):
        return None
    # Direct explicit hand_count argument embedded in a seat-specific belief
    # dict (keys include colours/hand_count).
    lower = {str(k).lower(): v for k, v in belief.items()}
    for container_key in ("hand_counts", "opponent_counts", "counts", "remaining"):
        container = lower.get(container_key)
        if isinstance(container, dict):
            for k, v in container.items():
                if str(k).lower() == seat and isinstance(v, (int, float)):
                    try:
                        return max(0, int(v))
                    except (TypeError, ValueError):
                        pass
    for snapshot_key in ("card_counter", "tracker_snapshot", "snapshot", "table_context"):
        snap = lower.get(snapshot_key)
        if isinstance(snap, dict):
            got = _extract_hand_count(snap, seat, None)
            if got is not None:
                return got
    # Seat-specific fields.
    if seat == "top" and isinstance(lower.get("teammate_count"), (int, float)):
        return max(0, int(lower["teammate_count"]))
    if seat == "self" and isinstance(lower.get("self_count"), (int, float)):
        return max(0, int(lower["self_count"]))
    seat_entry = None
    for k, v in lower.items():
        if k == seat:
            seat_entry = v
            break
    if isinstance(seat_entry, dict):
        for k in ("hand_count", "count", "remaining_count", "cards_count", "remaining"):
            if isinstance(seat_entry.get(k), (int, float)):
                return max(0, int(seat_entry[k]))
    if seat in lower and isinstance(lower.get(seat), (int, float)):
        return max(0, int(lower[seat]))
    for k in ("hand_count", "count", "remaining_count"):
        if isinstance(lower.get(k), (int, float)):
            return max(0, int(lower[k]))
    return None


def _extract_played(played_counts: Any, queried_color: Optional[str] = None) -> tuple[int, int]:
    """Return (played_count_of_queried_color, total_played)."""
    if played_counts is None:
        return 0, 0
    if not isinstance(played_counts, dict):
        raise ValueError("played_counts must be a dict or None")
    colors = played_counts.get("colors")
    total_raw = played_counts.get("total")
    try:
        total = int(total_raw) if total_raw is not None else None
    except (TypeError, ValueError):
        raise ValueError("invalid played total")
    if isinstance(colors, dict):
        color_counts = {}
        for k, v in colors.items():
            col = normalize_color(k)
            if col is not None and isinstance(v, (int, float)):
                color_counts[col] = int(v)
        if total is None:
            total = sum(color_counts.values())
        queried_played = (
            int(color_counts.get(queried_color, 0)) if queried_color else 0
        )
        return queried_played, max(0, int(total))
    # Direct {"B": 2, "R": 1, "total": 6} form.
    color_counts = {}
    numeric_total = 0
    for k, v in played_counts.items():
        if str(k).lower() in ("total", "actions", "numbers"):
            continue
        col = normalize_color(k)
        if col is not None and isinstance(v, (int, float)):
            color_counts[col] = int(v)
            numeric_total += int(v)
    if total is None:
        total = numeric_total
    queried_played = int(color_counts.get(queried_color, 0)) if queried_color else 0
    return queried_played, max(0, int(total))


def evaluate_plus4_challenge(
    belief: Any,
    challenger_seat: Any,
    queried_color: Any,
    played_counts: Any,
    *,
    hand_count: Optional[int] = None,
    parse_error: bool = False,
    visible_cards: Any = None,
    self_hand_cards: Any = None,
    teammate_cards: Any = None,
    bluff_odds_ratio: float = DEFAULT_BLUFF_ODDS_RATIO,
    conservative_p_min: float = CONSERVATIVE_P_MIN,
) -> dict[str, Any]:
    """Evaluate the +4 challenge popup with conservative EV/lack-colour logic.

    Phase 14 P1 adds two conservative refinements:
      1. subtract recognised self-hand and visible teammate cards from the
         unseen deck (both total and queried-colour counts), with defensive
         clamps so OCR noise can never inflate the denominator;
      2. discount the raw hypergeometric success probability by a Bayes bluff
         odds ratio ``r`` (default 0.35): opponents holding a colour often
         still choose +4, so ``p_post = p_raw*r / (p_raw*r + (1-p_raw))`` is
         the probability actually used for EV and the 0.38 safety floor.
    """
    seat = normalize_seat(challenger_seat)
    color = normalize_color(queried_color)
    try:
        r_ratio = float(bluff_odds_ratio)
    except (TypeError, ValueError):
        r_ratio = DEFAULT_BLUFF_ODDS_RATIO
    r_ratio = max(0.0, min(1.0, r_ratio))
    try:
        p_min = float(conservative_p_min)
    except (TypeError, ValueError):
        p_min = CONSERVATIVE_P_MIN
    p_min = max(0.0, min(1.0, p_min))
    if parse_error:
        return _safe_accept(
            "parse_error", challenger_seat=seat, queried_color=color,
            hand_count=None,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="弹窗/状态解析异常，安全回退接受加牌(+4)",
        )
    if seat is None:
        return _safe_accept(
            "missing_challenger", queried_color=color,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="读不清质疑发起者，安全回退接受加牌(+4)",
        )
    if color is None:
        return _safe_accept(
            "invalid_queried_color", challenger_seat=seat,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="读不清所问颜色，安全回退接受加牌(+4)",
        )
    try:
        lack_ev, lack_conf = _extract_lack_evidence(belief, seat, color)
    except Exception:
        return _safe_accept(
            "parse_error", challenger_seat=seat, queried_color=color,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="belief 解析异常，安全回退接受加牌(+4)",
        )
    if lack_ev:
        return _safe_accept(
            "lack_color_evidence", challenger_seat=seat, queried_color=color,
            hand_count=_extract_hand_count(belief, seat, hand_count),
            lack_evidence=True, lack_confidence=lack_conf,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation=(
                f"对手{seat}存在高置信缺{color}色证据(conf={lack_conf})，"
                "+4合法、质疑必败，接受加牌(+4)"
            ),
        )
    try:
        n = _extract_hand_count(belief, seat, hand_count)
    except Exception:
        return _safe_accept(
            "parse_error", challenger_seat=seat, queried_color=color,
            lack_confidence=lack_conf,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="对手手牌数解析异常，安全回退接受加牌(+4)",
        )
    if n is None:
        return _safe_accept(
            "missing_hand_count", challenger_seat=seat, queried_color=color,
            lack_confidence=lack_conf,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="读不清对手手牌数，安全回退接受加牌(+4)",
        )
    try:
        played_color, total_played = _extract_played(played_counts, color)
    except Exception:
        return _safe_accept(
            "parse_error", challenger_seat=seat, queried_color=color,
            hand_count=n, lack_confidence=lack_conf,
            bluff_odds_ratio=r_ratio, conservative_p_min=p_min,
            explanation="played_counts 解析异常，安全回退接受加牌(+4)",
        )
    try:
        visible_total_raw, visible_queried_raw = _extract_visible_counts(
            belief, color,
            visible_cards=visible_cards,
            self_hand_cards=self_hand_cards,
            teammate_cards=teammate_cards,
        )
    except Exception:
        visible_total_raw, visible_queried_raw = 0, 0
    # Defensive clamps: corrupt/duplicated reads must never produce an
    # inflated unseen fraction or a negative deck size.
    total_played_c = max(0, min(STANDARD_DECK_SIZE, int(total_played)))
    visible_total = max(
        0, min(STANDARD_DECK_SIZE - total_played_c, int(visible_total_raw))
    )
    played_color_c = max(0, min(CARDS_PER_COLOR, int(played_color)))
    visible_queried = max(
        0, min(visible_total, CARDS_PER_COLOR, int(visible_queried_raw))
    )
    unseen_total = max(1, STANDARD_DECK_SIZE - total_played_c - visible_total)
    remaining_color = max(
        0, min(CARDS_PER_COLOR, CARDS_PER_COLOR - played_color_c - visible_queried)
    )
    remaining_color = max(0, min(remaining_color, unseen_total))
    deck_fraction = max(0.0, min(1.0, float(remaining_color) / float(unseen_total)))
    p_raw = 1.0 - (1.0 - deck_fraction) ** max(0, int(n))
    p_raw = max(0.0, min(1.0, float(p_raw)))
    p_post = _bayes_bluff_posterior(p_raw, r_ratio)
    ev_challenge = (1.0 - p_post) * CHALLENGE_FAIL_LOSS
    ev_accept = ACCEPT_LOSS
    explain_math = (
        f"对手{seat}剩{n}张，扣除可见牌{visible_total}张(含{color}色{visible_queried}张)，"
        f"未见{color}色比例f={deck_fraction:.3f}"
        f"({remaining_color}/{unseen_total})，"
        f"p_raw={p_raw:.3f}，虚张先验折扣r={r_ratio:.2f}后p_post={p_post:.3f}，"
        f"质疑EV={ev_challenge:.2f} vs 接受={ev_accept:.0f}"
    )
    common = dict(
        challenger_seat=seat, queried_color=color, hand_count=n,
        p_raw=p_raw, p_post=p_post, deck_fraction=deck_fraction,
        lack_confidence=lack_conf, bluff_odds_ratio=r_ratio,
        conservative_p_min=p_min, visible_total=visible_total,
        visible_queried_color=visible_queried, unseen_total=unseen_total,
        remaining_queried_color=remaining_color,
    )
    if n <= 2:
        return _safe_accept(
            "hand_count_le_2",
            explanation=f"{explain_math}；对手手牌<=2张，保持保守接受加牌(+4)",
            **common,
        )
    if n < MIN_CHALLENGE_CARDS:
        return _safe_accept(
            "hand_count_below_4",
            explanation=f"{explain_math}；对手手牌<4张，保持保守接受加牌(+4)",
            **common,
        )
    if p_post < p_min:
        return _safe_accept(
            "low_success_probability",
            explanation=f"{explain_math}；p_post<{p_min:.2f}保守门槛，接受加牌(+4)",
            **common,
        )
    if not (ev_challenge < ev_accept):
        return _safe_accept(
            "ev_not_better",
            explanation=f"{explain_math}；质疑EV不优于接受，接受加牌(+4)",
            **common,
        )
    return {
        "action": "CHALLENGE_CALL",
        "decision": "CHALLENGE",
        "should_challenge": True,
        "challenge": True,
        "challenge_call": True,
        "action_cn": "质疑!",
        "kind": "CHALLENGE_CALL",
        "action_kind": "CHALLENGE_CALL",
        "selected": "质疑!",
        "selected_card": "质疑!",
        "button": "plus4_challenge_btn",
        "reason": "conservative_ev_challenge",
        "challenger_seat": seat,
        "queried_color": color,
        "hand_count": n,
        # Legacy p_success mirrors raw p; p_post is the decision probability.
        "p_success": round(p_raw, 4),
        "p": round(p_raw, 4),
        "p_raw": round(p_raw, 4),
        "p_post": round(p_post, 4),
        "bluff_odds_ratio": round(r_ratio, 4),
        "ev_challenge": round(ev_challenge, 3),
        "ev_accept": ev_accept,
        "break_even_p": round(BREAK_EVEN_P, 4),
        "conservative_p_min": round(p_min, 4),
        "deck_color_fraction": round(deck_fraction, 4),
        "visible_total": visible_total,
        "visible_queried_color": visible_queried,
        "unseen_total": unseen_total,
        "remaining_queried_color": remaining_color,
        "lack_evidence": False,
        "lack_confidence": (round(float(lack_conf), 4) if lack_conf is not None else None),
        "safe_fallback": False,
        "explanation": (
            f"{explain_math}；n>=4无缺色证据且p_post>={p_min:.2f}、EV优于+4，选择质疑!"
        ),
    }
