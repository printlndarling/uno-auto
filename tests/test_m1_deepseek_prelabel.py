"""Integrity tests for the DeepSeek pre-annotation tool and optional full-run draft."""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402

RUN_DIR = ROOT / "runs" / "m1_deepseek_full_20261218"
DRAFT = RUN_DIR / "draft_deepseek_full_v1.jsonl"
REQUESTS = RUN_DIR / "requests.jsonl"
SUMMARY = RUN_DIR / "summary.json"
CAPTURES = ROOT / "data" / "captures_track_a_v1"

HAS_PRIVATE_RUN = all(
    p.exists() for p in (DRAFT, REQUESTS, SUMMARY, CAPTURES / "manifest.jsonl")
)
requires_private_run = pytest.mark.skipif(
    not HAS_PRIVATE_RUN,
    reason="DeepSeek full pre-annotation private run artifacts are not present",
)


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_preannotate():
    return _load_tool("preannotate_track_a_deepseek_unit", "tools/preannotate_track_a_deepseek.py")


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class _FakeResponse:
    def __init__(self, chunks, *, clock: _FakeClock | None = None, status_code: int = 200,
                 body: bytes = b"") -> None:
        self.chunks = chunks
        self.clock = clock
        self.status_code = status_code
        self.content = body
        self.closed = False

    def iter_content(self, chunk_size: int = 64, decode_unicode: bool = False):
        assert decode_unicode is False
        for item in self.chunks:
            if isinstance(item, tuple):
                delay, chunk = item
                if self.clock is not None:
                    self.clock.advance(delay)
            else:
                chunk = item
            yield chunk

    def close(self) -> None:
        self.closed = True


class _FakeSession:
    def __init__(self, response_factory) -> None:
        self._response_factory = response_factory
        self.posts: list[dict] = []
        self.closed = False

    def post(self, url, **kwargs):
        self.posts.append({"url": url, **kwargs})
        return self._response_factory()

    def get(self, url, **kwargs):
        self.posts.append({"url": url, **kwargs})
        return self._response_factory()

    def close(self) -> None:
        self.closed = True


def _sse_completed(content: str = '{"scene":"normal"}') -> bytes:
    obj = {
        "type": "response.completed",
        "response": {
            "id": "resp_done",
            "model": "deepseek-test",
            "status": "completed",
            "usage": {"input_tokens": 1000, "output_tokens": 10, "total_tokens": 1010},
            "output": [{"content": [{"type": "output_text", "text": content}]}],
        },
    }
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")


def test_stream_one_parses_sse_incrementally_and_records_true_ttft(tmp_path, monkeypatch):
    pre = _load_preannotate()
    clock = _FakeClock(100.0)
    monkeypatch.setattr(pre.time, "perf_counter", clock)

    created = (
        b'data: {"type":"response.created","response":'
        b'{"id":"resp_abc","model":"deepseek-test","status":"in_progress"}}\n\n'
    )
    delta_line = "data: " + json.dumps(
        {"type": "response.output_text.delta", "delta": "你好，UNO"}, ensure_ascii=False
    ) + "\n\n"
    delta_bytes = delta_line.encode("utf-8")
    # Split inside a multi-byte UTF-8 character to exercise incremental decoding.
    cut = delta_bytes.index("你".encode("utf-8")) + 1
    completed = _sse_completed("ignored because deltas already arrived")

    resp = _FakeResponse(
        [
            (0.10, created),
            (0.40, delta_bytes[:cut]),
            (0.50, delta_bytes[cut:]),
            (0.50, completed),
        ],
        clock=clock,
    )
    session = _FakeSession(lambda: resp)
    raw_path = tmp_path / "sample.sse"

    res = pre.stream_one(
        "img_1", b"png-bytes", api_key="test-key", raw_path=raw_path, attempt=1, session=session
    )

    assert res["error"] is None
    assert res["http_status"] == 200
    assert res["content"] == "你好，UNO"
    assert res["response_id"] == "resp_done"
    assert res["model_returned"] == "deepseek-test"
    assert res["response_status"] == "completed"
    assert res["finish_reason"] == "completed"
    # TTFT must be stamped when the first text delta arrives, not after EOF.
    assert res["ttft_content_ms"] == pytest.approx(1000.0, abs=1.0)
    assert res["total_ms"] == pytest.approx(1500.0, abs=1.0)
    assert res["first_chunk_ms"] == pytest.approx(100.0, abs=1.0)
    assert res["ttft_content_ms"] < res["total_ms"]
    assert res["usage"]["prompt_tokens"] == 1000
    assert res["usage"]["completion_tokens"] == 10
    assert res["official_peak_cost_usd"] > 0
    assert raw_path.read_bytes() == b"".join(
        [created, delta_bytes[:cut], delta_bytes[cut:], completed]
    )
    assert res["raw_bytes"] == raw_path.stat().st_size
    assert session.posts[0]["stream"] is True
    assert resp.closed is True
    assert session.closed is False


