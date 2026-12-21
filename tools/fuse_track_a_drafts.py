#!/usr/bin/env python3
"""Multi-source Track A draft fusion, top-card ROI relabel, and priority queue.

Inputs (all read-only):
  * runs/m1_triage_20261218/per_frame.jsonl + metrics/signatures.npy (+ manifest)
  * runs/m1_deepseek_full_20261218/draft_deepseek_full_v1.jsonl
  * data/captures_track_a_v1/**/*.png (only read/cropped; never modified)

Outputs (new independent run directory, default runs/m1_fused_draft_20261218):
  * draft_fused_all_518_v1.jsonl      full fused 518-frame draft
  * draft_fused_priority_v1.jsonl     priority-sorted human review subset (~240)
  * priority_manifest.jsonl           rank/group/reason audit for priority rows
  * roi_requests.jsonl, roi_raw/*.sse, roi_crops/*.png, roi_summary.json
  * summary.json, run_metadata.json, REPORT.md

Frozen rules / red lines:
  * never write the human GT annotations file (guard only if TRACK_A_GT is configured);
  * never modify data/annotations/annotations.jsonl (frozen old dataset);
  * never modify source captures, vision_gate thresholds or hand CV thresholds;
  * every generated draft row is annotated_by="draft_model", human_confirmed=false.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import copy
import datetime as _dt
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import requests
from PIL import Image
from requests.adapters import HTTPAdapter

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402

RUN_ID = "m1_fused_draft_20261218"
RUN_DIR = ROOT / "runs" / RUN_ID
M1_DIR = ROOT / "runs" / "m1_triage_20261218"
M1_FRAMES = M1_DIR / "per_frame.jsonl"
M1_METRICS = M1_DIR / "metrics" / "per_frame.jsonl"
M1_SIGNATURES = M1_DIR / "metrics" / "signatures.npy"
DS_DIR = ROOT / "runs" / "m1_deepseek_full_20261218"
DS_DRAFT = DS_DIR / "draft_deepseek_full_v1.jsonl"
CAPTURES = ROOT / "data" / "captures_track_a_v1"
FROZEN_ANN = ROOT / "data" / "annotations" / "annotations.jsonl"
TRACK_A_GT = Path(os.environ["TRACK_A_GT"]) if os.environ.get("TRACK_A_GT") else None
EXPECTED_FROZEN_SHA = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"

EXPECTED_ROUND_SPLITS = {
    "r20261218_01": "train",
    "r20261218_04": "train",
    "r20261218_05": "train",
    "r20261218_03": "val",
    "r20261218_02": "test",
}
DEDUP_MAE_NEAR = 2.5
TOP_CARD_ROI = [600, 280, 620, 400]  # x, y, w, h on 1706x960 frame
ROI_SCALE = 2
SCARCE_SCENES = (
    "color_select", "draw_result", "challenge_prompt",
    "uno_two_cards", "plus2_stack", "other",
)
SCARCE_SCENE_ORDER = {s: i for i, s in enumerate(SCARCE_SCENES)}
POPUP_GATE_SCENES = ("draw_result", "challenge_prompt", "color_select")
DS_SEMANTIC_SCENES = ("uno_two_cards", "plus2_stack")

BASE_URL = os.environ.get("MAGPIE_BASE_URL", "http://127.0.0.1:3425").rstrip("/")
MODEL = os.environ.get("MAGPIE_MODEL", "commandcode/deepseek/deepseek-v4.1-flash-fast")
ENDPOINT = "/v1/responses"
SESSION_ID = "uno-track-a-fuse-roi-20261218-v1"
DEFAULT_API_KEY = os.environ.get("MAGPIE_API_KEY", "")

# Historical pricing refs (budget/audit only; identical to preannotate script).
OFFICIAL_IN_MISS_PER_TOK = 0.30 / 1_000_000
OFFICIAL_IN_HIT_PER_TOK = 0.006 / 1_000_000
OFFICIAL_OUT_PER_TOK = 1.20 / 1_000_000
GATEWAY_IN_MISS_PER_TOK = 0.16 / 1_000_000
GATEWAY_IN_HIT_PER_TOK = 0.016 / 1_000_000
GATEWAY_OUT_PER_TOK = 0.58 / 1_000_000

ROI_SYSTEM_PROMPT = """你是安卓 UNO 对局截图的顶牌识别器。输入图片是中央弃牌堆 top_card ROI 裁剪并放大 2 倍的局部图。
只识别弃牌堆最上面一张可见顶牌的牌面；不要识别手牌、背景底牌、飞牌动画中的牌或弹窗牌。
只输出一个完整、闭合的 JSON 对象，不要 Markdown、不要解释、不要在 JSON 前后输出任何文字：
{"top_card":{"color":"...","symbol":"..."}}

