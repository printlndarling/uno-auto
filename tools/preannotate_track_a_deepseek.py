#!/usr/bin/env python3
"""Track A v1 full pre-annotation draft using DeepSeek Flash via the local Magpie gateway.

Reads M1 triage metrics (read-only) and captured PNGs (read-only), sends each
frame once to the Responses API with thinking disabled, and writes:
  * runs/m1_deepseek_full_20261218/requests.jsonl  (per-request audit log)
  * runs/m1_deepseek_full_20261218/raw/*.sse       (raw streamed responses)
  * runs/m1_deepseek_full_20261218/draft_deepseek_full_v1.jsonl (schema-valid
    draft_model records; NEVER written to human GT annotations)
  * runs/m1_deepseek_full_20261218/run_metadata.json / summary.json

The script is resumable: completed image_ids in requests.jsonl are skipped.
Geometry (hand_slots visible/clickable boxes) comes from the frozen
hand_slot_cv_spike output in M1 metrics; semantic fields come from DeepSeek.
"""
from __future__ import annotations

import argparse
import base64
import codecs
import concurrent.futures
import datetime as _dt
import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402

RUN_ID = "m1_deepseek_full_20261218"
RUN_DIR = ROOT / "runs" / RUN_ID
CAPTURES = ROOT / "data" / "captures_track_a_v1"
M1_DIR = ROOT / "runs" / "m1_triage_20261218"
M1_METRICS = M1_DIR / "metrics" / "per_frame.jsonl"
M1_SELECTED = M1_DIR / "selected_keyframes.json"
FROZEN_ANN = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_FROZEN_SHA = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"

BASE_URL = os.environ.get("MAGPIE_BASE_URL", "http://127.0.0.1:3425").rstrip("/")
MODEL = os.environ.get("MAGPIE_MODEL", "commandcode/deepseek/deepseek-v4.1-flash-fast")
ENDPOINT = "/v1/responses"
SESSION_ID = "uno-track-a-prelabel-20261218-v1"

# Historical pricing refs from docs/DEEPSEEK_VISION_EVAL_20261218.md (budget guard only).
OFFICIAL_IN_MISS_PER_TOK = 0.30 / 1_000_000
OFFICIAL_IN_HIT_PER_TOK = 0.006 / 1_000_000
OFFICIAL_OUT_PER_TOK = 1.20 / 1_000_000
GATEWAY_IN_MISS_PER_TOK = 0.16 / 1_000_000
GATEWAY_IN_HIT_PER_TOK = 0.016 / 1_000_000
GATEWAY_OUT_PER_TOK = 0.58 / 1_000_000

SYSTEM_PROMPT = """你是安卓 UNO 对局截图的结构化视觉标注器。只识别画面事实，不做决策、不输出动作指令。
只输出一个完整、闭合的 JSON 对象，不要 Markdown、不要解释、不要在 JSON 前后输出任何文字：
{"scene":"...","effective_color":"...","turn_owner":"...","countdown_s":数字或null,"top_card":{"color":"...","symbol":"..."},"hand_cards":[{"color":"...","symbol":"..."}]}

字段与取值规则：
- scene 只能从以下选一个：normal（稳定普通对局）、color_select（四色选色框）、draw_result（抽牌/摸牌结果或保留/打出弹窗）、challenge_prompt（+4质疑弹窗）、multi_reveal（中央展示多张牌）、animation（飞牌/特效/过渡动画/UNO大字/禁止动画）、round_end（结算/排行/胜利/点击跳过/大厅菜单）、other（其他特殊界面）、plus2_stack（+2叠加）、uno_two_cards（己方剩2张UNO状态）。动画/飞牌帧优先 animation；明确弹窗优先对应弹窗。
- effective_color：桌面当前有效颜色，来自中央光环/箭头/颜色指示，不是顶牌固有颜色；红=R、黄=Y、绿=G、蓝=B，看不清或结算/大厅=UNKNOWN。
- turn_owner：底部己方当前行动=self，队友=teammate，对手=opponent，不确定=unknown。
- countdown_s：左上角对局总倒计时 mm:ss 换算成整数秒；没有、结算页或大厅写 null。
- top_card：中央弃牌堆最上方一张牌的牌面；被动画/弹窗/特效遮挡或无法确定写 {"color":"UNKNOWN","symbol":"UNKNOWN"}。
- hand_cards：只列画面底部己方手牌，按从左到右一张一项；不要列顶牌、对手/队友明牌、弹窗牌或飞牌动画中移动的牌；己方手牌区为空写 []。按实际可见牌面逐张写，禁止无依据连续重复同一牌面；若某张可见但牌面被遮挡，可写 UNKNOWN 项占位，不要遗漏可见槽位。
- color 取值：红牌 R、黄牌 Y、绿牌 G、蓝牌 B；普通变色牌与+4牌=WILD；看不清=UNKNOWN。
- symbol 取值：数字用字符串 "0".."9"；禁止/跳过=skip；反转=reverse；+2=draw2；普通变色牌=wild；+4=wild4；看不清=UNKNOWN。
- 合法组合：普通牌=颜色 R/Y/G/B + 数字/skip/reverse/draw2；万能牌=颜色 WILD + symbol wild 或 wild4；任意一边不确定可写 UNKNOWN。
- 只输出一行 JSON，不要输出 code fence 或注释。"""