def test_stream_one_reuses_thread_local_http_session(tmp_path, monkeypatch):
    pre = _load_preannotate()
    pre.close_thread_session()
    created_sessions: list[_FakeSession] = []

    def fake_build_session():
        session = _FakeSession(
            lambda: _FakeResponse([(0, _sse_completed())])
        )
        created_sessions.append(session)
        return session

    monkeypatch.setattr(pre, "_build_http_session", fake_build_session)
    try:
        for i in range(2):
            res = pre.stream_one(
                f"img_{i}", b"png", api_key="k",
                raw_path=tmp_path / f"{i}.sse", attempt=1,
            )
            assert res["error"] is None
            assert res["content"] == '{"scene":"normal"}'
        assert len(created_sessions) == 1
        assert len(created_sessions[0].posts) == 2
        assert created_sessions[0].closed is False
        assert pre.get_session() is created_sessions[0]
    finally:
        pre.close_thread_session()
    assert created_sessions[0].closed is True


def test_sse_parser_handles_completed_output_and_bad_lines():
    pre = _load_preannotate()
    parser = pre.SSEStreamParser(0.0, perf_counter_fn=lambda: 5.0)
    raw = (
        b"not an sse line\n"
        b"data: {broken json\n"
        b'data: {"type":"response.created","response":{"id":"resp_1","model":"m"}}\n'
        b"data: " + json.dumps({
            "type": "response.completed",
            "response": {
                "id": "resp_1",
                "status": "completed",
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                "output": [{"content": [{"type": "output_text", "text": '{"scene":"normal"}'}]}],
            },
        }).encode("utf-8")
    )
    parser.feed_bytes(raw)
    (content, reasoning, usage, raw_usage, error, finish_reason,
     response_status, model_returned, response_id, ttft) = parser.finish()
    assert content == '{"scene":"normal"}'
    assert reasoning == ""
    assert error is None
    assert finish_reason == "completed"
    assert response_status == "completed"
    assert model_returned == "m"
    assert response_id == "resp_1"
    assert ttft is None
    assert usage["prompt_tokens"] == 10
    assert usage["completion_tokens"] == 5
    assert raw_usage["total_tokens"] == 15
    costs = pre.calc_costs(usage)
    assert costs["gateway_cost_usd"] > 0
    assert costs["official_peak_cost_usd"] > 0


def test_budget_guard_serializes_first_request_and_blocks_concurrent_overshoot():
    pre = _load_preannotate()
    guard = pre.BudgetGuard(0.0025, floor_reserve_usd=0.0006)

    assert guard.acquire() is True  # first request is serialized to learn cost
    second: list[bool] = []
    entered = threading.Event()

    def waiter():
        entered.set()
        second.append(guard.acquire())

    t = threading.Thread(target=waiter)
    t.start()
    assert entered.wait(1.0)
    time.sleep(0.03)
    assert second == []  # no concurrent request before first cost is known

    guard.release(0.001)
    t.join(1.0)
    assert not t.is_alive()
    assert second == [True]

    third: list[bool] = []
    entered2 = threading.Event()

    def waiter2():
        entered2.set()
        third.append(guard.acquire())

    t2 = threading.Thread(target=waiter2)
    t2.start()
    assert entered2.wait(1.0)
    time.sleep(0.03)
    assert third == []  # waits while the second reservation is in flight

    guard.release(0.001)
    t2.join(1.0)
    assert not t2.is_alive()
    assert third == [False]
    assert guard.soft_stopped is True
    assert guard.spent_usd == pytest.approx(0.002)
    assert guard.spent_usd <= guard.budget_usd


