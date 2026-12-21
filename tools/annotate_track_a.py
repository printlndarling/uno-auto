#!/usr/bin/env python3
"""Track A zero-heavy-dependency local Web annotation/review tool.

Usage:
  python3 tools/annotate_track_a.py \
      --annotations path/to/annotations.jsonl \
      --captures path/to/captures_root \
      [--draft draft_model.jsonl] [--port 8765]

``--annotations`` is required (or set ``TRACK_A_ANNOTATIONS``); no default GT path is assumed.

Then open http://127.0.0.1:8765 in a browser.

Guarantees:
  * Python stdlib `http.server` + single-file native HTML5 Canvas (no CDN, no pip).
  * Serves captured frames read-only from the captures directory.
  * Loads optional draft_model pre-annotations (vision_gate or a DeepSeek draft
    JSONL file) into the UI only; drafts are NEVER auto-merged into GT.
  * Only an explicit POST /api/save with `confirm: true` (human clicks
    "确认保存") writes a record, and the server always stamps
    `annotated_by: "human"`, `human_confirmed: true`, `annotated_at`.
  * Every save is schema-validated and checked for round/burst split leakage
    against all other records + the capture manifest; atomic JSONL write.
"""
from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import mimetypes
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402

DEFAULT_ANNOTATIONS: Path | None = None
DEFAULT_CAPTURES = ROOT / "data" / "captures_track_a_v1"


# ---------------------------------------------------------------------------
# Core helpers (unit-testable without HTTP server)
# ---------------------------------------------------------------------------
def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_manifest(captures_dir: str | Path) -> list[dict]:
    return S.load_jsonl(str(Path(captures_dir) / "manifest.jsonl"))


def manifest_index(manifest: list[dict]) -> dict[str, dict]:
    out = {}
    for m in manifest:
        if isinstance(m, dict) and m.get("capture_id"):
            out[str(m["capture_id"])] = m
    return out


def resolve_image_path(captures_dir: str | Path, rel_or_abs: str | Path) -> Path:
    """Resolve a manifest frame path safely inside captures_dir."""
    cap_root = Path(captures_dir).resolve()
    p = Path(rel_or_abs)
    if not p.is_absolute():
        p = cap_root / p
    rp = p.resolve()
    if rp != cap_root and cap_root not in rp.parents:
        raise ValueError(f"image path {rel_or_abs!r} escapes captures dir {cap_root}")
    return rp


def build_skeleton(mrec: dict) -> dict:
    """Editable blank record derived from a manifest row (annotated_by stays None)."""
    game_mode = mrec.get("game_mode") if mrec.get("game_mode") in S.GAME_MODES else "duo"
    event_tag = mrec.get("event_tag") if mrec.get("event_tag") in S.EVENT_TAGS else "other"
    frame_idx = mrec.get("frame_idx") if S.is_int(mrec.get("frame_idx")) else 0
    return {
        "schema_version": S.SCHEMA_VERSION,
        "image_id": mrec.get("capture_id"),
        "image_path": mrec.get("path", ""),
        "capture_id": mrec.get("capture_id"),
        "round_id": mrec.get("round_id"),
        "burst_id": mrec.get("burst_id"),
        "frame_idx": frame_idx,
        "game_mode": game_mode,
        "event_tag": event_tag,
        "sha256": mrec.get("sha256"),
        "split": "",
        "annotated_by": None,
        "human_confirmed": False,
        "annotated_at": None,
        "effective_color": "UNKNOWN",
        "top_card": {"color": "UNKNOWN", "symbol": "UNKNOWN", "top_card_box": None, "rotation_deg": None},
        "hand_count": 0,
        "hand_cards_complete": False,
        "hand_slots": [],
        "ui_state": {
            "scene": "normal", "draw_result": False, "challenge_prompt": False,
            "multi_reveal": False, "round_end": False,
            "turn_owner": "unknown", "color_select_target": None,
        },
        "gt_action_kind": "UNKNOWN",
        "gt_color": None,
        "need_uno": None,
        "countdown_s": None,
        "notes": "",
        "special_rules": [],
    }


def _valid_geometry_box(box: Any) -> bool:
    return isinstance(box, (list, tuple)) and len(box) == 4 and all(S.is_int(v) for v in box) and not S.validate_box(list(box))


def _normalize_ui_state(raw: dict) -> dict:
    ui_in = raw.get("ui_state") if isinstance(raw.get("ui_state"), dict) else {}
    scene = ui_in.get("scene") or raw.get("scene") or "normal"
    if scene not in S.UI_SCENES:
        scene = "other"
    turn_owner = ui_in.get("turn_owner")
    if turn_owner not in S.TURN_OWNERS:
        turn_owner = "unknown"
    cst = ui_in.get("color_select_target")
    if cst not in S.STANDARD_COLORS:
        cst = None
    return {
        "scene": scene,
        "draw_result": scene == "draw_result",
        "challenge_prompt": scene == "challenge_prompt",
        "multi_reveal": scene == "multi_reveal",
        "round_end": scene == "round_end",
        "turn_owner": turn_owner,
        "color_select_target": cst,
    }


def normalize_draft(raw: Any, mrec: dict | None = None) -> dict:
    """Normalise a vision_gate / DeepSeek-style draft into the UI draft shape."""
    if not isinstance(raw, dict):
        raw = {}
    mrec = mrec or {}
    image_id = raw.get("image_id") or raw.get("capture_id") or mrec.get("capture_id")
    source = raw.get("draft_source")
    if source not in S.DRAFT_SOURCES:
        source = "other"
    draft: dict[str, Any] = {
        "image_id": image_id,
        "annotated_by": "draft_model",
        "draft_source": source,
        "split": raw.get("split") if raw.get("split") in S.SPLITS else "",
    }
    ui = _normalize_ui_state(raw)
    draft["ui_state"] = ui

    eff = raw.get("effective_color")
    if eff not in S.EFFECTIVE_COLOR_VALUES:
        eff = ui.get("effective_color", "UNKNOWN") if isinstance(ui.get("effective_color"), str) else "UNKNOWN"
    draft["effective_color"] = eff if eff in S.EFFECTIVE_COLOR_VALUES else "UNKNOWN"

    # ---- top card ----
    t_in = raw.get("top_card")
    color, symbol = "UNKNOWN", "UNKNOWN"
    tbox = None
    rot = None
    if isinstance(t_in, str):
        color, symbol = S.parse_card_label(t_in)
    elif isinstance(t_in, dict):
        c, s = t_in.get("color"), t_in.get("symbol")
        if c in S.COLOR_VALUES and s in S.SYMBOL_VALUES and S.valid_color_symbol_combo(c, s):
            color, symbol = c, s
        else:
            label = t_in.get("label") or t_in.get("card") or t_in.get("text")
            if label is not None:
                color, symbol = S.parse_card_label(label)
        b = t_in.get("top_card_box", t_in.get("box"))
        if _valid_geometry_box(b):
            tbox = [int(v) for v in b]
        r = t_in.get("rotation_deg")
        if S.is_number(r) and 0 <= float(r) < 360:
            rot = float(r)
    elif raw.get("top_card_color") or raw.get("top_card_symbol"):
        c, s = raw.get("top_card_color"), raw.get("top_card_symbol")
        if c in S.COLOR_VALUES and s in S.SYMBOL_VALUES and S.valid_color_symbol_combo(c, s):
            color, symbol = c, s
    draft["top_card"] = {"color": color, "symbol": symbol, "top_card_box": tbox, "rotation_deg": rot}

    # ---- hand slots ----
    hand_in = raw.get("hand_slots")
    if hand_in is None:
        hand_in = raw.get("hand_cards")
    if hand_in is None:
        hand_in = raw.get("hand")
    slots: list[dict] = []
    if isinstance(hand_in, list):
        for item in hand_in:
            c, s = "UNKNOWN", "UNKNOWN"
            vb = cb = None
            vw = None
            conf = None
            if isinstance(item, str):
                c, s = S.parse_card_label(item)
            elif isinstance(item, dict):
                ci, si = item.get("color"), item.get("symbol")
                if ci in S.COLOR_VALUES and si in S.SYMBOL_VALUES and S.valid_color_symbol_combo(ci, si):
                    c, s = ci, si
                else:
                    label = item.get("label") or item.get("card") or item.get("text")
                    if label is not None:
                        c, s = S.parse_card_label(label)
                b = item.get("visible_box")
                if _valid_geometry_box(b):
                    vb = [int(v) for v in b]
                b = item.get("clickable_box", item.get("box"))
                if _valid_geometry_box(b):
                    cb = [int(v) for v in b]
                if S.is_int(item.get("visible_width_px")) and item["visible_width_px"] > 0:
                    vw = int(item["visible_width_px"])
                if S.is_number(item.get("confidence")) and 0 <= float(item["confidence"]) <= 1:
                    conf = float(item["confidence"])
            elif item is None:
                pass
            if vb is not None and vw is None:
                vw = vb[2]
            if vb is None and cb is not None:
                vb = list(cb)
                vw = vw if vw is not None else cb[2]
            if vw is None:
                vw = 0
            entry = {
                "slot": len(slots), "visible_box": vb, "clickable_box": cb,
                "visible_width_px": vw, "color": c, "symbol": s,
            }
            if conf is not None:
                entry["confidence"] = conf
            slots.append(entry)
    draft["hand_slots"] = slots
    hc = raw.get("hand_count")
    if S.is_int(hc) and hc >= 0:
        draft["hand_count"] = hc
    elif slots:
        draft["hand_count"] = len(slots)
    else:
        draft["hand_count"] = None
    complete = raw.get("hand_cards_complete")
    if complete is True and slots and all(x["visible_box"] and x["clickable_box"] for x in slots) and draft["hand_count"] == len(slots):
        draft["hand_cards_complete"] = True
    else:
        draft["hand_cards_complete"] = False
    meta = raw.get("draft_meta")
    draft["draft_meta"] = meta if isinstance(meta, dict) else {}
    notes = raw.get("draft_notes") or raw.get("notes")
    draft["draft_notes"] = notes if isinstance(notes, str) else ""
    return draft


