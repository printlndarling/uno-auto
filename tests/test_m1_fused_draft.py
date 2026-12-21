"""Integrity tests for M1 fused drafts, ROI top-card relabel and priority queue."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import threading
import urllib.request
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402

RUN_DIR = ROOT / "runs" / "m1_fused_draft_20261218"
ALL_DRAFT = RUN_DIR / "draft_fused_all_518_v1.jsonl"
PRIORITY_DRAFT = RUN_DIR / "draft_fused_priority_v1.jsonl"
PRIORITY_MANIFEST = RUN_DIR / "priority_manifest.jsonl"
ROI_REQUESTS = RUN_DIR / "roi_requests.jsonl"
ROI_SUMMARY = RUN_DIR / "roi_summary.json"
SUMMARY = RUN_DIR / "summary.json"
CAPTURES = ROOT / "data" / "captures_track_a_v1"
M1_FRAMES = ROOT / "runs" / "m1_triage_20261218" / "per_frame.jsonl"
M1_SIGNATURES = ROOT / "runs" / "m1_triage_20261218" / "metrics" / "signatures.npy"
FROZEN_ANN = ROOT / "data" / "annotations" / "annotations.jsonl"
EXPECTED_FROZEN_SHA = "90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3"
EXPECTED_SPLITS = {
    "r20261218_01": "train",
    "r20261218_04": "train",
    "r20261218_05": "train",
    "r20261218_03": "val",
    "r20261218_02": "test",
}

pytestmark = pytest.mark.skipif(
    not (ALL_DRAFT.exists() and PRIORITY_DRAFT.exists() and ROI_REQUESTS.exists() and SUMMARY.exists()),
    reason="fused draft run has not been generated yet",
)


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_fused_full_draft_covers_manifest_schema_and_sources():
    manifest = _jsonl(CAPTURES / "manifest.jsonl")
    drafts = _jsonl(ALL_DRAFT)
    manifest_ids = {str(m["capture_id"]) for m in manifest}
    ids = [r["image_id"] for r in drafts]
    assert len(drafts) == len(ids) == len(set(ids)) == 518
    assert set(ids) == manifest_ids

    for rec in drafts:
        assert S.validate_record(rec) == [], rec.get("image_id")
        assert rec["annotated_by"] == "draft_model"
        assert rec["draft_source"] == "other"
        assert rec["human_confirmed"] is False
        assert rec["annotated_at"] is None
        assert rec["hand_cards_complete"] is False
        assert rec["hand_count"] == len(rec["hand_slots"])
        assert rec["split"] == EXPECTED_SPLITS[rec["round_id"]]
        fus = rec["draft_meta"]["fusion"]
        assert fus["fused_by"] == "tools/fuse_track_a_drafts.py"
        assert set(["vision_gate", "hand_slot_cv_spike", "deepseek_flash"]) <= set(fus["sources"])
        # notes contract: color_conflict token mirrors fusion metadata
        if fus.get("color_conflict"):
            cc = fus["color_conflict"]
            assert f"color_conflict(gate={cc['gate']}, ds={cc['ds']})" in rec["notes"]
        else:
            assert "color_conflict(" not in rec["notes"]
        # 6/9 rotation guard mirrors final top card symbol
        has69 = rec["top_card"]["symbol"] in ("6", "9")
        assert has69 == ("[CHECK_6_9]" in rec["notes"])
        if has69:
            assert fus["check_6_9"] is True
        if rec["ui_state"]["scene"] == "round_end":
            assert rec["effective_color"] == "UNKNOWN"

    assert S.check_split_leakage(drafts) == []
    assert len({(r["round_id"], r["split"]) for r in drafts}) == 5


def test_fused_scene_popup_lobby_and_semantic_rules():
    drafts = {r["image_id"]: r for r in _jsonl(ALL_DRAFT)}
    scenes: dict[str, int] = {}
    for rec in drafts.values():
        scenes[rec["ui_state"]["scene"]] = scenes.get(rec["ui_state"]["scene"], 0) + 1
    assert scenes == {
        "normal": 351, "animation": 119, "round_end": 25, "draw_result": 9,
        "challenge_prompt": 7, "uno_two_cards": 3, "color_select": 2,
        "plus2_stack": 1, "other": 1,
    }
    # 2 lobby false triggers are filtered into round_end.
    for iid in ("cap_000394", "cap_000395"):
        rec = drafts[iid]
        assert rec["ui_state"]["scene"] == "round_end"
        assert rec["draft_meta"]["fusion"]["non_table_suspect"] is True
        assert "lobby_menu_darkblue_panel" in rec["draft_meta"]["fusion"]["non_table_reasons"]
    # All 25 non-table suspects become round_end; all 9 real draw_result retained.
    round_end = [r for r in drafts.values() if r["ui_state"]["scene"] == "round_end"]
    assert len(round_end) == 25
    assert all(r["draft_meta"]["fusion"]["non_table_suspect"] for r in round_end)
    draw_result = [r for r in drafts.values() if r["ui_state"]["scene"] == "draw_result"]
    assert len(draw_result) == 9
    assert all(not r["draft_meta"]["fusion"]["non_table_suspect"] for r in draw_result)
    # DeepSeek semantic hints preserved.
    for rec in drafts.values():
        if rec["ui_state"]["scene"] == "uno_two_cards":
            assert rec["draft_meta"]["fusion"]["deepseek_flash_scene"] == "uno_two_cards"
        if rec["ui_state"]["scene"] == "plus2_stack":
            assert rec["draft_meta"]["fusion"]["deepseek_flash_scene"] == "plus2_stack"


def test_hand_slot_fusion_alignment_and_mismatch_notes():
    drafts = _jsonl(ALL_DRAFT)
    aligned = [r for r in drafts if r["draft_meta"]["fusion"]["hand_aligned"]]
    mismatch = [r for r in drafts if not r["draft_meta"]["fusion"]["hand_aligned"]]
    assert len(aligned) == 396
    assert len(mismatch) == 122
    assert sum(len(r["hand_slots"]) for r in aligned) == 1638
    for rec in mismatch:
        fus = rec["draft_meta"]["fusion"]
        hm = fus["hand_mismatch"]
        assert hm["cv_slots"] == len(rec["hand_slots"])
        assert hm["ds_count"] == len(rec["draft_meta"]["deepseek_flash"]["hand_cards_raw"])
        assert f"hand_count_conflict(cv={hm['cv_slots']}, ds={hm['ds_count']})" in rec["notes"]
        assert "ds_hand_cards=[" in rec["notes"]
        assert f"ds_hand_cards=[{', '.join(hm['ds_hand_cards_labels'])}]" in rec["notes"]
        # mismatch frames keep CV geometry with labels left UNKNOWN for human review
        for s in rec["hand_slots"]:
            assert s["color"] == "UNKNOWN" and s["symbol"] == "UNKNOWN"
            assert s["visible_width_px"] == s["visible_box"][2]
    for rec in aligned:
        ds_cards = rec["draft_meta"]["deepseek_flash"]["hand_cards_raw"]
        assert len(rec["hand_slots"]) == len(ds_cards)
        for slot, card in zip(rec["hand_slots"], ds_cards):
            assert slot["color"] == card["color"]
            assert slot["symbol"] == card["symbol"]


def test_top_card_roi_requests_audit_and_merge():
    reqs = _jsonl(ROI_REQUESTS)
    summary = json.loads(ROI_SUMMARY.read_text(encoding="utf-8"))
    run_summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    meta = json.loads((RUN_DIR / "roi_metadata.json").read_text(encoding="utf-8"))
    assert len(reqs) == len({r["image_id"] for r in reqs}) == 190
    assert all(r["status"] == "completed" for r in reqs)
    assert all(r["http_status"] == 200 for r in reqs)
    assert all(r.get("error") is None for r in reqs)
    assert all(int(r.get("reasoning_tokens") or 0) == 0 for r in reqs)
    assert all(r["target_reason"] in ("top_unknown", "top_color_conflict") for r in reqs)
    assert all(r["fused_scene"] != "round_end" for r in reqs)
    assert all(r["roi_xywh"] == [600, 280, 620, 400] for r in reqs)
    assert all(r["enlarged_size"] == [1240, 800] for r in reqs)
    assert sum(r["target_reason"] == "top_unknown" for r in reqs) == 162
    assert sum(r["target_reason"] == "top_color_conflict" for r in reqs) == 28
    assert meta["api_key_logged"] is False
    assert meta["max_retries"] == 0
    assert meta["target_count"] == 190
    assert len(list((RUN_DIR / "roi_raw").glob("*.sse"))) == 190
    crops = list((RUN_DIR / "roi_crops").glob("*.png"))
    assert len(crops) == 190
    with Image.open(crops[0]) as im:
        assert im.size == (1240, 800)

    assert summary["target_count"] == 190
    assert summary["requests_logged"] == summary["completed"] == 190
    assert summary["errors"] == 0
    assert summary["reasoning_tokens_total"] == 0
    assert summary["raw_files"] == summary["crop_files"] == 190
    assert summary["pending_ids"] == []
    assert summary["merged_definite_total"] == (
        summary["merged_definite_to_new_or_changed"] + summary["merged_definite_same_as_pre"]
    )
    assert summary["merged_definite_to_new_or_changed"] > 0
    assert run_summary["roi"]["total_tokens_total"] == summary["total_tokens_total"]

    drafts = {r["image_id"]: r for r in _jsonl(ALL_DRAFT)}
    target_ids = {r["image_id"] for r in reqs}
    for iid in target_ids:
        rec = drafts[iid]
        rt = rec["draft_meta"]["fusion"]["roi_top_card"]
        assert rt is not None and rt.get("request_status") == "completed"
        if rt.get("merged"):
            assert rec["top_card"]["color"] != "UNKNOWN"
            assert rec["top_card"]["symbol"] != "UNKNOWN"
            assert S.valid_color_symbol_combo(rec["top_card"]["color"], rec["top_card"]["symbol"])
            assert rec["top_card"]["top_card_box"] is not None
            assert "deepseek_flash_roi_top_card" in rec["draft_meta"]["fusion"]["sources"]
        else:
            pre = rt.get("pre_top_card") or {}
            assert rec["top_card"]["color"] == pre.get("color")
            assert rec["top_card"]["symbol"] == pre.get("symbol")
    # Non-target frames carry no ROI merge marker.
    non_target = [r for iid, r in drafts.items() if iid not in target_ids]
    assert len(non_target) == 518 - 190
    assert all(r["draft_meta"]["fusion"].get("roi_top_card") is None for r in non_target)


def test_priority_queue_selection_order_and_dedup():
    drafts = _jsonl(PRIORITY_DRAFT)
    manifest = _jsonl(PRIORITY_MANIFEST)
    full = {r["image_id"]: r for r in _jsonl(ALL_DRAFT)}
    pf_rows = _jsonl(M1_FRAMES)
    pf = {r["image_id"]: r for r in pf_rows}
    assert 220 <= len(drafts) <= 260
    assert len(drafts) == len(manifest) == 240
    ids = [r["image_id"] for r in drafts]
    assert len(set(ids)) == len(ids)
    assert [m["image_id"] for m in manifest] == ids
    assert [m["rank"] for m in manifest] == list(range(1, len(drafts) + 1))
    for rec in drafts:
        assert S.validate_record(rec) == [], rec.get("image_id")
        assert rec["annotated_by"] == "draft_model"
        assert rec["draft_source"] == "other"
        assert rec["human_confirmed"] is False
        assert rec["annotated_at"] is None
        assert rec["split"] == EXPECTED_SPLITS[rec["round_id"]]
        pr = rec["draft_meta"]["fusion"]["priority"]
        assert pr["priority_file"] == "draft_fused_priority_v1.jsonl"
    assert S.check_split_leakage(drafts) == []

    # Groups are strictly ordered by priority.
    group_rank = {
        "1_scarce_state": 0,
        "2_operable_zero_conflict": 1,
        "3_operable_wide_or_mismatch": 2,
        "3b_operable_other": 3,
        "4_clear_normal_negative": 4,
    }
    ranks = [group_rank[m["priority_group"]] for m in manifest]
    assert ranks == sorted(ranks)
    assert set(m["priority_group"] for m in manifest) == set(group_rank)

    # All scarce states retained; deduped round_end present; all 5 rounds covered.
    rare_scenes = {"color_select", "draw_result", "challenge_prompt", "uno_two_cards", "plus2_stack", "other"}
    all_rare = [
        iid for iid, r in full.items()
        if r["ui_state"]["scene"] in rare_scenes
        or pf[iid]["gate"]["flags"].get("other_multi_card")
        or pf[iid]["triage"]["extra"].get("multi_card_hint")
    ]
    assert len(all_rare) == 23
    assert set(all_rare) <= set(ids)
    grp1 = [m for m in manifest if m["priority_group"] == "1_scarce_state"]
    assert len(grp1) == 39
    round_end_ids = {iid for iid, r in full.items() if r["ui_state"]["scene"] == "round_end"}
    selected_round_end = [m["image_id"] for m in grp1 if m["image_id"] in round_end_ids]
    assert 10 <= len(selected_round_end) <= len(round_end_ids)
    assert set(m["round_id"] for m in manifest) == set(EXPECTED_SPLITS)
    assert len(set(m["round_id"] for m in manifest)) == 5
    # No non-key animation transitions in priority queue.
    assert all(r["ui_state"]["scene"] != "animation" for r in drafts)

    # Group 2 clean operable; Group 3 wide/mismatch operable; Group 4 non-operable negatives.
    for m in manifest:
        iid = m["image_id"]
        fus = full[iid]["draft_meta"]["fusion"]
        gate_op = bool(pf[iid]["gate"]["gate_operable"])
        if m["priority_group"] == "2_operable_zero_conflict":
            assert gate_op and fus["hand_aligned"] and fus["color_conflict"] is None
            assert not pf[iid]["cv"]["low_confidence_geometry"]
            assert len(full[iid]["hand_slots"]) < 7
            assert full[iid]["top_card"]["color"] != "UNKNOWN"
            assert full[iid]["top_card"]["symbol"] != "UNKNOWN"
        elif m["priority_group"] == "3_operable_wide_or_mismatch":
            assert gate_op
            mismatch = not fus["hand_aligned"]
            wide = len(full[iid]["hand_slots"]) >= 7 or bool(
                pf[iid]["triage"]["candidate_flags"].get("wide_hand_7plus")
            )
            assert mismatch or wide
        elif m["priority_group"] == "4_clear_normal_negative":
            assert not gate_op
            assert full[iid]["ui_state"]["scene"] == "normal"

    # Global signature dedup: no near-duplicate pair unless both are retained rare states.
    sigs = np.load(M1_SIGNATURES).astype(np.float32)
    id_order = [r["image_id"] for r in pf_rows]
    idx = {iid: k for k, iid in enumerate(id_order)}
    flat = sigs.reshape(sigs.shape[0], -1)
    rare_set = set(all_rare)
    for a in range(len(ids)):
        for b in range(a + 1, len(ids)):
            if ids[a] in rare_set and ids[b] in rare_set:
                continue
            mae = float(np.abs(flat[idx[ids[a]]] - flat[idx[ids[b]]]).mean())
            assert mae >= 2.5 - 1e-5, (ids[a], ids[b], mae)


def test_validation_summary_frozen_redlines_and_annotate_smoke(tmp_path):
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    assert summary["validation"]["all_ok"] is True
    assert summary["fusion"]["total_records"] == 518
    assert summary["fusion"]["schema_valid"] == 518
    assert summary["priority"]["selected"] == 240
    assert summary["priority"]["schema_valid"] == 240
    assert summary["run_metadata"]["frozen_annotations_unchanged"] is True
    assert summary["run_metadata"]["track_a_gt_unchanged"] is True
    assert summary["run_metadata"]["frozen_annotations_sha256_after"] == EXPECTED_FROZEN_SHA
    assert _sha(FROZEN_ANN) == EXPECTED_FROZEN_SHA
    assert summary["outputs"]["draft_fused_all_518_v1"]["sha256"] == _sha(ALL_DRAFT)
    assert summary["outputs"]["draft_fused_priority_v1"]["sha256"] == _sha(PRIORITY_DRAFT)

    A = _load_tool("annotate_track_a_fused_smoke", "tools/annotate_track_a.py")
    raw_priority = A.load_drafts_file(PRIORITY_DRAFT)
    priority = _jsonl(PRIORITY_DRAFT)
    assert list(raw_priority.keys()) == [r["image_id"] for r in priority]

    gt = tmp_path / "annotations_track_a_v1.jsonl"
    gt.write_text("", encoding="utf-8")
    state = A.AppState(gt, CAPTURES, draft_path=PRIORITY_DRAFT, auto_draft=False)
    st = state.state()
    assert st["counts"]["total"] == 518
    # Priority draft rows come first in exact rank order, remaining manifest after.
    assert [it["image_id"] for it in st["items"][:240]] == [r["image_id"] for r in priority]
    assert st["items"][0]["priority_rank"] == 1
    assert st["items"][0]["priority_group"] == "1_scarce_state"
    detail = state.item_detail(priority[0]["image_id"])
    assert detail is not None and detail["has_gt"] is False
    assert detail["draft"]["annotated_by"] == "draft_model"
    assert detail["draft"]["draft_source"] == "other"
    assert detail["draft"]["draft_notes"] == priority[0]["notes"]
    assert detail["draft"]["draft_meta"]["fusion"]["priority"]["rank"] == 1
    assert detail["record"]["annotated_by"] is None
    assert detail["record"]["human_confirmed"] is False
    assert detail["record"]["effective_color"] == priority[0]["effective_color"]
    assert gt.read_text(encoding="utf-8") == ""

    # Full 518 fused draft also loads.
    all_state = A.AppState(gt, CAPTURES, draft_path=ALL_DRAFT, auto_draft=False)
    assert len(all_state.state()["items"]) == 518
    assert all_state.item_detail("cap_000312")["draft"]["annotated_by"] == "draft_model"

    # HTTP smoke for priority draft with temporary empty GT.
    httpd = A.make_server(
        host="127.0.0.1", port=0, annotations_path=gt,
        captures_dir=CAPTURES, draft_path=PRIORITY_DRAFT, auto_draft=False,
    )
    port = httpd.server_address[1]
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(base + "/api/state", timeout=10) as resp:
            s = json.loads(resp.read().decode("utf-8"))
        assert s["items"][0]["image_id"] == priority[0]["image_id"]
        assert s["items"][0]["priority_rank"] == 1
        with urllib.request.urlopen(base + "/api/item/" + priority[0]["image_id"], timeout=10) as resp:
            d = json.loads(resp.read().decode("utf-8"))
        assert d["record"]["annotated_by"] is None
        assert d["draft"]["draft_notes"] == priority[0]["notes"]
        assert gt.read_text(encoding="utf-8") == ""
    finally:
        httpd.shutdown()
        httpd.server_close()
        th.join(timeout=5)
