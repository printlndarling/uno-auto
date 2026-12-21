"""Integrity tests for the full 518-frame DeepSeek pre-annotation draft."""
from __future__ import annotations

import importlib.util
import json
import sys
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

pytestmark = pytest.mark.skipif(
    not (DRAFT.exists() and REQUESTS.exists() and SUMMARY.exists()),
    reason="DeepSeek full pre-annotation has not been generated yet",
)


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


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


def test_deepseek_full_draft_round_split_no_leak():
    drafts = _jsonl(DRAFT)
    assert S.check_split_leakage(drafts) == []
    by_round: dict[str, set[str]] = {}
    for r in drafts:
        by_round.setdefault(r["round_id"], set()).add(r["split"])
    assert all(len(v) == 1 for v in by_round.values())
    assert set(next(iter(by_round.values()))) <= set(S.SPLITS)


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
