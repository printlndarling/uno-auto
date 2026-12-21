"""Frozen Track A dataset schema v1 (decoupled cards, boxes, UI state, split safety).

Dataset file: `data/annotations_track_a_v1.jsonl` (one JSON record per line).
This module is dependency-free (stdlib only) so it can be imported by the
annotation server, CLI split checker and pytest alike.

Key design points (see docs/TRACK_A_SCHEMA_V1.md):
  * card identity is decoupled into `color` + `symbol` (never a flat 54-class);
  * top card uses an axis-aligned horizontal box `top_card_box` (no OBB);
  * hand slots carry visible_box / clickable_box / visible_width_px / color / symbol;
  * ui_state explicitly carries draw_result / challenge_prompt / multi_reveal / round_end;
  * `annotated_by` is strictly "human" or "draft_model" - only human-confirmed
    records may be written to the GT file;
  * splits are assigned at round level: a round_id / burst_id must never span
    train / val / test.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Iterable

SCHEMA_VERSION = "track_a_v1"
CANVAS_W = 1706
CANVAS_H = 960
FENCE_Y_NORM = 550

COLOR_VALUES = ("R", "Y", "G", "B", "WILD", "UNKNOWN")
SYMBOL_VALUES = (
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "skip", "reverse", "draw2", "wild", "wild4", "UNKNOWN",
)
WILD_SYMBOLS = ("wild", "wild4")
STANDARD_SYMBOLS = ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "skip", "reverse", "draw2")
STANDARD_COLORS = ("R", "Y", "G", "B")
EFFECTIVE_COLOR_VALUES = ("R", "Y", "G", "B", "UNKNOWN")

UI_SCENES = (
    "normal", "color_select", "draw_result", "challenge_prompt",
    "multi_reveal", "animation", "round_end", "other",
    "plus2_stack", "uno_two_cards",
)
TURN_OWNERS = ("self", "teammate", "opponent", "unknown")
GAME_MODES = ("solo", "duo")
SPLITS = ("train", "val", "test")
ANNOTATED_BY_VALUES = ("human", "draft_model")
ACTION_KINDS = ("P", "UP", "PC", "UPC", "C", "D", "N", "UNKNOWN")
EVENT_TAGS = (
    "P", "UP", "UPC", "PC", "C", "D",
    "draw_result", "challenge", "multi_reveal", "animation",
    "7plus", "round_end", "other", "N",
)
DRAFT_SOURCES = ("vision_gate", "deepseek_flash", "qwen_roi", "manual", "other")

# Card label helpers for legacy Chinese strings (draft normalisation only).
_COLOR_PREFIX = {"红": "R", "黄": "Y", "绿": "G", "蓝": "B",
                 "红色": "R", "黄色": "Y", "绿色": "G", "蓝色": "B",
                 "R": "R", "Y": "Y", "G": "G", "B": "B"}
_SYMBOL_MAP = {
    "禁止": "skip", "跳过": "skip", "skip": "skip",
    "reverse": "reverse", "反转": "reverse", "转向": "reverse",
    "+2": "draw2", "＋2": "draw2", "draw2": "draw2",
}
CN_COLOR = {"R": "红", "Y": "黄", "G": "绿", "B": "蓝"}
SYMBOL_CN = {
    "skip": "禁止", "reverse": "Reverse", "draw2": "+2",
    "wild": "万能", "wild4": "万能+4",
}


def is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def valid_color_symbol_combo(color: Any, symbol: Any, *, allow_partial_unknown: bool = True) -> bool:
    """Check the decoupled color/symbol pair against the 54-card space."""
    if color not in COLOR_VALUES or symbol not in SYMBOL_VALUES:
        return False
    if color == "UNKNOWN" or symbol == "UNKNOWN":
        return bool(allow_partial_unknown)
    if symbol in WILD_SYMBOLS:
        return color == "WILD"
    if symbol in STANDARD_SYMBOLS:
        return color in STANDARD_COLORS
    return False


def format_card_label(color: str, symbol: str) -> str:
    """Human-readable Chinese label for a decoupled card (display only)."""
    if color == "UNKNOWN" or symbol == "UNKNOWN":
        return "unknown"
    if symbol in WILD_SYMBOLS:
        return SYMBOL_CN[symbol]
    prefix = CN_COLOR.get(color)
    if prefix is None:
        return "unknown"
    if symbol.isdigit():
        return f"{prefix}{symbol}"
    return f"{prefix}{SYMBOL_CN.get(symbol, symbol)}"


def parse_card_label(label: Any) -> tuple[str, str]:
    """Parse a legacy Chinese card label into (color, symbol); unknown -> UNKNOWN/UNKNOWN."""
    if label is None:
        return "UNKNOWN", "UNKNOWN"
    s = str(label).strip()
    if not s or s.lower().startswith("unknown") or "看不清" in s:
        return "UNKNOWN", "UNKNOWN"
    if s.startswith("万能"):
        if "+4" in s:
            return "WILD", "wild4"
        return "WILD", "wild"
    if "+4" in s:
        return "WILD", "wild4"
    color = None
    rest = s
    for token in ("红色", "黄色", "绿色", "蓝色", "红", "黄", "绿", "蓝"):
        if s.startswith(token):
            color = _COLOR_PREFIX[token]
            rest = s[len(token):]
            break
    if color is None:
        up = s[:1].upper()
        if up in STANDARD_COLORS:
            color = up
            rest = s[1:]
    if color is None or not rest:
        return "UNKNOWN", "UNKNOWN"
    if rest.isdigit() and 0 <= int(rest) <= 9:
        return color, str(int(rest))
    low = rest.strip().lower()
    if low in _SYMBOL_MAP:
        return color, _SYMBOL_MAP[low]
    return "UNKNOWN", "UNKNOWN"


def norm_from_pixel(x: float, y: float, w: int = CANVAS_W, h: int = CANVAS_H) -> tuple[int, int]:
    """Canvas pixel -> phase1 0..1000 protocol coords (same formula as protocol/vg)."""
    xn = int(round(x / max(1, w - 1) * 1000.0))
    yn = int(round(y / max(1, h - 1) * 1000.0))
    return max(0, min(1000, xn)), max(0, min(1000, yn))


def box_center(box: list[int] | tuple[int, int, int, int]) -> tuple[float, float]:
    x, y, w, h = box
    return x + (w - 1) / 2.0, y + (h - 1) / 2.0


def box_center_norm(box: list[int] | tuple[int, int, int, int]) -> tuple[int, int]:
    cx, cy = box_center(box)
    return norm_from_pixel(cx, cy)


def validate_box(box: Any, *, fence_required: bool = False) -> list[str]:
    """Validate an [x, y, w, h] horizontal box in 1706x960 canvas pixels."""
    errs: list[str] = []
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return ["box must be [x, y, w, h]"]
    if not all(is_int(v) for v in box):
        return ["box values must be integers"]
    x, y, w, h = (int(v) for v in box)
    if w <= 0 or h <= 0:
        errs.append("box width/height must be > 0")
        return errs
    if x < 0 or y < 0 or x + w > CANVAS_W or y + h > CANVAS_H:
        errs.append(f"box {box} outside {CANVAS_W}x{CANVAS_H} canvas")
    if fence_required:
        _, yn = box_center_norm((x, y, w, h))
        if yn < FENCE_Y_NORM:
            errs.append(f"box center y_norm={yn} < fence {FENCE_Y_NORM}")
    return errs


def _require_str(rec: dict, key: str, errs: list[str], *, allow_empty: bool = False) -> None:
    v = rec.get(key)
    if not isinstance(v, str) or (not allow_empty and not v.strip()):
        errs.append(f"{key} must be a non-empty string")


def _flag_consistency(ui: dict, scene: str, key: str, errs: list[str]) -> None:
    if key not in ui:
        errs.append(f"ui_state.{key} missing")
        return
    if not isinstance(ui.get(key), bool):
        errs.append(f"ui_state.{key} must be bool")
        return
    expected = (scene == key)
    if ui.get(key) != expected:
        errs.append(f"ui_state.{key}={ui.get(key)} inconsistent with scene={scene!r}")


def validate_record(rec: Any) -> list[str]:
    """Validate one Track A v1 record.  Returns a list of error strings (empty = ok)."""
    errs: list[str] = []
    if not isinstance(rec, dict):
        return ["record must be a JSON object"]

    if rec.get("schema_version") != SCHEMA_VERSION:
        errs.append(f"schema_version must be {SCHEMA_VERSION!r}")

    for k in ("image_id", "round_id", "capture_id", "burst_id", "image_path"):
        _require_str(rec, k, errs)
    if not is_int(rec.get("frame_idx")) or rec.get("frame_idx", -1) < 0:
        errs.append("frame_idx must be an int >= 0")
    if rec.get("game_mode") not in GAME_MODES:
        errs.append(f"game_mode must be one of {GAME_MODES}")
    if rec.get("event_tag") not in EVENT_TAGS:
        errs.append(f"event_tag must be one of {EVENT_TAGS}")

    by = rec.get("annotated_by")
    if by not in ANNOTATED_BY_VALUES:
        errs.append(f"annotated_by must be one of {ANNOTATED_BY_VALUES}")
    is_human = by == "human"
    if is_human:
        if rec.get("split") not in SPLITS:
            errs.append(f"human record split must be one of {SPLITS}")
        if not isinstance(rec.get("annotated_at"), str) or not rec.get("annotated_at"):
            errs.append("human record requires annotated_at")
        if rec.get("human_confirmed") is False:
            errs.append("annotated_by=human conflicts with human_confirmed=false")
    else:
        if rec.get("split") not in ("", None) + SPLITS:
            errs.append(f"draft split must be '' or one of {SPLITS}")
        if rec.get("draft_source") not in (None,) + DRAFT_SOURCES:
            errs.append(f"draft_source must be one of {DRAFT_SOURCES}")

    # ---- ui_state -------------------------------------------------------
    ui = rec.get("ui_state")
    if not isinstance(ui, dict):
        errs.append("ui_state must be an object")
    else:
        scene = ui.get("scene")
        if scene not in UI_SCENES:
            errs.append(f"ui_state.scene must be one of {UI_SCENES}")
        else:
            for flag in ("draw_result", "challenge_prompt", "multi_reveal", "round_end"):
                _flag_consistency(ui, scene, flag, errs)
        if ui.get("turn_owner", "unknown") not in TURN_OWNERS:
            errs.append(f"ui_state.turn_owner must be one of {TURN_OWNERS}")
        if ui.get("color_select_target") not in (None,) + STANDARD_COLORS:
            errs.append("ui_state.color_select_target must be None or R/Y/G/B")

    # ---- effective color ------------------------------------------------
    if rec.get("effective_color") not in EFFECTIVE_COLOR_VALUES:
        errs.append(f"effective_color must be one of {EFFECTIVE_COLOR_VALUES}")

    # ---- top card (decoupled color/symbol + horizontal box) -------------
    tc = rec.get("top_card")
    if not isinstance(tc, dict):
        errs.append("top_card must be an object with color/symbol/top_card_box")
    else:
        color, symbol = tc.get("color"), tc.get("symbol")
        if not valid_color_symbol_combo(color, symbol):
            errs.append(f"top_card color/symbol invalid combination: {color!r}/{symbol!r}")
        tbox = tc.get("top_card_box")
        if tbox is not None:
            for e in validate_box(tbox):
                errs.append(f"top_card.top_card_box: {e}")
        definite = color not in (None, "UNKNOWN") and symbol not in (None, "UNKNOWN")
        if definite and tbox is None:
            # Strict requirement for human-confirmed GT rows; drafts may be
            # box-free suggestions and are not written by this tool.
            if is_human:
                errs.append("top_card definite card requires top_card_box for human records")
        if tc.get("rotation_deg") is not None:
            r = tc.get("rotation_deg")
            if not is_number(r) or not (0 <= float(r) < 360):
                errs.append("top_card.rotation_deg must be None or [0, 360)")

    # ---- hand count / slots --------------------------------------------
    hc = rec.get("hand_count")
    if hc is not None:
        if not is_int(hc) or hc < 0 or hc > 30:
            errs.append("hand_count must be an int in [0, 30]")
    elif is_human:
        errs.append("human record requires integer hand_count")

    complete = rec.get("hand_cards_complete")
    if not isinstance(complete, bool):
        if is_human:
            errs.append("hand_cards_complete must be bool for human records")
    slots = rec.get("hand_slots")
    if not isinstance(slots, list):
        errs.append("hand_slots must be a list")
        slots = []
    seen_slots = set()
    for idx, s in enumerate(slots):
        if not isinstance(s, dict):
            errs.append(f"hand_slots[{idx}] must be an object")
            continue
        si = s.get("slot")
        if not is_int(si) or si < 0:
            errs.append(f"hand_slots[{idx}].slot must be int >= 0")
        elif si in seen_slots:
            errs.append(f"hand_slots duplicate slot {si}")
        else:
            seen_slots.add(si)
        if is_human and is_int(si) and si != idx:
            errs.append(f"hand_slots[{idx}].slot should equal list index {idx} (got {si})")

        vb, cb = s.get("visible_box"), s.get("clickable_box")
        for e in validate_box(vb):
            errs.append(f"hand_slots[{idx}].visible_box: {e}")
        for e in validate_box(cb, fence_required=True):
            errs.append(f"hand_slots[{idx}].clickable_box: {e}")
        vw = s.get("visible_width_px")
        if not is_int(vw) or vw <= 0:
            errs.append(f"hand_slots[{idx}].visible_width_px must be int > 0")
        else:
            if isinstance(vb, (list, tuple)) and len(vb) == 4 and is_int(vb[2]) and vw > CANVAS_W:
                errs.append(f"hand_slots[{idx}].visible_width_px too large")
            if is_human and isinstance(vb, (list, tuple)) and len(vb) == 4 and is_int(vb[2]) and vw != vb[2]:
                errs.append(f"hand_slots[{idx}].visible_width_px ({vw}) must equal visible_box width ({vb[2]})")
        if not valid_color_symbol_combo(s.get("color"), s.get("symbol")):
            errs.append(f"hand_slots[{idx}] invalid color/symbol combination: {s.get('color')!r}/{s.get('symbol')!r}")
        # clickable_box centre must lie inside visible_box (or at least overlap it)
        if (isinstance(vb, (list, tuple)) and len(vb) == 4 and isinstance(cb, (list, tuple)) and len(cb) == 4
                and all(is_int(v) for v in vb) and all(is_int(v) for v in cb) and vb[2] > 0 and vb[3] > 0 and cb[2] > 0 and cb[3] > 0):
            ccx, ccy = box_center(cb)
            if not (vb[0] <= ccx <= vb[0] + vb[2] and vb[1] <= ccy <= vb[1] + vb[3]):
                errs.append(f"hand_slots[{idx}] clickable_box centre outside visible_box")
        conf = s.get("confidence")
        if conf is not None and (not is_number(conf) or not (0.0 <= float(conf) <= 1.0)):
            errs.append(f"hand_slots[{idx}].confidence must be in [0, 1]")

    if is_human and is_int(hc) and isinstance(complete, bool):
        if complete and len(slots) != hc:
            errs.append(f"hand_cards_complete=true requires len(hand_slots)={hc} (got {len(slots)})")
        if not complete and len(slots) > hc:
            errs.append(f"len(hand_slots)={len(slots)} exceeds hand_count={hc}")

    # ---- optional action / misc fields ----------------------------------
    if rec.get("gt_action_kind") not in (None,) + ACTION_KINDS:
        errs.append(f"gt_action_kind must be one of {ACTION_KINDS} or null")
    if rec.get("gt_color") not in (None,) + STANDARD_COLORS:
        errs.append("gt_color must be null or R/Y/G/B")
    if rec.get("need_uno") not in (None, True, False):
        errs.append("need_uno must be null or bool")
    cd = rec.get("countdown_s")
    if cd is not None and not is_number(cd):
        errs.append("countdown_s must be null or number")
    if not isinstance(rec.get("notes", ""), str):
        errs.append("notes must be a string")
    sr = rec.get("special_rules", [])
    if not isinstance(sr, (list, str)):
        errs.append("special_rules must be a list or string")
    return errs


def record_round_and_split(rec: dict) -> tuple[str | None, str | None]:
    return rec.get("round_id"), rec.get("split") or None


def check_split_leakage(records: Iterable[dict], manifest: Iterable[dict] | None = None) -> list[str]:
    """Detect round/burst/split leakage and duplicate ids.  Returns list of errors."""
    errs: list[str] = []
    by_round: dict[str, set[str]] = {}
    by_burst_round: dict[str, set[str]] = {}
    by_burst_split: dict[str, set[str]] = {}
    seen_image: dict[str, int] = {}
    seen_capture: dict[str, int] = {}
    rows = list(records)
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            errs.append(f"record[{i}] is not an object")
            continue
        round_id = r.get("round_id")
        burst_id = r.get("burst_id")
        split = r.get("split") or None
        if split is not None and split not in SPLITS:
            errs.append(f"record[{i}] invalid split {split!r}")
        if round_id and split:
            by_round.setdefault(str(round_id), set()).add(split)
        if burst_id:
            if round_id:
                by_burst_round.setdefault(str(burst_id), set()).add(str(round_id))
            if split:
                by_burst_split.setdefault(str(burst_id), set()).add(split)
        iid = r.get("image_id")
        if iid:
            if iid in seen_image:
                errs.append(f"duplicate image_id {iid!r} (records {seen_image[iid]} and {i})")
            else:
                seen_image[iid] = i
        cid = r.get("capture_id")
        if cid:
            if cid in seen_capture:
                errs.append(f"duplicate capture_id {cid!r} (records {seen_capture[cid]} and {i})")
            else:
                seen_capture[cid] = i

    for round_id, splits in sorted(by_round.items()):
        if len(splits) > 1:
            errs.append(f"LEAK: round_id={round_id!r} spans multiple splits: {sorted(splits)}")
    for burst_id, rounds in sorted(by_burst_round.items()):
        if len(rounds) > 1:
            errs.append(f"LEAK: burst_id={burst_id!r} spans multiple round_ids: {sorted(rounds)}")
    for burst_id, splits in sorted(by_burst_split.items()):
        if len(splits) > 1:
            errs.append(f"LEAK: burst_id={burst_id!r} spans multiple splits: {sorted(splits)}")

    if manifest is not None:
        man = list(manifest)
        m_burst_round: dict[str, set[str]] = {}
        m_burst_frames: dict[str, set[str]] = {}
        for i, m in enumerate(man):
            if not isinstance(m, dict):
                errs.append(f"manifest[{i}] is not an object")
                continue
            bid = m.get("burst_id")
            rid = m.get("round_id")
            if bid:
                if rid:
                    m_burst_round.setdefault(str(bid), set()).add(str(rid))
                fid = m.get("capture_id") or m.get("frame_idx")
                m_burst_frames.setdefault(str(bid), set()).add(str(fid))
        for bid, rounds in sorted(m_burst_round.items()):
            if len(rounds) > 1:
                errs.append(f"LEAK(manifest): burst_id={bid!r} spans multiple round_ids: {sorted(rounds)}")
        # Annotated bursts must agree with the manifest's round assignment.
        for bid, rounds in sorted(by_burst_round.items()):
            if bid in m_burst_round and not (m_burst_round[bid] & rounds):
                errs.append(
                    f"MISMATCH: burst_id={bid!r} annotated under rounds {sorted(rounds)} "
                    f"but manifest has {sorted(m_burst_round[bid])}"
                )
        # Manifest frames from one burst must not be annotated under different rounds.
    return errs


def assign_round_splits(
    round_ids: Iterable[str],
    train_frac: float = 0.70,
    val_frac: float = 0.15,
    seed: str = "track_a_v1",
) -> dict[str, str]:
    """Deterministic round-level split assignment (all frames of a round stay together).

    Rounds are ordered by a stable hash of seed+round_id then partitioned so
    that every split receives at least one round when >= 3 rounds exist.
    """
    rounds = sorted({str(r) for r in round_ids if str(r).strip()})
    n = len(rounds)
    if n == 0:
        return {}
    if not (0 <= train_frac < 1 and 0 <= val_frac < 1 and train_frac + val_frac <= 1):
        raise ValueError("invalid split fractions")
    ordered = sorted(rounds, key=lambda r: hashlib.sha256(f"{seed}:{r}".encode()).hexdigest())
    if n == 1:
        return {ordered[0]: "train"}
    if n == 2:
        # Keep both rounds in train to avoid degenerate val/test with <1 round each;
        # or split train/val deterministically? Better: train + val so no leak but both sets have data.
        return {ordered[0]: "train", ordered[1]: "val"}
    n_val = max(1, int(math.floor(n * val_frac))) if val_frac > 0 else 0
    n_test = max(1, int(math.floor(n * (1.0 - train_frac - val_frac)))) if (1.0 - train_frac - val_frac) > 0 else 0
    # reserve at least one round for train
    while n_val + n_test > n - 1:
        if n_test > 0:
            n_test -= 1
        else:
            n_val -= 1
    n_train = n - n_val - n_test
    mapping: dict[str, str] = {}
    for i, r in enumerate(ordered):
        if i < n_train:
            mapping[r] = "train"
        elif i < n_train + n_val:
            mapping[r] = "val"
        else:
            mapping[r] = "test"
    return mapping


def apply_round_splits(records: list[dict], mapping: dict[str, str]) -> list[dict]:
    """Return copies of records with split set from round mapping; errors on missing round."""
    out = []
    missing = []
    for r in records:
        rid = r.get("round_id")
        if rid not in mapping:
            missing.append(rid)
            out.append(dict(r))
        else:
            nr = dict(r)
            nr["split"] = mapping[rid]
            out.append(nr)
    if missing:
        raise KeyError(f"round_ids missing from split mapping: {sorted(set(map(str, missing)))}")
    return out


def load_jsonl(path: str) -> list[dict]:
    from pathlib import Path
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def save_jsonl(path: str, records: list[dict]) -> None:
    from pathlib import Path
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(p)


def validate_dataset(records: list[dict], *, manifest: list[dict] | None = None) -> dict:
    """Full validation: per-record schema errors + split leakage summary."""
    record_errors = []
    for i, r in enumerate(records):
        errs = validate_record(r)
        if errs:
            record_errors.append({"index": i, "image_id": (r or {}).get("image_id") if isinstance(r, dict) else None, "errors": errs})
    leakage = check_split_leakage(records, manifest=manifest)
    return {
        "n_records": len(records),
        "record_errors": record_errors,
        "split_leakage_errors": leakage,
        "ok": not record_errors and not leakage,
    }


_ = re  # keep import for callers that expect helper regexes later
