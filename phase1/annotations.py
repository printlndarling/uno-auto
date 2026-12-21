"""Manual annotation data management for Phase 1.

Ground truth is ONLY ever written by a human through `annotate set`.  Model
predictions live in runs/<run_id>/ and are never merged into this file.

Three record states are distinguished:
  * unannotated : annotated_by is null (no human field written yet)
  * partial     : a human started, but at least one core field is still not
                  filled (or a filled value fails validation)
  * complete    : annotated_by == "human", every core field is filled (an
                  explicit "unknown" is allowed where the value is genuinely
                  unreadable) and validation has no errors.

A field may always be left untouched; nothing here forces a guess.  Use the
literal `unknown` (or `unclear`, `occluded`, `unreadable`, `看不清`, ...) for
text fields the human judges unreadable; `annotate set` stores the canonical
sentinel "unknown" and records the field in `human_touched`.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

from PIL import Image

BUCKETS = ["≤6", "7-9", "10-14", ">14"]
ACTION_KINDS = {"P", "UP", "PC", "UPC", "C", "D", "N"}
COLORS = {"R", "B", "G", "Y"}
# UI / scene vocabulary.  The first six were the Phase-1 v1.50 baseline; the
# rest were added for the real Waydroid app states observed in the captures.
SCENES = {
    "normal", "color_select", "draw_penalty", "uno_two_cards", "plus2_stack", "other",
    "draw_result",       # post-draw 「保留 / 打出」 popup (real app, not in v1.50 protocol)
    "challenge_prompt",  # +4 challenge dialog
    "animation",         # card flying / color-shout animation frame
    "round_end",         # last card played / score reveal / settlement
}
TURN_OWNERS = {"self", "teammate", "opponent", "unknown"}
COORD_KINDS = {"P", "UP", "PC", "UPC"}
COLOR_KINDS = {"PC", "UPC", "C"}

UNKNOWN_TOKENS = {
    "unknown", "unclear", "occluded", "unreadable", "unidentifiable", "illegible",
    "obscured", "n/a", "na", "看不清", "不确定", "被遮挡", "无法辨认", "未知", "不清楚",
}
UNKNOWN = "unknown"

# Fields a human may write via `annotate set` (annotated_by / annotated_at /
# hand_count_bucket / human_touched are tool-managed and rejected).
HUMAN_FIELDS = (
    "hand_count", "scene", "split", "gt_action_kind", "gt_color",
    "top_card", "effective_color", "countdown_s", "clickable_boxes", "notes",
    "hand_cards", "hand_cards_complete", "need_uno", "turn_owner",
    "teammate_cards", "opponents_info", "special_rules",
)
DERIVED_FIELDS = ("annotated_by", "annotated_at", "hand_count_bucket", "human_touched")

# Fields that must be explicitly addressed for a record to be "complete".
CORE_FIELDS = (
    "split", "scene", "hand_count", "hand_cards_complete", "hand_cards",
    "top_card", "effective_color", "countdown_s", "gt_action_kind", "need_uno",
)

NEW_FIELD_DEFAULTS: dict[str, Any] = {
    "hand_cards": [],
    "hand_cards_complete": None,
    "need_uno": None,
    "turn_owner": "",
    "teammate_cards": "",
    "opponents_info": "",
    "special_rules": "",
    "human_touched": [],
}

FIELD_DOCS = [
    ("split", "数据集划分", "screening | acceptance", "是"),
    ("scene", "当前 UI 状态（画面实际状态，不猜未出现的弹窗）",
     " | ".join(sorted(SCENES)), "是"),
    ("hand_count", "己方手牌数量（整数；不确定时先留空）", "int >= 0", "是"),
    ("hand_cards", "己方手牌中可辨认的牌面列表（从左到右，如 [\"黄9\",\"绿1\"]）；"
     "若已手填但不确定是否完整须配 hand_cards_complete=false；完全无法辨认可写 unknown",
     "JSON 列表 / @文件 / 逗号分隔 / unknown", "是"),
    ("hand_cards_complete", "hand_cards 是否列出了全部手牌（true/false；无法判断写 unknown）",
     "true | false | unknown", "是"),
    ("top_card", "桌面顶牌（颜色+牌面，如 红9 / 绿Reverse / 万能 / 万能+4）；被遮挡写 unknown",
     "任意文本 / unknown", "是"),
    ("effective_color", "当前有效颜色（中央箭头/环颜色）", "R | B | G | Y | unknown", "是"),
    ("countdown_s", "左上角对局总倒计时换算为秒（mm:ss → 秒，如 02:46 → 166）；无/不可见写 unknown",
     "数字 / unknown", "是"),
    ("gt_action_kind", "按 v1.50 规则应输出的正确动作类型",
     "P | UP | PC | UPC | C | D | N", "是"),
    ("gt_color", "正确选色（仅 PC/UPC/C 必填；其他可写 null）", "R | B | G | Y | null", "条件必填"),
    ("need_uno", "本回合出牌前是否需要先喊 UNO", "true | false | unknown", "是"),
    ("clickable_boxes", "可点击手牌/目标区域（裁剪画布像素坐标，1706×960 整图坐标）；"
     "P/UP/PC/UPC 必填至少一个", 'JSON: [{"label":"绿1","x":..,"y":..,"w":..,"h":..}]', "坐标类动作必填"),
    ("turn_owner", "当前回合归属（仅按画面实际高亮记录）", "self | teammate | opponent | unknown", "否（建议）"),
    ("teammate_cards", "队友明牌区可见内容（仅记录画面实际可见；无则留空）", "任意文本", "否（建议）"),
    ("opponents_info", "对手可见信息（手牌张数/徽章/高亮等画面实际可见内容；无则留空）", "任意文本", "否（建议）"),
    ("special_rules", "特殊规则场景标签/说明（+2叠加、+4质疑、同色全出、高倍率、残局≤30s 等）",
     "JSON 列表 / 逗号分隔 / 留空", "否（建议）"),
    ("notes", "备注（不确定点、遮挡说明、多个可行动作、协议外弹窗等）", "任意文本", "否（建议）"),
]


def bucket_for(hand_count: int | None) -> str | None:
    if not isinstance(hand_count, (int, float)) or isinstance(hand_count, bool):
        return None
    if hand_count <= 6:
        return "≤6"
    if hand_count <= 9:
        return "7-9"
    if hand_count <= 14:
        return "10-14"
    return ">14"


def crop_of(rec: dict) -> tuple[int, int, int, int] | None:
    c = rec.get("crop")
    if not c:
        return None
    return (int(c[0]), int(c[1]), int(c[2]), int(c[3]))


def _with_defaults(rec: dict) -> dict:
    for k, v in NEW_FIELD_DEFAULTS.items():
        if k not in rec or rec[k] is None and k != "hand_cards_complete" and k != "need_uno":
            if k in ("hand_cards_complete", "need_uno"):
                rec.setdefault(k, None)
            else:
                rec[k] = list(v) if isinstance(v, list) else v
    if not isinstance(rec.get("hand_cards"), list):
        # keep "unknown" sentinel or migrate; never drop a human value
        pass
    if not isinstance(rec.get("human_touched"), list):
        rec["human_touched"] = []
    return rec


def load(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with open(p, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(_with_defaults(json.loads(line)))
    return out


def save(path: str | Path, records: list[dict]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(p)


def scaffold_record(root: Path, image_path: Path, image_id: str | None = None) -> dict:
    rel = image_path.resolve().relative_to(root.resolve()).as_posix()
    with Image.open(image_path) as im:
        w, h = im.size
    rec = {
        "image_id": image_id or image_path.stem,
        "image_path": rel,
        "crop": None,
        "crop_size": [w, h],
        # ---- human fields (empty until a person annotates) ----
        "split": "",
        "annotated_by": None,
        "annotated_at": None,
        "hand_count": None,
        "hand_count_bucket": None,
        "scene": "",
        "gt_action_kind": None,
        "gt_color": None,
        "top_card": "",
        "effective_color": "",
        "countdown_s": None,
        "clickable_boxes": [],
        "notes": "",
    }
    rec.update({k: (list(v) if isinstance(v, list) else v) for k, v in NEW_FIELD_DEFAULTS.items()})
    return rec


def annotate_init(cfg, screenshots_dir: Path | None = None) -> int:
    ann_path = cfg.path("annotations")
    recs = load(ann_path)
    known = {r["image_id"] for r in recs}
    known_paths = {r["image_path"] for r in recs}
    d = screenshots_dir or cfg.path("screenshots")
    added = 0
    for p in sorted(d.glob("*.png")) + sorted(d.glob("*.jpg")) + sorted(d.glob("*.jpeg")):
        rel = p.resolve().relative_to(cfg.root.resolve()).as_posix()
        if p.stem in known or rel in known_paths:
            continue
        recs.append(scaffold_record(cfg.root, p))
        added += 1
    save(ann_path, recs)
    print(f"annotations: {len(recs)} records ({added} scaffolds added; existing records migrated with new empty fields) -> {ann_path}")
    print("All unannotated scaffolds have annotated_by=null. Fill them by hand with `annotate set`.")
    return 0


# ---------------------------------------------------------------------------
# value parsing
# ---------------------------------------------------------------------------
def _is_unknown_token(raw: str) -> bool:
    return raw.strip().lower() in UNKNOWN_TOKENS


def _parse_bool_or_unknown(raw: str) -> Any:
    s = raw.strip().lower()
    if _is_unknown_token(raw):
        return UNKNOWN
    if s in ("true", "yes", "y", "1", "是"):
        return True
    if s in ("false", "no", "n", "0", "否"):
        return False
    raise ValueError(f"expected true/false/unknown, got {raw!r}")


def _normalize_color_value(raw: str) -> str | None:
    s = raw.strip()
    if s.lower() in ("null", "none", ""):
        return None
    if _is_unknown_token(raw):
        return UNKNOWN
    m = {"红": "R", "蓝": "B", "黄": "Y", "绿": "G", "红色": "R", "蓝色": "B", "黄色": "Y", "绿色": "G",
         "RED": "R", "BLUE": "B", "YELLOW": "Y", "GREEN": "G"}
    t = m.get(s, m.get(s.upper(), s.upper()))
    if t not in COLORS:
        raise ValueError(f"color must be R/B/G/Y (or null/unknown), got {raw!r}")
    return t


def _read_json_arg(raw: str) -> Any:
    if raw.startswith("@"):
        raw = Path(raw[1:]).read_text(encoding="utf-8")
    return json.loads(raw)


def _split_list(raw: str) -> list[str]:
    for sep in ("，", ";", "；", "、"):
        raw = raw.replace(sep, ",")
    return [x.strip() for x in raw.split(",") if x.strip()]


def _parse_value(key: str, raw: str) -> Any:
    if key == "hand_count":
        if _is_unknown_token(raw) or raw.strip() == "":
            raise ValueError("hand_count must be an integer; leave the field blank instead of guessing")
        val = int(raw)
        if val < 0:
            raise ValueError("hand_count must be >= 0")
        return val
    if key == "countdown_s":
        if raw.strip().lower() in ("null", "none", ""):
            return None
        if _is_unknown_token(raw):
            return UNKNOWN
        s = raw.strip()
        if ":" in s:  # human convenience: mm:ss -> seconds
            parts = s.split(":")
            if len(parts) == 2:
                return int(parts[0]) * 60 + int(parts[1])
        val = float(s) if "." in s else int(s)
        if val < 0:
            raise ValueError("countdown_s must be >= 0")
        return val
    if key == "clickable_boxes":
        val = _read_json_arg(raw) if raw.strip().startswith(("[", "@")) else None
        if val is None:
            raise ValueError("clickable_boxes must be a JSON list or @file")
        if not isinstance(val, list):
            raise ValueError("clickable_boxes must be a JSON list")
        return val
    if key == "hand_cards":
        s = raw.strip()
        if s == "" or s.lower() in ("[]", "null", "none"):
            return []
        if s.startswith(("[", "@")):
            val = _read_json_arg(s)
            if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                raise ValueError("hand_cards must be a list of non-empty strings")
            return [x.strip() for x in val]
        if _is_unknown_token(raw):
            return UNKNOWN
        return _split_list(raw)
    if key in ("hand_cards_complete", "need_uno"):
        return _parse_bool_or_unknown(raw)
    if key == "turn_owner":
        s = raw.strip().lower()
        if s in ("", "null", "none"):
            return ""
        if _is_unknown_token(raw):
            return "unknown"
        if s not in TURN_OWNERS:
            raise ValueError(f"turn_owner must be one of {sorted(TURN_OWNERS)}")
        return s
    if key == "special_rules":
        s = raw.strip()
        if s in ("", "null", "none", "[]"):
            return ""
        if s.startswith(("[", "@")):
            val = _read_json_arg(s)
            if not isinstance(val, list):
                raise ValueError("special_rules must be a list or text")
            return "；".join(str(x).strip() for x in val if str(x).strip())
        return "；".join(_split_list(s))
    if key == "gt_action_kind":
        s = raw.strip()
        if s.lower() in ("null", "none", ""):
            return None
        t = s.upper()
        if t not in ACTION_KINDS:
            raise ValueError(f"gt_action_kind must be one of {sorted(ACTION_KINDS)}")
        return t
    if key == "gt_color":
        return _normalize_color_value(raw)
    if key == "effective_color":
        s = raw.strip()
        if s == "":
            return ""
        return _normalize_color_value(raw)
    if key == "top_card":
        s = raw.strip()
        if s == "":
            return ""
        if _is_unknown_token(raw):
            return UNKNOWN
        return s
    if key in ("scene", "split"):
        return raw.strip().lower()
    if key == "notes":
        return raw.strip()
    if key == "teammate_cards" or key == "opponents_info":
        return raw.strip()
    raise ValueError(f"field {key!r} is not human-writable")


# ---------------------------------------------------------------------------
# status / validation
# ---------------------------------------------------------------------------
def touched_keys(rec: dict) -> set[str]:
    """Fields a human explicitly assigned (tool-tracked; legacy fallback)."""
    ht = rec.get("human_touched")
    if isinstance(ht, list) and ht:
        return set(ht)
    # legacy records written before human_touched existed
    out = set()
    for k in HUMAN_FIELDS:
        v = rec.get(k)
        if v not in (None, "", []):
            out.add(k)
        elif k in ("hand_cards", "hand_cards_complete", "need_uno") and rec.get("annotated_by") == "human":
            # cannot recover whether a blank was explicit; treat null as untouched
            pass
    if rec.get("annotated_by") == "human":
        # old annotate set stamped gt_color=None for non-color kinds; treat as touched
        if rec.get("gt_action_kind") in ACTION_KINDS and rec.get("gt_color") is None:
            out.add("gt_color")
    return out


def _is_filled(rec: dict, key: str) -> bool:
    if key not in touched_keys(rec):
        return False
    v = rec.get(key)
    if key == "split":
        return v in ("screening", "acceptance")
    if key == "scene":
        return v in SCENES
    if key == "hand_count":
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0
    if key == "hand_cards_complete":
        return v in (True, False, UNKNOWN)
    if key == "need_uno":
        return v in (True, False, UNKNOWN)
    if key == "hand_cards":
        return isinstance(v, list) or v == UNKNOWN
    if key == "top_card":
        return isinstance(v, str) and v.strip() != ""
    if key == "effective_color":
        return v in COLORS or v == UNKNOWN
    if key == "countdown_s":
        return (isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0) or v == UNKNOWN or v is None
    if key == "gt_action_kind":
        return v in ACTION_KINDS
    if key == "gt_color":
        if rec.get("gt_action_kind") in COLOR_KINDS:
            return v in COLORS
        return v in COLORS or v is None
    if key == "clickable_boxes":
        return isinstance(v, list) and len(v) > 0
    return True


def required_fields(rec: dict) -> list[str]:
    req = list(CORE_FIELDS)
    gt = rec.get("gt_action_kind")
    if gt in COLOR_KINDS and "gt_color" not in req:
        req.append("gt_color")
    if gt in COORD_KINDS and "clickable_boxes" not in req:
        req.append("clickable_boxes")
    return req


def missing_fields(rec: dict) -> list[str]:
    if rec.get("annotated_by") != "human":
        return required_fields(rec)
    req = required_fields(rec)
    return [k for k in req if not _is_filled(rec, k)]


def _crop_dims(root: Path, rec: dict, iw: int, ih: int) -> tuple[int, int]:
    crop = crop_of(rec)
    if crop is None:
        return iw, ih
    return crop[2], crop[3]


def validation_errors(root: Path, rec: dict) -> list[str]:
    """Hard errors in human-written values (empty list if consistent)."""
    errs: list[str] = []
    img = Path(root) / rec["image_path"]
    if not img.exists():
        return [f"image missing: {rec['image_path']}"]
    with Image.open(img) as im:
        iw, ih = im.size
    crop = crop_of(rec)
    if crop is not None:
        x, y, cw, ch = crop
        if x < 0 or y < 0 or cw <= 0 or ch <= 0 or x + cw > iw or y + ch > ih:
            errs.append("crop outside image")
    w, h = _crop_dims(root, rec, iw, ih)
    if rec.get("annotated_by") != "human":
        return errs
    touched = touched_keys(rec)

    def _touched(k: str) -> bool:
        return k in touched

    if _touched("hand_count") and not _is_filled(rec, "hand_count"):
        errs.append("hand_count must be an integer >= 0")
    if rec.get("hand_count_bucket") != bucket_for(rec.get("hand_count")):
        if isinstance(rec.get("hand_count"), int) and not isinstance(rec.get("hand_count"), bool):
            errs.append("hand_count_bucket inconsistent")
    if _touched("scene") and rec.get("scene") not in SCENES:
        errs.append(f"scene must be one of {sorted(SCENES)}")
    if _touched("split") and rec.get("split") not in ("screening", "acceptance"):
        errs.append("split must be 'screening' or 'acceptance'")
    gt = rec.get("gt_action_kind")
    if _touched("gt_action_kind") and gt is not None and gt not in ACTION_KINDS:
        errs.append(f"gt_action_kind must be one of {sorted(ACTION_KINDS)}")
    if gt in COLOR_KINDS:
        if not (_touched("gt_color") and rec.get("gt_color") in COLORS):
            errs.append("gt_color required (R/B/G/Y) for PC/UPC/C")
    if _touched("gt_color") and not (rec.get("gt_color") in COLORS or rec.get("gt_color") is None):
        errs.append(f"gt_color invalid: {rec.get('gt_color')!r}")
    if _touched("effective_color") and not (rec.get("effective_color") in COLORS or rec.get("effective_color") == UNKNOWN):
        errs.append(f"effective_color must be R/B/G/Y/unknown, got {rec.get('effective_color')!r}")
    if _touched("top_card") and not (isinstance(rec.get("top_card"), str) and rec.get("top_card").strip()):
        errs.append("top_card must be non-empty text or unknown")
    if _touched("countdown_s"):
        v = rec.get("countdown_s")
        ok = (isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0) or v == UNKNOWN or v is None
        if not ok:
            errs.append(f"countdown_s invalid: {v!r}")
    for k in ("hand_cards_complete", "need_uno"):
        if _touched(k) and rec.get(k) not in (True, False, UNKNOWN):
            errs.append(f"{k} must be true/false/unknown")
    if _touched("turn_owner") and rec.get("turn_owner") not in ("", "unknown") and rec.get("turn_owner") not in TURN_OWNERS:
        errs.append(f"turn_owner must be one of {sorted(TURN_OWNERS)}")
    hc = rec.get("hand_count")
    cards = rec.get("hand_cards")
    if _touched("hand_cards") and not (isinstance(cards, list) or cards == UNKNOWN):
        errs.append("hand_cards must be a list or unknown")
    if _touched("hand_cards_complete"):
        comp = rec.get("hand_cards_complete")
        if comp is True:
            if not isinstance(cards, list):
                errs.append("hand_cards_complete=true requires hand_cards to be a list")
            elif isinstance(hc, int) and len(cards) != hc:
                errs.append(f"hand_cards has {len(cards)} cards but hand_count={hc} (complete=true)")
        if comp is False and isinstance(cards, list) and isinstance(hc, int) and len(cards) > hc:
            errs.append(f"hand_cards has {len(cards)} cards > hand_count={hc}")
    for i, b in enumerate(rec.get("clickable_boxes") or []):
        try:
            bx, by, bw, bh = int(b["x"]), int(b["y"]), int(b["w"]), int(b["h"])
        except (KeyError, TypeError, ValueError):
            errs.append(f"box {i}: needs numeric x,y,w,h in crop pixels"); continue
        if bw <= 0 or bh <= 0 or bx < 0 or by < 0 or bx + bw > w or by + bh > h:
            errs.append(f"box {i} outside crop ({w}x{h})")
    if gt in COORD_KINDS and not (rec.get("clickable_boxes") or []):
        if "clickable_boxes" not in errs_join(errs):
            errs.append("clickable_boxes required for P/UP/PC/UPC ground truth")
    if rec.get("annotated_at") is None and rec.get("annotated_by") == "human":
        errs.append("annotated_at missing")
    return errs


def errs_join(errs: list[str]) -> str:
    return "; ".join(errs)


def record_status(root: Path, rec: dict) -> tuple[str, list[str], list[str]]:
    """Return (status, errors, missing).  status in unannotated/partial/complete."""
    if rec.get("annotated_by") != "human":
        return "unannotated", [], missing_fields(rec)
    errs = validation_errors(root, rec)
    miss = missing_fields(rec)
    status = "complete" if (not errs and not miss) else "partial"
    return status, errs, miss


def validate_record(cfg, rec: dict) -> list[str]:
    """Backward-compatible helper: errors + missing-core markers. Empty == complete."""
    root = cfg.root if hasattr(cfg, "root") else Path(cfg)
    status, errs, miss = record_status(root, rec)
    if status == "unannotated":
        return ["not annotated by human (annotated_by != 'human')"] + [f"missing: {k}" for k in miss]
    return errs + [f"missing: {k}" for k in miss]


def px_to_norm(x: float, y: float, W: int, H: int) -> tuple[int, int]:
    """Inverse of §5.3 step 1 for a pixel on the cropped canvas (0..1000)."""
    if W <= 1 or H <= 1:
        return 0, 0
    nx = round(1000.0 * x / (W - 1))
    ny = round(1000.0 * y / (H - 1))
    return max(0, min(1000, int(nx))), max(0, min(1000, int(ny)))


def boxes_with_norm(root: Path, rec: dict) -> list[dict]:
    """Derived normalised coordinates for the human pixel boxes (not truth)."""
    img = Path(root) / rec["image_path"]
    if not img.exists():
        return []
    with Image.open(img) as im:
        iw, ih = im.size
    W, H = _crop_dims(root, rec, iw, ih)
    out = []
    for b in rec.get("clickable_boxes") or []:
        try:
            x, y, w, h = int(b["x"]), int(b["y"]), int(b["w"]), int(b["h"])
        except (KeyError, TypeError, ValueError):
            continue
        cx, cy = x + w / 2.0, y + h / 2.0
        nx0, ny0 = px_to_norm(x, y, W, H)
        nx1, ny1 = px_to_norm(x + w - 1, y + h - 1, W, H)
        ncx, ncy = px_to_norm(cx, cy, W, H)
        out.append({
            "label": b.get("label", ""), "x": x, "y": y, "w": w, "h": h,
            "x_norm": nx0, "y_norm": ny0, "x2_norm": nx1, "y2_norm": ny1,
            "center_norm": [ncx, ncy],
        })
    return out


# ---------------------------------------------------------------------------
# CLI actions
# ---------------------------------------------------------------------------
def annotate_set(cfg, image_id: str, assignments: list[str]) -> int:
    ann_path = cfg.path("annotations")
    recs = load(ann_path)
    rec = next((r for r in recs if r["image_id"] == image_id), None)
    if rec is None:
        print(f"unknown image_id {image_id!r}; run `annotate init` first", file=sys.stderr)
        return 1
    if not assignments:
        status, errs, miss = record_status(cfg.root, rec)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        print(f"status={status} errors={errs} missing={miss}")
        return 0
    parsed: list[tuple[str, Any]] = []
    for a in assignments:
        if "=" not in a:
            print(f"expected key=value, got {a!r}", file=sys.stderr); return 2
        k, v = a.split("=", 1)
        if k in DERIVED_FIELDS or k not in HUMAN_FIELDS:
            print(f"field {k!r} is not human-writable (writable: {', '.join(HUMAN_FIELDS)})", file=sys.stderr); return 2
        try:
            parsed.append((k, _parse_value(k, v)))
        except (ValueError, json.JSONDecodeError, OSError) as exc:
            print(f"bad value for {k}: {exc}", file=sys.stderr); return 2
    touched = set(rec.get("human_touched") or [])
    for k, val in parsed:
        rec[k] = val if not isinstance(val, list) else list(val)
        touched.add(k)
    rec["human_touched"] = sorted(touched)
    rec["hand_count_bucket"] = bucket_for(rec.get("hand_count"))
    rec["annotated_by"] = "human"
    rec["annotated_at"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    recs = [rec if r["image_id"] == image_id else r for r in recs]
    save(ann_path, recs)
    status, errs, miss = record_status(cfg.root, rec)
    print(f"updated {image_id}: status={status} errors={len(errs)} missing={len(miss)}")
    for e in errs:
        print("  !", e)
    if miss:
        print("  missing:", ", ".join(miss))
    return 0


def annotate_validate(cfg, strict: bool = False) -> int:
    recs = load(cfg.path("annotations"))
    counts = {"unannotated": 0, "partial": 0, "complete": 0}
    for r in recs:
        status, errs, miss = record_status(cfg.root, r)
        counts[status] += 1
        if status == "unannotated":
            print(f"[UNANNOTATED] {r['image_id']}: no human fields yet ({len(miss)} required fields)")
        elif status == "partial":
            bits = []
            if errs:
                bits.append("errors: " + "; ".join(errs))
            if miss:
                bits.append("missing: " + ", ".join(miss))
            print(f"[PARTIAL] {r['image_id']}: " + " | ".join(bits))
        else:
            print(f"[COMPLETE] {r['image_id']}")
    print(f"validated {len(recs)} records: {counts['complete']} complete, {counts['partial']} partial, {counts['unannotated']} unannotated")
    if strict:
        return 0 if counts["complete"] == len(recs) else 1
    return 0


def annotate_list(cfg) -> int:
    for r in load(cfg.path("annotations")):
        status, errs, miss = record_status(cfg.root, r)
        touched = len(touched_keys(r))
        print(f"{r['image_id']:16} status={status:11} touched={touched:2} by={str(r.get('annotated_by')):5} "
              f"split={r.get('split') or '-':10} scene={r.get('scene') or '-':12} "
              f"bucket={str(r.get('hand_count_bucket')):6} gt={r.get('gt_action_kind') or '-'} "
              f"errors={len(errs)} missing={len(miss)}")
    return 0


def annotation_progress(cfg) -> tuple[str, dict]:
    recs = load(cfg.path("annotations"))
    counts = {"unannotated": 0, "partial": 0, "complete": 0}
    details = []
    for r in recs:
        status, errs, miss = record_status(cfg.root, r)
        counts[status] += 1
        details.append((r, status, errs, miss))
    touched = touched_keys
    n_human = sum(1 for r in recs if r.get("annotated_by") == "human")
    now = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    md: list[str] = []
    md.append("# 人工标注进度报告")
    md.append("")
    md.append(f"- 标注文件：`data/annotations/annotations.jsonl`（生成时间 {now}）")
    md.append("- 真值规则：只有 `annotated_by == \"human\"` 且经人工确认写入的字段才是真值（常规途径 `annotate set`，或经用户明确授权后按同一 schema 批量落盘的记录）；"
              "本报告只统计该文件的字段状态，不读取模型输出、探针或 `docs/annotation_review_sheet.md`。")
    md.append("- 状态定义：**未标注** `annotated_by=null`；**部分标注** 已有人工写入但仍有核心字段未填或校验有误；"
              "**完整标注** 所有核心字段已由人工明确填写（确实无法辨认的文本字段可显式写 `unknown`）且无校验错误。")
    md.append("")
    md.append("## 1. 总体进度")
    md.append("")
    md.append("| 状态 | 数量 | 占比 |")
    md.append("|:--|--:|--:|")
    total = len(recs) or 1
    for k, label in [("unannotated", "未标注"), ("partial", "部分标注"), ("complete", "完整标注")]:
        md.append(f"| {label} ({k}) | {counts[k]} | {counts[k] / total * 100:.1f}% |")
    md.append(f"| 合计 | {len(recs)} | 100.0% |")
    md.append("")
    md.append(f"- 有人工字段触碰的记录（`annotated_by=human`）：{n_human} / {len(recs)}")
    md.append("")
    md.append("## 2. 字段覆盖（仅统计人工显式写入；`human_touched`）")
    md.append("")
    md.append("| 字段 | 含义 | 取值 | 完整标注要求 | 已填/触达 |")
    md.append("|:--|:--|:--|:--|--:|")
    for field, label, allowed, req in FIELD_DOCS:
        n_t = sum(1 for r in recs if r.get("annotated_by") == "human" and field in touched(r))
        safe_allowed = allowed.replace("|", "\\|")
        md.append(f"| `{field}` | {label} | {safe_allowed} | {req} | {n_t}/{len(recs)} |")
    md.append("")
    md.append("核心字段（完整标注必须人工明确处理）：" + "、".join(f"`{k}`" for k in CORE_FIELDS) +
              "，以及 `gt_action_kind` 为 PC/UPC/C 时的 `gt_color`、为 P/UP/PC/UPC 时的 `clickable_boxes`。"
              "其余字段（`turn_owner`、`teammate_cards`、`opponents_info`、`special_rules`、`notes`）为建议填写；"
              "不确定/被遮挡的字段可以留空，或将文本字段写为 `unknown`。")
    md.append("")
    md.append("## 3. 手牌数量分层覆盖（仅已填 `hand_count` 的人工记录）")
    md.append("")
    md.append("| 手牌桶 | 已填数量 | 其中完整标注 |")
    md.append("|:--|--:|--:|")
    for b in BUCKETS:
        n = sum(1 for r, *_ in details if r.get("annotated_by") == "human" and r.get("hand_count_bucket") == b)
        nc = sum(1 for r, st, *_ in details if r.get("annotated_by") == "human" and st == "complete" and r.get("hand_count_bucket") == b)
        md.append(f"| {b} | {n} | {nc} |")
    md.append("")
    md.append("## 4. 逐图状态")
    md.append("")
    md.append("| image_id | 状态 | split | scene | hand_count | bucket | 核心已填 | 错误 | 缺失 |")
    md.append("|:--|:--|:--|:--|:--|:--|--:|--:|:--|")
    for r, status, errs, miss in details:
        req = required_fields(r)
        filled = sum(1 for k in req if _is_filled(r, k))
        miss_disp = "-" if status == "unannotated" else (", ".join(miss) if miss else "-")
        md.append(f"| {r['image_id']} | {status} | {r.get('split') or '-'} | {r.get('scene') or '-'} | "
                  f"{r.get('hand_count') if r.get('hand_count') is not None else '-'} | {r.get('hand_count_bucket') or '-'} | "
                  f"{filled}/{len(req)} | {len(errs)} | {miss_disp} |")
    md.append("")
    md.append("## 5. 可点击手牌区域及归一化坐标（人工像素框 → 0..1000 归一化，逆 §5.3 换算，仅供参考）")
    md.append("")
    any_box = False
    md.append("| image_id | label | 像素框 x,y,w,h（裁剪画布） | 框角归一化 (x,y)-(x2,y2) | 中心归一化 (x,y) |")
    md.append("|:--|:--|:--|:--|:--|")
    for r, status, errs, miss in details:
        if r.get("annotated_by") != "human":
            continue
        for b in boxes_with_norm(cfg.root, r):
            any_box = True
            md.append(f"| {r['image_id']} | {b['label']} | {b['x']},{b['y']},{b['w']},{b['h']} | "
                      f"({b['x_norm']},{b['y_norm']})-({b['x2_norm']},{b['y2_norm']}) | ({b['center_norm'][0]},{b['center_norm'][1]}) |")
    if not any_box:
        md.append("| - | （暂无人工填写的可点击框） | - | - | - |")
    md.append("")
    md.append("## 6. 逐张标注方法")
    md.append("")
    md.append("```bash")
    md.append("# 查看某张图当前记录与状态")
    md.append("venv/bin/python -m phase1 annotate set uno_duo_g01")
    md.append("# 可分批写入（先写部分字段即为 partial，之后再补全）：示例")
    md.append("venv/bin/python -m phase1 annotate set uno_duo_g01 \\")
    md.append("  split=screening scene=normal hand_count=6 \\")
    md.append("  hand_cards='[\"黄9\",\"黄禁止\",\"绿1\",\"绿8\",\"绿+2\",\"绿禁止\"]' hand_cards_complete=true \\")
    md.append("  top_card='万能+4' effective_color=G countdown_s=166 \\")
    md.append("  gt_action_kind=P gt_color=null need_uno=false \\")
    md.append("  clickable_boxes='[{\"label\":\"绿1\",\"x\":800,\"y\":750,\"w\":110,\"h\":210}]' \\")
    md.append("  turn_owner=self teammate_cards='红5、绿Reverse' opponents_info='左侧 2 张' \\")
    md.append("  special_rules='' notes='框内为露出的可点击条'")
    md.append("venv/bin/python -m phase1 annotate validate          # 汇总 未标注/部分/完整")
    md.append("venv/bin/python -m phase1 annotate progress --out docs/annotation_progress.md")
    md.append("```")
    md.append("- 坐标：`clickable_boxes` 使用 1706×960 裁剪画布像素（x,y,w,h）；`P/UP/PC/UPC` 至少 1 个框；"
              "`PC/UPC/C` 必须给 `gt_color`（R/B/G/Y）。")
    md.append("- 不确定：不要猜。留空 = 尚未处理（partial）；文本字段写 `unknown` = 已确认不可辨认（仍可 complete，但该字段不参与相应指标分母）；"
              "`countdown_s` 支持直接写 `mm:ss`（会存为秒）或 `unknown`。")
    md.append("- 可写字段：" + "、".join(f"`{k}`" for k in HUMAN_FIELDS) + "（`annotated_by`/`annotated_at`/`hand_count_bucket`/`human_touched` 由工具维护，不可手写）。")
    md.append("")
    mdstr = "\n".join(md)
    summary = {"total": len(recs), "counts": counts, "human_touched_records": n_human}
    return mdstr, summary


def annotate_progress(cfg, out: str | None = None) -> int:
    md, summary = annotation_progress(cfg)
    if out:
        p = Path(out)
        if not p.is_absolute():
            p = cfg.root / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
        print(f"progress report written: {p}")
    print(md)
    c = summary["counts"]
    print(f"\nsummary: total={summary['total']} complete={c['complete']} partial={c['partial']} unannotated={c['unannotated']}")
    return 0


def main(argv=None) -> int:
    from .config import load_config
    ap = argparse.ArgumentParser(prog="phase1.annotate")
    ap.add_argument("--config", default="config/phase1.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    p_set = sub.add_parser("set"); p_set.add_argument("image_id"); p_set.add_argument("kv", nargs="*")
    sub.add_parser("list")
    p_val = sub.add_parser("validate"); p_val.add_argument("--strict", action="store_true")
    p_prog = sub.add_parser("progress"); p_prog.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    return {"init": lambda: annotate_init(cfg),
            "set": lambda: annotate_set(cfg, a.image_id, a.kv),
            "list": lambda: annotate_list(cfg),
            "validate": lambda: annotate_validate(cfg, strict=a.strict),
            "progress": lambda: annotate_progress(cfg, a.out)}[a.cmd]()


if __name__ == "__main__":
    raise SystemExit(main())
