"""Unit tests for Track A schema v1, split anti-leak, annotation tool and capture helpers.

All tests use temporary directories and synthetic PNGs; they never touch real
captures or the frozen Phase 1 annotations file.
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402


def _load_tool(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ANNOT = _load_tool("annotate_track_a_tool", "tools/annotate_track_a.py")
CAPTURE = _load_tool("capture_track_a_tool", "tools/capture_track_a.py")
CHECKER = _load_tool("check_track_a_split_tool", "tools/check_track_a_split.py")


def png_bytes(w: int = 1706, h: int = 960, color=(20, 120, 60, 255)) -> bytes:
    bio = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(bio, format="PNG")
    return bio.getvalue()


def make_valid_record(**overrides) -> dict:
    rec = {
        "schema_version": "track_a_v1",
        "image_id": "cap_000001",
        "image_path": "frames/rA/cap_000001_f00.png",
        "capture_id": "cap_000001",
        "round_id": "rA",
        "burst_id": "b0001",
        "frame_idx": 0,
        "game_mode": "duo",
        "event_tag": "P",
        "sha256": "0" * 64,
        "split": "train",
        "annotated_by": "human",
        "human_confirmed": True,
        "annotated_at": "2026-12-18T00:00:00Z",
        "effective_color": "R",
        "top_card": {
            "color": "R", "symbol": "6",
            "top_card_box": [640, 300, 240, 330], "rotation_deg": 105.0,
        },
        "hand_count": 2,
        "hand_cards_complete": True,
        "hand_slots": [
            {"slot": 0, "visible_box": [466, 651, 96, 301], "clickable_box": [476, 681, 76, 271],
             "visible_width_px": 96, "color": "Y", "symbol": "9"},
            {"slot": 1, "visible_box": [562, 651, 96, 301], "clickable_box": [572, 681, 76, 271],
             "visible_width_px": 96, "color": "B", "symbol": "5"},
        ],
        "ui_state": {
            "scene": "normal", "draw_result": False, "challenge_prompt": False,
            "multi_reveal": False, "round_end": False,
            "turn_owner": "self", "color_select_target": None,
        },
        "gt_action_kind": "D",
        "gt_color": None,
        "need_uno": None,
        "countdown_s": 12.0,
        "notes": "",
        "special_rules": [],
    }
    rec.update(overrides)
    if "image_id" in overrides and "capture_id" not in overrides:
        rec["capture_id"] = overrides["image_id"]
    return rec


def build_capture_dir(tmp_path: Path) -> Path:
    """Create a temp captures dir with 3 frames across 3 rounds via capture tool."""
    cap_dir = tmp_path / "captures"
    store = CAPTURE.ManifestStore(cap_dir)
    png = png_bytes()
    # cap_000001: rA / b0001 / f0
    CAPTURE.save_frame(store, png, round_id="rA", burst_id="b0001", frame_idx=0, event_tag="P",
                       game_mode="duo", source="test", trigger="unit", burst_size=1, interval_ms=0)
    # cap_000002: rA / b0001 / f1
    CAPTURE.save_frame(store, png, round_id="rA", burst_id="b0001", frame_idx=1, event_tag="P",
                       game_mode="duo", source="test", trigger="unit", burst_size=1, interval_ms=0)
    # cap_000003: rB / b0002 / f0
    CAPTURE.save_frame(store, png, round_id="rB", burst_id="b0002", frame_idx=0, event_tag="UP",
                       game_mode="duo", source="test", trigger="unit", burst_size=1, interval_ms=0)
    return cap_dir


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------
def test_valid_human_record_passes():
    rec = make_valid_record()
    assert S.validate_record(rec) == []
    res = S.validate_dataset([rec])
    assert res["ok"] and res["record_errors"] == [] and res["split_leakage_errors"] == []
    # wild / unknown combos
    for c, s in [("WILD", "wild"), ("WILD", "wild4"), ("UNKNOWN", "9"), ("G", "UNKNOWN"), ("R", "skip"), ("WILD", "UNKNOWN")]:
        assert S.valid_color_symbol_combo(c, s)
    for c, s in [("WILD", "5"), ("R", "wild"), ("R", "wild4"), ("B", "wild4"), ("WILD", "skip")]:
        assert not S.valid_color_symbol_combo(c, s)


def test_invalid_combinations_and_fields():
    cases = []
    r = make_valid_record()
    r["top_card"]["color"] = "WILD"
    r["top_card"]["symbol"] = "5"
    cases.append(r)

    r = make_valid_record()
    r["top_card"]["color"] = "R"
    r["top_card"]["symbol"] = "wild4"
    cases.append(r)

    r = make_valid_record()
    r["top_card"]["top_card_box"] = None  # definite card requires box
    cases.append(r)

    r = make_valid_record()
    r["hand_slots"][0]["color"] = "WILD"
    r["hand_slots"][0]["symbol"] = "3"
    cases.append(r)

    r = make_valid_record()
    r["hand_slots"][0]["clickable_box"] = [100, 100, 50, 50]  # above fence
    cases.append(r)

    r = make_valid_record()
    r["hand_slots"][0]["visible_box"] = [1700, 650, 100, 200]  # outside canvas
    cases.append(r)

    r = make_valid_record()
    r["hand_slots"][0]["visible_width_px"] = 50  # mismatch visible_box width
    cases.append(r)

    r = make_valid_record()
    r["hand_slots"][1]["slot"] = 5  # non-contiguous
    cases.append(r)

    r = make_valid_record()
    r["ui_state"]["scene"] = "draw_result"
    r["ui_state"]["draw_result"] = False  # inconsistent flag
    cases.append(r)

    r = make_valid_record(annotated_by="model")
    cases.append(r)

    r = make_valid_record(split="dev")
    cases.append(r)

    r = make_valid_record(annotated_at="")
    cases.append(r)

    r = make_valid_record(hand_count=3)  # complete=true but slots=2
    cases.append(r)

    r = make_valid_record(schema_version="track_a_v0")
    cases.append(r)

    for i, bad in enumerate(cases):
        errs = S.validate_record(bad)
        assert errs, f"case {i} should fail validation"


def test_fence_boundary_and_box_containment():
    # clickable center y=816 -> y_norm=851 >= 550 (ok)
    assert S.validate_box([476, 681, 76, 271], fence_required=True) == []
    # center y=119.5 -> y_norm=125 < 550 (fail)
    assert S.validate_box([100, 100, 40, 40], fence_required=True)
    # box center mapping matches protocol formula
    assert S.norm_from_pixel(1705, 959) == (1000, 1000)
    assert S.box_center_norm([1705, 959, 1, 1]) == (1000, 1000)
    # clickable center outside visible_box rejected
    rec = make_valid_record()
    rec["hand_slots"][0]["visible_box"] = [466, 651, 96, 301]
    rec["hand_slots"][0]["clickable_box"] = [700, 681, 76, 271]
    rec["hand_slots"][0]["visible_width_px"] = 96
    assert any("centre outside visible_box" in e for e in S.validate_record(rec))


def test_parse_and_format_card_labels():
    assert S.parse_card_label("红9") == ("R", "9")
    assert S.parse_card_label("绿禁止") == ("G", "skip")
    assert S.parse_card_label("黄+2") == ("Y", "draw2")
    assert S.parse_card_label("蓝Reverse") == ("B", "reverse")
    assert S.parse_card_label("万能") == ("WILD", "wild")
    assert S.parse_card_label("万能+4") == ("WILD", "wild4")
    assert S.parse_card_label("unknown") == ("UNKNOWN", "UNKNOWN")
    assert S.parse_card_label("") == ("UNKNOWN", "UNKNOWN")
    assert S.format_card_label("R", "9") == "红9"
    assert S.format_card_label("G", "skip") == "绿禁止"
    assert S.format_card_label("WILD", "wild4") == "万能+4"


# ---------------------------------------------------------------------------
# Round / burst split anti-leak
# ---------------------------------------------------------------------------
def test_round_and_burst_split_leakage_detected():
    r1 = make_valid_record(image_id="cap_000001", round_id="rA", burst_id="b0001", split="train")
    r2 = make_valid_record(image_id="cap_000002", round_id="rA", burst_id="b0001", split="test")
    errs = S.check_split_leakage([r1, r2])
    assert any("round_id='rA' spans multiple splits" in e for e in errs)
    assert any("burst_id='b0001' spans multiple splits" in e for e in errs)

    # same burst across two rounds
    r3 = make_valid_record(image_id="cap_000003", round_id="rB", burst_id="b0001", split="val")
    errs = S.check_split_leakage([r1, r3])
    assert any("burst_id='b0001' spans multiple round_ids" in e for e in errs)

    # duplicate image_id
    r4 = make_valid_record(image_id="cap_000001", round_id="rA", burst_id="b0001", split="train")
    r4["image_path"] = "frames/rA/cap_000001_f01.png"
    errs = S.check_split_leakage([r1, r4])
    assert any("duplicate image_id 'cap_000001'" in e for e in errs)

    # clean dataset
    clean = [
        make_valid_record(image_id="cap_000001", round_id="rA", burst_id="b0001", split="train"),
        make_valid_record(image_id="cap_000002", round_id="rB", burst_id="b0002", split="val"),
    ]
    assert S.check_split_leakage(clean) == []


def test_manifest_split_mismatch_and_manifest_burst_leak():
    man = [
        {"capture_id": "cap_000001", "round_id": "rA", "burst_id": "b0001", "frame_idx": 0, "path": "x.png"},
        {"capture_id": "cap_000002", "round_id": "rB", "burst_id": "b0001", "frame_idx": 1, "path": "x.png"},
    ]
    errs = S.check_split_leakage([], manifest=man)
    assert any("LEAK(manifest): burst_id='b0001'" in e for e in errs)

    man2 = [
        {"capture_id": "cap_000001", "round_id": "rA", "burst_id": "b0001", "frame_idx": 0, "path": "x.png"},
    ]
    rec = make_valid_record(image_id="cap_000001", round_id="rOTHER", burst_id="b0001", split="train")
    errs = S.check_split_leakage([rec], manifest=man2)
    assert any("MISMATCH: burst_id='b0001'" in e for e in errs)


def test_assign_round_splits_deterministic_and_round_preserving():
    rounds = [f"r{i:02d}" for i in range(12)]
    m1 = S.assign_round_splits(rounds)
    m2 = S.assign_round_splits(list(reversed(rounds)))
    assert m1 == m2  # order independent + deterministic
    assert set(m1) == set(rounds)
    assert set(m1.values()) == {"train", "val", "test"}
    assert S.assign_round_splits(["only"]) == {"only": "train"}
    assert S.assign_round_splits([]) == {}

    recs = [
        make_valid_record(image_id="cap_000001", round_id="r00", burst_id="b0001", split="train"),
        make_valid_record(image_id="cap_000002", round_id="r00", burst_id="b0002", split="train"),
        make_valid_record(image_id="cap_000003", round_id="r05", burst_id="b0003", split="train"),
    ]
    out = S.apply_round_splits(recs, m1)
    assert out[0]["split"] == out[1]["split"] == m1["r00"]
    assert out[2]["split"] == m1["r05"]
    assert S.check_split_leakage(out) == []
    with pytest.raises(KeyError):
        S.apply_round_splits(recs, {"r00": "train"})


# ---------------------------------------------------------------------------
# Annotation tool core functions
# ---------------------------------------------------------------------------
def test_normalize_draft_legacy_and_apply():
    raw = {
        "image_id": "cap_000001",
        "draft_source": "deepseek_flash",
        "top_card": "红9",
        "hand_cards": ["黄9", {"label": "绿禁止"}, {"color": "B", "symbol": "5"}],
        "scene": "draw_result",
        "effective_color": "Y",
        "hand_count": 3,
    }
    d = ANNOT.normalize_draft(raw, {"capture_id": "cap_000001"})
    assert d["annotated_by"] == "draft_model"
    assert d["draft_source"] == "deepseek_flash"
    assert d["top_card"]["color"] == "R" and d["top_card"]["symbol"] == "9"
    assert [s["color"] + ":" + s["symbol"] for s in d["hand_slots"]] == ["Y:9", "G:skip", "B:5"]
    assert d["ui_state"]["scene"] == "draw_result"
    assert d["ui_state"]["draw_result"] is True and d["ui_state"]["challenge_prompt"] is False
    assert d["effective_color"] == "Y"
    assert d["hand_count"] == 3
    assert d["hand_cards_complete"] is False  # no boxes from legacy draft

    skel = ANNOT.build_skeleton({
        "capture_id": "cap_000001", "path": "frames/rA/cap_000001_f00.png",
        "round_id": "rA", "burst_id": "b0001", "frame_idx": 0,
        "game_mode": "duo", "event_tag": "P",
    })
    merged = ANNOT.apply_draft_to_record(skel, d)
    assert merged["annotated_by"] is None and merged["human_confirmed"] is False
    assert merged["top_card"]["color"] == "R" and merged["top_card"]["symbol"] == "9"
    assert len(merged["hand_slots"]) == 3
    assert merged["ui_state"]["scene"] == "draw_result"
    assert merged["split"] == ""


def test_save_requires_confirm_and_forces_human(tmp_path):
    cap_dir = build_capture_dir(tmp_path)
    ann_path = tmp_path / "annotations_track_a_v1.jsonl"
    manifest = ANNOT.load_manifest(cap_dir)
    mrec = manifest[0]
    rec = make_valid_record(
        image_id=mrec["capture_id"], image_path=mrec["path"], capture_id=mrec["capture_id"],
        round_id=mrec["round_id"], burst_id=mrec["burst_id"], frame_idx=mrec["frame_idx"],
        sha256=mrec["sha256"],
        annotated_by="draft_model", annotated_at="1999-01-01T00:00:00Z", human_confirmed=False,
    )
    # missing confirm
    res = ANNOT.save_human_record(ann_path, {"record": rec}, captures_dir=cap_dir, manifest=manifest)
    assert res["ok"] is False and "confirm" in " ".join(res["errors"]).lower()
    # explicit confirm false
    res = ANNOT.save_human_record(ann_path, {"confirm": False, "record": rec}, captures_dir=cap_dir, manifest=manifest)
    assert res["ok"] is False
    assert not ann_path.exists()

    # confirm true -> server stamps human + real timestamp
    res = ANNOT.save_human_record(
        ann_path, {"confirm": True, "record": rec},
        captures_dir=cap_dir, manifest=manifest, now="2026-12-18T10:00:00Z",
    )
    assert res["ok"], res["errors"]
    saved = res["record"]
    assert saved["annotated_by"] == "human"
    assert saved["human_confirmed"] is True
    assert saved["annotated_at"] == "2026-12-18T10:00:00Z"
    rows = S.load_jsonl(str(ann_path))
    assert len(rows) == 1 and rows[0]["annotated_by"] == "human"
    assert S.validate_dataset(rows, manifest=manifest)["ok"]


def test_save_rejects_schema_and_split_leak_and_tamper(tmp_path):
    cap_dir = build_capture_dir(tmp_path)
    ann_path = tmp_path / "annotations_track_a_v1.jsonl"
    manifest = ANNOT.load_manifest(cap_dir)
    by_id = {m["capture_id"]: m for m in manifest}

    def rec_for(cid, **over):
        m = by_id[cid]
        base = make_valid_record(
            image_id=cid, image_path=m["path"], capture_id=cid, round_id=m["round_id"],
            burst_id=m["burst_id"], frame_idx=m["frame_idx"], sha256=m["sha256"],
        )
        base.update(over)
        return base

    # invalid schema -> rejected, no file written
    bad = rec_for("cap_000001")
    bad["hand_slots"][0]["clickable_box"] = [100, 100, 50, 50]
    res = ANNOT.save_human_record(ann_path, {"confirm": True, "record": bad}, captures_dir=cap_dir, manifest=manifest)
    assert res["ok"] is False and not ann_path.exists()

    # first save rA split=train
    res = ANNOT.save_human_record(ann_path, {"confirm": True, "record": rec_for("cap_000001")},
                                  captures_dir=cap_dir, manifest=manifest)
    assert res["ok"], res["errors"]

    # second frame same round rA but split=test -> split leak rejected
    leak = rec_for("cap_000002", split="test")
    res = ANNOT.save_human_record(ann_path, {"confirm": True, "record": leak}, captures_dir=cap_dir, manifest=manifest)
    assert res["ok"] is False
    assert any("LEAK" in e for e in res["errors"])
    assert len(S.load_jsonl(str(ann_path))) == 1

    # same round same split ok; server overrides tampered round/burst/path from manifest
    tampered = rec_for("cap_000002", split="train", round_id="HACKED", burst_id="HACKED_B", image_path="/etc/passwd")
    res = ANNOT.save_human_record(ann_path, {"confirm": True, "record": tampered},
                                  captures_dir=cap_dir, manifest=manifest)
    assert res["ok"], res["errors"]
    assert res["record"]["round_id"] == "rA"
    assert res["record"]["burst_id"] == "b0001"
    assert res["record"]["image_path"] == by_id["cap_000002"]["path"]
    assert len(S.load_jsonl(str(ann_path))) == 2

    # different round rB split=val ok
    res = ANNOT.save_human_record(ann_path, {"confirm": True, "record": rec_for("cap_000003", split="val")},
                                  captures_dir=cap_dir, manifest=manifest)
    assert res["ok"], res["errors"]
    assert len(S.load_jsonl(str(ann_path))) == 3

    # unknown image_id rejected
    unk = rec_for("cap_000001", image_id="cap_999999")
    res = ANNOT.save_human_record(ann_path, {"confirm": True, "record": unk}, captures_dir=cap_dir, manifest=manifest)
    assert res["ok"] is False

    # existing GT containing a draft_model record is refused
    ann2 = tmp_path / "bad_gt.jsonl"
    draft = make_valid_record(image_id="cap_000001")
    draft["annotated_by"] = "draft_model"
    S.save_jsonl(str(ann2), [draft])
    res = ANNOT.save_human_record(ann2, {"confirm": True, "record": rec_for("cap_000001")},
                                  captures_dir=cap_dir, manifest=manifest)
    assert res["ok"] is False


def test_image_path_escape_rejected(tmp_path):
    cap_dir = tmp_path / "cap"
    cap_dir.mkdir()
    out = tmp_path / "escape.png"
    out.write_bytes(png_bytes())
    with pytest.raises(ValueError):
        ANNOT.resolve_image_path(cap_dir, "../escape.png")
    with pytest.raises(ValueError):
        ANNOT.resolve_image_path(cap_dir, str(out))


def test_app_state_drafts_never_merged_and_http_smoke(tmp_path):
    cap_dir = build_capture_dir(tmp_path)
    ann_path = tmp_path / "annotations_track_a_v1.jsonl"
    draft_path = tmp_path / "drafts.jsonl"
    draft_path.write_text(json.dumps({
        "image_id": "cap_000001", "draft_source": "deepseek_flash",
        "top_card": "红9", "hand_cards": ["黄9"], "scene": "normal", "effective_color": "R",
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    app = ANNOT.AppState(ann_path, cap_dir, draft_path=draft_path, auto_draft=False)
    st = app.state()
    assert st["counts"]["total"] == 3 and st["counts"]["human_confirmed"] == 0
    detail = app.item_detail("cap_000001")
    assert detail is not None and detail["has_gt"] is False
    assert detail["draft"]["annotated_by"] == "draft_model"
    assert detail["record"]["top_card"]["color"] == "R"
    assert detail["record"]["annotated_by"] is None
    assert not ann_path.exists()  # loading drafts never writes GT

    httpd = ANNOT.make_server(host="127.0.0.1", port=0, annotations_path=ann_path, captures_dir=cap_dir,
                              draft_path=draft_path, auto_draft=False)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(base + "/") as r:
            html = r.read().decode("utf-8")
            assert "确认保存" in html and "canvas" in html
        with urllib.request.urlopen(base + "/api/state") as r:
            state = json.loads(r.read().decode("utf-8"))
            assert state["counts"]["total"] == 3
        with urllib.request.urlopen(base + "/api/item/cap_000001") as r:
            item = json.loads(r.read().decode("utf-8"))
            assert item["draft"]["draft_source"] == "deepseek_flash"
        with urllib.request.urlopen(base + "/api/image/cap_000001") as r:
            data = r.read()
            assert data[:8] == b"\x89PNG\r\n\x1a\n"

        manifest = ANNOT.load_manifest(cap_dir)
        m = {x["capture_id"]: x for x in manifest}["cap_000001"]
        rec = make_valid_record(
            image_id="cap_000001", image_path=m["path"], capture_id="cap_000001",
            round_id=m["round_id"], burst_id=m["burst_id"], frame_idx=m["frame_idx"], sha256=m["sha256"],
            annotated_by="draft_model", annotated_at="fake", human_confirmed=False,
        )
        # no confirm -> 400
        req = urllib.request.Request(base + "/api/save", data=json.dumps({"record": rec}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req)
        assert ei.value.code == 400
        assert not ann_path.exists()
        # confirm -> 200 and saved as human
        req = urllib.request.Request(base + "/api/save", data=json.dumps({"confirm": True, "record": rec}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req) as r:
            saved = json.loads(r.read().decode("utf-8"))
            assert saved["ok"] is True and saved["record"]["annotated_by"] == "human"
        rows = S.load_jsonl(str(ann_path))
        assert len(rows) == 1 and rows[0]["annotated_by"] == "human"
        assert rows[0]["annotated_at"] != "fake"
        # saved record now returned as GT
        with urllib.request.urlopen(base + "/api/item/cap_000001") as r:
            item2 = json.loads(r.read().decode("utf-8"))
            assert item2["has_gt"] is True and item2["record"]["annotated_by"] == "human"
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=3)


def test_split_checker_cli(tmp_path):
    ann_path = tmp_path / "a.jsonl"
    rec1 = make_valid_record(image_id="cap_000001", round_id="rA", burst_id="b0001", split="train")
    rec2 = make_valid_record(image_id="cap_000002", round_id="rA", burst_id="b0001", split="test")
    S.save_jsonl(str(ann_path), [rec1, rec2])
    code = CHECKER.run_check(ann_path, None, schema=True, quiet=True)
    assert code == 1
    S.save_jsonl(str(ann_path), [rec1])
    assert CHECKER.run_check(ann_path, None, schema=True, quiet=True) == 0


# ---------------------------------------------------------------------------
# Capture tool core helpers (no real backend / no real screen access)
# ---------------------------------------------------------------------------
def test_capture_png_validation_and_tag_normalization():
    good = png_bytes()
    assert CAPTURE.validate_png_bytes(good) == (1706, 960)
    with pytest.raises(CAPTURE.CaptureError):
        CAPTURE.validate_png_bytes(png_bytes(1080, 2340))
    with pytest.raises(CAPTURE.CaptureError):
        CAPTURE.validate_png_bytes(b"not a png")
    assert CAPTURE.normalize_event_tag("challenge_prompt") == "challenge"
    assert CAPTURE.normalize_event_tag("multi/reveal") == "multi_reveal"
    assert CAPTURE.normalize_event_tag("anim") == "animation"
    assert CAPTURE.normalize_event_tag("draw") == "draw_result"
    assert CAPTURE.normalize_event_tag("roundend") == "round_end"
    assert CAPTURE.normalize_event_tag("P") == "P"
    assert CAPTURE.normalize_game_mode("duo") == "duo"
    assert CAPTURE.normalize_game_mode("solo") == "solo"


def test_capture_manifest_store_append_continue_and_progress(tmp_path):
    out = tmp_path / "captures"
    store = CAPTURE.ManifestStore(out)
    png = png_bytes()
    b1 = store.new_burst_id()
    assert b1 == "b0001"
    r1 = CAPTURE.save_frame(store, png, round_id="rA", burst_id=b1, frame_idx=0, event_tag="P",
                            game_mode="duo", source="test", trigger="unit", burst_size=2, interval_ms=180,
                            capture_ms=12.3, timestamp="2026-12-18T00:00:00Z")
    r2 = CAPTURE.save_frame(store, png, round_id="rA", burst_id=b1, frame_idx=1, event_tag="P",
                            game_mode="duo", source="test", trigger="unit", burst_size=2, interval_ms=180,
                            capture_ms=11.1, timestamp="2026-12-18T00:00:00Z")
    assert r1["capture_id"] == "cap_000001" and r2["capture_id"] == "cap_000002"
    for k in ("capture_id", "timestamp", "sha256", "round_id", "burst_id", "frame_idx", "event_tag"):
        assert k in r1
    assert r1["sha256"] == CAPTURE.sha256_bytes(png)
    assert (out / r1["path"]).read_bytes() == png

    # restart store -> ids continue, manifest loaded
    store2 = CAPTURE.ManifestStore(out)
    assert store2.new_burst_id() == "b0002"
    r3 = CAPTURE.save_frame(store2, png, round_id="rB", burst_id="b0002", frame_idx=0, event_tag="UP",
                            game_mode="solo", source="test", trigger="unit", burst_size=1, interval_ms=0,
                            capture_ms=9.0, timestamp="2026-12-18T00:00:05Z")
    records = CAPTURE.load_manifest(out / "manifest.jsonl")
    assert len(records) == 3 and records[-1]["capture_id"] == "cap_000003"

    # invalid png does not append
    with pytest.raises(CAPTURE.CaptureError):
        CAPTURE.save_frame(store2, b"bad", round_id="rB", burst_id="b0002", frame_idx=1, event_tag="UP",
                           game_mode="solo", source="test", trigger="unit", burst_size=1, interval_ms=0)
    assert len(CAPTURE.load_manifest(out / "manifest.jsonl")) == 3

    progress = CAPTURE.compute_progress(records)
    assert progress["total_frames"] == 3
    assert progress["total_rounds"] == 2
    assert progress["total_bursts"] == 2
    by_tag = {x["event_tag"]: x for x in progress["per_tag"]}
    assert by_tag["P"]["captured"] == 2 and by_tag["P"]["remaining"] == 198 and by_tag["P"]["bursts"] == 1
    assert by_tag["UP"]["captured"] == 1 and by_tag["UP"]["done"] is False
    text = CAPTURE.progress_board_text(progress)
    assert "总帧数: 3" in text and "P" in text and "draw_result" in text
    assert r3["game_mode"] == "solo"
