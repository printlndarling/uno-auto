"""Build deterministic engine input from a human annotation record."""
from __future__ import annotations

from typing import Any

from .cards import COLORS, normalize_color
from .state import GameState


def state_from_annotation(rec: dict, *, game_mode: str | None = None,
                          same_color_all_out: bool | None = None) -> GameState:
    boxes_by_label: dict[str, list[int]] = {}
    for b in rec.get("clickable_boxes") or []:
        label = str(b.get("label", "")).strip()
        if not label:
            continue
        box = [int(b["x"]), int(b["y"]), int(b["w"]), int(b["h"])]
        boxes_by_label.setdefault(label, box)

    hand = []
    for label in rec.get("hand_cards") or []:
        if not isinstance(label, str):
            continue
        hand.append({"card": label, "box": boxes_by_label.get(label.strip())})

    notes = str(rec.get("notes") or "")
    rules = rec.get("special_rules") or ""
    if isinstance(rules, list):
        rules_text = " ".join(str(x) for x in rules)
    else:
        rules_text = str(rules)
    if game_mode is None:
        game_mode = "solo" if ("4人" in notes and "2v2" not in notes) else "duo"
    if same_color_all_out is None:
        same_color_all_out = "同色全出" in (rules_text + notes)

    teammate = rec.get("teammate_cards") or []
    if isinstance(teammate, str):
        teammate = [x.strip() for x in teammate.replace("，", ",").split(",") if x.strip()]

    countdown = rec.get("countdown_s")
    if not isinstance(countdown, (int, float)) or isinstance(countdown, bool):
        countdown = None

    return GameState.from_dict({
        "ui_state": rec.get("scene", "normal"),
        "top_card": rec.get("top_card"),
        "active_color": rec.get("effective_color"),
        "hand_cards": hand,
        "teammate_cards": teammate,
        "countdown_s": countdown,
        "game_mode": game_mode,
        "same_color_all_out": same_color_all_out,
        "turn_owner": rec.get("turn_owner"),
        "hand_cards_complete": rec.get("hand_cards_complete"),
    })