def make_vision_gate_draft(captures_dir: str | Path, mrec: dict) -> dict:
    """Run frozen vision_gate (read-only) to build a draft_model pre-annotation."""
    image_id = mrec.get("capture_id")
    draft: dict[str, Any] = {
        "image_id": image_id,
        "annotated_by": "draft_model",
        "draft_source": "vision_gate",
        "ui_state": _normalize_ui_state({}),
        "effective_color": "UNKNOWN",
        "top_card": {"color": "UNKNOWN", "symbol": "UNKNOWN", "top_card_box": None, "rotation_deg": None},
        "hand_count": None,
        "hand_cards_complete": False,
        "hand_slots": [],
        "draft_meta": {},
        "draft_notes": "",
    }
    try:
        from vision_gate import gate as vg_gate  # lazy import
        img_path = resolve_image_path(captures_dir, mrec.get("path", ""))
        res = vg_gate.analyze_path(img_path)
    except Exception as exc:  # pragma: no cover - defensive
        draft["draft_meta"] = {"error": f"{type(exc).__name__}: {exc}"}
        return draft
    scene = res.get("scene") if res.get("scene") in S.UI_SCENES else "other"
    eff = res.get("effective_color") if res.get("effective_color") in S.EFFECTIVE_COLOR_VALUES else "UNKNOWN"
    draft["ui_state"] = _normalize_ui_state({"scene": scene})
    draft["effective_color"] = eff
    draft["draft_meta"] = {
        "scene": res.get("scene"),
        "gate_operable": res.get("gate_operable"),
        "flags": res.get("flags", {}),
        "effective_color_scores": res.get("effective_color_scores"),
        "effective_color_margin_ratio": res.get("effective_color_margin_ratio"),
        "compute_ms": res.get("compute_ms"),
        "total_ms": res.get("total_ms"),
        "note": "vision_gate draft only predicts scene/colour gate; top card / hand must be filled by human",
    }
    return draft


def apply_draft_to_record(rec: dict, draft: dict) -> dict:
    """Fill an editable copy of rec with draft_model suggestions (never marks human)."""
    out = copy.deepcopy(rec)
    out["annotated_by"] = None
    out["human_confirmed"] = False
    out["annotated_at"] = None
    if not isinstance(draft, dict):
        return out
    if draft.get("split") in S.SPLITS:
        out["split"] = draft["split"]
    if isinstance(draft.get("ui_state"), dict):
        out["ui_state"] = copy.deepcopy(draft["ui_state"])
    if draft.get("effective_color") in S.EFFECTIVE_COLOR_VALUES:
        out["effective_color"] = draft["effective_color"]
    tc = draft.get("top_card")
    if isinstance(tc, dict):
        c, s = tc.get("color"), tc.get("symbol")
        if c in S.COLOR_VALUES and s in S.SYMBOL_VALUES and S.valid_color_symbol_combo(c, s):
            out["top_card"]["color"] = c
            out["top_card"]["symbol"] = s
        if _valid_geometry_box(tc.get("top_card_box")):
            out["top_card"]["top_card_box"] = [int(v) for v in tc["top_card_box"]]
        if S.is_number(tc.get("rotation_deg")) and 0 <= float(tc["rotation_deg"]) < 360:
            out["top_card"]["rotation_deg"] = float(tc["rotation_deg"])
    slots_in = draft.get("hand_slots") if isinstance(draft.get("hand_slots"), list) else []
    slots = []
    for i, s in enumerate(slots_in):
        if not isinstance(s, dict):
            continue
        vb = s.get("visible_box") if _valid_geometry_box(s.get("visible_box")) else None
        cb = s.get("clickable_box") if _valid_geometry_box(s.get("clickable_box")) else None
        if vb is not None:
            vb = [int(v) for v in vb]
            vw = vb[2]
        else:
            vw = 0
        if vb is None and cb is not None:
            vb = [int(v) for v in cb]
            vw = vb[2]
        c, sym = s.get("color"), s.get("symbol")
        if not (c in S.COLOR_VALUES and sym in S.SYMBOL_VALUES and S.valid_color_symbol_combo(c, sym)):
            c, sym = "UNKNOWN", "UNKNOWN"
        entry: dict[str, Any] = {
            "slot": len(slots),
            "visible_box": vb,
            "clickable_box": [int(v) for v in cb] if cb is not None else None,
            "visible_width_px": vw,
            "color": c,
            "symbol": sym,
        }
        conf = s.get("confidence")
        if S.is_number(conf) and 0 <= float(conf) <= 1:
            entry["confidence"] = float(conf)
        slots.append(entry)
    if slots:
        out["hand_slots"] = slots
    if S.is_int(draft.get("hand_count")) and draft["hand_count"] >= 0:
        out["hand_count"] = draft["hand_count"]
    elif slots and not (S.is_int(out.get("hand_count")) and out["hand_count"] > 0):
        out["hand_count"] = len(slots)
    out["hand_cards_complete"] = bool(
        draft.get("hand_cards_complete") is True
        and slots
        and all(x["visible_box"] and x["clickable_box"] for x in slots)
        and out.get("hand_count") == len(slots)
    )
    return out


def load_drafts_file(draft_path: str | Path | None) -> dict[str, dict]:
    """Load draft records from JSONL / JSON array / JSON object mapping id -> draft."""
    if not draft_path:
        return {}
    p = Path(draft_path)
    if not p.exists():
        return {}
    text = p.read_text(encoding="utf-8").strip()
    if not text:
        return {}
    raws: list[dict] = []
    if text.startswith("["):
        obj = json.loads(text)
        if isinstance(obj, list):
            raws = [x for x in obj if isinstance(x, dict)]
    elif text.startswith("{") and "\n{" not in text:
        obj = json.loads(text)
        if isinstance(obj, dict):
            if "records" in obj and isinstance(obj["records"], list):
                raws = [x for x in obj["records"] if isinstance(x, dict)]
            elif "image_id" in obj or "capture_id" in obj:
                raws = [obj]
            else:
                for k, v in obj.items():
                    if isinstance(v, dict):
                        v = dict(v)
                        v.setdefault("image_id", k)
                        raws.append(v)
    else:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                raws.append(obj)
    out: dict[str, dict] = {}
    for r in raws:
        iid = r.get("image_id") or r.get("capture_id")
        if not iid:
            continue
        out[str(iid)] = r
    return out


def load_annotations_by_id(annotations_path: str | Path) -> dict[str, dict]:
    out = {}
    for r in S.load_jsonl(str(annotations_path)):
        if isinstance(r, dict) and r.get("image_id"):
            out[str(r["image_id"])] = r
    return out


def save_human_record(
    annotations_path: str | Path,
    payload: Any,
    *,
    captures_dir: str | Path,
    manifest: list[dict] | None = None,
    now: str | None = None,
) -> dict:
    """Validate + persist one human-confirmed record.

    Returns {"ok": bool, "errors": list[str], "record": dict|None}.
    Requires payload {"confirm": true, "record": {...}}.
    Server always forces annotated_by="human", human_confirmed=True,
    annotated_at=now and immutable manifest identity fields.
    """
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["payload must be a JSON object"], "record": None}
    if payload.get("confirm") is not True:
        return {"ok": False, "errors": ["必须显式点击确认保存（confirm=true）后才允许写入 GT"], "record": None}
    rec_in = payload.get("record")
    if not isinstance(rec_in, dict):
        return {"ok": False, "errors": ["payload.record must be an object"], "record": None}
    if manifest is None:
        manifest = load_manifest(captures_dir)
    by_id = manifest_index(manifest)
    image_id = str(rec_in.get("image_id") or "")
    mrec = by_id.get(image_id)
    if mrec is None:
        return {"ok": False, "errors": [f"unknown image_id {image_id!r}: not in capture manifest"], "record": None}

    # Check image exists inside captures_dir.
    try:
        img_path = resolve_image_path(captures_dir, mrec.get("path", ""))
        if not img_path.exists():
            return {"ok": False, "errors": [f"image file missing: {img_path}"], "record": None}
    except ValueError as exc:
        return {"ok": False, "errors": [str(exc)], "record": None}

    rec: dict[str, Any] = {
        "schema_version": S.SCHEMA_VERSION,
        "image_id": mrec.get("capture_id"),
        "image_path": mrec.get("path", ""),
        "capture_id": mrec.get("capture_id"),
        "round_id": mrec.get("round_id"),
        "burst_id": mrec.get("burst_id"),
        "frame_idx": mrec.get("frame_idx"),
        "game_mode": mrec.get("game_mode"),
        "event_tag": mrec.get("event_tag"),
        "sha256": mrec.get("sha256"),
        # mutable annotation fields
        "split": rec_in.get("split"),
        "annotated_by": "human",
        "human_confirmed": True,
        "annotated_at": now or utc_now(),
        "effective_color": rec_in.get("effective_color"),
        "top_card": copy.deepcopy(rec_in.get("top_card")),
        "hand_count": rec_in.get("hand_count"),
        "hand_cards_complete": rec_in.get("hand_cards_complete"),
        "hand_slots": copy.deepcopy(rec_in.get("hand_slots")),
        "ui_state": copy.deepcopy(rec_in.get("ui_state")),
        "gt_action_kind": rec_in.get("gt_action_kind"),
        "gt_color": rec_in.get("gt_color"),
        "need_uno": rec_in.get("need_uno"),
        "countdown_s": rec_in.get("countdown_s"),
        "notes": rec_in.get("notes", ""),
        "special_rules": copy.deepcopy(rec_in.get("special_rules", [])),
    }
    if isinstance(rec_in.get("draft_source"), str):
        # provenance only; record itself is human-confirmed
        rec["reviewed_from_draft"] = rec_in["draft_source"]

    errors = S.validate_record(rec)
    if errors:
        return {"ok": False, "errors": errors, "record": None}

    existing = S.load_jsonl(str(annotations_path))
    # Only human records belong to the GT file (check the whole file, including
    # any pre-existing draft row for the same image_id before replacing it).
    for r in existing:
        if isinstance(r, dict) and r.get("annotated_by") != "human":
            return {"ok": False, "errors": [f"GT file contains non-human record image_id={r.get('image_id')!r}"], "record": None}
    others = [r for r in existing if not (isinstance(r, dict) and str(r.get("image_id")) == image_id)]
    combined = others + [rec]
    leak_errors = S.check_split_leakage(combined, manifest=manifest)
    if leak_errors:
        return {"ok": False, "errors": leak_errors, "record": None}

    S.save_jsonl(str(annotations_path), combined)
    return {"ok": True, "errors": [], "record": rec}


