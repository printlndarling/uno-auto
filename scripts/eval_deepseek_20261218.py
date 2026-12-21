#!/usr/bin/env python3
"""Offline DeepSeek vision evaluation on the 43 human-annotated UNO screenshots.

Uses the gateway Responses API with reasoning.effort=none (verified to produce
reasoning_tokens=0; chat-completions path was observed to keep reasoning on).
One-shot, no automatic retries.  Stops before any call would breach the
approval budget ($4 soft stop / $5 hard cap).  Writes only to a new run dir;
never modifies screenshots, annotations, protocol/parser, or prior runs.
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.phase1.annotations import load as load_annotations  # noqa: E402
from legacy.phase1.config import load_config  # noqa: E402
from legacy.phase1.protocol import parse_action, map_to_crop  # noqa: E402
from legacy.phase1.report import evaluate_row  # noqa: E402
from legacy.phase1.tuned_prompts import get_prompt_set  # noqa: E402

RUN_ID = "game_duo_deepseek_v4flash_20261218_v1"
RUN_DIR = ROOT / "runs" / RUN_ID
BASE_URL = os.environ.get("MAGPIE_BASE_URL", "http://127.0.0.1:3425").rstrip("/")
MODEL = os.environ.get("MAGPIE_MODEL", "commandcode/deepseek/deepseek-v4.1-flash-fast")
SESSION_ID = "uno-deepseek-eval-20261218-v1"
BUDGET_STOP_USD = 4.0
BUDGET_HARD_USD = 5.0
# Conservative official DeepSeek Flash peak rates (USD / token) for budget guard.
OFFICIAL_IN_MISS_PER_TOK = 0.30 / 1_000_000
OFFICIAL_IN_HIT_PER_TOK = 0.006 / 1_000_000
OFFICIAL_OUT_PER_TOK = 1.20 / 1_000_000
GATEWAY_IN_MISS_PER_TOK = 0.16 / 1_000_000
GATEWAY_IN_HIT_PER_TOK = 0.016 / 1_000_000
GATEWAY_OUT_PER_TOK = 0.58 / 1_000_000
WORST_NEXT_OFFICIAL_USD = 8000 * OFFICIAL_IN_MISS_PER_TOK + 512 * OFFICIAL_OUT_PER_TOK
ARMS = [
    ("action_tuned", "tuned", "action"),
    ("probe_tuned", "tuned", "probe"),
    ("action_v150", "v150", "action"),
    ("probe_v150", "v150", "probe"),
]
USER_INSTRUCTION = "请分析这张安卓 UNO 游戏截图，并严格按系统提示只输出一个动作。"
PROBE_INSTRUCTION = "请输出 JSON："


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def append_jsonl(p: Path, row: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def normalize_usage(raw: dict | None) -> dict:
    """Normalize Responses API usage to OpenAI chat-like keys for cost/reporting."""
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
    details = u.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0)
    uncached = max(0, prompt - cached)
    cgw = (uncached * GATEWAY_IN_MISS_PER_TOK + cached * GATEWAY_IN_HIT_PER_TOK
           + completion * GATEWAY_OUT_PER_TOK)
    cof = (uncached * OFFICIAL_IN_MISS_PER_TOK + cached * OFFICIAL_IN_HIT_PER_TOK
           + completion * OFFICIAL_OUT_PER_TOK)
    return {
        "gateway_cost_usd": round(cgw, 8),
        "official_peak_cost_usd": round(cof, 8),
        "cached_prompt_tokens": cached,
        "uncached_prompt_tokens": uncached,
        "reasoning_tokens": int(((u.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0),
    }


def parse_probe(text: str) -> dict | None:
    import re
    s = (text or "").strip().strip("`").strip()
    m = re.search(r"\{.*\}", s, re.DOTALL)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None


def build_headers() -> dict:
    key = os.environ.get("MAGPIE_API_KEY")
    if not key:
        raise SystemExit("MAGPIE_API_KEY is not set")
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "X-Magpie-Session": SESSION_ID,
    }


def make_payload(image_bytes: bytes, system_prompt: str, user_text: str, kind: str) -> dict:
    data_uri = "data:image/png;base64," + base64.b64encode(image_bytes).decode("ascii")
    return {
        "model": MODEL,
        "instructions": system_prompt,
        "input": [{"role": "user", "content": [
            {"type": "input_text", "text": user_text},
            {"type": "input_image", "image_url": data_uri, "detail": "high"},
        ]}],
        "temperature": 0.0,
        "top_p": 1.0,
        "max_output_tokens": 32 if kind == "action" else 512,
        "stream": True,
        "reasoning": {"effort": "none"},
        "store": False,
    }


def stream_responses(session: requests.Session, payload: dict, raw_path: Path, kind: str) -> dict:
    """Perform exactly one HTTP request to /v1/responses, stream it, save raw SSE."""
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    t0_perf = time.perf_counter()
    t0_wall = now_iso()
    result: dict[str, Any] = {
        "started_at": t0_wall, "http_status": None, "error": None,
        "content": "", "reasoning_content": "", "finish_reason": "",
        "usage": {}, "raw_usage": {}, "model_returned": "", "response_id": "",
        "response_status": "", "incomplete_details": None,
        "raw_path": raw_path.relative_to(ROOT).as_posix(),
        "raw_sha256": None, "raw_bytes": 0, "chunks": 0,
        "content_chunks": 0, "reasoning_chunks": 0, "sse_events": 0,
    }
    raw_buf = bytearray()
    line_buf = b""
    accumulated = ""
    t_first_chunk = None
    t_first_content = None
    t_first_reasoning = None
    t_first_protocol_match = None
    t_first_valid_action = None
    action_events_checked = 0

    def process_line(line: bytes, t_now: float) -> None:
        nonlocal accumulated, t_first_protocol_match, t_first_valid_action
        nonlocal t_first_content, t_first_reasoning, action_events_checked
        s = line.strip()
        if not s.startswith(b"data:"):
            return
        data = s[5:].strip()
        if not data or data == b"[DONE]":
            return
        try:
            obj = json.loads(data.decode("utf-8"))
        except Exception:
            result["sse_parse_errors"] = result.get("sse_parse_errors", 0) + 1
            return
        if not isinstance(obj, dict):
            return
        result["sse_events"] += 1
        etype = obj.get("type")
        resp = obj.get("response") if isinstance(obj.get("response"), dict) else None
        if resp:
            if resp.get("id"):
                result["response_id"] = str(resp.get("id"))
            if resp.get("model"):
                result["model_returned"] = str(resp.get("model"))
            if resp.get("status"):
                result["response_status"] = str(resp.get("status"))
            if resp.get("incomplete_details"):
                result["incomplete_details"] = resp.get("incomplete_details")
            if resp.get("usage"):
                result["raw_usage"] = resp.get("usage") or {}
                result["usage"] = normalize_usage(result["raw_usage"])
            if etype == "response.completed" and not result["content"] and isinstance(resp.get("output"), list):
                # fallback if no delta events were seen
                texts = []
                for item in resp.get("output") or []:
                    for part in (item.get("content") or []) if isinstance(item, dict) else []:
                        if isinstance(part, dict) and part.get("type") == "output_text" and part.get("text"):
                            texts.append(part.get("text"))
                if texts:
                    result["content"] = "".join(texts)
                    accumulated = result["content"]
        if etype == "response.output_text.delta":
            c = obj.get("delta")
            if isinstance(c, str) and c:
                result["content"] += c
                result["content_chunks"] += 1
                accumulated += c
                if t_first_content is None:
                    t_first_content = t_now
                if kind == "action":
                    action_events_checked += 1
                    act = parse_action(accumulated)
                    if (not act.note) and t_first_protocol_match is None:
                        t_first_protocol_match = t_now
                    if ("\n" in accumulated or "\r" in accumulated) and t_first_valid_action is None:
                        first_line = accumulated.splitlines()[0] if accumulated.splitlines() else ""
                        if first_line.strip():
                            act2 = parse_action(first_line)
                            if not act2.note:
                                t_first_valid_action = t_now
        elif etype in ("response.reasoning_text.delta", "response.reasoning_summary_text.delta"):
            c = obj.get("delta")
            if isinstance(c, str) and c:
                result["reasoning_content"] += c
                result["reasoning_chunks"] += 1
                if t_first_reasoning is None:
                    t_first_reasoning = t_now
        elif etype in ("response.failed", "response.incomplete", "error"):
            if etype == "error":
                result["error"] = f"stream_error: {obj}"
            elif etype == "response.failed":
                result["error"] = f"response_failed: {resp.get('error') if resp else obj}"
            elif etype == "response.incomplete":
                result["finish_reason"] = "incomplete"
                result["incomplete_details"] = resp.get("incomplete_details") if resp else obj.get("incomplete_details")

    try:
        resp = session.post(
            BASE_URL + "/v1/responses",
            headers=build_headers(),
            json=payload,
            stream=True,
            timeout=(15, 180),
        )
        result["http_status"] = resp.status_code
        t_headers = time.perf_counter()
        result["headers_ms"] = round((t_headers - t0_perf) * 1000.0, 2)
        result["response_headers"] = {
            k: v for k, v in resp.headers.items()
            if k.lower().startswith("x-magpie") or k.lower() in ("content-type", "date", "server")
        }
        if resp.status_code != 200:
            body = resp.content
            raw_buf.extend(body)
            result["error"] = f"http_{resp.status_code}: {body[:1000].decode('utf-8', 'replace')}"
            result["body_preview"] = body[:2000].decode("utf-8", "replace")
        else:
            for chunk in resp.iter_content(chunk_size=64, decode_unicode=False):
                if not chunk:
                    continue
                t_now = time.perf_counter()
                if t_first_chunk is None:
                    t_first_chunk = t_now
                raw_buf.extend(chunk)
                result["chunks"] += 1
                line_buf += chunk
                while b"\n" in line_buf:
                    line, line_buf = line_buf.split(b"\n", 1)
                    process_line(line, t_now)
            if line_buf.strip():
                process_line(line_buf, time.perf_counter())
            if not result["finish_reason"] and result.get("response_status"):
                result["finish_reason"] = result["response_status"]
            if result.get("response_status") == "incomplete":
                result["finish_reason"] = "incomplete"
        resp.close()
        t_end = time.perf_counter()
        result["completed_at"] = now_iso()
        result["total_ms"] = round((t_end - t0_perf) * 1000.0, 2)
        result["first_chunk_ms"] = round((t_first_chunk - t0_perf) * 1000.0, 2) if t_first_chunk else None
        result["ttft_content_ms"] = round((t_first_content - t0_perf) * 1000.0, 2) if t_first_content else None
        result["first_reasoning_ms"] = round((t_first_reasoning - t0_perf) * 1000.0, 2) if t_first_reasoning else None
        result["first_protocol_match_ms"] = round((t_first_protocol_match - t0_perf) * 1000.0, 2) if t_first_protocol_match else None
        if kind == "action":
            if t_first_valid_action is None and result["content"].strip():
                act_end = parse_action(result["content"])
                if not act_end.note:
                    t_first_valid_action = t_end
            result["first_valid_action_ms"] = round((t_first_valid_action - t0_perf) * 1000.0, 2) if t_first_valid_action else None
        else:
            result["first_valid_action_ms"] = None
    except Exception as exc:  # network timeout etc: record and stop; never retry
        t_end = time.perf_counter()
        result["completed_at"] = now_iso()
        result["total_ms"] = round((t_end - t0_perf) * 1000.0, 2)
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["first_chunk_ms"] = round((t_first_chunk - t0_perf) * 1000.0, 2) if t_first_chunk else None
        result["ttft_content_ms"] = round((t_first_content - t0_perf) * 1000.0, 2) if t_first_content else None
        result["first_reasoning_ms"] = round((t_first_reasoning - t0_perf) * 1000.0, 2) if t_first_reasoning else None
        result["first_protocol_match_ms"] = round((t_first_protocol_match - t0_perf) * 1000.0, 2) if t_first_protocol_match else None
        result["first_valid_action_ms"] = round((t_first_valid_action - t0_perf) * 1000.0, 2) if t_first_valid_action else None

    raw = bytes(raw_buf)
    raw_path.write_bytes(raw)
    result["raw_sha256"] = sha256_bytes(raw)
    result["raw_bytes"] = len(raw)
    result["action_events_checked"] = action_events_checked
    result["content"] = result["content"].strip()
    result["reasoning_content"] = result["reasoning_content"].strip()
    result.update(calc_costs(result.get("usage")))
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-calls", type=int, default=0, help="0 = run all remaining jobs")
    ap.add_argument("--only", default="", help="optional arm:image_id single job override")
    args = ap.parse_args()

    if not os.environ.get("MAGPIE_API_KEY"):
        raise SystemExit("MAGPIE_API_KEY env var required (value not logged)")
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    raw_dir = RUN_DIR / "raw"
    raw_dir.mkdir(exist_ok=True)
    req_path = RUN_DIR / "requests.jsonl"
    existing = load_jsonl(req_path)
    done_keys = {(r.get("arm"), r.get("image_id")) for r in existing if r.get("status") == "completed"}
    preflight_summary_path = RUN_DIR / "preflight" / "preflight_summary.json"
    preflight_base_gw = 0.0
    preflight_base_off = 0.0
    preflight_info = None
    if preflight_summary_path.exists():
        preflight_info = json.loads(preflight_summary_path.read_text(encoding="utf-8"))
        preflight_base_gw = float(preflight_info.get("gateway_cost_usd") or 0)
        preflight_base_off = float(preflight_info.get("official_peak_cost_usd") or 0)

    cfg = load_config(ROOT / "config" / "phase1.toml")
    ann_path = ROOT / "data" / "annotations" / "annotations.jsonl"
    ann_records = load_annotations(ann_path)
    anns = {r["image_id"]: r for r in ann_records}
    image_ids = [r["image_id"] for r in sorted(ann_records, key=lambda x: x["image_id"])]
    prompts = {"tuned": get_prompt_set("tuned", "duo"), "v150": get_prompt_set("v150", "duo")}

    for ver, ps in prompts.items():
        (RUN_DIR / f"system_prompt_{ver}.txt").write_text(ps["system"], encoding="utf-8")
        (RUN_DIR / f"probe_prompt_{ver}.txt").write_text(ps["probe"], encoding="utf-8")
    manifest = {
        "run_id": RUN_ID, "generated_at": now_iso(), "base_url": BASE_URL, "model": MODEL,
        "endpoint": "/v1/responses",
        "session_header": SESSION_ID,
        "api_key_env": "MAGPIE_API_KEY", "api_key_logged": False,
        "budget_soft_stop_usd": BUDGET_STOP_USD, "budget_hard_cap_usd": BUDGET_HARD_USD,
        "no_auto_retry": True,
        "preflight_record": preflight_info,
        "annotations_path": ann_path.relative_to(ROOT).as_posix(),
        "annotations_sha256": sha256_file(ann_path),
        "n_images": len(image_ids),
        "human_annotated": sum(1 for r in ann_records if r.get("annotated_by") == "human"),
        "screenshots": [{
            "image_id": i, "path": anns[i]["image_path"], "sha256": sha256_file(ROOT / anns[i]["image_path"]),
            "bytes": (ROOT / anns[i]["image_path"]).stat().st_size,
        } for i in image_ids],
        "prompts": {v: {
            "system_sha256": ps["system_sha256"], "probe_sha256": ps["probe_sha256"],
        } for v, ps in prompts.items()},
        "arms": [{"arm": a, "prompt_version": v, "kind": k} for a, v, k in ARMS],
        "request_params": {
            "endpoint": "/v1/responses", "stream": True,
            "temperature": 0.0, "top_p": 1.0,
            "max_output_tokens_action": 32, "max_output_tokens_probe": 512,
            "reasoning": {"effort": "none"},
            "image_input": "data:image/png;base64, original PNG, input_image.detail=high",
            "instructions": "system prompt verbatim",
            "store": False,
        },
        "pricing": {
            "gateway_per_token_usd": {"input_miss": GATEWAY_IN_MISS_PER_TOK, "input_hit": GATEWAY_IN_HIT_PER_TOK, "output": GATEWAY_OUT_PER_TOK},
            "official_peak_per_token_usd": {"input_miss": OFFICIAL_IN_MISS_PER_TOK, "input_hit": OFFICIAL_IN_HIT_PER_TOK, "output": OFFICIAL_OUT_PER_TOK},
        },
        "script_sha256": sha256_file(Path(__file__)),
    }
    try:
        s0 = requests.Session(); s0.trust_env = False
        r = s0.get(BASE_URL + "/v1/models", headers={"Authorization": f"Bearer {os.environ['MAGPIE_API_KEY']}"}, timeout=10)
        manifest["gateway_models_at_start"] = r.json() if r.status_code == 200 else {"status": r.status_code, "body": r.text[:1000]}
    except Exception as exc:
        manifest["gateway_models_at_start"] = {"error": str(exc)}
    (RUN_DIR / "run_metadata.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (RUN_DIR / "eval_script.py").write_text(Path(__file__).read_text(encoding="utf-8"), encoding="utf-8")

    session = requests.Session()
    session.trust_env = False
    adapter = HTTPAdapter(max_retries=0)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    completed_rows = list(existing)
    total_gw = preflight_base_gw + sum(float(r.get("gateway_cost_usd") or 0) for r in completed_rows)
    total_off = preflight_base_off + sum(float(r.get("official_peak_cost_usd") or 0) for r in completed_rows)
    calls_made = 0
    stopped_reason = None
    incident_rows = []

    def all_jobs():
        if args.only:
            arm, iid = args.only.split(":", 1)
            return [(arm, iid)]
        out = []
        for arm, ver, kind in ARMS:
            for iid in image_ids:
                out.append((arm, iid))
        return out

    arm_meta = {a: (v, k) for a, v, k in ARMS}
    for arm, iid in all_jobs():
        if arm not in arm_meta or iid not in anns:
            raise SystemExit(f"bad job {arm}:{iid}")
        if (arm, iid) in done_keys:
            continue
        peak = max(total_gw, total_off)
        if peak >= BUDGET_STOP_USD:
            stopped_reason = f"soft_stop_reached_{peak:.6f}_usd"
            break
        if peak + WORST_NEXT_OFFICIAL_USD > BUDGET_HARD_USD:
            stopped_reason = f"hard_cap_guard_{peak:.6f}_usd"
            break
        if args.max_calls and calls_made >= args.max_calls:
            stopped_reason = f"max_calls_{args.max_calls}_reached"
            break

        ver, kind = arm_meta[arm]
        rec = anns[iid]
        image_bytes = (ROOT / rec["image_path"]).read_bytes()
        system_prompt = prompts[ver]["system"] if kind == "action" else prompts[ver]["probe"]
        user_text = USER_INSTRUCTION if kind == "action" else PROBE_INSTRUCTION
        payload = make_payload(image_bytes, system_prompt, user_text, kind)
        raw_path = raw_dir / f"{arm}__{iid}.sse"
        res = stream_responses(session, payload, raw_path, kind)
        calls_made += 1

        reasoning_tokens = int(res.get("reasoning_tokens") or 0)
        if res.get("error") is None and reasoning_tokens > 0:
            res["error"] = f"thinking_not_disabled: reasoning_tokens={reasoning_tokens}"

        row: dict[str, Any] = {
            "call_index": len(completed_rows) + 1,
            "arm": arm, "prompt_version": ver, "kind": kind, "image_id": iid,
            "image_path": rec["image_path"], "image_sha256": sha256_bytes(image_bytes),
            "image_bytes": len(image_bytes),
            "status": "completed" if res.get("error") is None else "error",
            "started_at": res.get("started_at"), "completed_at": res.get("completed_at"),
            "http_status": res.get("http_status"),
            "headers_ms": res.get("headers_ms"),
            "first_chunk_ms": res.get("first_chunk_ms"),
            "ttft_content_ms": res.get("ttft_content_ms"),
            "first_reasoning_ms": res.get("first_reasoning_ms"),
            "first_protocol_match_ms": res.get("first_protocol_match_ms"),
            "first_valid_action_ms": res.get("first_valid_action_ms"),
            "total_ms": res.get("total_ms"),
            "chunks": res.get("chunks"), "content_chunks": res.get("content_chunks"),
            "reasoning_chunks": res.get("reasoning_chunks"), "sse_events": res.get("sse_events"),
            "reasoning_content": res.get("reasoning_content"),
            "finish_reason": res.get("finish_reason"), "response_status": res.get("response_status"),
            "incomplete_details": res.get("incomplete_details"),
            "raw_path": res.get("raw_path"), "raw_sha256": res.get("raw_sha256"), "raw_bytes": res.get("raw_bytes"),
            "response_id": res.get("response_id"), "model_returned": res.get("model_returned"),
            "response_headers": res.get("response_headers", {}),
            "usage": res.get("usage", {}), "raw_usage": res.get("raw_usage", {}),
            "cached_prompt_tokens": res.get("cached_prompt_tokens", 0),
            "uncached_prompt_tokens": res.get("uncached_prompt_tokens", 0),
            "reasoning_tokens": reasoning_tokens,
            "gateway_cost_usd": res.get("gateway_cost_usd", 0.0),
            "official_peak_cost_usd": res.get("official_peak_cost_usd", 0.0),
            "budget_guard_before": {"cum_gateway_usd": round(total_gw, 8), "cum_official_usd": round(total_off, 8)},
            "error": res.get("error"),
            "content": res.get("content", ""),
        }
        if res.get("error"):
            row["response_body_preview"] = res.get("body_preview")
        if kind == "action":
            action = parse_action(res.get("content", ""), cfg.fence)
            row.update({
                "action": action.as_dict(),
                "action_kind": action.kind,
                "x_norm": action.x_norm, "y_norm": action.y_norm, "color": action.color,
                "parse_note": action.note,
                "x_crop": None, "y_crop": None, "x_screen": None, "y_screen": None,
            })
            if action.has_coords:
                cw, ch = rec.get("crop_size", [1706, 960])
                xc, yc = map_to_crop(action.x_norm, action.y_norm, cw, ch)
                row["x_crop"], row["y_crop"] = xc, yc
                origin = rec.get("screen_origin") or [0, 0]
                row["x_screen"], row["y_screen"] = int(origin[0]) + xc, int(origin[1]) + yc
            row.update(evaluate_row(row, rec))
        else:
            parsed = parse_probe(res.get("content", ""))
            row["probe_parsed"] = parsed is not None
            row["probe"] = parsed
            if res.get("error"):
                row["probe_parsed"] = False
        total_gw += float(row["gateway_cost_usd"] or 0)
        total_off += float(row["official_peak_cost_usd"] or 0)
        row["cum_gateway_cost_usd"] = round(total_gw, 8)
        row["cum_official_peak_cost_usd"] = round(total_off, 8)
        append_jsonl(req_path, row)
        completed_rows.append(row)
        print(json.dumps({
            "n": len(completed_rows), "arm": arm, "image_id": iid, "http": row["http_status"],
            "total_ms": row["total_ms"], "ttft_ms": row["ttft_content_ms"],
            "prompt_tokens": row["usage"].get("prompt_tokens"), "completion_tokens": row["usage"].get("completion_tokens"),
            "reasoning_tokens": row["reasoning_tokens"],
            "content": row["content"][:120], "cost_gw": row["gateway_cost_usd"],
            "cum_gw": round(total_gw, 6), "cum_official": round(total_off, 6),
            "error": row["error"],
        }, ensure_ascii=False), flush=True)
        if res.get("error"):
            incident_rows.append({"arm": arm, "image_id": iid, "error": res.get("error")})
            stopped_reason = f"request_error_stop:{str(res.get('error'))[:120]}"
            break

    status = {
        "updated_at": now_iso(), "run_id": RUN_ID,
        "n_rows": len(completed_rows),
        "n_completed": sum(1 for r in completed_rows if r.get("status") == "completed"),
        "n_errors": sum(1 for r in completed_rows if r.get("status") != "completed"),
        "calls_this_invocation": calls_made,
        "cum_gateway_cost_usd": round(total_gw, 8),
        "cum_official_peak_cost_usd": round(total_off, 8),
        "preflight_base_gateway_usd": preflight_base_gw,
        "preflight_base_official_usd": preflight_base_off,
        "budget_soft_stop_usd": BUDGET_STOP_USD, "budget_hard_cap_usd": BUDGET_HARD_USD,
        "stopped_reason": stopped_reason,
        "incidents": incident_rows,
        "completed_keys": sorted(f"{r['arm']}:{r['image_id']}" for r in completed_rows if r.get("status") == "completed"),
    }
    (RUN_DIR / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False), flush=True)
    return 0 if not incident_rows else 2


if __name__ == "__main__":
    raise SystemExit(main())