def test_budget_guard_concurrent_workers_never_exceed_budget():
    pre = _load_preannotate()
    budget = 0.01
    guard = pre.BudgetGuard(budget, floor_reserve_usd=0.001)
    lock = threading.Lock()
    started = 0

    def worker():
        nonlocal started
        for _ in range(5):
            if not guard.acquire():
                return
            with lock:
                started += 1
            time.sleep(0.002)
            guard.release(0.001)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(5.0)
    assert all(not th.is_alive() for th in threads)
    assert guard.spent_usd == pytest.approx(started * 0.001)
    assert guard.spent_usd <= budget + 1e-9
    assert guard.started <= 10


def test_headers_and_payload_keep_secret_out_of_defaults():
    pre = _load_preannotate()
    assert "Authorization" not in pre.build_headers("")
    assert pre.build_headers("demo-key")["Authorization"] == "Bearer demo-key"
    payload = pre.make_payload(b"png")
    assert payload["stream"] is True
    assert payload["max_output_tokens"] == 1024


@requires_private_run
def test_deepseek_full_draft_covers_manifest_and_is_schema_valid():
    manifest = _jsonl(CAPTURES / "manifest.jsonl")
    drafts = _jsonl(DRAFT)
    manifest_ids = {str(m["capture_id"]) for m in manifest}
    draft_ids = [d["image_id"] for d in drafts]
    assert len(drafts) == len(manifest_ids) == 518
    assert len(set(draft_ids)) == len(draft_ids)
    assert set(draft_ids) == manifest_ids

    for rec in drafts:
        assert S.validate_record(rec) == [], rec.get("image_id")
        assert rec["annotated_by"] == "draft_model"
        assert rec["draft_source"] == "deepseek_flash"
        assert rec["human_confirmed"] is False
        assert rec["annotated_at"] is None
        assert rec["hand_cards_complete"] is False
        assert rec["hand_count"] == len(rec["hand_slots"])
        assert rec["ui_state"]["scene"] in S.UI_SCENES
        assert rec["effective_color"] in S.EFFECTIVE_COLOR_VALUES


@requires_private_run
def test_deepseek_full_draft_round_split_no_leak():
    drafts = _jsonl(DRAFT)
    assert S.check_split_leakage(drafts) == []
    by_round: dict[str, set[str]] = {}
    for r in drafts:
        by_round.setdefault(r["round_id"], set()).add(r["split"])
    assert all(len(v) == 1 for v in by_round.values())
    assert set(next(iter(by_round.values()))) <= set(S.SPLITS)


@requires_private_run
def test_deepseek_requests_audit_and_summary_consistency():
    reqs = _jsonl(REQUESTS)
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    assert len(reqs) == 518
    assert all(r["status"] == "completed" for r in reqs)
    assert all(int(r.get("reasoning_tokens") or 0) == 0 for r in reqs)
    assert all(r.get("http_status") == 200 for r in reqs)
    completed_ids = {r["image_id"] for r in reqs}
    assert len(completed_ids) == 518
    raw_files = list((RUN_DIR / "raw").glob("*.sse"))
    assert len(raw_files) >= 518
    assert summary["completed"] == 518
    assert summary["drafts_written"] == 518
    assert summary["drafts_schema_valid"] == 518
    assert summary["annotations_unchanged"] is True
    assert summary["draft_sha256"] is not None


@requires_private_run
def test_annotate_tool_loads_deepseek_draft(tmp_path):
    A = _load_tool("annotate_track_a_deepseek_smoke", "tools/annotate_track_a.py")
    drafts_raw = A.load_drafts_file(DRAFT)
    assert len(drafts_raw) == 518
    gt = tmp_path / "annotations_track_a_v1.jsonl"
    gt.write_text("", encoding="utf-8")
    state = A.AppState(gt, CAPTURES, draft_path=DRAFT, auto_draft=False)
    items = state.state()["items"]
    assert len(items) == 518
    detail = state.item_detail("cap_000312")
    assert detail is not None
    assert detail["draft"]["draft_source"] == "deepseek_flash"
    assert detail["draft"]["annotated_by"] == "draft_model"
    assert detail["has_gt"] is False
    assert detail["record"]["human_confirmed"] is False
    assert detail["record"]["annotated_by"] is None
    assert detail["record"]["effective_color"] == detail["draft"]["effective_color"]
    # Loading drafts must never modify the GT file.
    assert gt.read_text(encoding="utf-8") == ""
