"""M1 smoke/integrity tests for triage outputs, selected keyframes and CV draft.

These tests only read generated M1 artifacts and real captures; they use a
temporary GT annotation path so the real Track A GT file is never touched.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
import urllib.request
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402

M1_DIR = ROOT / "runs" / "m1_triage_20261218"
CAPTURES = ROOT / "data" / "captures_track_a_v1"
DRAFT = M1_DIR / "draft_cv_v1.jsonl"
SELECTED = M1_DIR / "selected_keyframes.json"
SUMMARY = M1_DIR / "triage_summary.json"


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pytestmark = pytest.mark.skipif(
    not (DRAFT.exists() and SELECTED.exists() and SUMMARY.exists() and CAPTURES.exists()),
    reason="M1 triage outputs / captures have not been generated yet",
)

ANNOT = _load_tool("annotate_track_a_m1_smoke", "tools/annotate_track_a.py")
TRIAGE = _load_tool("triage_captures_m1_smoke", "tools/triage_captures_v1.py")


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_draft_cv_v1_schema_and_source_labels():
    records = _load_jsonl(DRAFT)
    assert 150 <= len(records) <= 250
    for rec in records:
        errors = S.validate_record(rec)
        assert errors == [], f"{rec.get('image_id')}: {errors}"
        assert rec["annotated_by"] == "draft_model"
        assert rec["draft_source"] == "vision_gate"
        assert rec["human_confirmed"] is False
        assert rec["annotated_at"] is None
        assert rec["hand_cards_complete"] is False
        assert rec["top_card"]["color"] == "UNKNOWN"
        assert rec["top_card"]["symbol"] == "UNKNOWN"
        assert rec["hand_count"] == len(rec["hand_slots"])
        for slot in rec["hand_slots"]:
            assert slot["color"] == "UNKNOWN"
            assert slot["symbol"] == "UNKNOWN"
            assert slot["visible_width_px"] == slot["visible_box"][2]


def test_selected_keyframes_and_round_split_no_leak():
    doc = json.loads(SELECTED.read_text(encoding="utf-8"))
    kfs = doc["keyframes"]
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    draft = _load_jsonl(DRAFT)
    assert len(kfs) == len({k["image_id"] for k in kfs}) == summary["selection"]["n_selected"]
    assert len(draft) == len(kfs)
    assert {k["image_id"] for k in kfs} == {r["image_id"] for r in draft}

    split_plan = doc["round_split_plan"]
    assert set(split_plan) == {f"r20261218_0{i}" for i in range(1, 6)}
    assert set(split_plan.values()) == set(S.SPLITS)
    assert split_plan == summary["selection"]["round_split_plan"]

    # Every selected frame and every draft must use its round's split; no round leaks.
    by_image = {r["image_id"]: r for r in draft}
    for k in kfs:
        assert k["split"] == split_plan[k["round_id"]]
        assert by_image[k["image_id"]]["split"] == split_plan[k["round_id"]]
    for r in draft:
        assert r["split"] == split_plan[r["round_id"]]

    # No burst is split across train/val/test.
    burst_round = {}
    for k in kfs:
        burst_round.setdefault(k["burst_id"], set()).add(k["round_id"])
    assert all(len(v) == 1 for v in burst_round.values())


def test_triage_lobby_and_popup_candidate_classification():
    # Pixel heuristic: dark-blue bottom menu panel vs green game table.
    img = np.zeros((960, 1706, 3), dtype=np.uint8)
    img[..., 1] = 180  # green table
    assert TRIAGE.lobby_menu_darkblue_ratio(img) < 0.05
    img[700:950, 100:1600] = (20, 40, 140)  # BGR? RGB dark blue panel
    assert TRIAGE.lobby_menu_darkblue_ratio(img) >= TRIAGE.LOBBY_MENU_DARKBLUE_MIN

    def row(scene, ratio):
        return {
            "lobby_menu_darkblue_ratio": ratio,
            "gate": {
                "scene": scene,
                "gate_operable": False,
                "effective_color_scores": {"R": 10.0, "B": 0.0},
                "flags": {scene: True, "popup": True},
                "features": {"timer_bright": 5000.0, "hand_white": 20000.0},
            },
            "cv": {"pred_slot_count": 3},
        }

    lobby = TRIAGE.classify_row(row("challenge_prompt", 0.7))
    assert lobby["primary_bucket"] == "round_end_or_lobby"
    assert "lobby_menu_darkblue_panel" in lobby["non_table_reasons"]
    assert lobby["candidate_flags"]["challenge_candidate"] is False
    assert lobby["candidate_flags"]["round_end_or_lobby"] is True

    real = TRIAGE.classify_row(row("challenge_prompt", 0.1))
    assert real["primary_bucket"] == "challenge_candidate"
    assert real["candidate_flags"]["challenge_candidate"] is True
    assert real["non_table_suspect"] is False


def test_annotate_tool_loads_draft_and_http_prefill(tmp_path):
    draft_raw = ANNOT.load_drafts_file(DRAFT)
    draft_records = _load_jsonl(DRAFT)
    assert len(draft_raw) == len(draft_records) == 200
    for rec in draft_records:
        norm = ANNOT.normalize_draft(draft_raw[rec["image_id"]], None)
        assert norm["annotated_by"] == "draft_model"
        assert norm["split"] == rec["split"]
        assert norm["top_card"]["color"] == "UNKNOWN"

    # HTTP smoke with a temporary (empty) GT file; never writes real annotations.
    gt_path = tmp_path / "annotations_track_a_v1.jsonl"
    gt_path.write_text("", encoding="utf-8")
    httpd = ANNOT.make_server(
        host="127.0.0.1", port=0,
        annotations_path=gt_path, captures_dir=CAPTURES,
        draft_path=DRAFT, auto_draft=False,
    )
    port = httpd.server_address[1]
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        target = draft_records[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=10) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        assert state.get("ok", True) is not False
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/item/{target['image_id']}", timeout=10
        ) as resp:
            detail = json.loads(resp.read().decode("utf-8"))
        assert detail["image_id"] == target["image_id"]
        assert detail["has_gt"] is False
        assert detail["draft"]["annotated_by"] == "draft_model"
        assert detail["draft"]["split"] == target["split"]
        rec = detail["record"]
        # UI editable record stays unconfirmed (never auto-labelled human/draft_model);
        # the draft payload itself is draft_model and only confirm-save writes human GT.
        assert rec["annotated_by"] is None
        assert rec["human_confirmed"] is False
        assert rec["split"] == target["split"]
        assert rec["effective_color"] == target["effective_color"]
        assert rec["top_card"]["color"] == "UNKNOWN"
        assert len(rec["hand_slots"]) == target["hand_count"]
        assert gt_path.read_text(encoding="utf-8") == ""
    finally:
        httpd.shutdown()
        httpd.server_close()
        th.join(timeout=5)