# ---------------------------------------------------------------------------
# Server application state
# ---------------------------------------------------------------------------
class AppState:
    def __init__(
        self,
        annotations_path: str | Path = DEFAULT_ANNOTATIONS,
        captures_dir: str | Path = DEFAULT_CAPTURES,
        draft_path: str | Path | None = None,
        auto_draft: bool = True,
    ):
        if annotations_path is None:
            raise ValueError("annotations_path is required (pass --annotations or set TRACK_A_ANNOTATIONS)")
        self.annotations_path = Path(annotations_path)
        self.captures_dir = Path(captures_dir)
        self.draft_path = Path(draft_path) if draft_path else None
        self.auto_draft = bool(auto_draft)
        self.lock = threading.RLock()
        self.manifest: list[dict] = []
        self.by_id: dict[str, dict] = {}
        self.explicit_drafts: dict[str, dict] = {}
        self._drafts_cache: dict[str, dict | None] = {}
        self.reload()

    def reload(self) -> None:
        with self.lock:
            self.manifest = load_manifest(self.captures_dir)
            self.by_id = manifest_index(self.manifest)
            self.explicit_drafts = load_drafts_file(self.draft_path)
            self._drafts_cache = {}

    def get_draft(self, image_id: str) -> dict | None:
        cache = self._drafts_cache
        if image_id in cache:
            return cache[image_id]
        mrec = self.by_id.get(image_id)
        draft: dict | None = None
        if mrec is not None:
            if image_id in self.explicit_drafts:
                draft = normalize_draft(self.explicit_drafts[image_id], mrec)
            elif self.auto_draft:
                draft = make_vision_gate_draft(self.captures_dir, mrec)
        with self.lock:
            cache[image_id] = draft
        return draft

    def state(self) -> dict:
        with self.lock:
            gt = load_annotations_by_id(self.annotations_path)
            manifest = list(self.manifest)
        round_splits: dict[str, str] = {}
        for r in gt.values():
            rid = r.get("round_id")
            if rid and r.get("split") in S.SPLITS:
                round_splits[str(rid)] = r["split"]
        # When an explicit draft file is loaded, surface its rows first in draft
        # file order (priority drafts are ordered by review priority), then any
        # remaining manifest frames in manifest order.
        ordered_manifest: list[dict] = []
        seen_ids: set[str] = set()
        for iid in self.explicit_drafts.keys():
            m = self.by_id.get(str(iid))
            if m is not None:
                ordered_manifest.append(m)
                seen_ids.add(str(iid))
        for m in manifest:
            iid = str(m.get("capture_id"))
            if iid not in seen_ids:
                ordered_manifest.append(m)
                seen_ids.add(iid)

        items = []
        n_human = 0
        split_counts = {k: 0 for k in S.SPLITS}
        for m in ordered_manifest:
            iid = str(m.get("capture_id"))
            rec = gt.get(iid)
            has_gt = rec is not None
            if has_gt:
                n_human += 1
                if rec.get("split") in split_counts:
                    split_counts[rec["split"]] += 1
            has_draft = iid in self.explicit_drafts or self.auto_draft
            raw_draft = self.explicit_drafts.get(iid) if iid in self.explicit_drafts else None
            fusion_meta = ((raw_draft or {}).get("draft_meta") or {}).get("fusion") if isinstance(raw_draft, dict) else None
            pr_meta = fusion_meta.get("priority") if isinstance(fusion_meta, dict) else None
            pr_meta = pr_meta if isinstance(pr_meta, dict) else {}
            items.append({
                "image_id": iid,
                "round_id": m.get("round_id"),
                "burst_id": m.get("burst_id"),
                "frame_idx": m.get("frame_idx"),
                "game_mode": m.get("game_mode"),
                "event_tag": m.get("event_tag"),
                "has_gt": has_gt,
                "annotated_at": rec.get("annotated_at") if has_gt else None,
                "has_draft": bool(has_draft),
                "draft_source": (raw_draft or {}).get("draft_source") if iid in self.explicit_drafts else ("vision_gate" if self.auto_draft else None),
                "draft_notes": (raw_draft or {}).get("notes") if isinstance(raw_draft, dict) else "",
                "priority_rank": pr_meta.get("rank"),
                "priority_group": pr_meta.get("group"),
                "priority_reasons": pr_meta.get("reasons") or [],
            })
        return {
            "annotations_path": str(self.annotations_path),
            "captures_dir": str(self.captures_dir),
            "draft_path": str(self.draft_path) if self.draft_path else None,
            "auto_draft": self.auto_draft,
            "counts": {
                "total": len(manifest),
                "human_confirmed": n_human,
                "remaining": len(manifest) - n_human,
                "by_split": split_counts,
            },
            "round_splits": round_splits,
            "items": items,
            "schema_version": S.SCHEMA_VERSION,
            "canvas": [S.CANVAS_W, S.CANVAS_H],
            "fence_y_norm": S.FENCE_Y_NORM,
        }

    def item_detail(self, image_id: str) -> dict | None:
        with self.lock:
            mrec = self.by_id.get(image_id)
            if mrec is None:
                return None
            gt = load_annotations_by_id(self.annotations_path).get(image_id)
            round_splits = {}
            for r in S.load_jsonl(str(self.annotations_path)):
                if isinstance(r, dict) and r.get("round_id") and r.get("split") in S.SPLITS:
                    round_splits[str(r["round_id"])] = r["split"]
            manifest = list(self.manifest)
        draft = self.get_draft(image_id)
        if gt is not None:
            record = copy.deepcopy(gt)
        else:
            record = build_skeleton(mrec)
            if draft is not None:
                record = apply_draft_to_record(record, draft)
        return {
            "image_id": image_id,
            "manifest": mrec,
            "record": record,
            "has_gt": gt is not None,
            "draft": draft,
            "round_splits": round_splits,
            "enums": {
                "colors": list(S.COLOR_VALUES),
                "symbols": list(S.SYMBOL_VALUES),
                "scenes": list(S.UI_SCENES),
                "turn_owners": list(S.TURN_OWNERS),
                "splits": list(S.SPLITS),
                "effective_colors": list(S.EFFECTIVE_COLOR_VALUES),
                "action_kinds": list(S.ACTION_KINDS),
                "standard_colors": list(S.STANDARD_COLORS),
                "canvas": [S.CANVAS_W, S.CANVAS_H],
                "fence_y_norm": S.FENCE_Y_NORM,
            },
        }

    def save(self, payload: Any) -> dict:
        with self.lock:
            manifest = list(self.manifest)
            out = save_human_record(
                self.annotations_path, payload,
                captures_dir=self.captures_dir, manifest=manifest,
            )
        return out

    def image_bytes(self, image_id: str) -> tuple[bytes, str] | None:
        mrec = self.by_id.get(image_id)
        if mrec is None:
            return None
        try:
            p = resolve_image_path(self.captures_dir, mrec.get("path", ""))
        except ValueError:
            return None
        if not p.exists() or not p.is_file():
            return None
        ctype = mimetypes.guess_type(str(p))[0] or "image/png"
        return p.read_bytes(), ctype


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "TrackAAnnotate/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet default logging
        sys.stderr.write("[annotate_track_a] " + (fmt % args) + "\n")

    @property
    def app(self) -> AppState:
        return self.server.app_state  # type: ignore[attr-defined]

    def _send(self, code: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: Any) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html"):
                self._send(200, HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
                return
            if path == "/api/state":
                self._json(200, self.app.state())
                return
            if path.startswith("/api/item/"):
                image_id = unquote(path[len("/api/item/"):])
                detail = self.app.item_detail(image_id)
                if detail is None:
                    self._json(404, {"ok": False, "error": f"unknown image_id {image_id!r}"})
                else:
                    self._json(200, detail)
                return
            if path.startswith("/api/image/"):
                image_id = unquote(path[len("/api/image/"):])
                got = self.app.image_bytes(image_id)
                if got is None:
                    self._json(404, {"ok": False, "error": "image not found"})
                else:
                    data, ctype = got
                    self._send(200, data, ctype)
                return
            self._json(404, {"ok": False, "error": "not found"})
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self._json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    def do_POST(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            if parsed.path != "/api/save":
                self._json(404, {"ok": False, "error": "not found"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 8 * 1024 * 1024:
                self._json(400, {"ok": False, "errors": ["invalid request body"]})
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                self._json(400, {"ok": False, "errors": [f"invalid JSON: {exc}"]})
                return
            res = self.app.save(payload)
            if res.get("ok"):
                self._json(200, res)
            else:
                self._json(400, res)
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self._json(500, {"ok": False, "errors": [f"{type(exc).__name__}: {exc}"]})


# ---------------------------------------------------------------------------
# Single-file HTML5 Canvas UI (native HTML/CSS/JS, zero external dependencies)
# ---------------------------------------------------------------------------
HTML_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Track A 标注复核 v1</title>
<style>
:root {
  --bg:#0f172a; --panel:#111c33; --panel2:#16233f; --line:#2a3a5c;
  --text:#e6edf7; --muted:#8ea3c4; --accent:#38bdf8; --warn:#fbbf24;
  --ok:#4ade80; --danger:#f87171; --top:#fb923c; --visible:#4ade80;
}
* { box-sizing:border-box; }
html,body { margin:0; padding:0; height:100%; background:var(--bg); color:var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC", sans-serif; font-size:13px; }
.topbar { display:flex; align-items:center; gap:16px; padding:8px 14px; background:var(--panel);
  border-bottom:1px solid var(--line); position:sticky; top:0; z-index:20; }
.topbar h1 { font-size:15px; margin:0; white-space:nowrap; }
.topbar .stat { color:var(--muted); white-space:nowrap; }
.topbar .grow { flex:1; }
.badge { display:inline-block; padding:1px 7px; border-radius:10px; font-size:11px; border:1px solid var(--line); }
.badge.human { background:#12351f; color:var(--ok); border-color:#1f6b3a; }
.badge.draft { background:#3a2f0b; color:var(--warn); border-color:#7a5c12; }
.badge.none { background:#1e293b; color:var(--muted); }
.layout { display:flex; height:calc(100vh - 43px); }
.sidebar { width:250px; min-width:220px; background:var(--panel); border-right:1px solid var(--line);
  overflow-y:auto; padding:8px; }
.sidebar h3 { margin:4px 4px 8px; font-size:12px; color:var(--muted); font-weight:600; text-transform:uppercase; letter-spacing:0.04em; }
.sidebar .filter { width:100%; margin-bottom:8px; padding:5px 7px; background:var(--panel2);
  color:var(--text); border:1px solid var(--line); border-radius:5px; }
.frame-item { padding:6px 8px; border:1px solid transparent; border-radius:6px; margin-bottom:4px; cursor:pointer; }
.frame-item:hover { background:var(--panel2); }
.frame-item.active { background:#1e3358; border-color:var(--accent); }
.frame-item .id { font-weight:600; }
.frame-item .meta { color:var(--muted); font-size:11px; margin-top:2px; display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
.center { flex:1; min-width:0; overflow:auto; padding:10px 12px; }
.canvas-toolbar { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:8px; }
.canvas-wrap { position:relative; max-width:1150px; }
canvas#canvas { width:100%; height:auto; display:block; background:#000; border:1px solid var(--line);
  border-radius:6px; cursor:crosshair; touch-action:none; }
.hint { color:var(--muted); font-size:11px; margin-top:6px; line-height:1.5; }
.right { width:430px; min-width:360px; background:var(--panel); border-left:1px solid var(--line);
  overflow-y:auto; padding:10px 12px 40px; }
.section { border:1px solid var(--line); border-radius:7px; padding:8px 10px; margin-bottom:10px; background:var(--panel2); }
.section h3 { margin:0 0 7px; font-size:12px; color:var(--muted); display:flex; align-items:center; gap:8px; }
.row { display:flex; gap:6px; align-items:center; flex-wrap:wrap; margin-bottom:6px; }
.label { color:var(--muted); font-size:11px; min-width:52px; }
button { background:#1c2c4d; color:var(--text); border:1px solid var(--line); border-radius:5px;
  padding:4px 8px; cursor:pointer; font-size:12px; }
button:hover { border-color:var(--accent); }
button.active { background:#0e4a66; border-color:var(--accent); color:#fff; }
button.primary { background:#166534; border-color:#22c55e; color:#fff; font-weight:600; padding:7px 14px; }
button.primary:hover { background:#15803d; }
button.danger { border-color:#7f1d1d; color:#fca5a5; }
button.small { padding:2px 6px; font-size:11px; }
select, input[type=text], input[type=number], textarea { background:#0b1426; color:var(--text);
  border:1px solid var(--line); border-radius:5px; padding:3px 6px; font-size:12px; }
textarea { width:100%; min-height:50px; resize:vertical; }
input[type=number] { width:70px; }
.pill-group { display:flex; flex-wrap:wrap; gap:4px; }
.pill { padding:3px 7px; border-radius:12px; border:1px solid var(--line); background:#0b1426; cursor:pointer; font-size:12px; }
.pill.active { background:#0e4a66; border-color:var(--accent); }
.slot-row { border:1px solid var(--line); border-radius:6px; padding:6px; margin-bottom:6px; background:#0d1830; }
.slot-row.selected { border-color:var(--warn); box-shadow:0 0 0 1px #fbbf2455 inset; }
.slot-row .head { display:flex; align-items:center; gap:6px; margin-bottom:4px; }
.slot-row .cardlabel { font-weight:600; }
.slot-row .boxinfo { color:var(--muted); font-size:11px; margin-top:3px; }
.draft-banner { background:#3a2f0b; border:1px solid #7a5c12; color:#fde68a; border-radius:6px;
  padding:6px 9px; margin-bottom:9px; font-size:12px; line-height:1.5; }
.errors { background:#3b1212; border:1px solid #7f1d1d; color:#fecaca; border-radius:6px;
  padding:7px 9px; margin-top:8px; white-space:pre-wrap; font-size:12px; display:none; }
.okmsg { background:#0f2e1a; border:1px solid #1f6b3a; color:#bbf7d0; border-radius:6px;
  padding:7px 9px; margin-top:8px; font-size:12px; display:none; }
.empty { padding:40px; text-align:center; color:var(--muted); line-height:1.8; }
.kbd { display:inline-block; border:1px solid var(--line); border-radius:3px; padding:0 4px;
  font-family:monospace; font-size:11px; background:#0b1426; }
.flag-on { color:var(--ok); } .flag-off { color:var(--muted); }
</style>
</head>
<body>
<div class="topbar">
  <h1>Track A 标注复核 <span style="color:var(--muted);font-weight:400">schema v1</span></h1>
  <span id="topStats" class="stat"></span>
  <span class="grow"></span>
  <span id="topStatus" class="stat"></span>
</div>
<div class="layout">
  <div class="sidebar">
    <input id="filterInput" class="filter" placeholder="过滤 image_id / round / notes / 优先级" oninput="renderList()">
    <label style="display:flex;gap:5px;align-items:center;margin:0 4px 8px;font-size:12px;color:var(--muted)"><input type="checkbox" id="onlyDraftChk" checked onchange="renderList()"> 仅显示有草稿帧</label>
    <h3>帧列表</h3>
    <div id="frameList"></div>
  </div>
  <div class="center" id="centerPane">
    <div id="canvasArea" style="display:none">
      <div class="canvas-toolbar">
        <button id="btnModeTop" onclick="setDrawMode('top')">画 top_card_box</button>
        <button id="btnModeClick" onclick="setDrawMode('click')">画手牌 clickable_box</button>
        <button id="btnModeVisible" onclick="setDrawMode('visible')">画手牌 visible_box</button>
        <button onclick="setDrawMode('none')">取消绘制 (Esc)</button>
        <span id="focusInfo" class="stat" style="color:var(--muted)"></span>
      </div>
      <div class="canvas-wrap">
        <canvas id="canvas" width="1706" height="960"></canvas>
      </div>
      <div class="hint">
        在画布上按住左键拖拽绘制轴对齐水平框。
        <span class="kbd">t</span> 焦点顶部牌；
        <span class="kbd">j</span>/<span class="kbd">k</span> 切换手牌槽；
        <span class="kbd">a</span> 新增手牌槽；
        <span class="kbd">Backspace</span> 删除选中槽；
        颜色 <span class="kbd">r</span><span class="kbd">y</span><span class="kbd">g</span><span class="kbd">b</span><span class="kbd">w</span><span class="kbd">u</span>；
        点数 <span class="kbd">0-9</span>、<span class="kbd">s</span>禁止 <span class="kbd">v</span>反转 <span class="kbd">d</span>+2 <span class="kbd">f</span>万能 <span class="kbd">x</span>万能+4 <span class="kbd">z</span>UNKNOWN；
        <span class="kbd">o</span>/<span class="kbd">p</span> 循环 scene；<span class="kbd">e</span> 循环生效色。
        手牌可点框中心必须满足 y_norm ≥ 550（画布虚线）。
      </div>
      <div id="errorsBox" class="errors"></div>
      <div id="okBox" class="okmsg"></div>
    </div>
    <div id="emptyMsg" class="empty">
      尚未加载帧。<br>请确认 capture 目录已有 manifest.jsonl 与 frames/ 截图，<br>
      然后刷新本页面（或重启 <code>tools/annotate_track_a.py</code>）。
    </div>
  </div>
  <div class="right" id="rightPane"></div>
</div>
<script>
const CANVAS_W = 1706, CANVAS_H = 960, FENCE_Y_NORM = 550;
const SYMBOL_CN = {skip:'禁止', reverse:'反转', draw2:'+2', wild:'万能', wild4:'万能+4'};
const COLOR_CN = {R:'红', Y:'黄', G:'绿', B:'蓝', WILD:'万能', UNKNOWN:'?'};
const SCENE_CN = {
  normal:'正常可操作', color_select:'选色', draw_result:'摸牌结果', challenge_prompt:'+4质疑',
  multi_reveal:'多牌展示', animation:'动画', round_end:'回合结束', other:'其他',
  plus2_stack:'+2堆叠', uno_two_cards:'UNO两张'
};
const SYMBOLS_UI = ['0','1','2','3','4','5','6','7','8','9','skip','reverse','draw2','wild','wild4','UNKNOWN'];
const COLORS_UI = ['R','Y','G','B','WILD','UNKNOWN'];
const EFFECTIVE_UI = ['R','Y','G','B','UNKNOWN'];

let appState = null;
let current = null;      // {item, manifest, record, draft, has_gt, round_splits, enums}
let imageObj = null;
let focusTop = true;     // true => keyboard/card focus on top card, false => selected slot
let selectedSlot = -1;
let drawMode = 'none';   // none | top | click | visible
let drag = null;         // {x,y,curX,curY}
let filterText = '';

function cardLabel(color, symbol) {
  if (color === 'UNKNOWN' || symbol === 'UNKNOWN') return 'unknown';
  if (symbol === 'wild') return '万能';
  if (symbol === 'wild4') return '万能+4';
  const p = COLOR_CN[color] || '?';
  return symbol.match(/^[0-9]$/) ? (p + symbol) : (p + (SYMBOL_CN[symbol] || symbol));
}
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function apiGet(url) {
  const r = await fetch(url, {cache: 'no-store'});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}
async function refreshState() {
  appState = await apiGet('/api/state');
  const c = appState.counts;
  document.getElementById('topStats').textContent =
    `已确认 human ${c.human_confirmed} / ${c.total}  |  待标注 ${c.remaining}  |  split train:${c.by_split.train} val:${c.by_split.val} test:${c.by_split.test}`;
  renderList();
}
function renderList() {
  if (!appState) return;
  const box = document.getElementById('frameList');
  const f = filterText.trim().toLowerCase();
  const onlyDraftEl = document.getElementById('onlyDraftChk');
  const onlyDraft = onlyDraftEl ? onlyDraftEl.checked : false;
  const items = appState.items.filter(it => {
    if (onlyDraft && !it.has_draft) return false;
    if (!f) return true;
    const st = it.has_gt ? 'human' : 'pending';
    const hay = [
      it.image_id, it.round_id, it.event_tag, it.game_mode, it.burst_id, st,
      it.has_draft ? 'draft' : '', it.draft_notes || '',
      it.priority_group || '', it.priority_rank ? ('rank' + it.priority_rank + ' #' + it.priority_rank) : '',
      (it.priority_reasons || []).join(' '),
    ].join(' ').toLowerCase();
    return hay.includes(f);
  });
  box.innerHTML = items.map(it => {
    const cls = it.has_gt ? 'human' : (it.has_draft ? 'draft' : 'none');
    const txt = it.has_gt ? 'human' : (it.has_draft ? 'draft' : '未标注');
    const active = current && current.item.image_id === it.image_id ? ' active' : '';
    return `<div class="frame-item${active}" onclick="openItem('${esc(it.image_id)}')">
      <div class="id">${esc(it.image_id)}</div>
      <div class="meta">
        <span>${esc(it.round_id)}</span><span>·</span><span>${esc(it.event_tag)}</span>
        <span>·</span><span>${esc(it.game_mode)}</span>
        <span class="badge ${cls}">${txt}</span>
        ${it.priority_rank ? `<span class="badge draft" title="${esc(it.priority_group || '')}">P#${esc(String(it.priority_rank))}</span>` : ''}
        ${it.has_gt ? `<span style="color:var(--muted)">${esc(it.split || '')}</span>` : ''}
      </div>
    </div>`;
  }).join('') || '<div style="color:var(--muted);padding:8px">无匹配帧</div>';
}

async function openItem(imageId) {
  hideMsgs();
  try {
    current = await apiGet('/api/item/' + encodeURIComponent(imageId));
  } catch (e) {
    alert('加载失败: ' + e.message);
    return;
  }
  // reset UI-local edit state
  focusTop = true;
  selectedSlot = (current.record.hand_slots || []).length ? 0 : -1;
  if ((current.record.hand_slots || []).length === 0) { focusTop = true; }
  drawMode = 'none';
  drag = null;
  current.item = {image_id: imageId};
  current._dirty = false;
  document.getElementById('canvasArea').style.display = 'block';
  document.getElementById('emptyMsg').style.display = 'none';
  document.getElementById('topStatus').innerHTML = current.has_gt
    ? `<span class="badge human">已确认 human</span> <span style="color:var(--muted)">${esc(current.record.split || '')}</span>`
    : `<span class="badge draft">草稿 / 待人工确认</span>`;
  renderList();
  renderPanel();
  drawCanvas();
  imageObj = new Image();
  imageObj.onload = () => drawCanvas();
  imageObj.onerror = () => { showErr('图片加载失败: ' + imageId); };
  imageObj.src = '/api/image/' + encodeURIComponent(imageId) + '?t=' + Date.now();
}

function hideMsgs() {
  const e = document.getElementById('errorsBox');
  const o = document.getElementById('okBox');
  if (e) e.style.display = 'none';
  if (o) o.style.display = 'none';
}
function showErr(msg) {
  const e = document.getElementById('errorsBox');
  const o = document.getElementById('okBox');
  if (!e) return;
  e.textContent = msg;
  e.style.display = 'block';
  if (o) o.style.display = 'none';
}
function showOk(msg) {
  const e = document.getElementById('errorsBox');
  const o = document.getElementById('okBox');
  if (!o) return;
  o.textContent = msg;
  o.style.display = 'block';
  if (e) e.style.display = 'none';
}

// ---------------- edits ----------------
function markDirty() { if (current) current._dirty = true; }

function setDrawMode(mode) {
  drawMode = mode;
  if ((mode === 'click' || mode === 'visible') && selectedSlot < 0) {
    if (current && current.record.hand_slots.length > 0) selectedSlot = 0;
    else { showErr('请先点击“添加手牌槽”并选中一个槽'); drawMode = 'none'; }
  }
  if (mode === 'top') focusTop = true;
  if ((mode === 'click' || mode === 'visible') && selectedSlot >= 0) focusTop = false;
  renderPanel();
  drawCanvas();
}

function addSlot() {
  if (!current) return;
  const slots = current.record.hand_slots;
  slots.push({
    slot: slots.length, visible_box: null, clickable_box: null,
    visible_width_px: 0, color: 'UNKNOWN', symbol: 'UNKNOWN'
  });
  selectedSlot = slots.length - 1;
  focusTop = false;
  markDirty();
  renderPanel(); drawCanvas();
}
function deleteSlot(i) {
  if (!current) return;
  const slots = current.record.hand_slots;
  if (i < 0 || i >= slots.length) return;
  slots.splice(i, 1);
  slots.forEach((s, idx) => { s.slot = idx; });
  if (selectedSlot >= slots.length) selectedSlot = slots.length - 1;
  markDirty();
  renderPanel(); drawCanvas();
}
function selectSlot(i) {
  if (!current) return;
  if (i >= 0 && i < current.record.hand_slots.length) {
    selectedSlot = i;
    focusTop = false;
    renderPanel(); drawCanvas();
  }
}

function setScene(scene) {
  if (!current) return;
  const ui = current.record.ui_state;
  ui.scene = scene;
  ui.draw_result = (scene === 'draw_result');
  ui.challenge_prompt = (scene === 'challenge_prompt');
  ui.multi_reveal = (scene === 'multi_reveal');
  ui.round_end = (scene === 'round_end');
  markDirty(); renderPanel(); drawCanvas();
}
function cycleScene(dir) {
  if (!current) return;
  const arr = current.enums.scenes;
  let idx = arr.indexOf(current.record.ui_state.scene);
  if (idx < 0) idx = 0;
  idx = (idx + dir + arr.length) % arr.length;
  setScene(arr[idx]);
}
function setEffective(c) {
  if (!current) return;
  current.record.effective_color = c;
  markDirty(); renderPanel(); drawCanvas();
}
function cycleEffective() {
  if (!current) return;
  const arr = current.enums.effective_colors;
  let idx = arr.indexOf(current.record.effective_color);
  if (idx < 0) idx = arr.length - 1;
  setEffective(arr[(idx + 1) % arr.length]);
}

function applyColor(c) {
  if (!current) return;
  if (focusTop) {
    const tc = current.record.top_card;
    tc.color = c;
    if ((c === 'R' || c === 'Y' || c === 'G' || c === 'B') && (tc.symbol === 'wild' || tc.symbol === 'wild4')) {
      tc.symbol = 'UNKNOWN';
    }
  } else if (selectedSlot >= 0 && selectedSlot < current.record.hand_slots.length) {
    const s = current.record.hand_slots[selectedSlot];
    s.color = c;
    if ((c === 'R' || c === 'Y' || c === 'G' || c === 'B') && (s.symbol === 'wild' || s.symbol === 'wild4')) {
      s.symbol = 'UNKNOWN';
    }
  } else return;
  markDirty(); renderPanel(); drawCanvas();
}
function applySymbol(sym) {
  if (!current) return;
  let apply = (obj) => {
    obj.symbol = sym;
    if (sym === 'wild' || sym === 'wild4') obj.color = 'WILD';
  };
  if (focusTop) apply(current.record.top_card);
  else if (selectedSlot >= 0 && selectedSlot < current.record.hand_slots.length) apply(current.record.hand_slots[selectedSlot]);
  else return;
  markDirty(); renderPanel(); drawCanvas();
}
function setTopColor(c) { focusTop = true; applyColor(c); }
function setTopSymbol(s) { focusTop = true; applySymbol(s); }
function setSlotColor(i, c) { selectedSlot = i; focusTop = false; applyColor(c); }
function setSlotSymbol(i, s) { selectedSlot = i; focusTop = false; applySymbol(s); }
function clearTopBox() {
  if (!current) return;
  current.record.top_card.top_card_box = null;
  markDirty(); renderPanel(); drawCanvas();
}
function clearSlotBox(i, which) {
  if (!current) return;
  const s = current.record.hand_slots[i];
  if (!s) return;
  if (which === 'both') { s.visible_box = null; s.clickable_box = null; s.visible_width_px = 0; }
  else if (which === 'click') { s.clickable_box = null; }
  else if (which === 'visible') { s.visible_box = null; s.visible_width_px = 0; }
  markDirty(); renderPanel(); drawCanvas();
}
function editSlotBoxFromPanel(i, which) {
  selectedSlot = i; focusTop = false;
  setDrawMode(which);
}
function setSplit(v) {
  if (!current) return;
  current.record.split = v;
  markDirty(); renderPanel();
}

// ---------------- innerHTML builders ----------------
function pillButtons(currentVal, values, clickFn, labelFn) {
  return values.map(v => {
    const active = currentVal === v ? ' active' : '';
    return `<button class="pill${active}" onclick="${clickFn}('${v}')">${esc(labelFn ? labelFn(v) : v)}</button>`;
  }).join('');
}

function renderPanel() {
  const pane = document.getElementById('rightPane');
  if (!current) { pane.innerHTML = ''; return; }
  const rec = current.record;
  const tc = rec.top_card;
  const ui = rec.ui_state;
  const draft = current.draft;
  const slots = rec.hand_slots;

  // toolbar buttons state
  for (const [id, mode] of [['btnModeTop','top'], ['btnModeClick','click'], ['btnModeVisible','visible']]) {
    const el = document.getElementById(id);
    if (el) el.classList.toggle('active', drawMode === mode);
  }
  const fi = document.getElementById('focusInfo');
  if (fi) {
    fi.textContent = focusTop
      ? '当前焦点: 顶部牌 top_card'
      : (selectedSlot >= 0 ? `当前焦点: 手牌槽 #${selectedSlot}` : '当前焦点: 无（点击槽或按 j）');
  }

  let html = '';
  if (!current.has_gt) {
    html += `<div class="draft-banner"><b>草稿模式（未写入 GT）</b>：以下为预标注建议（draft_model），
      不会自动合并为真值。请逐项核对/修改，点击底部“确认保存”后才会以 <b>annotated_by: human</b> 写入。</div>`;
  } else {
    html += `<div class="draft-banner" style="background:#0f2e1a;border-color:#1f6b3a;color:#bbf7d0">
      <b>已确认 human 记录</b>（annotated_at=${esc(rec.annotated_at || '')}）。可复核修改后再次确认保存。</div>`;
  }

  // ---- identity info ----
  const m = current.manifest || {};
  html += `<div class="section">
    <h3>帧信息</h3>
    <div class="row"><span class="label">image_id</span><b>${esc(m.capture_id)}</b></div>
    <div class="row"><span class="label">round</span>${esc(m.round_id)} <span class="label" style="min-width:0">burst</span>${esc(m.burst_id)} <span class="label" style="min-width:0">frame</span>${esc(m.frame_idx)}</div>
    <div class="row"><span class="label">game_mode</span>${esc(m.game_mode)} <span class="label" style="min-width:0">tag</span>${esc(m.event_tag)}</div>
    <div class="row"><span class="label">split</span>
      <select onchange="setSplit(this.value)">
        <option value="" ${rec.split ? '' : 'selected'}>-- 请选择 split --</option>
        ${current.enums.splits.map(s => `<option value="${s}" ${rec.split === s ? 'selected' : ''}>${s}</option>`).join('')}
      </select>
      ${(current.round_splits && current.round_splits[m.round_id]) ? `<span style="color:var(--ok)">该 round 已定为 ${esc(current.round_splits[m.round_id])}</span>` : `<span style="color:var(--warn)">该 round 尚未定 split（同一 round/burst 不可跨 split）</span>`}
    </div>
  </div>`;

  // ---- draft meta ----
  if (draft) {
    const meta = draft.draft_meta || {};
    const src = draft.draft_source || 'draft_model';
    let lines = [];
    if (src === 'vision_gate') {
      lines.push(`scene=<b>${esc(meta.scene || '?')}</b> · gate_operable=<b>${esc(String(meta.gate_operable))}</b> · effective_color=<b>${esc(draft.effective_color)}</b> · margin_ratio=<b>${esc(String(meta.effective_color_margin_ratio))}</b> · compute=${esc(String(meta.compute_ms))}ms`);
      if (meta.note) lines.push(esc(meta.note));
      if (meta.error) lines.push('ERROR: ' + esc(meta.error));
    } else {
      lines.push(`source=<b>${esc(src)}</b>` + (draft.draft_notes ? ' · ' + esc(draft.draft_notes) : ''));
      const fus = (meta && meta.fusion) || {};
      if (fus.priority) {
        lines.push(`priority=<b>#${esc(String(fus.priority.rank))} ${esc(fus.priority.group || '')}</b> · ${esc((fus.priority.reasons || []).join(', '))}`);
      }
      if (fus.scene_rule) {
        lines.push(`fused_scene=<b>${esc(fus.fused_scene || '')}</b> (${esc(fus.scene_rule)}) · gate=${esc(fus.vision_gate_scene || '')} · ds=${esc(fus.deepseek_flash_scene || '')}`);
      }
      if (fus.roi_top_card && fus.roi_top_card.merged) {
        const rt = fus.roi_top_card.parsed_top_card || {};
        lines.push(`ROI top_card=<b>${esc(rt.color || '')}/${esc(rt.symbol || '')}</b>` + (fus.roi_top_card.changed ? ' (changed)' : ' (confirmed)'));
      }
    }
    html += `<div class="section"><h3>预标注草稿 draft_model <span class="badge draft">draft_model</span></h3>
      <div style="line-height:1.6">${lines.join('<br>')}</div></div>`;
  }

  // ---- top card ----
  html += `<div class="section">
    <h3>顶部牌 top_card ${focusTop ? '<span class="badge human">焦点</span>' : ''}</h3>
    <div class="row"><span class="label">color</span><div class="pill-group">${pillButtons(tc.color, COLORS_UI, 'setTopColor', c => c === 'WILD' ? '万能' : (COLOR_CN[c] || c))}</div></div>
    <div class="row"><span class="label">symbol</span><div class="pill-group">${pillButtons(tc.symbol, SYMBOLS_UI, 'setTopSymbol', s => SYMBOL_CN[s] || s)}</div></div>
    <div class="row"><span class="label">当前</span><b>${esc(cardLabel(tc.color, tc.symbol))}</b></div>
    <div class="row">
      <button class="${drawMode === 'top' ? 'active' : ''}" onclick="setDrawMode('top')">画 top_card_box</button>
      <button class="small" onclick="clearTopBox()">清除框</button>
      <span class="boxinfo" style="color:var(--muted)">${tc.top_card_box ? 'box=' + esc(JSON.stringify(tc.top_card_box)) : '无框（需拖拽绘制）'}</span>
    </div>
  </div>`;

  // ---- hand ----
  html += `<div class="section">
    <h3>手牌 hand_slots</h3>
    <div class="row">
      <span class="label">hand_count</span>
      <input type="number" min="0" max="30" value="${rec.hand_count == null ? '' : rec.hand_count}" oninput="if(current){current.record.hand_count = this.value === '' ? null : parseInt(this.value,10); markDirty();}">
      <label style="display:flex;gap:4px;align-items:center"><input type="checkbox" ${rec.hand_cards_complete ? 'checked' : ''} onchange="if(current){current.record.hand_cards_complete = this.checked; markDirty();}"> 全部手牌已标全</label>
      <button onclick="addSlot()">+ 添加手牌槽 (a)</button>
    </div>
    <div style="color:var(--muted);font-size:11px;margin-bottom:6px">已建槽 ${slots.length} 个 / hand_count=${rec.hand_count == null ? '?' : rec.hand_count}。全部标全时槽数须等于 hand_count；clickable 框中心 y_norm ≥ 550。</div>`;
  for (let i = 0; i < slots.length; i++) {
    const s = slots[i];
    const sel = (selectedSlot === i && !focusTop) ? ' selected' : '';
    html += `<div class="slot-row${sel}" onclick="selectSlot(${i})">
      <div class="head">
        <b>槽 #${i}</b> <span class="cardlabel">${esc(cardLabel(s.color, s.symbol))}</span>
        <span style="flex:1"></span>
        <button class="small" onclick="event.stopPropagation();editSlotBoxFromPanel(${i},'click')">画可点框</button>
        <button class="small" onclick="event.stopPropagation();editSlotBoxFromPanel(${i},'visible')">画可见框</button>
        <button class="small danger" onclick="event.stopPropagation();deleteSlot(${i})">删</button>
      </div>
      <div class="row" onclick="event.stopPropagation()">
        <span class="label">color</span>
        <div class="pill-group">${COLORS_UI.map(c => `<button class="pill${s.color === c ? ' active' : ''}" onclick="setSlotColor(${i},'${c}')">${esc(COLOR_CN[c] || c)}</button>`).join('')}</div>
      </div>
      <div class="row" onclick="event.stopPropagation()">
        <span class="label">symbol</span>
        <div class="pill-group">${SYMBOLS_UI.map(sym => `<button class="pill${s.symbol === sym ? ' active' : ''}" onclick="setSlotSymbol(${i},'${sym}')">${esc(SYMBOL_CN[sym] || sym)}</button>`).join('')}</div>
      </div>
      <div class="row" onclick="event.stopPropagation()">
        <span class="label">宽度</span>
        <input type="number" min="1" value="${s.visible_width_px || ''}" onchange="if(current&&current.record.hand_slots[${i}]){current.record.hand_slots[${i}].visible_width_px = parseInt(this.value,10)||0; markDirty();}">
        <span class="boxinfo">visible=${s.visible_box ? JSON.stringify(s.visible_box) : '无'} · click=${s.clickable_box ? JSON.stringify(s.clickable_box) : '无'}</span>
        <button class="small" onclick="clearSlotBox(${i},'both')">清框</button>
      </div>
    </div>`;
  }
  if (!slots.length) html += `<div style="color:var(--muted)">暂无手牌槽。点击“+ 添加手牌槽”或按 <span class="kbd">a</span>。</div>`;
  html += `</div>`;

  // ---- UI state ----
  html += `<div class="section">
    <h3>界面状态 ui_state</h3>
    <div class="row"><span class="label">scene</span>
      <select onchange="setScene(this.value)">
        ${current.enums.scenes.map(sc => `<option value="${sc}" ${ui.scene === sc ? 'selected' : ''}>${sc} (${SCENE_CN[sc] || sc})</option>`).join('')}
      </select>
    </div>
    <div class="row" style="font-size:12px">
      ${['draw_result','challenge_prompt','multi_reveal','round_end'].map(f =>
        `<span class="${ui[f] ? 'flag-on' : 'flag-off'}">${ui[f] ? '☑' : '☐'} ${f}</span>`).join(' ')}
    </div>
    <div class="row"><span class="label">turn_owner</span>
      <select onchange="if(current){current.record.ui_state.turn_owner=this.value; markDirty();}">
        ${current.enums.turn_owners.map(t => `<option value="${t}" ${ui.turn_owner === t ? 'selected' : ''}>${t}</option>`).join('')}
      </select>
      <span class="label" style="min-width:0">选色目标</span>
      <select onchange="if(current){current.record.ui_state.color_select_target=this.value||null; markDirty();}">
        <option value="" ${ui.color_select_target ? '' : 'selected'}>无</option>
        ${current.enums.standard_colors.map(c => `<option value="${c}" ${ui.color_select_target === c ? 'selected' : ''}>${c}</option>`).join('')}
      </select>
    </div>
    <div class="row"><span class="label">生效色</span><div class="pill-group">${pillButtons(rec.effective_color, EFFECTIVE_UI, 'setEffective', c => COLOR_CN[c] || c)}</div></div>
    <div class="row"><span class="label">倒计时 s</span><input type="number" step="0.1" min="0" value="${rec.countdown_s == null ? '' : rec.countdown_s}" oninput="if(current){current.record.countdown_s = this.value === '' ? null : parseFloat(this.value); markDirty();}"></div>
  </div>`;

  // ---- action / notes ----
  html += `<div class="section">
    <h3>动作 GT（可选）与备注</h3>
    <div class="row"><span class="label">action</span>
      <select onchange="if(current){current.record.gt_action_kind=this.value; markDirty();}">
        ${current.enums.action_kinds.map(a => `<option value="${a}" ${rec.gt_action_kind === a ? 'selected' : ''}>${a}</option>`).join('')}
      </select>
      <span class="label" style="min-width:0">选色</span>
      <select onchange="if(current){current.record.gt_color=this.value||null; markDirty();}">
        <option value="" ${rec.gt_color ? '' : 'selected'}>无</option>
        ${current.enums.standard_colors.map(c => `<option value="${c}" ${rec.gt_color === c ? 'selected' : ''}>${c}</option>`).join('')}
      </select>
      <label style="display:flex;gap:4px;align-items:center"><input type="checkbox" ${rec.need_uno ? 'checked' : ''} onchange="if(current){current.record.need_uno = this.checked ? true : null; markDirty();}"> 需 UNO</label>
    </div>
    <div class="row"><span class="label">特殊规则</span>
      <input type="text" style="flex:1;min-width:150px" value="${esc((rec.special_rules || []).join(', '))}" placeholder="逗号分隔，如 6/9旋转, 同色全出" onchange="if(current){current.record.special_rules = this.value.split(',').map(s=>s.trim()).filter(Boolean); markDirty();}">
    </div>
    <div class="row"><span class="label">notes</span></div>
    <textarea oninput="if(current){current.record.notes = this.value; markDirty();}">${esc(rec.notes || '')}</textarea>
  </div>`;

  html += `<div class="section">
    <button class="primary" onclick="confirmSave()">确认保存（annotated_by: human）</button>
    <button onclick="reloadCurrent()" style="margin-left:8px">放弃修改/重新加载</button>
    <div style="color:var(--muted);font-size:11px;margin-top:6px">仅点击本按钮才会以 human 写入 <code>${esc(appState ? appState.annotations_path : '')}</code>；草稿不会自动合并。</div>
  </div>`;

  pane.innerHTML = html;
}

async function reloadCurrent() {
  if (!current) return;
  const id = current.manifest.capture_id;
  await refreshState();
  await openItem(id);
}

// ---------------- canvas rendering ----------------
function drawCanvas() {
  const canvas = document.getElementById('canvas');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, CANVAS_W, CANVAS_H);
  if (imageObj && imageObj.complete) {
    ctx.drawImage(imageObj, 0, 0, CANVAS_W, CANVAS_H);
  } else {
    ctx.fillStyle = '#111'; ctx.fillRect(0, 0, CANVAS_W, CANVAS_H);
  }
  if (!current) return;
  const rec = current.record;

  // Fence line y_norm=550 (protocol coordinate formula uses h-1)
  const fy = FENCE_Y_NORM / 1000 * (CANVAS_H - 1);
  ctx.save();
  ctx.setLineDash([14, 10]);
  ctx.strokeStyle = 'rgba(250, 204, 21, 0.85)';
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(0, fy); ctx.lineTo(CANVAS_W, fy); ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = 'rgba(250, 204, 21, 0.95)';
  ctx.font = '22px sans-serif';
  ctx.fillText('fence y_norm=550 (手牌可点框中心须在此线下方)', 12, fy - 10);
  ctx.restore();

  function drawBox(box, color, label, dashed, width) {
    if (!box || box.length !== 4) return;
    const [x, y, w, h] = box;
    ctx.save();
    ctx.setLineDash(dashed ? [10, 8] : []);
    ctx.strokeStyle = color;
    ctx.lineWidth = width || 4;
    ctx.strokeRect(x + 0.5, y + 0.5, w, h);
    ctx.setLineDash([]);
    const lw = ctx.measureText(label).width + 12;
    const ly = Math.max(26, y - 6);
    ctx.fillStyle = 'rgba(0,0,0,0.72)';
    ctx.fillRect(x, ly - 24, lw, 26);
    ctx.fillStyle = color;
    ctx.font = 'bold 20px sans-serif';
    ctx.fillText(label, x + 6, ly - 5);
    ctx.restore();
  }

  // top card box
  const tc = rec.top_card;
  if (tc.top_card_box) drawBox(tc.top_card_box, '#fb923c', 'top ' + cardLabel(tc.color, tc.symbol), false, 5);

  // hand slots
  const slots = rec.hand_slots || [];
  for (let i = 0; i < slots.length; i++) {
    const s = slots[i];
    const isSel = (selectedSlot === i && !focusTop);
    if (s.visible_box) drawBox(s.visible_box, '#4ade80', `#${i} vis`, true, isSel ? 4 : 3);
    if (s.clickable_box) drawBox(s.clickable_box, '#38bdf8', `#${i} ${cardLabel(s.color, s.symbol)}`, false, isSel ? 6 : 4);
    if (!s.visible_box && !s.clickable_box) {
      // show a small marker for slots without boxes
      ctx.save();
      ctx.fillStyle = isSel ? '#fbbf24' : '#64748b';
      ctx.font = 'bold 22px sans-serif';
      ctx.fillText(`#${i} (未画框)`, 20, 70 + i * 28);
      ctx.restore();
    }
  }

  // temp drag rect
  if (drag) {
    const x = Math.min(drag.x, drag.curX), y = Math.min(drag.y, drag.curY);
    const w = Math.abs(drag.curX - drag.x), h = Math.abs(drag.curY - drag.y);
    ctx.save();
    ctx.setLineDash([8, 6]);
    ctx.strokeStyle = '#fde047';
    ctx.lineWidth = 4;
    ctx.strokeRect(x, y, w, h);
    ctx.fillStyle = 'rgba(253, 224, 71, 0.15)';
    ctx.fillRect(x, y, w, h);
    ctx.restore();
  }
}

function canvasPoint(ev) {
  const canvas = document.getElementById('canvas');
  const r = canvas.getBoundingClientRect();
  const x = Math.round((ev.clientX - r.left) * (CANVAS_W / r.width));
  const y = Math.round((ev.clientY - r.top) * (CANVAS_H / r.height));
  return {x: Math.max(0, Math.min(CANVAS_W, x)), y: Math.max(0, Math.min(CANVAS_H, y))};
}

function onPointerDown(ev) {
  if (ev.button !== 0 || !current) return;
  if (drawMode === 'none') return;
  if ((drawMode === 'click' || drawMode === 'visible') && selectedSlot < 0) {
    showErr('请先添加/选中一个手牌槽'); return;
  }
  const p = canvasPoint(ev);
  drag = {x: p.x, y: p.y, curX: p.x, curY: p.y};
  document.getElementById('canvas').setPointerCapture(ev.pointerId);
  drawCanvas();
  ev.preventDefault();
}
function onPointerMove(ev) {
  if (!drag) return;
  const p = canvasPoint(ev);
  drag.curX = p.x; drag.curY = p.y;
  drawCanvas();
}
function onPointerUp(ev) {
  if (!drag || !current) return;
  const p = canvasPoint(ev);
  const x0 = Math.min(drag.x, p.x), y0 = Math.min(drag.y, p.y);
  const w = Math.abs(p.x - drag.x), h = Math.abs(p.y - drag.y);
  const mode = drawMode;
  const slotIdx = selectedSlot;
  drag = null;
  if (w < 4 || h < 4) { drawCanvas(); return; }
  const box = [Math.round(x0), Math.round(y0), Math.round(w), Math.round(h)];
  if (mode === 'top') {
    current.record.top_card.top_card_box = box;
  } else if (mode === 'click' && slotIdx >= 0 && current.record.hand_slots[slotIdx]) {
    const s = current.record.hand_slots[slotIdx];
    s.clickable_box = box;
    if (!s.visible_box) { s.visible_box = [...box]; s.visible_width_px = box[2]; }
  } else if (mode === 'visible' && slotIdx >= 0 && current.record.hand_slots[slotIdx]) {
    const s = current.record.hand_slots[slotIdx];
    s.visible_box = box;
    s.visible_width_px = box[2];
    if (!s.clickable_box) s.clickable_box = [...box];
  }
  markDirty();
  renderPanel();
  drawCanvas();
}
const _canvasEl = document.getElementById('canvas');
_canvasEl.addEventListener('pointerdown', onPointerDown);
_canvasEl.addEventListener('pointermove', onPointerMove);
_canvasEl.addEventListener('pointerup', onPointerUp);
_canvasEl.addEventListener('pointercancel', () => { drag = null; drawCanvas(); });

// ---------------- keyboard shortcuts ----------------
document.addEventListener('keydown', ev => {
  if (!current) return;
  const t = (ev.target && ev.target.tagName || '').toLowerCase();
  if (t === 'input' || t === 'textarea' || t === 'select') return;
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const k = ev.key;
  if (k === 'Escape') { setDrawMode('none'); return; }
  if (k === 't' || k === 'T') { focusTop = true; renderPanel(); drawCanvas(); return; }
  if (k === 'a' || k === 'A') { ev.preventDefault(); addSlot(); return; }
  if (k === 'j' || k === 'ArrowDown') {
    ev.preventDefault();
    const n = current.record.hand_slots.length;
    if (n > 0) { selectedSlot = (selectedSlot + 1 + n) % n; focusTop = false; renderPanel(); drawCanvas(); }
    return;
  }
  if (k === 'k' || k === 'ArrowUp') {
    ev.preventDefault();
    const n = current.record.hand_slots.length;
    if (n > 0) { selectedSlot = (selectedSlot <= 0 ? n : selectedSlot) - 1; focusTop = false; renderPanel(); drawCanvas(); }
    return;
  }
  if (k === 'Backspace' || k === 'Delete') {
    if (!focusTop && selectedSlot >= 0) { ev.preventDefault(); deleteSlot(selectedSlot); }
    return;
  }
  if (k === 'o' || k === 'O') { cycleScene(1); return; }
  if (k === 'p' || k === 'P') { cycleScene(-1); return; }
  if (k === 'e' || k === 'E') { cycleEffective(); return; }
  const kl = k.toLowerCase();
  if (kl === 'r') { ev.preventDefault(); applyColor('R'); return; }
  if (kl === 'y') { ev.preventDefault(); applyColor('Y'); return; }
  if (kl === 'g') { ev.preventDefault(); applyColor('G'); return; }
  if (kl === 'b') { ev.preventDefault(); applyColor('B'); return; }
  if (kl === 'w') { ev.preventDefault(); applyColor('WILD'); return; }
  if (kl === 'u') { ev.preventDefault(); applyColor('UNKNOWN'); return; }
  if (k >= '0' && k <= '9') { ev.preventDefault(); applySymbol(k); return; }
  if (kl === 's') { ev.preventDefault(); applySymbol('skip'); return; }
  if (kl === 'v') { ev.preventDefault(); applySymbol('reverse'); return; }
  if (kl === 'd') { ev.preventDefault(); applySymbol('draw2'); return; }
  if (kl === 'f') { ev.preventDefault(); applySymbol('wild'); return; }
  if (kl === 'x') { ev.preventDefault(); applySymbol('wild4'); return; }
  if (kl === 'z') { ev.preventDefault(); applySymbol('UNKNOWN'); return; }
});

// ---------------- save ----------------
function buildRecordForSave() {
  const src = current.record;
  const rec = {
    image_id: current.manifest.capture_id,
    schema_version: src.schema_version || 'track_a_v1',
    annotated_by: 'human',
    split: src.split || '',
    effective_color: src.effective_color,
    top_card: JSON.parse(JSON.stringify(src.top_card)),
    hand_count: (src.hand_count === '' || src.hand_count == null) ? null : Number(src.hand_count),
    hand_cards_complete: !!src.hand_cards_complete,
    hand_slots: (src.hand_slots || []).map((s, idx) => ({
      slot: idx,
      visible_box: s.visible_box,
      clickable_box: s.clickable_box,
      visible_width_px: Number(s.visible_width_px) || 0,
      color: s.color,
      symbol: s.symbol,
      ...(s.confidence != null ? {confidence: s.confidence} : {})
    })),
    ui_state: JSON.parse(JSON.stringify(src.ui_state)),
    gt_action_kind: src.gt_action_kind || 'UNKNOWN',
    gt_color: src.gt_color || null,
    need_uno: (src.need_uno === true) ? true : null,
    countdown_s: (src.countdown_s == null || src.countdown_s === '') ? null : Number(src.countdown_s),
    notes: src.notes || '',
    special_rules: Array.isArray(src.special_rules) ? src.special_rules : []
  };
  if (current.draft && current.draft.draft_source) rec.draft_source = current.draft.draft_source;
  return rec;
}

async function confirmSave() {
  if (!current) return;
  hideMsgs();
  const rec = buildRecordForSave();
  try {
    const r = await fetch('/api/save', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({confirm: true, record: rec})
    });
    const j = await r.json().catch(() => ({}));
    if (r.ok && j.ok) {
      current.record = j.record;
      current.has_gt = true;
      current._dirty = false;
      await refreshState();
      document.getElementById('topStatus').innerHTML =
        `<span class="badge human">已确认 human</span> <span style="color:var(--muted)">${esc(j.record.split || '')}</span>`;
      renderList();
      renderPanel();
      drawCanvas();
      showOk(`已写入 GT：${j.record.image_id} (annotated_by=human, split=${j.record.split})`);
    } else {
      const errs = (j.errors || [j.error || ('HTTP ' + r.status)]);
      showErr('保存被拒绝（未写入）：\n- ' + errs.join('\n- '));
    }
  } catch (e) {
    showErr('保存请求失败: ' + e.message);
  }
}

// ---------------- boot ----------------
document.getElementById('filterInput').addEventListener('input', e => { filterText = e.target.value; renderList(); });
(async function boot() {
  try {
    await refreshState();
    if (appState.items.length === 0) {
      document.getElementById('canvasArea').style.display = 'none';
      document.getElementById('emptyMsg').style.display = 'block';
    } else {
      await openItem(appState.items[0].image_id);
    }
  } catch (e) {
    document.getElementById('emptyMsg').innerHTML = '加载状态失败: ' + esc(e.message);
  }
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def make_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    annotations_path: str | Path = DEFAULT_ANNOTATIONS,
    captures_dir: str | Path = DEFAULT_CAPTURES,
    draft_path: str | Path | None = None,
    auto_draft: bool = True,
) -> ThreadingHTTPServer:
    app = AppState(annotations_path, captures_dir, draft_path=draft_path, auto_draft=auto_draft)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.app_state = app  # type: ignore[attr-defined]
    return httpd


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    env_ann = os.environ.get("TRACK_A_ANNOTATIONS")
    ap.add_argument("--annotations", type=Path, default=Path(env_ann) if env_ann else None,
                    help="Track A v1 GT JSONL (required; or set TRACK_A_ANNOTATIONS)")
    ap.add_argument("--captures", type=Path, default=DEFAULT_CAPTURES,
                    help="Capture root containing manifest.jsonl + frames/ (default data/captures_track_a_v1)")
    ap.add_argument("--draft", type=Path, default=None,
                    help="optional draft_model JSONL/JSON file (DeepSeek or exported draft)")
    ap.add_argument("--no-auto-draft", action="store_true",
                    help="disable on-the-fly vision_gate draft pre-annotation")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    if args.annotations is None:
        ap.error("--annotations is required (or set TRACK_A_ANNOTATIONS)")
    httpd = make_server(
        host=args.host, port=args.port,
        annotations_path=args.annotations, captures_dir=args.captures,
        draft_path=args.draft, auto_draft=not args.no_auto_draft,
    )
    print("=" * 72)
    print("Track A 本地标注/复核工具已启动")
    print(f"  浏览器打开:   http://{args.host}:{args.port}")
    print(f"  GT 文件:      {args.annotations}")
    print(f"  captures:     {args.captures}")
    print(f"  draft 文件:   {args.draft if args.draft else '(none)'}")
    print(f"  auto draft:   {'vision_gate' if not args.no_auto_draft else 'off'}")
    print("  安全约定: 仅浏览器点击“确认保存”才会写入 annotated_by=human；草稿绝不自动合并。")
    print("  Ctrl+C 退出")
    print("=" * 72)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