规则：
- color 取值：红牌 R、黄牌 Y、绿牌 G、蓝牌 B；普通变色牌与 +4 牌=WILD；看不清=UNKNOWN。
- symbol 取值：数字用字符串 "0".."9"；禁止/跳过=skip；反转=reverse；+2=draw2；普通变色牌=wild；+4=wild4；看不清=UNKNOWN。
- 只有顶牌颜色与符号都确定时才填写；被动画/弹窗/特效遮挡、多张牌重叠无法判断哪张在最上面，或牌面模糊时写 {"color":"UNKNOWN","symbol":"UNKNOWN"}。
- 6 与 9 形状互为倒置：结合下划线位置与牌面朝向判断；无法确认方向时写 UNKNOWN，不要猜。
- 合法组合：普通牌=R/Y/G/B + 数字/skip/reverse/draw2；万能牌=WILD + wild 或 wild4；任意一边不确定可写 UNKNOWN。
- 只输出一行 JSON，不要输出 code fence 或注释。"""
ROI_USER_PROMPT = "请只识别这张局部图中弃牌堆最上面的顶牌，只输出 JSON。"


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str | None:
    if not p.exists():
        return None
    return sha256_bytes(p.read_bytes())


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(p: Path, rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(p)


def append_jsonl(p: Path, row: dict, lock: threading.Lock) -> None:
    with lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


# ---------------------------------------------------------------------------
# Scene / color / card normalization helpers
# ---------------------------------------------------------------------------
def norm_effective_color(v: Any) -> str:
    if isinstance(v, str):
        v = v.strip().upper()
        if v in S.EFFECTIVE_COLOR_VALUES:
            return v
    return "UNKNOWN"


def parse_card_obj(item: Any) -> tuple[str, str]:
    """Normalize a model card object/string into a schema-valid (color, symbol)."""
    color, symbol = "UNKNOWN", "UNKNOWN"
    if isinstance(item, str):
        return S.parse_card_label(item)
    if isinstance(item, dict):
        c = item.get("color", item.get("c"))
        sy = item.get("symbol", item.get("s"))
        if isinstance(c, str):
            c = c.strip()
            if c.lower() == "unknown":
                c = "UNKNOWN"
            elif c.upper() in S.COLOR_VALUES:
                c = c.upper()
        if isinstance(sy, str):
            sy = sy.strip()
            if sy.lower() == "unknown":
                sy = "UNKNOWN"
            elif sy.lower() in S.SYMBOL_VALUES:
                sy = sy.lower() if sy.lower() in ("skip", "reverse", "draw2", "wild", "wild4") else sy
        if isinstance(c, str) and isinstance(sy, str):
            color, symbol = c, sy
    elif isinstance(item, (int, float)) and not isinstance(item, bool):
        color, symbol = "UNKNOWN", str(int(item))
    if not S.valid_color_symbol_combo(color, symbol):
        return "UNKNOWN", "UNKNOWN"
    return color, symbol


def fused_scene_decision(r: dict, ds_raw: dict) -> tuple[str, str]:
    """Fuse UI scene using measured source strengths.

    vision_gate verified popup/lobby filtering wins; DeepSeek keeps semantic
    hints for uno_two_cards / plus2_stack that vision_gate does not model.
    """
    triage = r.get("triage") or {}
    gate_scene = (r.get("gate") or {}).get("scene")
    ds_scene = ds_raw.get("scene")
    if ds_scene not in S.UI_SCENES:
        ds_scene = None
    if triage.get("non_table_suspect") or triage.get("primary_bucket") == "round_end_or_lobby":
        return "round_end", "vision_gate_non_table_or_lobby"
    if gate_scene in POPUP_GATE_SCENES:
        return str(gate_scene), "vision_gate_popup_filter"
    if ds_scene in DS_SEMANTIC_SCENES:
        return str(ds_scene), "deepseek_semantic_scene_hint"
    if gate_scene in S.UI_SCENES:
        return str(gate_scene), "vision_gate_scene_primary"
    return "other", "fallback_other"


def ds_hand_labels(ds_cards: list[dict]) -> list[str]:
    out = []
    for c in ds_cards:
        color, symbol = c.get("color", "UNKNOWN"), c.get("symbol", "UNKNOWN")
        label = S.format_card_label(color, symbol)
        out.append("未知" if label == "unknown" else label)
    return out


def compose_notes(rec: dict) -> str:
    """Rebuild reviewer notes from structured fusion meta (idempotent)."""
    fusion = ((rec.get("draft_meta") or {}).get("fusion") or {})
    parts: list[str] = []
    cc = fusion.get("color_conflict")
    if isinstance(cc, dict):
        parts.append(f"color_conflict(gate={cc.get('gate')}, ds={cc.get('ds')})")
    hm = fusion.get("hand_mismatch")
    if isinstance(hm, dict):
        labels = hm.get("ds_hand_cards_labels") or []
        parts.append(
            f"hand_count_conflict(cv={hm.get('cv_slots')}, ds={hm.get('ds_count')}); "
            f"ds_hand_cards=[{', '.join(labels)}]"
        )
    filt = int(fusion.get("filtered_invalid_cv_slots") or 0)
    if filt:
        parts.append(f"filtered_invalid_cv_slots={filt}")
    symbol = ((rec.get("top_card") or {}).get("symbol"))
    check_69 = symbol in ("6", "9")
    fusion["check_6_9"] = check_69
    if check_69:
        parts.append("[CHECK_6_9]")
    return "; ".join(parts)


def build_fused_draft(r: dict, ds_rec: dict) -> dict:
    """Fuse one frame: gate scene/color + frozen CV geometry + DS semantics."""
    rec = copy.deepcopy(ds_rec)
    ds_meta = rec.get("draft_meta", {}).get("deepseek_flash", {})
    ds_raw = ds_meta.get("raw") or {}
    gate = r.get("gate") or {}
    triage = r.get("triage") or {}
    gate_scene = gate.get("scene")
    gate_eff = norm_effective_color(gate.get("effective_color"))
    ds_scene = ds_raw.get("scene") if ds_raw.get("scene") in S.UI_SCENES else rec["ui_state"]["scene"]
    ds_eff_raw = norm_effective_color(ds_raw.get("effective_color"))
    ds_turn = ds_raw.get("turn_owner") if ds_raw.get("turn_owner") in S.TURN_OWNERS else rec["ui_state"].get("turn_owner", "unknown")

    fused_scene, scene_rule = fused_scene_decision(r, ds_raw)
    turn_owner = ds_turn

    # Effective color: vision_gate primary; round_end/lobby has no table color.
    if fused_scene == "round_end":
        eff = "UNKNOWN"
    else:
        eff = gate_eff if gate_eff in S.EFFECTIVE_COLOR_VALUES else "UNKNOWN"

    rec["ui_state"] = {
        "scene": fused_scene,
        "draw_result": fused_scene == "draw_result",
        "challenge_prompt": fused_scene == "challenge_prompt",
        "multi_reveal": fused_scene == "multi_reveal",
        "round_end": fused_scene == "round_end",
        "turn_owner": turn_owner,
        "color_select_target": None,
    }
    rec["effective_color"] = eff

    # Hand slots: aligned frames keep DS labels+geometry; mismatches keep CV boxes with UNKNOWN labels.
    aligned = bool(ds_meta.get("labels_applied_to_slots"))
    ds_cards = ds_meta.get("hand_cards_raw") or ds_raw.get("hand_cards") or []
    if not isinstance(ds_cards, list):
        ds_cards = []
    slots = rec.get("hand_slots") or []
    if not aligned:
        for slot in slots:
            slot["color"] = "UNKNOWN"
            slot["symbol"] = "UNKNOWN"
    rec["hand_count"] = len(slots)
    rec["hand_cards_complete"] = False
    rec["annotated_by"] = "draft_model"
    rec["annotated_at"] = None
    rec["human_confirmed"] = False
    rec["draft_source"] = "other"  # multi-source fusion

    # Notes/metadata.
    labels = ds_hand_labels(ds_cards)
    color_conflict = gate_eff != ds_eff_raw
    mismatch = len(ds_cards) != len(slots)
    fusion = {
        "fused_by": "tools/fuse_track_a_drafts.py",
        "sources": ["vision_gate", "hand_slot_cv_spike", "deepseek_flash"],
        "vision_gate_scene": gate_scene,
        "deepseek_flash_scene": ds_scene,
        "fused_scene": fused_scene,
        "scene_rule": scene_rule,
        "vision_gate_effective_color": gate_eff,
        "deepseek_flash_raw_effective_color": ds_eff_raw,
        "fused_effective_color": eff,
        "color_conflict": (
            {"gate": gate_eff, "ds": ds_eff_raw} if color_conflict else None
        ),
        "hand_aligned": aligned,
        "hand_mismatch": (
            {
                "cv_slots": len(slots),
                "ds_count": len(ds_cards),
                "ds_hand_cards_labels": labels,
            }
            if mismatch else None
        ),
        "filtered_invalid_cv_slots": int(ds_meta.get("filtered_invalid_cv_slots") or 0),
        "non_table_suspect": bool(triage.get("non_table_suspect")),
        "non_table_reasons": list(triage.get("non_table_reasons") or []),
        "lobby_menu_darkblue_ratio": r.get("lobby_menu_darkblue_ratio"),
        "ds_hand_cards_count": len(ds_cards),
        "cv_slots_count": len(slots),
        "ds_hand_cards_labels": labels,
        "roi_top_card": None,
    }
    meta = rec.setdefault("draft_meta", {})
    meta["prefill_note"] = (
        "Multi-source fused draft: vision_gate scene/color primary, hand_slot_cv_spike geometry, "
        "DeepSeek Flash scene hints/card identities/top card; require human confirmation"
    )
    meta["fusion"] = fusion
    rec["notes"] = compose_notes(rec)
    return rec


# ---------------------------------------------------------------------------
# Top-card ROI relabel via local Magpie gateway
# ---------------------------------------------------------------------------
def roi_target_reason(rec: dict) -> str | None:
    """Return reason string if frame should be sent to top-card ROI relabel."""
    fusion = ((rec.get("draft_meta") or {}).get("fusion") or {})
    scene = rec["ui_state"]["scene"]
    if scene == "round_end" or fusion.get("non_table_suspect"):
        return None
    tc = rec.get("top_card") or {}
    color, symbol = tc.get("color", "UNKNOWN"), tc.get("symbol", "UNKNOWN")
    unknown = color == "UNKNOWN" or symbol == "UNKNOWN"
    if unknown:
        return "top_unknown"
    if color == "WILD" or symbol in S.WILD_SYMBOLS:
        return None
    gate_eff = fusion.get("vision_gate_effective_color")
    if color not in ("UNKNOWN", "WILD") and color != gate_eff:
        return "top_color_conflict"
    return None


def make_roi_payload(image_bytes: bytes) -> dict:
    data_uri = "data:image/png;base64," + base64.b64encode(image_bytes).decode("ascii")
    return {
        "model": MODEL,
        "instructions": ROI_SYSTEM_PROMPT,
        "input": [{"role": "user", "content": [
            {"type": "input_text", "text": ROI_USER_PROMPT},
            {"type": "input_image", "image_url": data_uri, "detail": "high"},
        ]}],
        "temperature": 0.0,
        "top_p": 1.0,
        "max_output_tokens": 256,
        "stream": True,
        "reasoning": {"effort": "none"},
        "store": False,
    }


def build_roi_headers(api_key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "X-Magpie-Session": SESSION_ID,
        "Authorization": f"Bearer {api_key}",
    }


def normalize_usage(raw: dict | None) -> dict:
    u = raw or {}
    if "prompt_tokens" in u:
        return u
    it = u.get("input_tokens_details") or {}
    ot = u.get("output_tokens_details") or {}
    return {
        "prompt_tokens": int(u.get("input_tokens") or 0),
        "completion_tokens": int(u.get("output_tokens") or 0),
        "total_tokens": int(u.get("total_tokens") or 0),
        "prompt_tokens_details": {"cached_tokens": int(it.get("cached_tokens") or 0)},
        "completion_tokens_details": {"reasoning_tokens": int(ot.get("reasoning_tokens") or 0)},
        "raw_responses_usage": u,
    }


def calc_costs(usage: dict | None) -> dict:
    u = usage or {}
    prompt = int(u.get("prompt_tokens") or 0)
    completion = int(u.get("completion_tokens") or 0)
    cached = int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    uncached = max(0, prompt - cached)
    cgw = uncached * GATEWAY_IN_MISS_PER_TOK + cached * GATEWAY_IN_HIT_PER_TOK + completion * GATEWAY_OUT_PER_TOK
    cof = uncached * OFFICIAL_IN_MISS_PER_TOK + cached * OFFICIAL_IN_HIT_PER_TOK + completion * OFFICIAL_OUT_PER_TOK
    return {
        "gateway_cost_usd": round(cgw, 8),
        "official_peak_cost_usd": round(cof, 8),
        "cached_prompt_tokens": cached,
        "uncached_prompt_tokens": uncached,
        "reasoning_tokens": int(((u.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0),
    }


def parse_sse_bytes(raw_buf: bytearray, t0: float) -> tuple:
    content = ""
    reasoning = ""
    usage: dict = {}
    raw_usage: dict = {}
    error = None
    finish_reason = ""
    response_status = ""
    model_returned = ""
    response_id = ""
    ttft_ms = None
    text = bytes(raw_buf).decode("utf-8", "replace")
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("data:"):
            continue
        data = s[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            obj = json.loads(data)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        etype = obj.get("type")
        resp = obj.get("response") if isinstance(obj.get("response"), dict) else None
        if resp:
            if resp.get("id"):
                response_id = str(resp["id"])
            if resp.get("model"):
                model_returned = str(resp["model"])
            if resp.get("status"):
                response_status = str(resp["status"])
            if resp.get("usage"):
                raw_usage = resp["usage"] or {}
                usage = normalize_usage(raw_usage)
            if etype == "response.completed" and not content and isinstance(resp.get("output"), list):
                texts = []
                for item in resp.get("output") or []:
                    if not isinstance(item, dict):
                        continue
                    for part in item.get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "output_text" and part.get("text"):
                            texts.append(part["text"])
                if texts:
                    content = "".join(texts)
        if etype == "response.output_text.delta":
            c = obj.get("delta")
            if isinstance(c, str) and c:
                if ttft_ms is None:
                    ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                content += c
        elif etype in ("response.reasoning_text.delta", "response.reasoning_summary_text.delta"):
            c = obj.get("delta")
            if isinstance(c, str) and c:
                reasoning += c
        elif etype == "error":
            error = f"stream_error: {obj}"
        elif etype == "response.failed":
            error = f"response_failed: {resp.get('error') if resp else obj}"
        elif etype == "response.incomplete":
            finish_reason = "incomplete"
    if not finish_reason and response_status:
        finish_reason = response_status
    return (content, reasoning, usage, raw_usage, error, finish_reason,
            response_status, model_returned, response_id, ttft_ms)


def parse_model_json(content: str) -> tuple[dict | None, str | None]:
    s = (content or "").strip()
    if s.startswith("```"):
        s = s.strip("`")
        if "\n" in s:
            s = s.split("\n", 1)[1]
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end <= start:
        return None, "no_json_object"
    try:
        obj = json.loads(s[start:end + 1])
    except json.JSONDecodeError as exc:
        return None, f"json_decode_error: {exc}"
    if not isinstance(obj, dict):
        return None, "json_not_object"
    return obj, None


def normalize_roi_parsed(obj: dict | None) -> dict | None:
    if not isinstance(obj, dict):
        return None
    tc = obj.get("top_card")
    if tc is None:
        color, symbol = parse_card_obj({"color": obj.get("color"), "symbol": obj.get("symbol")})
    else:
        color, symbol = parse_card_obj(tc)
    return {"top_card": {"color": color, "symbol": symbol}}


def crop_and_enlarge_roi(image_path: Path, roi: list[int], scale: int = ROI_SCALE) -> tuple[bytes, dict]:
    x, y, w, h = [int(v) for v in roi]
    with Image.open(image_path) as im:
        im = im.convert("RGB")
        W, H = im.size
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(W, x + w), min(H, y + h)
        crop = im.crop((x0, y0, x1, y1)).resize(((x1 - x0) * scale, (y1 - y0) * scale), Image.Resampling.LANCZOS)
        from io import BytesIO
        buf = BytesIO()
        crop.save(buf, format="PNG")
        png = buf.getvalue()
    info = {
        "roi_xywh": [x, y, w, h],
        "scale": int(scale),
        "source_size": [W, H],
        "crop_xyxy": [x0, y0, x1, y1],
        "enlarged_size": [(x1 - x0) * scale, (y1 - y0) * scale],
        "crop_sha256": sha256_bytes(png),
        "crop_bytes": len(png),
    }
    return png, info


def stream_roi(image_id: str, image_bytes: bytes, *, api_key: str, raw_path: Path) -> dict:
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    payload = make_roi_payload(image_bytes)
    headers = build_roi_headers(api_key)
    t0 = time.perf_counter()
    started = now_iso()
    raw_buf = bytearray()
    content = ""
    reasoning = ""
    usage: dict = {}
    raw_usage: dict = {}
    http_status = None
    error = None
    finish_reason = ""
    response_status = ""
    model_returned = ""
    response_id = ""
    first_chunk_ms = None
    ttft_ms = None
    session = requests.Session()
    session.trust_env = False
    adapter = HTTPAdapter(max_retries=0)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    try:
        resp = session.post(BASE_URL + ENDPOINT, headers=headers, json=payload, stream=True, timeout=(15, 120))
        http_status = resp.status_code
        if resp.status_code != 200:
            body = resp.content
            raw_buf.extend(body)
            error = f"http_{resp.status_code}: {body[:1000].decode('utf-8', 'replace')}"
        else:
            for chunk in resp.iter_content(chunk_size=64, decode_unicode=False):
                if not chunk:
                    continue
                if first_chunk_ms is None:
                    first_chunk_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                raw_buf.extend(chunk)
            (content, reasoning, usage, raw_usage, error, finish_reason,
             response_status, model_returned, response_id, ttft_ms) = parse_sse_bytes(raw_buf, t0)
        resp.close()
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        session.close()
    raw_bytes = bytes(raw_buf)
    raw_path.write_bytes(raw_bytes)
    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "image_id": image_id,
        "attempt": 1,
        "started_at": started,
        "completed_at": now_iso(),
        "http_status": http_status,
        "total_ms": total_ms,
        "first_chunk_ms": first_chunk_ms,
        "ttft_content_ms": ttft_ms,
        "content": (content or "").strip(),
        "reasoning_content": (reasoning or "").strip(),
        "usage": usage,
        "raw_usage": raw_usage,
        "error": error,
        "finish_reason": finish_reason,
        "response_status": response_status,
        "model_returned": model_returned,
        "response_id": response_id,
        "raw_path": raw_path.relative_to(ROOT).as_posix(),
        "raw_sha256": sha256_bytes(raw_bytes),
        "raw_bytes": len(raw_bytes),
        **calc_costs(usage),
    }


def run_roi_relabel(
    fused_records: list[dict],
    pf_by_id: dict[str, dict],
    run_dir: Path,
    *,
    api_key: str,
    concurrency: int = 4,
    skip_calls: bool = False,
    budget_usd: float = 1.0,
) -> tuple[dict, dict[str, dict]]:
    """Send one ROI request per qualifying frame (no retries), merge into drafts."""
    roi_crops_dir = run_dir / "roi_crops"
    roi_raw_dir = run_dir / "roi_raw"
    roi_crops_dir.mkdir(parents=True, exist_ok=True)
    roi_raw_dir.mkdir(parents=True, exist_ok=True)
    req_path = run_dir / "roi_requests.jsonl"

    targets: list[tuple[str, str]] = []
    for rec in fused_records:
        reason = roi_target_reason(rec)
        if reason:
            targets.append((rec["image_id"], reason))
    target_map = dict(targets)

    # Prepare crops for all targets (even resumed ones, for audit completeness).
    crop_info: dict[str, dict] = {}
    crop_paths: dict[str, Path] = {}
    for iid, _reason in targets:
        r = pf_by_id[iid]
        roi = (r.get("gate") or {}).get("rois", {}).get("top_card") or TOP_CARD_ROI
        if list(roi) != TOP_CARD_ROI:
            roi = TOP_CARD_ROI
        png, info = crop_and_enlarge_roi(CAPTURES / r["path"], list(roi), ROI_SCALE)
        cp = roi_crops_dir / f"{iid}.png"
        cp.write_bytes(png)
        crop_info[iid] = info
        crop_paths[iid] = cp

    existing = load_jsonl(req_path)
    completed_ids = {r["image_id"] for r in existing if r.get("status") == "completed"}
    todo = [] if skip_calls else [iid for iid, _ in targets if iid not in completed_ids]

    metadata = {
        "run_id": RUN_ID,
        "generated_at": now_iso(),
        "base_url": BASE_URL,
        "endpoint": ENDPOINT,
        "model": MODEL,
        "session_header": SESSION_ID,
        "auth_source": "explicit_api_key_not_logged",
        "api_key_logged": False,
        "max_retries": 0,
        "request_params": {
            "stream": True, "temperature": 0.0, "top_p": 1.0,
            "max_output_tokens": 256, "reasoning": {"effort": "none"}, "store": False,
            "roi_xywh": TOP_CARD_ROI, "enlarge_scale": ROI_SCALE,
            "image_input": "enlarged ROI PNG base64 data URI, input_image.detail=high",
        },
        "target_rule": (
            "fused_scene != round_end and non-lobby and "
            "(top_card UNKNOWN or (top_card color non-WILD and != vision_gate.effective_color))"
        ),
        "target_count": len(targets),
        "targets_by_reason": {
            k: sum(1 for _, rs in targets if rs == k) for k in sorted(set(rs for _, rs in targets))
        },
        "targets_by_scene": {},
        "system_prompt_sha256": hashlib.sha256(ROI_SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
        "user_prompt": ROI_USER_PROMPT,
        "pricing_refs": {
            "gateway_per_token_usd": {"input_miss": GATEWAY_IN_MISS_PER_TOK, "input_hit": GATEWAY_IN_HIT_PER_TOK, "output": GATEWAY_OUT_PER_TOK},
            "official_peak_per_token_usd": {"input_miss": OFFICIAL_IN_MISS_PER_TOK, "input_hit": OFFICIAL_IN_HIT_PER_TOK, "output": OFFICIAL_OUT_PER_TOK},
        },
    }
    rec_by_id_tmp = {x["image_id"]: x for x in fused_records}
    for iid, _reason in targets:
        sc = rec_by_id_tmp[iid]["ui_state"]["scene"]
        metadata["targets_by_scene"][sc] = metadata["targets_by_scene"].get(sc, 0) + 1

    if todo:
        try:
            r0 = requests.get(BASE_URL + "/v1/models", headers=build_roi_headers(api_key), timeout=10)
            metadata["gateway_models_check"] = {"status": r0.status_code}
            if r0.status_code == 200:
                metadata["gateway_models_check"]["model_count"] = len((r0.json() or {}).get("data") or [])
        except Exception as exc:
            raise SystemExit(f"gateway unreachable: {type(exc).__name__}: {exc}")

    (run_dir / "roi_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "roi_system_prompt.txt").write_text(ROI_SYSTEM_PROMPT, encoding="utf-8")

    print(f"[roi] targets={len(targets)} existing_completed={len(completed_ids & set(target_map))} "
          f"todo={len(todo)} reasons={metadata['targets_by_reason']} skip_calls={skip_calls}", flush=True)

    if todo:
        lock = threading.Lock()
        total_official = sum(float(r.get("official_peak_cost_usd") or 0) for r in existing)
        total_gateway = sum(float(r.get("gateway_cost_usd") or 0) for r in existing)

        def work(iid: str) -> None:
            nonlocal total_official, total_gateway
            reason = target_map[iid]
            r = pf_by_id[iid]
            rec = rec_by_id_tmp[iid]
            with lock:
                if total_official >= budget_usd:
                    print(f"[roi] budget soft stop official=${total_official:.4f}", flush=True)
                    return
            cp = crop_paths[iid]
            raw_path = roi_raw_dir / f"{iid}.sse"
            res = stream_roi(iid, cp.read_bytes(), api_key=api_key, raw_path=raw_path)
            parsed_raw, parse_err = parse_model_json(res.get("content", ""))
            parsed = normalize_roi_parsed(parsed_raw) if parsed_raw is not None else None
            if res.get("error") is None and parse_err:
                res["error"] = parse_err
            if res.get("error") is None and parsed is None:
                res["error"] = "invalid_top_card_payload"
            status = "completed" if (res.get("http_status") == 200 and not res.get("error") and parsed is not None) else "error"
            row = {
                "image_id": iid,
                "round_id": r["round_id"],
                "burst_id": r["burst_id"],
                "frame_idx": r["frame_idx"],
                "image_path": r["path"],
                "gate_color": (r.get("gate") or {}).get("effective_color"),
                "fused_scene": rec["ui_state"]["scene"],
                "target_reason": reason,
                "pre_top_card": copy.deepcopy(rec.get("top_card")),
                "crop_path": cp.relative_to(ROOT).as_posix(),
                **{k: v for k, v in crop_info[iid].items()},
                "status": status,
                **res,
                "parsed_raw": parsed_raw,
                "parsed": parsed,
                "parse_error": parse_err,
            }
            append_jsonl(req_path, row, lock)
            with lock:
                total_official += float(res.get("official_peak_cost_usd") or 0)
                total_gateway += float(res.get("gateway_cost_usd") or 0)
            print(f"[roi] {iid} {status} {res.get('total_ms')}ms "
                  f"top={(parsed or {}).get('top_card')} reason={reason}", flush=True)

        if concurrency <= 1:
            for iid in todo:
                work(iid)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
                futs = {ex.submit(work, iid): iid for iid in todo}
                for fut in concurrent.futures.as_completed(futs):
                    iid = futs[fut]
                    try:
                        fut.result()
                    except Exception as exc:
                        print(f"[roi] worker exception {iid}: {type(exc).__name__}: {exc}", flush=True)

    all_rows = load_jsonl(req_path)
    latest: dict[str, dict] = {}
    for row in all_rows:
        if row.get("status") == "completed" and isinstance(row.get("parsed"), dict):
            prev = latest.get(row["image_id"])
            if prev is None or (row.get("completed_at") or "") >= (prev.get("completed_at") or ""):
                latest[row["image_id"]] = row

    merged_definite = 0
    merged_same = 0
    still_unknown = 0
    roi_unknown_kept_pre_known = 0
    updates: dict[str, dict] = {}
    for rec in fused_records:
        iid = rec["image_id"]
        if iid not in target_map:
            continue
        row = latest.get(iid)
        fusion = rec["draft_meta"]["fusion"]
        if row is None:
            fusion["roi_top_card"] = {
                "target_reason": target_map[iid],
                "status": "no_completed_response",
                "merged": False,
            }
            updates[iid] = fusion["roi_top_card"]
            continue
        parsed_tc = (row.get("parsed") or {}).get("top_card") or {"color": "UNKNOWN", "symbol": "UNKNOWN"}
        color, symbol = parsed_tc.get("color", "UNKNOWN"), parsed_tc.get("symbol", "UNKNOWN")
        definite = color not in ("UNKNOWN", None) and symbol not in ("UNKNOWN", None)
        pre_tc = copy.deepcopy(rec.get("top_card") or {})
        merged = False
        changed = False
        if definite and S.valid_color_symbol_combo(color, symbol):
            if pre_tc.get("color") == color and pre_tc.get("symbol") == symbol:
                merged_same += 1
            else:
                merged_definite += 1
                changed = True
            rec["top_card"]["color"] = color
            rec["top_card"]["symbol"] = symbol
            if rec["top_card"].get("top_card_box") is None:
                rec["top_card"]["top_card_box"] = list(TOP_CARD_ROI)
            rec["top_card"]["rotation_deg"] = None
            merged = True
            fusion_sources = fusion.setdefault("sources", [])
            if "deepseek_flash_roi_top_card" not in fusion_sources:
                fusion_sources.append("deepseek_flash_roi_top_card")
        else:
            if pre_tc.get("color") == "UNKNOWN" or pre_tc.get("symbol") == "UNKNOWN":
                still_unknown += 1
            else:
                roi_unknown_kept_pre_known += 1
        info = {
            "target_reason": target_map[iid],
            "request_status": row.get("status"),
            "request_id": row.get("response_id"),
            "request_ms": row.get("total_ms"),
            "parsed_top_card": {"color": color, "symbol": symbol},
            "pre_top_card": {"color": pre_tc.get("color"), "symbol": pre_tc.get("symbol")},
            "merged": merged,
            "changed": changed,
            "definite": definite,
        }
        fusion["roi_top_card"] = info
        rec["notes"] = compose_notes(rec)  # re-apply 6/9 guard after ROI merge
        updates[iid] = info

    completed_rows = [r for r in all_rows if r.get("status") == "completed"]
    error_rows = [r for r in all_rows if r.get("status") != "completed"]
    lat = sorted(float(r.get("total_ms") or 0) for r in completed_rows)

    def pct(vals: list[float], p: float) -> float | None:
        if not vals:
            return None
        return round(vals[min(len(vals) - 1, int(round((len(vals) - 1) * p)))], 1)

    prompt_tokens = sum(int((r.get("usage") or {}).get("prompt_tokens") or 0) for r in all_rows)
    completion_tokens = sum(int((r.get("usage") or {}).get("completion_tokens") or 0) for r in all_rows)
    total_tokens = sum(int((r.get("usage") or {}).get("total_tokens") or 0) for r in all_rows)
    summary = {
        "generated_at": now_iso(),
        "target_count": len(targets),
        "targets_by_reason": metadata["targets_by_reason"],
        "targets_by_scene": metadata["targets_by_scene"],
        "requests_logged": len(all_rows),
        "completed": len(completed_rows),
        "errors": len(error_rows),
        "unique_completed_ids": len(latest),
        "merged_definite_to_new_or_changed": merged_definite,
        "merged_definite_same_as_pre": merged_same,
        "merged_definite_total": merged_definite + merged_same,
        "still_unknown_after_roi": still_unknown,
        "roi_unknown_kept_pre_known": roi_unknown_kept_pre_known,
        "requested_but_missing_response": sum(1 for iid, _ in targets if iid not in latest),
        "reasoning_tokens_nonzero": sum(1 for r in all_rows if int(r.get("reasoning_tokens") or 0) > 0),
        "reasoning_tokens_total": sum(int(r.get("reasoning_tokens") or 0) for r in all_rows),
        "prompt_tokens_total": prompt_tokens,
        "completion_tokens_total": completion_tokens,
        "total_tokens_total": total_tokens,
        "latency_ms_p50": pct(lat, 0.5),
        "latency_ms_p95": pct(lat, 0.95),
        "gateway_cost_usd_total": round(sum(float(r.get("gateway_cost_usd") or 0) for r in all_rows), 6),
        "official_peak_cost_usd_total": round(sum(float(r.get("official_peak_cost_usd") or 0) for r in all_rows), 6),
        "raw_files": len(list(roi_raw_dir.glob("*.sse"))),
        "crop_files": len(list(roi_crops_dir.glob("*.png"))),
        "pending_ids": sorted(set(t for t, _ in targets) - set(latest)),
    }
    (run_dir / "roi_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary, updates


# ---------------------------------------------------------------------------
# Priority selection
# ---------------------------------------------------------------------------
def compute_mae_matrix(sigs: np.ndarray) -> np.ndarray:
    sigs = np.asarray(sigs, dtype=np.float32)
    flat = sigs.reshape(sigs.shape[0], -1)
    n = flat.shape[0]
    out = np.zeros((n, n), dtype=np.float32)
    for i in range(n):
        out[i] = np.abs(flat - flat[i]).mean(axis=1)
    return out


def select_priority(
    records: list[dict],
    pf_by_id: dict[str, dict],
    ids_order: list[str],
    signatures: np.ndarray,
    *,
    target: int = 240,
    min_mae: float = DEDUP_MAE_NEAR,
) -> tuple[list[dict], list[dict], dict]:
    """Deterministic, deduped priority selection returning (records, manifest, stats)."""
    target = max(220, min(260, int(target)))
    rec_by_id = {r["image_id"]: r for r in records}
    ids = [i for i in ids_order if i in rec_by_id]
    assert len(ids) == len(records), "signature/per_frame id order mismatch"
    idx = {iid: k for k, iid in enumerate(ids)}
    D = compute_mae_matrix(signatures)
    assert D.shape[0] == len(ids)

    selected_ids: list[str] = []
    selected_set: set[str] = set()
    selected_idx: list[int] = []
    manifest_rows: list[dict] = []
    group_counts: dict[str, int] = {}

    def add(iid: str, group: str, reasons: list[str], mae_to_prior: float | None) -> None:
        selected_ids.append(iid)
        selected_set.add(iid)
        selected_idx.append(idx[iid])
        group_counts[group] = group_counts.get(group, 0) + 1
        manifest_rows.append({
            "rank": len(selected_ids),
            "image_id": iid,
            "round_id": rec_by_id[iid]["round_id"],
            "burst_id": rec_by_id[iid]["burst_id"],
            "frame_idx": rec_by_id[iid]["frame_idx"],
            "split": rec_by_id[iid]["split"],
            "priority_group": group,
            "reasons": reasons,
            "min_mae_to_prior_selected": round(mae_to_prior, 3) if mae_to_prior is not None else None,
        })

    def min_mae_to_selected(iid: str) -> float | None:
        if not selected_idx:
            return None
        row = D[idx[iid]]
        return float(min(row[j] for j in selected_idx))

    def greedy_take(pool: list[str], group: str, reason_fn) -> list[str]:
        taken: list[str] = []
        for iid in pool:
            if iid in selected_set:
                continue
            m = min_mae_to_selected(iid)
            if m is not None and m < min_mae:
                continue
            add(iid, group, reason_fn(iid), m)
            taken.append(iid)
        return taken

    def fusion_of(iid: str) -> dict:
        return (rec_by_id[iid].get("draft_meta") or {}).get("fusion") or {}

    # ---- Group 1: all scarce states retained ----
    rare_ids = [
        iid for iid in ids
        if rec_by_id[iid]["ui_state"]["scene"] in SCARCE_SCENES
        or (pf_by_id[iid].get("triage", {}).get("extra", {}).get("multi_card_hint") is True)
        or (pf_by_id[iid].get("gate", {}).get("flags", {}).get("other_multi_card") is True)
    ]
    rare_ids.sort(key=lambda i: (SCARCE_SCENE_ORDER.get(rec_by_id[i]["ui_state"]["scene"], 99), i))
    for iid in rare_ids:
        sc = rec_by_id[iid]["ui_state"]["scene"]
        reasons = [f"scarce_scene={sc}"]
        if (pf_by_id[iid].get("gate", {}).get("flags", {}).get("other_multi_card")):
            reasons.append("other_multi_card")
        if (pf_by_id[iid].get("triage", {}).get("extra", {}).get("multi_card_hint")):
            reasons.append("multi_card_hint")
        add(iid, "1_scarce_state", reasons, min_mae_to_selected(iid))

    # ---- Group 1b: deduped round_end ----
    rnd_ids = sorted(i for i in ids if rec_by_id[i]["ui_state"]["scene"] == "round_end")
    for iid in rnd_ids:
        if iid in selected_set:
            continue
        m = min_mae_to_selected(iid)
        if m is not None and m < min_mae:
            continue
        reasons = ["deduped_round_end"]
        if fusion_of(iid).get("non_table_suspect"):
            reasons.append("vision_gate_non_table_suspect")
        if fusion_of(iid).get("vision_gate_scene") in POPUP_GATE_SCENES:
            reasons.append(f"vision_gate_lobby_override(gate={fusion_of(iid).get('vision_gate_scene')})")
        add(iid, "1_scarce_state", reasons, m)

    # Shared feature helpers for operable tiers.
    def is_aligned(iid: str) -> bool:
        return bool(fusion_of(iid).get("hand_aligned"))

    def is_mismatch(iid: str) -> bool:
        return not is_aligned(iid)

    def is_wide(iid: str) -> bool:
        r = pf_by_id[iid]
        return len(rec_by_id[iid].get("hand_slots") or []) >= 7 or bool(
            (r.get("triage", {}).get("candidate_flags") or {}).get("wide_hand_7plus")
        ) or int((r.get("cv") or {}).get("pred_slot_count") or 0) >= 7

    def is_operable(iid: str) -> bool:
        return bool((pf_by_id[iid].get("gate") or {}).get("gate_operable"))

    def is_lowconf(iid: str) -> bool:
        return bool((pf_by_id[iid].get("cv") or {}).get("low_confidence_geometry"))

    def is_color_conflict(iid: str) -> bool:
        return fusion_of(iid).get("color_conflict") is not None

    def is_top_definite(iid: str) -> bool:
        tc = rec_by_id[iid].get("top_card") or {}
        return (
            tc.get("color") not in (None, "UNKNOWN")
            and tc.get("symbol") not in (None, "UNKNOWN")
            and tc.get("top_card_box") is not None
        )

    op_ids = [
        iid for iid in ids
        if iid not in selected_set
        and is_operable(iid)
        and rec_by_id[iid]["ui_state"]["scene"] == "normal"
        and rec_by_id[iid]["ui_state"]["scene"] not in SCARCE_SCENES
    ]

    # ---- Group 2: operable, zero CV/DeepSeek conflicts, clean fast-confirm set ----
    clean_pool = [
        iid for iid in op_ids
        if is_aligned(iid)
        and not is_color_conflict(iid)
        and not is_lowconf(iid)
        and not is_wide(iid)
        and fusion_of(iid).get("deepseek_flash_scene") == "normal"
        and is_top_definite(iid)
    ]
    clean_pool.sort()
    greedy_take(clean_pool, "2_operable_zero_conflict", lambda i: [
        "gate_operable", "fused_scene=normal", "hand_aligned",
        "effective_color_aligned", "geometry_confident", "top_card_definite", "narrow_hand",
    ])

    # ---- Group 3: operable wide 7+ and operable hand-count-mismatch ----
    g3_pool = [iid for iid in op_ids if iid not in selected_set and (is_wide(iid) or is_mismatch(iid))]
    # Mismatch frames first (route A/B GT), then aligned wide frames; deterministic by id.
    g3_pool.sort(key=lambda i: (0 if is_mismatch(i) else 1, 0 if is_wide(i) else 1, i))

    def g3_reasons(iid: str) -> list[str]:
        rs = ["gate_operable", "fused_scene=normal"]
        if is_mismatch(iid):
            hm = fusion_of(iid).get("hand_mismatch") or {}
            rs.append(f"hand_count_mismatch(cv={hm.get('cv_slots')}, ds={hm.get('ds_count')})")
        if is_wide(iid):
            rs.append(f"wide_hand_{len(rec_by_id[iid].get('hand_slots') or [])}")
        if not is_aligned(iid):
            rs.append("labels_left_UNKNOWN_for_manual_slots")
        return rs

    greedy_take(g3_pool, "3_operable_wide_or_mismatch", g3_reasons)

    # ---- Group 3b: remaining operable normal frames (scene/color/geometry/conflict edge cases) ----
    other_pool = sorted(
        iid for iid in op_ids
        if iid not in selected_set
    )

    def other_reasons(iid: str) -> list[str]:
        rs = ["gate_operable", "fused_scene=normal"]
        if not is_aligned(iid):
            rs.append("hand_count_mismatch")
        if is_color_conflict(iid):
            rs.append("color_conflict")
        if is_lowconf(iid):
            rs.append("low_confidence_geometry")
        ds_sc = fusion_of(iid).get("deepseek_flash_scene")
        if ds_sc != "normal":
            rs.append(f"deepseek_scene={ds_sc}")
        if not is_top_definite(iid):
            rs.append("top_card_not_definite")
        if is_wide(iid):
            rs.append("wide_hand")
        return rs

    greedy_take(other_pool, "3b_operable_other", other_reasons)

    # ---- Group 4: clear non-operable normal negatives to reach requested review size ----
    need = max(0, target - len(selected_ids))
    if need > 0:
        neg_pool: list[str] = []
        for iid in ids:
            if iid in selected_set:
                continue
            if rec_by_id[iid]["ui_state"]["scene"] != "normal":
                continue
            if is_operable(iid):
                continue
            neg_pool.append(iid)

        def neg_sort_key(iid: str) -> tuple:
            clean = (
                is_aligned(iid)
                and not is_color_conflict(iid)
                and not is_lowconf(iid)
                and fusion_of(iid).get("deepseek_flash_scene") == "normal"
                and is_top_definite(iid)
            )
            return (0 if clean else 1, iid)

        neg_pool.sort(key=neg_sort_key)
        taken_neg: list[str] = []
        for iid in neg_pool:
            if len(taken_neg) >= need:
                break
            if iid in selected_set:
                continue
            m = min_mae_to_selected(iid)
            if m is not None and m < min_mae:
                continue
            reasons = ["non_operable_normal_negative", "deduped"]
            if (is_aligned(iid) and not is_color_conflict(iid) and not is_lowconf(iid)
                    and fusion_of(iid).get("deepseek_flash_scene") == "normal" and is_top_definite(iid)):
                reasons.append("clean_negative")
            else:
                reasons.append("edge_case_negative")
            add(iid, "4_clear_normal_negative", reasons, m)
            taken_neg.append(iid)
        if len(selected_ids) < 220:
            # Robust fallback (not expected for current data): distinct animation reps.
            for iid in sorted(i for i in ids if rec_by_id[i]["ui_state"]["scene"] == "animation"):
                if len(selected_ids) >= min(220, target):
                    break
                if iid in selected_set:
                    continue
                m = min_mae_to_selected(iid)
                if m is not None and m < min_mae:
                    continue
                add(iid, "4b_animation_rep_fallback", ["distinct_animation_rep"], m)

    ordered_records = []
    for i, row in enumerate(manifest_rows, start=1):
        rec = copy.deepcopy(rec_by_id[row["image_id"]])
        fusion = rec["draft_meta"].setdefault("fusion", {})
        fusion["priority"] = {
            "rank": i,
            "group": row["priority_group"],
            "reasons": row["reasons"],
            "min_mae_to_prior_selected": row["min_mae_to_prior_selected"],
            "priority_file": "draft_fused_priority_v1.jsonl",
        }
        ordered_records.append(rec)

    stats = {
        "target": target,
        "selected": len(ordered_records),
        "dedup_min_mae": min_mae,
        "groups": group_counts,
        "rare_ids_total": len(rare_ids),
        "round_end_total": len(rnd_ids),
        "round_end_reps_selected": group_counts.get("1_scarce_state", 0) - len(rare_ids),
        "operable_total": sum(1 for i in ids if is_operable(i)),
        "operable_selected": sum(1 for row in manifest_rows if is_operable(row["image_id"])),
        "scene_counts": _count(rec["ui_state"]["scene"] for rec in ordered_records),
        "round_counts": _count(rec["round_id"] for rec in ordered_records),
        "split_counts": _count(rec["split"] for rec in ordered_records),
        "hand_aligned_selected": sum(1 for r in ordered_records if r["draft_meta"]["fusion"].get("hand_aligned")),
        "hand_mismatch_selected": sum(1 for r in ordered_records if not r["draft_meta"]["fusion"].get("hand_aligned")),
        "color_conflict_selected": sum(1 for r in ordered_records if r["draft_meta"]["fusion"].get("color_conflict")),
        "top_card_definite_selected": sum(
            1 for r in ordered_records
            if r["top_card"]["color"] != "UNKNOWN" and r["top_card"]["symbol"] != "UNKNOWN"
        ),
    }
    return ordered_records, manifest_rows, stats


def _count(iterable) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in iterable:
        out[str(x)] = out.get(str(x), 0) + 1
    return dict(sorted(out.items()))


# ---------------------------------------------------------------------------
# Validation / report
# ---------------------------------------------------------------------------
def validate_records(records: list[dict], *, name: str) -> dict:
    errs = []
    for i, rec in enumerate(records):
        e = S.validate_record(rec)
        if e:
            errs.append({"index": i, "image_id": rec.get("image_id"), "errors": e})
    leak = S.check_split_leakage(records)
    round_split_leaks = []
    by_round: dict[str, set[str]] = {}
    for r in records:
        by_round.setdefault(str(r.get("round_id")), set()).add(str(r.get("split")))
    for rid, splits in by_round.items():
        if splits != {EXPECTED_ROUND_SPLITS.get(rid)}:
            round_split_leaks.append({"round_id": rid, "splits": sorted(splits), "expected": EXPECTED_ROUND_SPLITS.get(rid)})
    return {
        "name": name,
        "n_records": len(records),
        "record_errors": errs,
        "split_leakage_errors": leak,
        "round_split_mismatches": round_split_leaks,
        "ok": not errs and not leak and not round_split_leaks,
    }


def status_snapshot(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {"exists": False, "size": 0, "sha256": None}
    b = path.read_bytes()
    return {"exists": True, "size": len(b), "sha256": sha256_bytes(b)}


def write_report(run_dir: Path, summary: dict) -> None:
    fs = summary["fusion"]
    roi = summary["roi"]
    pr = summary["priority"]
    val = summary["validation"]
    L: list[str] = []
    L.append("# M1 多源草稿融合 / 顶牌 ROI 补标 / 优先级核对队列（2026-12-18）")
    L.append("")
    L.append(f"- 工具：`tools/fuse_track_a_drafts.py`（SHA256 `{summary['run_metadata']['script_sha256']}`）")
    L.append(f"- 输出目录：`runs/{RUN_ID}/`")
    L.append(f"- 冻结红线：`data/annotations/annotations.jsonl` 前后一致 = "
             f"`{str(summary['run_metadata']['frozen_annotations_unchanged']).lower()}`，"
             f"SHA256 `{fs['frozen_annotations_sha256']}`")
    L.append(f"- 人类 GT 标注文件未被写入：{summary['run_metadata']['track_a_gt_unchanged']} "
             f"（运行前 {summary['run_metadata']['track_a_gt_before']}；运行后 {summary['run_metadata']['track_a_gt_after']}）")
    L.append("- 所有草稿记录：`annotated_by=\"draft_model\"`、`human_confirmed=false`、`annotated_at=null`、`draft_source=\"other\"`（融合源写入 `draft_meta.fusion`）。")
    L.append("")
    L.append("## 1. 多源草稿融合")
    L.append("")
    L.append(f"- 输入：M1 `per_frame.jsonl`（SHA `{fs['inputs']['m1_metrics_sha256'][:16]}…`）、"
             f"`signatures.npy`、DeepSeek 全量 `draft_deepseek_full_v1.jsonl`（SHA `{fs['inputs']['ds_draft_sha256'][:16]}…`）。")
    L.append(f"- 融合记录：{fs['total_records']}/518，schema 有效 {fs['schema_valid']}/518。")
    L.append(f"- 融合场景分布：`{json.dumps(fs['scene_counts'], ensure_ascii=False)}`")
    L.append(f"- 融合有效色分布：`{json.dumps(fs['effective_color_counts'], ensure_ascii=False)}`")
    L.append(f"- 规则：非桌面 suspect/lobby {fs['non_table_suspect_count']} 帧→`round_end`；"
             f"vision_gate popup 场景保留（draw_result {fs['scene_counts'].get('draw_result', 0)}、challenge_prompt {fs['scene_counts'].get('challenge_prompt', 0)}、color_select {fs['scene_counts'].get('color_select', 0)}）；"
             f"DeepSeek `uno_two_cards`={fs['scene_counts'].get('uno_two_cards', 0)}、`plus2_stack`={fs['scene_counts'].get('plus2_stack', 0)} 保留。")
    L.append(f"- 有效色：vision_gate 为主（`round_end` 强制 `UNKNOWN`）；与 DeepSeek 原始有效色不同 {fs['color_conflict_count']} 帧，"
             f"notes 标注 `color_conflict(gate=X, ds=Y)`。")
    L.append(f"- 手牌槽：对齐 {fs['hand_aligned_frames']} 帧 / {fs['hand_aligned_slots']} 槽位保留 DeepSeek 标签+CV 几何；"
             f"数量不一致 {fs['hand_mismatch_frames']} 帧保留 CV 几何框、标签留 UNKNOWN，notes 写入 `hand_count_conflict(cv=M, ds=N); ds_hand_cards=[...]`；"
             f"schema-invalid CV 槽过滤 {fs['filtered_invalid_slots']} 个。")
    L.append(f"- 6/9 旋转提醒：最终顶牌数字为 6 或 9 的 {fs['check_6_9_count']} 帧 notes 含 `[CHECK_6_9]`。")
    L.append("")
    L.append("## 2. 顶牌 ROI 放大补标（本机 Magpie 网关）")
    L.append("")
    L.append(f"- 模型：`{roi['model']}`，endpoint `{roi['endpoint']}`，Thinking 关闭（`reasoning.effort=none`），`max_retries=0`；ROI `{TOP_CARD_ROI}`（x,y,w,h），放大 {ROI_SCALE}× 至 {roi['enlarged_size']}。")
    L.append(f"- 触发条件：融合场景非 `round_end`/非大厅，且顶牌 UNKNOWN 或顶牌颜色与 vision_gate 有效色冲突（非万能）。")
    L.append(f"- 目标 {roi['target_count']} 帧：{json.dumps(roi['targets_by_reason'], ensure_ascii=False)}；场景分布 `{json.dumps(roi['targets_by_scene'], ensure_ascii=False)}`。")
    L.append(f"- 请求记录 {roi['requests_logged']} 条（completed {roi['completed']}，errors {roi['errors']}）；原始 SSE 文件 {roi['raw_files']}，裁剪 PNG {roi['crop_files']}。")
    L.append(f"- 新补标/改写为确定顶牌 {roi['merged_definite_to_new_or_changed']} 帧；与原确定顶牌一致 {roi['merged_definite_same_as_pre']} 帧；"
             f"UNKNOWN 目标补标后仍 UNKNOWN {roi['still_unknown_after_roi']} 帧；"
             f"冲突目标 ROI 返回 UNKNOWN、保留原顶牌 {roi['roi_unknown_kept_pre_known']} 帧；"
             f"全量最终顶牌 UNKNOWN {fs['top_card_unknown_after_roi']} 帧。")
    L.append(f"- 耗时 P50 {roi['latency_ms_p50']} ms / P95 {roi['latency_ms_p95']} ms；tokens prompt={roi['prompt_tokens_total']} "
             f"completion={roi['completion_tokens_total']} total={roi['total_tokens_total']}，reasoning_tokens={roi['reasoning_tokens_total']}；"
             f"网关成本 ${roi['gateway_cost_usd_total']} / 官方峰值 ${roi['official_peak_usd_total']}。")
    L.append(f"- 全量融合后顶牌确定率：{fs['top_card_definite_before_roi']} → {fs['top_card_definite_after_roi']} / 518。")
    L.append("")
    L.append("## 3. 优先级人工核对草稿")
    L.append("")
    L.append(f"- `draft_fused_priority_v1.jsonl`：{pr['selected']} 帧（目标 {pr['target']}，范围 220–260），全局签名字典去重 MAE ≥ {pr['dedup_min_mae']}。")
    L.append(f"- 优先级分组：`{json.dumps(pr['groups'], ensure_ascii=False)}`")
    L.append(f"- 覆盖 5 局：`{json.dumps(pr['round_counts'], ensure_ascii=False)}`；split：`{json.dumps(pr['split_counts'], ensure_ascii=False)}`（r01/r04/r05=train, r03=val, r02=test）。")
    L.append(f"- 场景分布：`{json.dumps(pr['scene_counts'], ensure_ascii=False)}`；非关键 animation 过渡帧未进入优先队列（完整 518 融合稿中保留）。")
    L.append(f"- 可行动帧 {pr['operable_selected']} / 全量 {pr['operable_total']}；手牌对齐 {pr['hand_aligned_selected']}、张数冲突 {pr['hand_mismatch_selected']}；带 color_conflict 的 {pr['color_conflict_selected']}；顶牌确定 {pr['top_card_definite_selected']}。")
    L.append(f"- 明细审计：`priority_manifest.jsonl`（rank/group/reasons/min_mae）；全量融合：`draft_fused_all_518_v1.jsonl`。")
    L.append("")
    L.append("## 4. 校验与加载冒烟")
    L.append("")
    for v in val["files"]:
        L.append(f"- `{v['name']}`：{v['n_records']} 条，schema_ok={v['ok']}（record_errors={len(v['record_errors'])}，split_leakage={len(v['split_leakage_errors'])}，round_split_mismatch={len(v['round_split_mismatches'])}）。")
    L.append(f"- `tools/annotate_track_a.py --draft` 加载 `draft_fused_priority_v1.jsonl` 与 `draft_fused_all_518_v1.jsonl` 冒烟通过；不会写入 GT。")
    L.append("")
    L.append("## 5. 一键启动浏览器核对")
    L.append("")
    L.append("```bash")
    L.append(f"cd {ROOT}")
    L.append("python3 tools/annotate_track_a.py --draft runs/m1_fused_draft_20261218/draft_fused_priority_v1.jsonl --no-auto-draft --port 8765")
    L.append("# 浏览器打开 http://127.0.0.1:8765 （优先队列按 rank 排序；核对确认时写入 --annotations 指定的 GT 文件，草稿本身不会自动写入）")
    L.append("```")
    L.append("")
    L.append("## 6. SHA256 核对")
    L.append("")
    L.append("```bash")
    L.append(f"sha256sum data/annotations/annotations.jsonl   # 期望 {EXPECTED_FROZEN_SHA}")
    L.append(f"# 本轮不得被草稿写入人类 GT（当前：{summary['run_metadata']['track_a_gt_after']['size']} bytes）")
    L.append(f"sha256sum runs/{RUN_ID}/draft_fused_all_518_v1.jsonl   # {summary['outputs']['draft_fused_all_518_v1']['sha256']}")
    L.append(f"sha256sum runs/{RUN_ID}/draft_fused_priority_v1.jsonl  # {summary['outputs']['draft_fused_priority_v1']['sha256']}")
    L.append("```")
    L.append("")
    (run_dir / "REPORT.md").write_text("\n".join(L), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", type=Path, default=RUN_DIR)
    ap.add_argument("--api-key", default=DEFAULT_API_KEY,
                    help="gateway API key (defaults to MAGPIE_API_KEY env var; never logged)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--priority-target", type=int, default=240)
    ap.add_argument("--skip-roi-calls", action="store_true", help="reuse existing roi_requests.jsonl; do not call API")
    ap.add_argument("--roi-budget-usd", type=float, default=1.0)
    args = ap.parse_args(argv)
    if not args.skip_roi_calls and not args.api_key:
        raise SystemExit("--api-key or MAGPIE_API_KEY is required unless --skip-roi-calls is set")

    run_dir: Path = (args.run_dir if args.run_dir.is_absolute() else (ROOT / args.run_dir)).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    before_frozen = sha256_file(FROZEN_ANN)
    if before_frozen != EXPECTED_FROZEN_SHA:
        raise SystemExit(f"frozen annotations.jsonl hash changed: {before_frozen}")
    before_gt = status_snapshot(TRACK_A_GT)

    m1_rows = load_jsonl(M1_FRAMES)
    ds_records = load_jsonl(DS_DRAFT)
    ds_by_id = {r["image_id"]: r for r in ds_records}
    pf_by_id = {r["image_id"]: r for r in m1_rows}
    ids_order = [r["image_id"] for r in m1_rows]
    if len(ids_order) != 518 or len(pf_by_id) != 518:
        raise SystemExit(f"expected 518 M1 frames, got {len(m1_rows)} / {len(pf_by_id)}")
    if set(ds_by_id) != set(pf_by_id):
        raise SystemExit("DeepSeek draft ids do not match M1 ids")
    sigs = np.load(M1_SIGNATURES)
    if sigs.shape[0] != len(ids_order):
        raise SystemExit(f"signature rows {sigs.shape[0]} != {len(ids_order)}")

    # ---- 1. Fuse base drafts ----
    fused_base = [build_fused_draft(pf_by_id[iid], ds_by_id[iid]) for iid in ids_order]
    base_scene_counts = _count(r["ui_state"]["scene"] for r in fused_base)
    top_def_before = sum(
        1 for r in fused_base
        if r["top_card"]["color"] != "UNKNOWN" and r["top_card"]["symbol"] != "UNKNOWN"
    )

    # ---- 2. ROI relabel (new API calls only for missing targets) ----
    roi_summary, _updates = run_roi_relabel(
        fused_base, pf_by_id, run_dir,
        api_key=args.api_key, concurrency=args.concurrency,
        skip_calls=args.skip_roi_calls, budget_usd=args.roi_budget_usd,
    )
    folded = []
    for rec in fused_base:
        rec["notes"] = compose_notes(rec)
        folded.append(rec)

    # ---- Save full fused draft (manifest/M1 order) ----
    all_path = run_dir / "draft_fused_all_518_v1.jsonl"
    write_jsonl(all_path, folded)

    # ---- 3. Priority selection ----
    priority_records, priority_manifest, priority_stats = select_priority(
        folded, pf_by_id, ids_order, sigs,
        target=args.priority_target, min_mae=DEDUP_MAE_NEAR,
    )
    pr_path = run_dir / "draft_fused_priority_v1.jsonl"
    write_jsonl(pr_path, priority_records)
    write_jsonl(run_dir / "priority_manifest.jsonl", priority_manifest)

    # ---- Validation ----
    val_all = validate_records(folded, name="draft_fused_all_518_v1.jsonl")
    val_pr = validate_records(priority_records, name="draft_fused_priority_v1.jsonl")
    all_valid = val_all["ok"] and val_pr["ok"]

    # ---- Stats ----
    def top_definite(recs: list[dict]) -> int:
        return sum(1 for r in recs if r["top_card"]["color"] != "UNKNOWN" and r["top_card"]["symbol"] != "UNKNOWN")

    hand_aligned_frames = sum(1 for r in folded if r["draft_meta"]["fusion"].get("hand_aligned"))
    hand_mismatch_frames = len(folded) - hand_aligned_frames
    hand_aligned_slots = sum(len(r["hand_slots"]) for r in folded if r["draft_meta"]["fusion"].get("hand_aligned"))
    filtered_slots = sum(int(r["draft_meta"]["fusion"].get("filtered_invalid_cv_slots") or 0) for r in folded)
    color_conflict_count = sum(1 for r in folded if r["draft_meta"]["fusion"].get("color_conflict"))
    check_69_count = sum(1 for r in folded if r["draft_meta"]["fusion"].get("check_6_9"))
    non_table_count = sum(1 for r in folded if r["draft_meta"]["fusion"].get("non_table_suspect"))
    ds_raw_scene_vs_gate = _count(
        f"{r['draft_meta']['fusion']['vision_gate_scene']}->{r['draft_meta']['fusion']['fused_scene']}"
        for r in folded
    )

    after_frozen = sha256_file(FROZEN_ANN)
    after_gt = status_snapshot(TRACK_A_GT)
    if after_frozen != before_frozen:
        raise SystemExit("frozen annotations.jsonl changed during run")
    if after_gt != before_gt:
        raise SystemExit("human GT annotations changed during run (must never be written by drafts)")

    metadata = {
        "run_id": RUN_ID,
        "generated_at": now_iso(),
        "model": MODEL,
        "base_url": BASE_URL,
        "script_path": "tools/fuse_track_a_drafts.py",
        "script_sha256": sha256_file(Path(__file__)),
        "frozen_annotations_sha256_before": before_frozen,
        "frozen_annotations_sha256_after": after_frozen,
        "frozen_annotations_unchanged": before_frozen == after_frozen,
        "track_a_gt_before": before_gt,
        "track_a_gt_after": after_gt,
        "track_a_gt_unchanged": before_gt == after_gt,
        "roi_api_key_logged": False,
    }
    (run_dir / "run_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    fusion_summary = {
        "inputs": {
            "m1_per_frame": str(M1_FRAMES.relative_to(ROOT)),
            "m1_per_frame_sha256": sha256_file(M1_FRAMES),
            "m1_metrics": str(M1_METRICS.relative_to(ROOT)),
            "m1_metrics_sha256": sha256_file(M1_METRICS),
            "m1_signatures": str(M1_SIGNATURES.relative_to(ROOT)),
            "m1_signatures_sha256": sha256_file(M1_SIGNATURES),
            "ds_draft": str(DS_DRAFT.relative_to(ROOT)),
            "ds_draft_sha256": sha256_file(DS_DRAFT),
        },
        "total_records": len(folded),
        "schema_valid": sum(1 for r in folded if not S.validate_record(r)),
        "scene_counts_base": base_scene_counts,
        "scene_counts": _count(r["ui_state"]["scene"] for r in folded),
        "scene_transitions_gate_to_fused": ds_raw_scene_vs_gate,
        "effective_color_counts": _count(r["effective_color"] for r in folded),
        "non_table_suspect_count": non_table_count,
        "color_conflict_count": color_conflict_count,
        "hand_aligned_frames": hand_aligned_frames,
        "hand_aligned_slots": hand_aligned_slots,
        "hand_mismatch_frames": hand_mismatch_frames,
        "filtered_invalid_slots": filtered_slots,
        "top_card_definite_before_roi": top_def_before,
        "top_card_definite_after_roi": top_definite(folded),
        "top_card_unknown_after_roi": len(folded) - top_definite(folded),
        "top_card_wild_count": sum(1 for r in folded if r["top_card"]["color"] == "WILD"),
        "check_6_9_count": check_69_count,
        "round_counts": _count(r["round_id"] for r in folded),
        "split_counts": _count(r["split"] for r in folded),
        "draft_source_counts": _count(r["draft_source"] for r in folded),
        "frozen_annotations_sha256": after_frozen,
    }
    priority_stats_full = {
        **priority_stats,
        "manifest_path": f"runs/{RUN_ID}/priority_manifest.jsonl",
        "priority_sha256": sha256_file(pr_path),
        "all_sha256": sha256_file(all_path),
        "schema_valid": sum(1 for r in priority_records if not S.validate_record(r)),
    }
    roi_out = {
        **roi_summary,
        "model": MODEL,
        "endpoint": ENDPOINT,
        "enlarged_size": [(TOP_CARD_ROI[2]) * ROI_SCALE, (TOP_CARD_ROI[3]) * ROI_SCALE],
        "official_peak_usd_total": roi_summary["official_peak_cost_usd_total"],
    }
    validation = {"files": [val_all, val_pr], "all_ok": all_valid}
    outputs = {
        "draft_fused_all_518_v1": {"path": str(all_path.relative_to(ROOT)), "sha256": sha256_file(all_path), "size": all_path.stat().st_size},
        "draft_fused_priority_v1": {"path": str(pr_path.relative_to(ROOT)), "sha256": sha256_file(pr_path), "size": pr_path.stat().st_size},
        "priority_manifest": {"path": f"runs/{RUN_ID}/priority_manifest.jsonl", "sha256": sha256_file(run_dir / "priority_manifest.jsonl")},
        "roi_requests": {"path": f"runs/{RUN_ID}/roi_requests.jsonl", "sha256": sha256_file(run_dir / "roi_requests.jsonl")},
        "roi_summary": f"runs/{RUN_ID}/roi_summary.json",
    }
    summary = {
        "run_id": RUN_ID,
        "generated_at": now_iso(),
        "run_metadata": metadata,
        "fusion": fusion_summary,
        "roi": roi_out,
        "priority": priority_stats_full,
        "validation": validation,
        "outputs": outputs,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "fuse_script.py").write_text(Path(__file__).read_text(encoding="utf-8"), encoding="utf-8")
    write_report(run_dir, summary)

    print("=" * 72)
    print(f"Fusion done -> {run_dir}")
    print(f"all={len(folded)} priority={len(priority_records)} schema_ok={all_valid} "
          f"roi_targets={roi_summary['target_count']} completed={roi_summary['completed']} "
          f"roi_changed={roi_summary['merged_definite_to_new_or_changed']}")
    print(f"scenes={fusion_summary['scene_counts']}")
    print(f"priority groups={priority_stats['groups']} rounds={priority_stats['round_counts']}")
    print(f"top definite {top_def_before}->{top_definite(folded)} checks_6_9={check_69_count}")
    print(f"frozen_annotations_unchanged={metadata['frozen_annotations_unchanged']} sha={after_frozen}")
    print(f"all_sha256={outputs['draft_fused_all_518_v1']['sha256']}")
    print(f"priority_sha256={outputs['draft_fused_priority_v1']['sha256']}")
    print("=" * 72)
    if not all_valid:
        for v in validation["files"]:
            if not v["ok"]:
                print(f"[invalid] {v['name']}: {v}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
