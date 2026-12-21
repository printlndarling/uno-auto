#!/usr/bin/env python3
"""Track-B ROI-cropped card recognition with the local Qwen3-VL-4B llama-server.

Read-only client: sends the Task-1 top-card ROI and bottom-hand ROI (upscaled
to 1024 long edge) to the already running local server at 127.0.0.1:8080 and
asks ONLY for card recognition (no turn/rule/action questions).  It never
starts/stops/reconfigures the server and makes no external API calls.
Writes only to a new run directory `runs/game_duo_roi_qwen_20261218_v1/`.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.annotations import bucket_for  # noqa: E402
from legacy.phase1.imageops import prepare  # noqa: E402
from legacy.phase1.report import (  # noqa: E402
    _definite, latency_stats, normalize_card,
)
from vision_gate.rois import ROIS  # noqa: E402

RUN_ID = "game_duo_roi_qwen_20261218_v1"
RUN_DIR = ROOT / "runs" / RUN_ID
ANN_PATH = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_ANN_SHA256 = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
BASE_URL = os.environ.get("LLAMA_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
MODEL = os.environ.get("LLAMA_MODEL", "qwen3-vl-4b-instruct-q4_k_m")
START_CMD = "bash scripts/start_server.sh start  # do NOT run automatically from this script"
MAX_TOKENS_TOP = 64
MAX_TOKENS_HAND = 256
TIMEOUT_S = 180.0

SYSTEM_PROMPT = "你是 UNO 牌面 OCR 识别器，只做卡牌颜色和牌面识别。严禁判断当前回合、合法性、策略或输出动作，只输出一行 JSON。"
PROMPT_TOP = """这是从 UNO 游戏截图中裁剪并放大的中央弃牌堆顶牌区域。请只识别最上面一张顶牌的颜色和牌面。
只输出一行 JSON，不要 Markdown、不要解释：
{"top_card":"红9"}
牌名格式：颜色(红/蓝/黄/绿)+牌面(0-9/禁止/Reverse/+2)；万能写"万能"或"万能+4"；看不清或不是单张牌写"unknown"。"""
PROMPT_HAND = """这是从 UNO 游戏截图中裁剪并放大的底部己方手牌区域。请从左到右识别所有可见手牌（包括重叠、只露出窄条的手牌）。
只输出一行 JSON，不要 Markdown、不要解释：
{"hand_cards":["红9","蓝+2"]}
牌名格式：颜色(红/蓝/黄/绿)+牌面(0-9/禁止/Reverse/+2)；万能写"万能"或"万能+4"；无法辨认的牌写"unknown"；没有手牌输出 {"hand_cards":[]}。"""


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def parse_probe(text: str) -> dict | None:
    """Same strict JSON extraction convention as scripts/eval_deepseek."""
    s = (text or "").strip().strip("`").strip()
    m = re.search(r"\{.*\}", s, re.DOTALL)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None


def _multiset(tokens: list) -> Counter:
    return Counter(normalize_card(t) for t in tokens if str(t).strip())


def call_chat(session: requests.Session, prepared, prompt: str, max_tokens: int) -> dict:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": prepared.data_uri()}},
                ],
            },
        ],
        "temperature": 0.0,
        "top_p": 1.0,
        "max_tokens": max_tokens,
        "stream": False,
        "cache_prompt": False,
    }
    t0 = time.perf_counter()
    try:
        r = session.post(BASE_URL + "/v1/chat/completions", json=payload, timeout=TIMEOUT_S)
        wall_ms = (time.perf_counter() - t0) * 1000.0
    except requests.RequestException as exc:
        return {
            "content": "", "wall_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "http_status": 0, "finish_reason": "", "usage": {}, "timings": {},
            "model": "", "error": str(exc),
        }
    if r.status_code != 200:
        return {
            "content": "", "wall_ms": round(wall_ms, 2), "http_status": r.status_code,
            "finish_reason": "", "usage": {}, "timings": {}, "model": "",
            "error": r.text[:2000],
        }
    try:
        data = r.json()
        choice = data["choices"][0]
        content = choice.get("message", {}).get("content") or ""
        return {
            "content": content.strip(),
            "raw_content": content,
            "wall_ms": round(wall_ms, 2),
            "http_status": r.status_code,
            "finish_reason": choice.get("finish_reason", ""),
            "usage": data.get("usage", {}) or {},
            "timings": data.get("timings", {}) or {},
            "model": data.get("model", ""),
            "error": None,
        }
    except (ValueError, KeyError, IndexError) as exc:
        return {
            "content": "", "wall_ms": round(wall_ms, 2), "http_status": r.status_code,
            "finish_reason": "", "usage": {}, "timings": {}, "model": "",
            "error": f"bad response: {exc}; body={r.text[:500]}",
        }


def main() -> int:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    ann_sha_before = sha256_file(ANN_PATH)
    recs = [json.loads(l) for l in ANN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    recs.sort(key=lambda r: r["image_id"])

    session = requests.Session()
    session.trust_env = False  # never route localhost through a proxy

    # Read-only health/model check. Never start/stop/reconfigure the server.
    health_ok = False
    health_text = ""
    models_json = None
    try:
        hr = session.get(BASE_URL + "/health", timeout=5)
        health_text = hr.text
        health_ok = hr.status_code == 200 and '"ok"' in hr.text
        if health_ok:
            mr = session.get(BASE_URL + "/v1/models", timeout=10)
            models_json = mr.json()
    except requests.RequestException as exc:
        health_text = str(exc)
    if not health_ok:
        info = {
            "run_id": RUN_ID,
            "status": "offline",
            "base_url": BASE_URL,
            "health": health_text,
            "startup_command": START_CMD,
            "note": "llama-server was offline; script did not start it. Start manually with the command above, then re-run this script.",
        }
        (RUN_DIR / "offline_status.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    model_ids = [m.get("id") for m in (models_json or {}).get("models", [])]
    # Save prompts verbatim for reproducibility.
    (RUN_DIR / "system_prompt.txt").write_text(SYSTEM_PROMPT + "\n", encoding="utf-8")
    (RUN_DIR / "prompt_top_card.txt").write_text(PROMPT_TOP + "\n", encoding="utf-8")
    (RUN_DIR / "prompt_hand_cards.txt").write_text(PROMPT_HAND + "\n", encoding="utf-8")

    def prepare_arm(rec: dict, arm: str):
        roi = ROIS["top_card"] if arm == "top_card" else ROIS["hand"]
        prep = prepare(
            ROOT / rec["image_path"], target="1024", crop=roi,
            allow_upscale=True, resample="lanczos", fmt="png",
        )
        return prep

    # Warmup once per arm on the first frame; not included in scored/timed rows.
    warmup = []
    for arm in ("top_card", "hand"):
        prep = prepare_arm(recs[0], arm)
        prompt = PROMPT_TOP if arm == "top_card" else PROMPT_HAND
        max_toks = MAX_TOKENS_TOP if arm == "top_card" else MAX_TOKENS_HAND
        res = call_chat(session, prep, prompt, max_toks)
        warmup.append({"arm": arm, "wall_ms": res["wall_ms"], "http_status": res["http_status"], "error": res["error"]})
    if any(w.get("error") for w in warmup):
        info = {
            "run_id": RUN_ID, "status": "warmup_error", "base_url": BASE_URL,
            "health": health_text, "model_ids": model_ids, "warmup": warmup,
            "startup_command": START_CMD,
        }
        (RUN_DIR / "offline_status.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 1

    started_at = now_iso()
    req_rows: list[dict] = []
    per_image: list[dict] = []
    for idx, rec in enumerate(recs):
        arm_results: dict[str, dict] = {}
        for arm in ("top_card", "hand"):
            prep = prepare_arm(rec, arm)
            prompt = PROMPT_TOP if arm == "top_card" else PROMPT_HAND
            max_toks = MAX_TOKENS_TOP if arm == "top_card" else MAX_TOKENS_HAND
            res = call_chat(session, prep, prompt, max_toks)
            parsed = parse_probe(res.get("content", "")) if not res.get("error") else None
            row = {
                "image_id": rec["image_id"],
                "arm": arm,
                "variant": "qwen3_vl_4b_roi",
                "base_url": BASE_URL,
                "model_requested": MODEL,
                "prepared": {
                    "roi": list(ROIS["top_card"] if arm == "top_card" else ROIS["hand"]),
                    "crop_box": list(prep.crop_box),
                    "crop_size": list(prep.crop_size),
                    "sent_size": list(prep.sent_size),
                    "scale": round(prep.scale, 4),
                    "target": prep.target,
                    "mime": prep.mime,
                    "image_bytes": len(prep.data),
                    "image_sha256": sha256_bytes(prep.data),
                },
                "max_tokens": max_toks,
                "probe_parsed": parsed is not None,
                "probe": parsed,
                "error": res.get("error"),
                **{k: v for k, v in res.items() if k not in ("raw_content",)},
            }
            if "raw_content" in res:
                row["content_raw"] = res["raw_content"]
            req_rows.append(row)
            arm_results[arm] = row
            print(json.dumps({
                "n": len(req_rows) // 2 + (1 if arm == "hand" else 0), "image_id": rec["image_id"],
                "arm": arm, "wall_ms": row["wall_ms"], "http": row["http_status"],
                "parsed": row["probe_parsed"], "content": row["content"][:140],
            }, ensure_ascii=False), flush=True)

        top_row, hand_row = arm_results["top_card"], arm_results["hand"]
        top_probe = top_row["probe"] if top_row["probe_parsed"] else None
        hand_probe = hand_row["probe"] if hand_row["probe_parsed"] else None
        top_pred = top_probe.get("top_card") if isinstance(top_probe, dict) else None
        hand_pred = hand_probe.get("hand_cards") if isinstance(hand_probe, dict) else None

        gt_top_raw = rec.get("top_card")
        gt_top_scored = rec.get("annotated_by") == "human" and _definite(gt_top_raw)
        top_ok = None
        if gt_top_scored and top_row["probe_parsed"]:
            top_ok = normalize_card(top_pred) == normalize_card(gt_top_raw)
        top_ok_all_gt = None
        if gt_top_scored:
            top_ok_all_gt = bool(top_row["probe_parsed"]) and normalize_card(top_pred) == normalize_card(gt_top_raw)

        gt_hand_count = rec.get("hand_count")
        gt_hc_scored = rec.get("annotated_by") == "human" and isinstance(gt_hand_count, int) and not isinstance(gt_hand_count, bool)
        hc_ok = None
        if gt_hc_scored and hand_row["probe_parsed"]:
            hc_ok = isinstance(hand_pred, list) and len(hand_pred) == gt_hand_count
        hc_ok_all_gt = None
        if gt_hc_scored:
            hc_ok_all_gt = bool(hand_row["probe_parsed"]) and isinstance(hand_pred, list) and len(hand_pred) == gt_hand_count

        gt_cards = rec.get("hand_cards")
        gt_key_scored = (
            rec.get("annotated_by") == "human"
            and rec.get("hand_cards_complete") is True
            and isinstance(gt_cards, list) and len(gt_cards) > 0
        )
        exact_ok = None
        recall = precision = None
        exact_ok_all_gt = None
        if gt_key_scored:
            if hand_row["probe_parsed"] and isinstance(hand_pred, list):
                gm, pm = _multiset(gt_cards), _multiset(hand_pred)
                inter = sum((gm & pm).values())
                recall = inter / len(gt_cards)
                precision = inter / max(1, len(hand_pred))
                exact_val = bool(gm == pm)
            elif hand_row["probe_parsed"]:
                recall, precision, exact_val = 0.0, 0.0, False
            else:
                recall, precision, exact_val = 0.0, 0.0, False
            exact_ok_all_gt = exact_val
            if hand_row["probe_parsed"]:
                exact_ok = exact_val

        per_image.append({
            "image_id": rec["image_id"],
            "variant": "qwen3_vl_4b_roi",
            "annotated": rec.get("annotated_by") == "human",
            "gt_top_card": gt_top_raw,
            "gt_top_card_scored": gt_top_scored,
            "pred_top_card": top_pred,
            "top_content": top_row["content"],
            "top_parse_ok": top_row["probe_parsed"],
            "top_ok": top_ok,
            "top_ok_all_gt": top_ok_all_gt,
            "gt_hand_count": gt_hand_count,
            "gt_hand_count_scored": gt_hc_scored,
            "pred_hand_cards": hand_pred,
            "pred_hand_count": len(hand_pred) if isinstance(hand_pred, list) else None,
            "hand_content": hand_row["content"],
            "hand_parse_ok": hand_row["probe_parsed"],
            "hand_count_ok": hc_ok,
            "hand_count_ok_all_gt": hc_ok_all_gt,
            "gt_hand_cards": gt_cards,
            "gt_hand_cards_complete": rec.get("hand_cards_complete"),
            "gt_key_hand_scored": gt_key_scored,
            "key_hand_exact_ok": exact_ok,
            "key_hand_exact_ok_all_gt": exact_ok_all_gt,
            "key_hand_recall": round(recall, 4) if recall is not None else None,
            "key_hand_precision": round(precision, 4) if precision is not None else None,
            "top_wall_ms": top_row["wall_ms"],
            "hand_wall_ms": hand_row["wall_ms"],
            "combined_wall_ms": round(top_row["wall_ms"] + hand_row["wall_ms"], 2),
            "top_error": top_row["error"],
            "hand_error": hand_row["error"],
            "hand_count_bucket": bucket_for(gt_hand_count) or "unknown",
        })

    finished_at = now_iso()
    with open(RUN_DIR / "requests.jsonl", "w", encoding="utf-8") as fh:
        for row in req_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with open(RUN_DIR / "per_image.jsonl", "w", encoding="utf-8") as fh:
        for row in per_image:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ---- strict metrics mirroring phase1/report.py probe conventions ----
    top_req = [r for r in req_rows if r["arm"] == "top_card"]
    hand_req = [r for r in req_rows if r["arm"] == "hand"]
    top_parse_rate = sum(1 for r in top_req if r["probe_parsed"]) / len(top_req)
    hand_parse_rate = sum(1 for r in hand_req if r["probe_parsed"]) / len(hand_req)

    top_scored = [r for r in per_image if r["gt_top_card_scored"] and r["top_parse_ok"]]
    top_correct = sum(1 for r in top_scored if r["top_ok"])
    top_scored_all = [r for r in per_image if r["gt_top_card_scored"]]
    top_correct_all = sum(1 for r in top_scored_all if r["top_ok_all_gt"])

    hc_scored = [r for r in per_image if r["gt_hand_count_scored"] and r["hand_parse_ok"]]
    hc_correct = sum(1 for r in hc_scored if r["hand_count_ok"])
    hc_scored_all = [r for r in per_image if r["gt_hand_count_scored"]]
    hc_correct_all = sum(1 for r in hc_scored_all if r["hand_count_ok_all_gt"])

    key_scored = [r for r in per_image if r["gt_key_hand_scored"] and r["hand_parse_ok"]]
    key_correct = sum(1 for r in key_scored if r["key_hand_exact_ok"])
    key_scored_all = [r for r in per_image if r["gt_key_hand_scored"]]
    key_correct_all = sum(1 for r in key_scored_all if r["key_hand_exact_ok_all_gt"])
    mean_recall = sum(r["key_hand_recall"] for r in key_scored) / len(key_scored) if key_scored else None
    mean_precision = sum(r["key_hand_precision"] for r in key_scored) / len(key_scored) if key_scored else None

    # Diagnostic breakdown by hand-count bucket (key exact all-GT denominator).
    by_bucket = defaultdict(lambda: {"n": 0, "exact": 0, "hc_ok": 0, "hc_n": 0})
    for r in per_image:
        if not r["gt_key_hand_scored"]:
            continue
        b = by_bucket[r["hand_count_bucket"]]
        b["n"] += 1
        b["exact"] += int(bool(r["key_hand_exact_ok_all_gt"]))
        if r["gt_hand_count_scored"]:
            b["hc_n"] += 1
            b["hc_ok"] += int(bool(r["hand_count_ok_all_gt"]))

    def _timings(rows, key):
        vals = []
        for r in rows:
            v = (r.get("timings") or {}).get(key)
            if isinstance(v, (int, float)):
                vals.append(float(v))
        return latency_stats(vals)

    lat_top = latency_stats([r["wall_ms"] for r in top_req])
    lat_hand = latency_stats([r["wall_ms"] for r in hand_req])
    lat_combined = latency_stats([r["combined_wall_ms"] for r in per_image])

    # Go / No-Go thresholds for rescuing local 4B via ROI cropping:
    # Top card must clearly beat full-image 4B tuned (19.4%) and approach
    # DeepSeek tuned (61.1%); key hand exact must show material improvement
    # over full-image 4B (2.5%) to justify local 4B as a recognizer.
    top_acc_strict = round(top_correct / len(top_scored), 4) if top_scored else None
    key_acc_strict = round(key_correct / len(key_scored), 4) if key_scored else None
    go_top = top_acc_strict is not None and top_acc_strict >= 0.60
    go_hand = key_acc_strict is not None and key_acc_strict >= 0.30
    verdict = "GO" if (go_top and go_hand) else ("PARTIAL-GO (top card only)" if go_top else "NO-GO")

    summary = {
        "metadata": {
            "run_id": RUN_ID,
            "started_at": started_at,
            "finished_at": finished_at,
            "base_url": BASE_URL,
            "model_requested": MODEL,
            "model_ids_on_server": model_ids,
            "health": health_text,
            "annotation_sha256_before": ann_sha_before,
            "annotation_sha256_expected": EXPECTED_ANN_SHA256,
            "annotation_hash_unchanged": ann_sha_before == EXPECTED_ANN_SHA256,
            "n_images": len(per_image),
            "n_requests": len(req_rows),
            "warmup": warmup,
            "roi_top_card": list(ROIS["top_card"]),
            "roi_hand": list(ROIS["hand"]),
            "image_prep": "phase1.imageops.prepare(target='1024', crop=ROI, allow_upscale=True, resample='lanczos', fmt='png')",
            "temperature": 0.0,
            "top_p": 1.0,
            "max_tokens": {"top_card": MAX_TOKENS_TOP, "hand_cards": MAX_TOKENS_HAND},
            "prompts_pure_recognition_only": True,
            "note": "Read-only local llama-server client; no service start/stop/config changes; no external API calls.",
        },
        "metrics": {
            "top_card_parse_rate": round(top_parse_rate, 4),
            "top_card_accuracy": top_acc_strict,  # report.py probe口径: parsed rows only
            "top_card_scored": len(top_scored),
            "top_card_correct": top_correct,
            "top_card_accuracy_all_gt_denominator": round(top_correct_all / len(top_scored_all), 4) if top_scored_all else None,
            "top_card_scored_all_gt": len(top_scored_all),
            "hand_parse_rate": round(hand_parse_rate, 4),
            "hand_count_accuracy": round(hc_correct / len(hc_scored), 4) if hc_scored else None,  # report.py probe口径
            "hand_count_scored": len(hc_scored),
            "hand_count_correct": hc_correct,
            "hand_count_accuracy_all_gt_denominator": round(hc_correct_all / len(hc_scored_all), 4) if hc_scored_all else None,
            "hand_count_scored_all_gt": len(hc_scored_all),
            "key_hand_cards_exact_accuracy": key_acc_strict,  # report.py probe口径
            "key_hand_cards_scored": len(key_scored),
            "key_hand_cards_correct": key_correct,
            "key_hand_cards_exact_accuracy_all_gt_denominator": round(key_correct_all / len(key_scored_all), 4) if key_scored_all else None,
            "key_hand_cards_scored_all_gt": len(key_scored_all),
            "key_hand_cards_mean_recall": round(mean_recall, 4) if mean_recall is not None else None,
            "key_hand_cards_mean_precision": round(mean_precision, 4) if mean_precision is not None else None,
            "key_hand_exact_by_bucket_all_gt": dict(by_bucket),
        },
        "latency": {
            "top_card_wall_ms": lat_top,
            "hand_wall_ms": lat_hand,
            "combined_per_image_wall_ms": lat_combined,
            "top_card_server_prompt_ms": _timings(top_req, "prompt_ms"),
            "top_card_server_predicted_ms": _timings(top_req, "predicted_ms"),
            "hand_server_prompt_ms": _timings(hand_req, "prompt_ms"),
            "hand_server_predicted_ms": _timings(hand_req, "predicted_ms"),
            "note": "wall_ms includes local HTTP + image upload/encoding + inference; server timings are from llama-server response timings.",
        },
        "verdict": {
            "decision": verdict,
            "go_top_card": go_top,
            "go_hand": go_hand,
            "thresholds": {"top_card_accuracy_strict_min": 0.60, "key_hand_exact_strict_min": 0.30},
            "rationale": (
                "Compare against historical full-image Qwen3-VL-4B tuned: top card 19.4% (7/36), key hand exact 2.5% (1/40). "
                "If ROI cropping does not lift top card to >=60% and key hand exact to >=30% (still far below DeepSeek tuned 90%), "
                "do not rely on local 4B as the card recognizer."
            ),
        },
        "diagnostics": {
            "top_card_errors": [
                {"image_id": r["image_id"], "gt": r["gt_top_card"], "pred": r["pred_top_card"],
                 "raw": r["top_content"][:200]}
                for r in per_image if r["gt_top_card_scored"] and not r["top_ok_all_gt"]
            ],
            "key_hand_errors": [
                {"image_id": r["image_id"], "gt_cards": r["gt_hand_cards"],
                 "pred_cards": r["pred_hand_cards"], "gt_count": r["gt_hand_count"],
                 "pred_count": r["pred_hand_count"], "parse_ok": r["hand_parse_ok"]}
                for r in per_image if r["gt_key_hand_scored"] and not r["key_hand_exact_ok_all_gt"]
            ],
        },
    }
    (RUN_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- Markdown report ----
    m = summary["metrics"]
    lat = summary["latency"]
    md = []
    md.append("# Track-B: ROI-Cropped Local Qwen3-VL-4B Card Recognition")
    md.append("")
    md.append(f"- Run ID: `{RUN_ID}`")
    md.append(f"- Window: {started_at} -> {finished_at}")
    md.append(f"- Server: `{BASE_URL}` (read-only, existing process); model `{MODEL}`")
    md.append(f"- Dataset: {len(per_image)} images, {len(req_rows)} image-requests (top-card ROI + hand ROI)")
    md.append(f"- Annotation SHA256 unchanged: `{ann_sha_before}` (match expected: {ann_sha_before == EXPECTED_ANN_SHA256})")
    md.append("- Prompt scope: **card recognition only**; no turn gating, no legality/rule reasoning, no action output.")
    md.append(f"- ROI crops: top_card `{list(ROIS['top_card'])}`, hand `{list(ROIS['hand'])}`; upscaled to 1024 long edge with `phase1.imageops.prepare`.")
    md.append("")
    md.append("## Verdict")
    md.append("")
    md.append(f"**{verdict}** — can ROI cropping rescue local Qwen3-VL-4B?")
    md.append("")
    md.append(f"- Top card strict accuracy: **{pct(m['top_card_accuracy'])}** ({m['top_card_correct']}/{m['top_card_scored']}; all-GT denominator {pct(m['top_card_accuracy_all_gt_denominator'])}, unparsed counted wrong)")
    md.append(f"- Hand exact (key cards): **{pct(m['key_hand_cards_exact_accuracy'])}** ({m['key_hand_cards_correct']}/{m['key_hand_cards_scored']}; all-GT denominator {pct(m['key_hand_cards_exact_accuracy_all_gt_denominator'])})")
    md.append(f"- Hand count: **{pct(m['hand_count_accuracy'])}** ({m['hand_count_correct']}/{m['hand_count_scored']}; all-GT denominator {pct(m['hand_count_accuracy_all_gt_denominator'])})")
    md.append(f"- Rationale: {summary['verdict']['rationale']}")
    md.append("")
    md.append("## Strict metrics (same normalization/definite口径 as phase1/report.py probe)")
    md.append("")
    md.append("| Metric | Strict acc. (scored n) | All-GT denominator |")
    md.append("|:--|--:|--:|")
    md.append(f"| Top card exact (parse rate {pct(m['top_card_parse_rate'])}) | **{pct(m['top_card_accuracy'])}** ({m['top_card_correct']}/{m['top_card_scored']}) | {pct(m['top_card_accuracy_all_gt_denominator'])} ({m['top_card_scored_all_gt']}) |")
    md.append(f"| Hand count (parse rate {pct(m['hand_parse_rate'])}) | **{pct(m['hand_count_accuracy'])}** ({m['hand_count_correct']}/{m['hand_count_scored']}) | {pct(m['hand_count_accuracy_all_gt_denominator'])} ({m['hand_count_scored_all_gt']}) |")
    md.append(f"| Key hand exact multiset | **{pct(m['key_hand_cards_exact_accuracy'])}** ({m['key_hand_cards_correct']}/{m['key_hand_cards_scored']}) | {pct(m['key_hand_cards_exact_accuracy_all_gt_denominator'])} ({m['key_hand_cards_scored_all_gt']}) |")
    md.append(f"| Key hand mean recall / precision | {pct(m['key_hand_cards_mean_recall'])} / {pct(m['key_hand_cards_mean_precision'])} | - |")
    md.append("")
    md.append("Strict column counts only parsed responses, matching `_probe_metrics_rows` in `phase1/report.py`; the all-GT column additionally counts parse failures as wrong so a low parse rate cannot inflate accuracy.")
    md.append("")
    md.append("### Key-hand exact by hand-count bucket (all-GT denominator)")
    md.append("")
    md.append("| Bucket | n | Exact | Hand count ok |")
    md.append("|:--|--:|--:|--:|")
    for b, v in sorted(by_bucket.items()):
        md.append(f"| {b} | {v['n']} | {v['exact']}/{v['n']} | {v['hc_ok']}/{v['hc_n']} |")
    md.append("")
    md.append("## Latency (wall ms per request, local server, warm)")
    md.append("")
    md.append("| Arm | N | P50 ms | P95 ms | P99 ms | Max ms | Mean ms |")
    md.append("|:--|--:|--:|--:|--:|--:|--:|")
    for label, l in (("Top-card ROI request", lat["top_card_wall_ms"]),
                     ("Hand ROI request", lat["hand_wall_ms"]),
                     ("Combined per image (top+hand sequential)", lat["combined_per_image_wall_ms"])):
        md.append(f"| {label} | {l['n']} | {l['p50_ms']:.1f} | {l['p95_ms']:.1f} | {l['p99_ms']:.1f} | {l['max_ms']:.1f} | {l['mean_ms']:.1f} |")
    md.append("")
    md.append("## Top-card errors on scored GT")
    md.append("")
    md.append("| Image | GT | Pred | Raw response |")
    md.append("|:--|:--|:--|:--|")
    for e in summary["diagnostics"]["top_card_errors"]:
        md.append(f"| {e['image_id']} | {e['gt']} | {e['pred']} | `{str(e['raw']).replace('|', '/')[:120]}` |")
    md.append("")
    md.append("## Key-hand exact errors (all-GT denominator)")
    md.append("")
    md.append("| Image | GT count | Pred count | GT cards | Pred cards |")
    md.append("|:--|--:|--:|:--|:--|")
    for e in summary["diagnostics"]["key_hand_errors"]:
        md.append(f"| {e['image_id']} | {e['gt_count']} | {e['pred_count']} | {', '.join(e['gt_cards'])} | {e['pred_cards']} |")
    md.append("")
    md.append("## Image-prep / server notes")
    md.append("")
    md.append(f"- Prep: {summary['metadata']['image_prep']}")
    md.append(f"- Warmup requests (excluded from scored rows): {json.dumps(warmup, ensure_ascii=False)}")
    md.append("- Server was already online and was used read-only; no service start/stop/config change and no external paid API call was made.")
    if not health_ok:
        md.append(f"- Offline startup command (for manual use): `{START_CMD}`")
    md.append("")
    (RUN_DIR / "report.md").write_text("\n".join(md), encoding="utf-8")

    ann_sha_after = sha256_file(ANN_PATH)
    if ann_sha_after != ann_sha_before or ann_sha_after != EXPECTED_ANN_SHA256:
        print("ERROR: annotation hash changed!", file=sys.stderr)
        return 2
    print(json.dumps({
        "run_dir": str(RUN_DIR.relative_to(ROOT)),
        "top_card": f"{m['top_card_correct']}/{m['top_card_scored']} strict; all-GT {m['top_card_correct']}/{m['top_card_scored_all_gt']}",
        "hand_count": f"{m['hand_count_correct']}/{m['hand_count_scored']}",
        "key_hand_exact": f"{m['key_hand_cards_correct']}/{m['key_hand_cards_scored']} strict; all-GT {m['key_hand_cards_correct']}/{m['key_hand_cards_scored_all_gt']}",
        "parse_rates": {"top": m["top_card_parse_rate"], "hand": m["hand_parse_rate"]},
        "latency_p50_p95_ms": {
            "top": [lat["top_card_wall_ms"]["p50_ms"], lat["top_card_wall_ms"]["p95_ms"]],
            "hand": [lat["hand_wall_ms"]["p50_ms"], lat["hand_wall_ms"]["p95_ms"]],
            "combined": [lat["combined_per_image_wall_ms"]["p50_ms"], lat["combined_per_image_wall_ms"]["p95_ms"]],
        },
        "verdict": verdict,
        "annotation_sha_ok": ann_sha_after == EXPECTED_ANN_SHA256,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