USER_PROMPT = "请标注这张安卓 UNO 截图，只输出 JSON。"


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_triage_module():
    spec = importlib.util.spec_from_file_location(
        "triage_m1_for_deepseek", ROOT / "tools" / "triage_captures_v1.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["triage_m1_for_deepseek"] = mod
    spec.loader.exec_module(mod)
    return mod


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def append_jsonl(p: Path, row: dict, lock: threading.Lock) -> None:
    with lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def resolve_api_key() -> tuple[str, str]:
    """Use MAGPIE_API_KEY if set, else the local Magpie caller key (never logged)."""
    env_key = os.environ.get("MAGPIE_API_KEY")
    if env_key:
        return env_key, "env:MAGPIE_API_KEY"
    p = Path.home() / ".config" / "magpie" / "caller-keys.json"
    if p.exists():
        try:
            arr = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(arr, list):
                for item in arr:
                    if isinstance(item, dict) and item.get("secret"):
                        return str(item["secret"]), "local_magpie_caller_key"
        except Exception:
            pass
    return "", "none"


def build_headers(api_key: str) -> dict:
    h = {"Content-Type": "application/json", "Accept": "text/event-stream", "X-Magpie-Session": SESSION_ID}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


def make_payload(image_bytes: bytes) -> dict:
    data_uri = "data:image/png;base64," + base64.b64encode(image_bytes).decode("ascii")
    return {
        "model": MODEL,
        "instructions": SYSTEM_PROMPT,
        "input": [{"role": "user", "content": [
            {"type": "input_text", "text": USER_PROMPT},
            {"type": "input_image", "image_url": data_uri, "detail": "high"},
        ]}],
        "temperature": 0.0,
        "top_p": 1.0,
        "max_output_tokens": 1024,
        "stream": True,
        "reasoning": {"effort": "none"},
        "store": False,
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


# Official-peak per-request reservation floor used by BudgetGuard once at
# least one response has been observed.  Historical p95 is ~$0.00058; the
# guard also tracks observed maxima with a safety factor at runtime.
MIN_REQUEST_RESERVE_USD = 0.0006
BUDGET_SAFETY_FACTOR = 1.25

_SESSION_LOCAL = threading.local()


def _build_http_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    adapter = HTTPAdapter(max_retries=0)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def get_session() -> requests.Session:
    """Return a reusable requests.Session local to the calling thread.

    Each worker thread keeps one connection-pooled Session for all requests
    instead of constructing and closing a Session per image.
    """
    session = getattr(_SESSION_LOCAL, "session", None)
    if session is None:
        session = _build_http_session()
        _SESSION_LOCAL.session = session
    return session


def close_thread_session() -> None:
    session = getattr(_SESSION_LOCAL, "session", None)
    if session is not None:
        try:
            session.close()
        finally:
            _SESSION_LOCAL.session = None


class BudgetGuard:
    """Thread-safe soft budget guard with in-flight reservations.

    The first request is serialized alone so its real cost becomes an
    observation; later concurrent requests reserve ``max(floor,
    observed_max * safety_factor)`` before starting.  Waiters re-check after
    every completion instead of racing past the budget check.
    """

    def __init__(
        self,
        budget_usd: float,
        *,
        initial_spent: float = 0.0,
        observed_max_usd: float = 0.0,
        has_observation: bool = False,
        floor_reserve_usd: float = MIN_REQUEST_RESERVE_USD,
        safety_factor: float = BUDGET_SAFETY_FACTOR,
    ) -> None:
        self.budget_usd = float(budget_usd)
        self.spent_usd = max(0.0, float(initial_spent))
        self.observed_max_usd = max(0.0, float(observed_max_usd))
        self.floor_reserve_usd = max(0.0, float(floor_reserve_usd))
        self.safety_factor = max(1.0, float(safety_factor))
        self._has_observation = bool(has_observation) or self.observed_max_usd > 0
        self._inflight = 0
        self.started = 0
        self.soft_stopped = False
        self._cond = threading.Condition()

    def _reserve_usd(self) -> float:
        return max(self.floor_reserve_usd, self.observed_max_usd * self.safety_factor)

    def acquire(self) -> bool:
        with self._cond:
            while True:
                if self.budget_usd <= 0 or self.spent_usd >= self.budget_usd:
                    self.soft_stopped = True
                    return False
                if not self._has_observation:
                    # Learn the first request's real cost before allowing
                    # concurrent traffic; this prevents startup overshoot.
                    if self._inflight == 0:
                        self._inflight = 1
                        self.started += 1
                        return True
                    self._cond.wait()
                    continue
                reserve = self._reserve_usd()
                projected = self.spent_usd + (self._inflight + 1) * reserve
                if projected <= self.budget_usd + 1e-12:
                    self._inflight += 1
                    self.started += 1
                    return True
                if self._inflight == 0:
                    self.soft_stopped = True
                    return False
                self._cond.wait()

    def release(self, actual_cost_usd: float) -> None:
        cost = max(0.0, float(actual_cost_usd or 0.0))
        with self._cond:
            if self._inflight > 0:
                self._inflight -= 1
            self.spent_usd += cost
            self._has_observation = True
            if cost > self.observed_max_usd:
                self.observed_max_usd = cost
            self._cond.notify_all()


class SSEStreamParser:
    """Incremental SSE parser that timestamps the first text delta live."""

    def __init__(self, t0: float, *, perf_counter_fn=None) -> None:
        self.t0 = t0
        self._perf_counter = perf_counter_fn or time.perf_counter
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._buf = ""
        self._finished = False
        self.content = ""
        self.reasoning = ""
        self.usage: dict = {}
        self.raw_usage: dict = {}
        self.error: str | None = None
        self.finish_reason = ""
        self.response_status = ""
        self.model_returned = ""
        self.response_id = ""
        self.ttft_ms: float | None = None

    def feed_bytes(self, chunk: bytes) -> None:
        if chunk:
            self._buf += self._decoder.decode(chunk)
            self._drain(final=False)

    def finish(self) -> tuple:
        if not self._finished:
            self._buf += self._decoder.decode(b"", final=True)
            self._drain(final=True)
            self._finished = True
        finish_reason = self.finish_reason
        if not finish_reason and self.response_status:
            finish_reason = self.response_status
        return (
            self.content,
            self.reasoning,
            self.usage,
            self.raw_usage,
            self.error,
            finish_reason,
            self.response_status,
            self.model_returned,
            self.response_id,
            self.ttft_ms,
        )

    def _drain(self, *, final: bool) -> None:
        while True:
            idx = self._buf.find("\n")
            if idx < 0:
                break
            line = self._buf[:idx]
            self._buf = self._buf[idx + 1:]
            self._process_line(line)
        if final and self._buf:
            self._process_line(self._buf)
            self._buf = ""

    def _process_line(self, line: str) -> None:
        s = line.strip()
        if not s.startswith("data:"):
            return
        data = s[5:].strip()
        if not data or data == "[DONE]":
            return
        try:
            obj = json.loads(data)
        except json.JSONDecodeError:
            return
        if not isinstance(obj, dict):
            return
        etype = obj.get("type")
        resp = obj.get("response") if isinstance(obj.get("response"), dict) else None
        if resp:
            if resp.get("id"):
                self.response_id = str(resp["id"])
            if resp.get("model"):
                self.model_returned = str(resp["model"])
            if resp.get("status"):
                self.response_status = str(resp["status"])
            if resp.get("usage"):
                self.raw_usage = resp["usage"] or {}
                self.usage = normalize_usage(self.raw_usage)
            if etype == "response.completed" and not self.content and isinstance(resp.get("output"), list):
                texts = []
                for item in resp.get("output") or []:
                    if not isinstance(item, dict):
                        continue
                    for part in item.get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "output_text" and part.get("text"):
                            texts.append(part["text"])
                if texts:
                    self.content = "".join(texts)
        if etype == "response.output_text.delta":
            c = obj.get("delta")
            if isinstance(c, str) and c:
                if self.ttft_ms is None:
                    self.ttft_ms = round((self._perf_counter() - self.t0) * 1000.0, 2)
                self.content += c
        elif etype in ("response.reasoning_text.delta", "response.reasoning_summary_text.delta"):
            c = obj.get("delta")
            if isinstance(c, str) and c:
                self.reasoning += c
        elif etype == "error":
            self.error = f"stream_error: {obj}"
        elif etype == "response.failed":
            self.error = f"response_failed: {resp.get('error') if resp else obj}"
        elif etype == "response.incomplete":
            self.finish_reason = "incomplete"


def stream_one(image_id: str, image_bytes: bytes, *, api_key: str, raw_path: Path,
               attempt: int, session: requests.Session | None = None) -> dict:
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    payload = make_payload(image_bytes)
    headers = build_headers(api_key)
    t0 = time.perf_counter()
    started = now_iso()
    raw_buf = bytearray()
    parser = SSEStreamParser(t0)
    http_status = None
    error = None
    first_chunk_ms = None
    resp = None
    http_session = session if session is not None else get_session()
    try:
        resp = http_session.post(BASE_URL + ENDPOINT, headers=headers, json=payload, stream=True, timeout=(15, 180))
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
                parser.feed_bytes(chunk)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
    (content, reasoning, usage, raw_usage, parser_error, finish_reason,
     response_status, model_returned, response_id, ttft_ms) = parser.finish()
    if error is None and parser_error is not None:
        error = parser_error

    raw_sha = hashlib.sha256(bytes(raw_buf)).hexdigest()
    raw_path.write_bytes(bytes(raw_buf))
    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    try:
        raw_rel = raw_path.relative_to(ROOT).as_posix()
    except ValueError:
        raw_rel = str(raw_path)
    return {
        "image_id": image_id,
        "attempt": attempt,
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
        "raw_path": raw_rel,
        "raw_sha256": raw_sha,
        "raw_bytes": len(raw_buf),
        **calc_costs(usage),
    }


def parse_sse_bytes(raw_buf: bytearray, t0: float) -> tuple:
    """Offline parser over already-buffered SSE bytes (kept for diagnostics)."""
    parser = SSEStreamParser(t0)
    parser.feed_bytes(bytes(raw_buf))
    return parser.finish()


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
    candidate = s[start:end + 1]
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError as exc:
        return None, f"json_decode_error: {exc}"
    if not isinstance(obj, dict):
        return None, "json_not_object"
    return obj, None


def _parse_card(item: Any) -> tuple[str, str]:
    color, symbol = "UNKNOWN", "UNKNOWN"
    if isinstance(item, str):
        return S.parse_card_label(item)
    if isinstance(item, dict):
        c = item.get("color", item.get("c"))
        sy = item.get("symbol", item.get("s"))
        if isinstance(c, str) and c.upper() == "UNKNOWN":
            c = "UNKNOWN"
        if isinstance(sy, str) and sy.lower() == "unknown":
            sy = "UNKNOWN"
        if isinstance(c, str) and isinstance(sy, str):
            color, symbol = c, sy
    if not S.valid_color_symbol_combo(color, symbol):
        return "UNKNOWN", "UNKNOWN"
    return color, symbol


def normalize_deepseek_result(raw: dict) -> dict:
    scene = raw.get("scene")
    if scene not in S.UI_SCENES:
        scene = None
    eff = raw.get("effective_color")
    if isinstance(eff, str):
        eff = eff.strip().upper()
    if eff not in S.EFFECTIVE_COLOR_VALUES:
        eff = "UNKNOWN"
    turn = raw.get("turn_owner")
    if not isinstance(turn, str) or turn not in S.TURN_OWNERS:
        turn = "unknown"
    cd = raw.get("countdown_s")
    if isinstance(cd, bool) or not isinstance(cd, (int, float)) or not (0 <= float(cd) <= 24 * 3600):
        cd = None
    else:
        cd = int(cd) if float(cd).is_integer() else float(cd)
    tc = raw.get("top_card")
    tc_color, tc_symbol = _parse_card(tc) if isinstance(tc, (dict, str)) else ("UNKNOWN", "UNKNOWN")
    hc_raw = raw.get("hand_cards")
    hand_cards: list[dict] = []
    if isinstance(hc_raw, list):
        for item in hc_raw[:30]:
            c, sy = _parse_card(item)
            hand_cards.append({"color": c, "symbol": sy})
    return {
        "scene": scene,
        "effective_color": eff,
        "turn_owner": turn,
        "countdown_s": cd,
        "top_card": {"color": tc_color, "symbol": tc_symbol},
        "hand_cards": hand_cards,
    }


def apply_deepseek_to_draft(base: dict, ds_norm: dict, *, gate_scene: str, gate_color: str,
                            cv_slots: list[dict], filtered_slots: int) -> tuple[dict, dict]:
    out = json.loads(json.dumps(base, ensure_ascii=False))
    notes: list[str] = []

    scene = ds_norm.get("scene") or (gate_scene if gate_scene in S.UI_SCENES else "other")
    out["ui_state"] = {
        "scene": scene,
        "draw_result": scene == "draw_result",
        "challenge_prompt": scene == "challenge_prompt",
        "multi_reveal": scene == "multi_reveal",
        "round_end": scene == "round_end",
        "turn_owner": ds_norm.get("turn_owner", "unknown"),
        "color_select_target": None,
    }
    ds_eff = ds_norm.get("effective_color")
    eff = ds_eff
    if eff not in S.EFFECTIVE_COLOR_VALUES or eff == "UNKNOWN":
        # Round-end/lobby has no meaningful effective color; do not inherit gate noise there.
        if scene == "round_end":
            eff = "UNKNOWN"
        else:
            eff = gate_color if gate_color in S.EFFECTIVE_COLOR_VALUES else "UNKNOWN"
    out["effective_color"] = eff
    out["countdown_s"] = ds_norm.get("countdown_s")

    tc = ds_norm.get("top_card") or {}
    out["top_card"]["color"] = tc.get("color", "UNKNOWN")
    out["top_card"]["symbol"] = tc.get("symbol", "UNKNOWN")
    top_definite = out["top_card"]["color"] != "UNKNOWN" and out["top_card"]["symbol"] != "UNKNOWN"
    if scene in ("animation", "round_end") and not top_definite:
        out["top_card"]["top_card_box"] = None
    elif out["top_card"]["top_card_box"] is None:
        roi = ((out.get("draft_meta") or {}).get("vision_gate") or {}).get("top_card_roi")
        if isinstance(roi, list) and len(roi) == 4 and (top_definite or scene in ("normal", "draw_result", "challenge_prompt", "color_select", "other")):
            out["top_card"]["top_card_box"] = [int(v) for v in roi]

    # Geometry slots: base draft already has filtered valid slots (or all slots).
    slots = out.get("hand_slots") or []
    ds_cards = ds_norm.get("hand_cards") or []
    labels_applied = False
    if len(ds_cards) == len(slots):
        for slot, card in zip(slots, ds_cards):
            slot["color"] = card["color"]
            slot["symbol"] = card["symbol"]
        labels_applied = True
    else:
        notes.append(
            f"DRAFT: DeepSeek hand_cards={len(ds_cards)} vs CV slots={len(slots)}; hand labels left UNKNOWN"
        )
    if filtered_slots:
        notes.append(f"DRAFT: filtered {filtered_slots} schema-invalid CV slot(s)")
    out["hand_count"] = len(slots)
    out["hand_cards_complete"] = False
    out["notes"] = "；".join(notes)
    out["annotated_by"] = "draft_model"
    out["draft_source"] = "deepseek_flash"
    out["human_confirmed"] = False
    out["annotated_at"] = None
    meta = out.setdefault("draft_meta", {})
    meta["prefill_note"] = (
        "DeepSeek Flash supplies scene/effective_color/turn_owner/countdown/top_card/card identities; "
        "frozen hand_slot_cv_spike supplies hand_slots geometry; drafts require human confirmation"
    )
    meta["deepseek_flash"] = {
        "raw": ds_norm,
        "hand_cards_raw": ds_norm.get("hand_cards"),
        "labels_applied_to_slots": labels_applied,
        "hand_cards_count": len(ds_cards),
        "cv_slots_count": len(slots),
        "filtered_invalid_cv_slots": filtered_slots,
        "effective_color_fallback_to_gate": (
            ds_norm.get("effective_color") in ("UNKNOWN", None)
            and out["effective_color"] != "UNKNOWN"
        ),
        "scene_fallback_to_gate": ds_norm.get("scene") is None,
    }
    meta["vision_gate"] = {
        "scene": gate_scene,
        "effective_color": gate_color,
    }
    return out, {"labels_applied": labels_applied, "hand_cards_count": len(ds_cards),
                 "cv_slots_count": len(slots), "filtered_slots": filtered_slots,
                 "notes": notes}


def prepare_base_drafts(triage_mod, rows: list[dict], selected_doc: dict) -> dict[str, dict]:
    split_plan = selected_doc.get("round_split_plan") or triage_mod.build_split_plan(
        sorted({r["round_id"] for r in rows})
    )
    bases: dict[str, dict] = {}
    for r in rows:
        cv = r.setdefault("cv", {})
        if "slot_widths_px" not in cv:
            cv["slot_widths_px"] = [int(s["visible_width_px"]) for s in cv.get("slots", [])]
        if "tiny_slot_widths_px" not in cv:
            cv["tiny_slot_widths_px"] = [w for w in cv["slot_widths_px"] if w < 20]
        split = split_plan.get(r["round_id"], "")
        base = triage_mod.build_draft_record(r, split)
        bases[r["image_id"]] = base
    return bases


def validate_and_filter_slots(base: dict, triage_mod) -> tuple[dict, int]:
    out = json.loads(json.dumps(base, ensure_ascii=False))
    valid_slots = []
    filtered = 0
    for s in out.get("hand_slots", []):
        errs = triage_mod.check_slot_schema(s)
        if errs:
            filtered += 1
            continue
        valid_slots.append(s)
    out["hand_slots"] = valid_slots
    out["hand_count"] = len(valid_slots)
    return out, filtered


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="comma-separated image_ids for preflight/subset")
    ap.add_argument("--limit", type=int, default=0, help="max requests this run (0=all remaining)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--max-attempts", type=int, default=1, help="attempts per image in one run (default 1)")
    ap.add_argument("--budget-usd", type=float, default=5.0, help="official-peak soft budget guard")
    ap.add_argument("--run-dir", type=Path, default=RUN_DIR)
    args = ap.parse_args(argv)

    before_sha = sha256_file(FROZEN_ANN)
    if before_sha != EXPECTED_FROZEN_SHA:
        raise SystemExit(f"frozen annotations.jsonl hash changed: {before_sha}")

    triage_mod = load_triage_module()
    manifest = triage_mod.load_manifest(CAPTURES)
    rows = load_jsonl(M1_METRICS)
    by_id = {r["image_id"]: r for r in rows}
    selected_doc = json.loads(M1_SELECTED.read_text(encoding="utf-8"))
    bases_all = prepare_base_drafts(triage_mod, rows, selected_doc)

    run_dir: Path = args.run_dir
    run_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = run_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    req_path = run_dir / "requests.jsonl"
    lock = threading.Lock()

    api_key, auth_source = resolve_api_key()
    # Verify gateway reachability first (read-only GET; no billable call).
    r = None
    try:
        r = get_session().get(BASE_URL + "/v1/models", headers=build_headers(api_key), timeout=10)
        models_info = {"status": r.status_code}
        if r.status_code == 200:
            models_info["model_count"] = len((r.json() or {}).get("data") or [])
    except Exception as exc:
        raise SystemExit(f"gateway unreachable: {type(exc).__name__}: {exc}")
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:
                pass

    metadata = {
        "run_id": RUN_ID,
        "generated_at": now_iso(),
        "base_url": BASE_URL,
        "endpoint": ENDPOINT,
        "model": MODEL,
        "session_header": SESSION_ID,
        "auth_source": auth_source,
        "api_key_logged": False,
        "budget_soft_stop_usd": args.budget_usd,
        "system_prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest(),
        "user_prompt": USER_PROMPT,
        "request_params": {
            "stream": True, "temperature": 0.0, "top_p": 1.0,
            "max_output_tokens": 1024, "reasoning": {"effort": "none"}, "store": False,
            "image_input": "original PNG base64 data URI, input_image.detail=high",
        },
        "pricing_refs": {
            "gateway_per_token_usd": {"input_miss": GATEWAY_IN_MISS_PER_TOK, "input_hit": GATEWAY_IN_HIT_PER_TOK, "output": GATEWAY_OUT_PER_TOK},
            "official_peak_per_token_usd": {"input_miss": OFFICIAL_IN_MISS_PER_TOK, "input_hit": OFFICIAL_IN_HIT_PER_TOK, "output": OFFICIAL_OUT_PER_TOK},
        },
        "frozen_annotations_sha256_before": before_sha,
        "gateway_models_check": models_info,
        "script_sha256": sha256_file(Path(__file__)),
    }
    (run_dir / "run_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "system_prompt.txt").write_text(SYSTEM_PROMPT, encoding="utf-8")
    (run_dir / "preannotate_script.py").write_text(Path(__file__).read_text(encoding="utf-8"), encoding="utf-8")

    existing = load_jsonl(req_path)
    completed_ids = {r["image_id"] for r in existing if r.get("status") == "completed"}
    existing_costs = [float(r.get("official_peak_cost_usd") or 0) for r in existing]
    total_official = sum(existing_costs)
    total_gateway = sum(float(r.get("gateway_cost_usd") or 0) for r in existing)
    budget_guard = BudgetGuard(
        args.budget_usd,
        initial_spent=total_official,
        observed_max_usd=max(existing_costs, default=0.0),
        has_observation=bool(existing),
    )

    wanted_ids = [str(m.get("capture_id")) for m in manifest]
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        wanted_ids = [i for i in wanted_ids if i in want]
    todo = [i for i in wanted_ids if i not in completed_ids]
    if args.limit and args.limit > 0:
        todo = todo[:args.limit]

    print(f"[prelabel] model={MODEL} base={BASE_URL} auth={auth_source} total_manifest={len(manifest)} "
          f"completed={len(completed_ids)} todo={len(todo)} concurrency={args.concurrency}", flush=True)

    # Worker: one request per image, parse/validate, append log. Retries handled inside worker.
    results_lock = threading.Lock()
    budget_stop_reported = False

    def work(image_id: str) -> dict | None:
        nonlocal total_official, total_gateway, budget_stop_reported
        if budget_guard.soft_stopped:
            return None
        m = next((x for x in manifest if x.get("capture_id") == image_id), None)
        if m is None:
            return {"image_id": image_id, "status": "unknown_image"}
        image_path = CAPTURES / m["path"]
        image_bytes = image_path.read_bytes()
        image_sha = hashlib.sha256(image_bytes).hexdigest()
        last_row = None
        for attempt in range(1, max(1, args.max_attempts) + 1):
            if not budget_guard.acquire():
                with results_lock:
                    if not budget_stop_reported:
                        budget_stop_reported = True
                        print(f"[prelabel] budget soft stop reached official=${total_official:.4f}", flush=True)
                return None
            raw_path = raw_dir / f"{image_id}.sse" if attempt == 1 else raw_dir / f"{image_id}.a{attempt}.sse"
            res = None
            try:
                res = stream_one(image_id, image_bytes, api_key=api_key, raw_path=raw_path, attempt=attempt)
                parsed, parse_err = parse_model_json(res.get("content", ""))
                if res.get("error") is None and parse_err:
                    res["error"] = parse_err
                status = "completed" if (res.get("http_status") == 200 and not res.get("error") and parsed is not None) else "error"
                row = {
                    "image_id": image_id,
                    "round_id": m.get("round_id"),
                    "burst_id": m.get("burst_id"),
                    "frame_idx": m.get("frame_idx"),
                    "image_path": m["path"],
                    "image_sha256": image_sha,
                    "image_bytes": len(image_bytes),
                    "status": status,
                    **res,
                    "parsed": parsed,
                    "parse_error": parse_err,
                }
                append_jsonl(req_path, row, results_lock)
                with results_lock:
                    total_official += float(res.get("official_peak_cost_usd") or 0)
                    total_gateway += float(res.get("gateway_cost_usd") or 0)
            finally:
                budget_guard.release(float((res or {}).get("official_peak_cost_usd") or 0))
            last_row = row
            if status == "completed":
                print(f"[prelabel] {image_id} ok {res.get('total_ms')}ms out={len(res.get('content',''))} "
                      f"official=${row.get('official_peak_cost_usd',0):.6f}", flush=True)
                return row
            print(f"[prelabel] {image_id} attempt {attempt} error={res.get('error')} http={res.get('http_status')}", flush=True)
        return last_row

    # Execute
    call_count = 0
    if args.concurrency <= 1:
        for iid in todo:
            work(iid)
            call_count += 1
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as ex:
            futs = {ex.submit(work, iid): iid for iid in todo}
            for fut in concurrent.futures.as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:
                    print(f"[prelabel] worker exception {futs[fut]}: {type(exc).__name__}: {exc}", flush=True)
                call_count += 1

    # Build/refresh drafts from all completed request rows (one per image, latest completed wins).
    all_rows = load_jsonl(req_path)
    latest: dict[str, dict] = {}
    for r in all_rows:
        if r.get("status") == "completed" and isinstance(r.get("parsed"), dict):
            prev = latest.get(r["image_id"])
            if prev is None or (r.get("completed_at") or "") >= (prev.get("completed_at") or ""):
                latest[r["image_id"]] = r

    draft_path = run_dir / "draft_deepseek_full_v1.jsonl"
    drafts: list[dict] = []
    schema_fail: list[dict] = []
    apply_stats = []
    for m in manifest:
        iid = str(m.get("capture_id"))
        if iid not in latest or iid not in bases_all:
            continue
        base, filtered = validate_and_filter_slots(bases_all[iid], triage_mod)
        r = by_id[iid]
        ds_norm = normalize_deepseek_result(latest[iid]["parsed"])
        rec, st = apply_deepseek_to_draft(
            base, ds_norm,
            gate_scene=r["gate"]["scene"],
            gate_color=r["gate"]["effective_color"],
            cv_slots=base.get("hand_slots") or [],
            filtered_slots=filtered,
        )
        m["triage"] = r.get("triage", {})
        errs = S.validate_record(rec)
        if errs:
            schema_fail.append({"image_id": iid, "errors": errs})
        rec["_meta_apply"] = st
        drafts.append(rec)
        apply_stats.append({"image_id": iid, **st})

    # Strip transient helper key before writing/validating.
    clean_drafts = []
    for rec in drafts:
        rec2 = {k: v for k, v in rec.items() if k != "_meta_apply"}
        clean_drafts.append(rec2)
        # draft_meta already captures label status; keep schema clean
    with open(draft_path, "w", encoding="utf-8") as fh:
        for rec in clean_drafts:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")

    # Summary stats
    all_valid = all(not S.validate_record(rec) for rec in clean_drafts)
    schema_errors_clean = [{"image_id": r["image_id"], "errors": S.validate_record(r)} for r in clean_drafts if S.validate_record(r)]
    scene_counts: dict[str, int] = {}
    eff_counts: dict[str, int] = {}
    top_definite = 0
    top_wild = 0
    hand_labels_applied = 0
    for rec in clean_drafts:
        scene_counts[rec["ui_state"]["scene"]] = scene_counts.get(rec["ui_state"]["scene"], 0) + 1
        eff_counts[rec["effective_color"]] = eff_counts.get(rec["effective_color"], 0) + 1
        if rec["top_card"]["color"] != "UNKNOWN" and rec["top_card"]["symbol"] != "UNKNOWN":
            top_definite += 1
        if rec["top_card"]["color"] == "WILD":
            top_wild += 1
        if rec["draft_meta"]["deepseek_flash"]["labels_applied_to_slots"]:
            hand_labels_applied += 1

    completed_rows = [r for r in all_rows if r.get("status") == "completed"]
    error_rows = [r for r in all_rows if r.get("status") != "completed"]
    latencies = sorted(float(r.get("total_ms") or 0) for r in completed_rows)
    def pct(vals, p):
        if not vals:
            return None
        return round(vals[min(len(vals) - 1, int(round((len(vals) - 1) * p)))], 1)
    summary = {
        "run_id": RUN_ID,
        "generated_at": now_iso(),
        "saved_py_script": "runs/m1_deepseek_full_20261218/preannotate_script.py",
        "model": MODEL,
        "manifest_total": len(manifest),
        "requests_logged": len(all_rows),
        "completed": len(completed_rows),
        "errors": len(error_rows),
        "drafts_written": len(clean_drafts),
        "drafts_schema_valid": sum(1 for rec in clean_drafts if not S.validate_record(rec)),
        "schema_failures": schema_errors_clean,
        "scene_counts": scene_counts,
        "effective_color_counts": eff_counts,
        "top_card_definite_rate": round(top_definite / len(clean_drafts), 4) if clean_drafts else None,
        "top_card_wild_count": top_wild,
        "hand_labels_applied_to_slots": hand_labels_applied,
        "hand_label_mismatch_or_unknown": len(clean_drafts) - hand_labels_applied,
        "latency_ms_p50": pct(latencies, 0.5),
        "latency_ms_p95": pct(latencies, 0.95),
        "gateway_cost_usd_total": round(total_gateway, 6),
        "official_peak_cost_usd_total": round(total_official, 6),
        "reasoning_tokens_nonzero": sum(1 for r in all_rows if int(r.get("reasoning_tokens") or 0) > 0),
        "draft_path": str(draft_path),
        "draft_sha256": sha256_file(draft_path) if draft_path.exists() else None,
        "annotations_sha256_before": before_sha,
        "annotations_sha256_after": sha256_file(FROZEN_ANN),
        "annotations_unchanged": sha256_file(FROZEN_ANN) == before_sha,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 72)
    print(f"DeepSeek preannotation done -> {run_dir}")
    print(f"completed={summary['completed']}/{summary['manifest_total']} drafts={summary['drafts_written']} "
          f"schema_valid={summary['drafts_schema_valid']} errors={summary['errors']}")
    print(f"scenes={scene_counts} effective={eff_counts}")
    print(f"latency P50={summary['latency_ms_p50']}ms P95={summary['latency_ms_p95']}ms "
          f"gateway=${summary['gateway_cost_usd_total']} official_peak=${summary['official_peak_cost_usd_total']}")
    print(f"annotations_unchanged={summary['annotations_unchanged']} sha={summary['annotations_sha256_after']}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
