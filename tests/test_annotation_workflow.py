"""Offline unit tests for the human-annotation workflow and report metrics.

Run: venv/bin/python -m unittest tests.test_annotation_workflow -v
These tests use temporary directories only; they never touch the real
data/annotations/annotations.jsonl or any experiment run.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from legacy.phase1 import annotations as A
from legacy.phase1.config import Config, load_config
from legacy.phase1.report import build_summary, evaluate_row, render_markdown

ROOT = Path(__file__).resolve().parent.parent


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "shots").mkdir()
        # two tiny screenshots: 200x100 and 300x100
        Image.new("RGB", (200, 100), (20, 30, 40)).save(self.root / "shots" / "img_a.png")
        Image.new("RGB", (300, 100), (20, 30, 40)).save(self.root / "shots" / "img_b.png")
        base = load_config(ROOT / "config" / "phase1.toml").raw
        raw = copy.deepcopy(base)
        raw["paths"] = dict(raw["paths"])
        raw["paths"]["annotations"] = "ann.jsonl"
        raw["paths"]["screenshots"] = "shots"
        raw["paths"]["runs"] = "runs"
        raw["paths"]["reports"] = "reports"
        raw["paths"]["overlays"] = "overlays"
        raw["paths"]["raw_screenshots"] = "shots"
        self.cfg = Config(raw=raw, root=self.root)
        recs = [A.scaffold_record(self.root, self.root / "shots" / "img_a.png"),
                A.scaffold_record(self.root, self.root / "shots" / "img_b.png")]
        A.save(self.cfg.path("annotations"), recs)

    def tearDown(self):
        self.tmp.cleanup()

    def q(self, fn, *a, **k):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*a, **k)

    def set(self, image_id, *kv):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = A.annotate_set(self.cfg, image_id, list(kv))
        return rc, buf.getvalue(), err.getvalue()


COMPLETE_P = [
    "split=screening", "scene=normal", "hand_count=4",
    'hand_cards=["黄9","绿1","绿禁止","绿Reverse"]', "hand_cards_complete=true",
    "top_card=绿2", "effective_color=绿", "countdown_s=02:02",
    "gt_action_kind=P", "gt_color=null", "need_uno=false",
    'clickable_boxes=[{"label":"绿1","x":50,"y":40,"w":30,"h":40}]',
    "turn_owner=self", "teammate_cards=红5", "opponents_info=左侧2张",
    "special_rules=+2叠加,残局", "notes=测试",
]


class AnnotationWorkflowTest(Base):
    def test_scaffold_has_new_fields_and_is_unannotated(self):
        recs = A.load(self.cfg.path("annotations"))
        self.assertEqual(len(recs), 2)
        r = recs[0]
        for k in ("hand_cards", "hand_cards_complete", "need_uno", "turn_owner", "teammate_cards",
                  "opponents_info", "special_rules", "human_touched"):
            self.assertIn(k, r)
        st, errs, miss = A.record_status(self.root, r)
        self.assertEqual(st, "unannotated")
        self.assertEqual(len(miss), len(A.CORE_FIELDS))

    def test_partial_then_complete(self):
        rc, out, _ = self.set("img_a", "split=screening", "scene=normal", "hand_count=4")
        self.assertEqual(rc, 0)
        self.assertIn("status=partial", out)
        rec = A.load(self.cfg.path("annotations"))[0]
        self.assertEqual(rec["annotated_by"], "human")
        self.assertEqual(rec["hand_count_bucket"], "≤6")
        st, errs, miss = A.record_status(self.root, rec)
        self.assertEqual(st, "partial")
        self.assertIn("gt_action_kind", miss)
        self.assertIn("top_card", miss)

        rc, out, _ = self.set("img_a", *COMPLETE_P)
        self.assertEqual(rc, 0)
        self.assertIn("status=complete", out)
        rec = A.load(self.cfg.path("annotations"))[0]
        st, errs, miss = A.record_status(self.root, rec)
        self.assertEqual(st, "complete", (errs, miss))
        self.assertEqual(rec["effective_color"], "G")
        self.assertEqual(rec["countdown_s"], 122)
        self.assertEqual(rec["hand_cards"], ["黄9", "绿1", "绿禁止", "绿Reverse"])
        self.assertEqual(rec["need_uno"], False)
        self.assertEqual(rec["special_rules"], "+2叠加；残局")
        self.assertIn("clickable_boxes", rec["human_touched"])

    def test_unknown_allowed_no_forcing(self):
        kv = ["split=screening", "scene=normal", "hand_count=4",
              'hand_cards=["黄9"]', "hand_cards_complete=false",
              "top_card=unknown", "effective_color=unknown", "countdown_s=unknown",
              "gt_action_kind=D", "need_uno=unknown", "notes=被弹窗遮挡"]
        rc, out, _ = self.set("img_a", *kv)
        self.assertEqual(rc, 0)
        rec = A.load(self.cfg.path("annotations"))[0]
        st, errs, miss = A.record_status(self.root, rec)
        self.assertEqual(st, "complete", (errs, miss))
        self.assertEqual(rec["top_card"], "unknown")
        self.assertEqual(rec["effective_color"], "unknown")
        self.assertEqual(rec["countdown_s"], "unknown")
        self.assertEqual(rec["need_uno"], "unknown")
        # countdown 'unknown' must not make GT colour invalid; D needs no color/boxes
        self.assertEqual(A.missing_fields(rec), [])

    def test_partial_stays_when_conditional_fields_missing(self):
        rc, out, _ = self.set("img_a", "split=screening", "scene=normal", "hand_count=4",
                             'hand_cards=["万能","红4","红8","黄1"]', "hand_cards_complete=true",
                             "top_card=万能+4", "effective_color=R", "countdown_s=01:36",
                             "gt_action_kind=PC", "need_uno=false", "gt_color=null")
        self.assertEqual(rc, 0)
        rec = A.load(self.cfg.path("annotations"))[0]
        st, errs, miss = A.record_status(self.root, rec)
        self.assertEqual(st, "partial")
        self.assertIn("gt_color", miss)
        self.assertIn("clickable_boxes", miss)
        self.assertTrue(any("gt_color required" in e for e in errs))
        self.assertTrue(any("clickable_boxes required" in e for e in errs))

    def test_validation_errors(self):
        # bad colour rejected at parse time, file unchanged
        rc, out, err = self.set("img_a", "effective_color=purple")
        self.assertEqual(rc, 2)
        self.assertIn("bad value", err)
        recs = A.load(self.cfg.path("annotations"))
        self.assertEqual(recs[0]["effective_color"], "")
        self.assertIsNone(recs[0]["annotated_by"])
        # derived field rejected
        rc, _, err = self.set("img_a", "annotated_by=human")
        self.assertEqual(rc, 2)
        # complete hand list but wrong length
        rc, out, _ = self.set("img_a", *[x for x in COMPLETE_P if not x.startswith("hand_cards=")] + ['hand_cards=["黄9","绿1","绿禁止"]'])
        self.assertEqual(rc, 0)
        rec = A.load(self.cfg.path("annotations"))[0]
        st, errs, miss = A.record_status(self.root, rec)
        self.assertEqual(st, "partial")
        self.assertTrue(any("hand_cards has 3 cards" in e for e in errs))
        # box outside crop
        rc, out, _ = self.set("img_a", *[x for x in COMPLETE_P if not x.startswith("hand_cards=")] + [
            'hand_cards=["黄9","绿1","绿禁止","绿Reverse"]',
            'clickable_boxes=[{"label":"x","x":190,"y":10,"w":30,"h":20}]'])
        rec = A.load(self.cfg.path("annotations"))[0]
        st, errs, miss = A.record_status(self.root, rec)
        self.assertEqual(st, "partial")
        self.assertTrue(any("outside crop" in e for e in errs))

    def test_annotate_validate_and_progress(self):
        self.q(A.annotate_set, self.cfg, "img_a", COMPLETE_P)
        recs = A.load(self.cfg.path("annotations"))
        counts = {"unannotated": 0, "partial": 0, "complete": 0}
        for r in recs:
            counts[A.record_status(self.root, r)[0]] += 1
        self.assertEqual(counts, {"unannotated": 1, "partial": 0, "complete": 1})
        md, summ = A.annotation_progress(self.cfg)
        self.assertEqual(summ["counts"]["complete"], 1)
        self.assertEqual(summ["counts"]["unannotated"], 1)
        self.assertIn("| 完整标注 (complete) | 1 |", md)
        self.assertIn("img_a", md)
        rc = self.q(A.annotate_validate, self.cfg, strict=True)
        self.assertEqual(rc, 1)
        rc = self.q(A.annotate_validate, self.cfg, strict=False)
        self.assertEqual(rc, 0)

    def test_boxes_with_norm(self):
        self.set("img_a", *COMPLETE_P)
        rec = A.load(self.cfg.path("annotations"))[0]
        bn = A.boxes_with_norm(self.root, rec)
        self.assertEqual(len(bn), 1)
        b = bn[0]
        self.assertEqual(b["x_norm"], round(1000 * 50 / 199))
        self.assertEqual(b["y_norm"], round(1000 * 40 / 99))
        self.assertEqual(b["x2_norm"], round(1000 * 79 / 199))
        self.assertEqual(b["y2_norm"], round(1000 * 79 / 99))
        self.assertEqual(b["center_norm"], [round(1000 * 65 / 199), round(1000 * 60 / 99)])
        for v in (b["x_norm"], b["y_norm"], b["x2_norm"], b["y2_norm"], *b["center_norm"]):
            self.assertTrue(0 <= v <= 1000)

    def test_migration_preserves_existing(self):
        # init on existing file must not add duplicates or alter values
        self.set("img_a", "split=screening", "scene=normal", "hand_count=7")
        rc = self.q(A.annotate_init, self.cfg)
        recs = A.load(self.cfg.path("annotations"))
        self.assertEqual(len(recs), 2)
        r = recs[0]
        self.assertEqual(r["hand_count"], 7)
        self.assertEqual(r["hand_count_bucket"], "7-9")
        self.assertEqual(r["annotated_by"], "human")
        self.assertIn("split", r["human_touched"])


class ReportMetricsTest(Base):
    def _pred(self, image_id, variant, kind, x_norm=None, y_norm=None, color=None, parse_note=""):
        x_crop = y_crop = None
        w, h = (200, 100) if image_id == "img_a" else (300, 100)
        if x_norm is not None:
            from legacy.phase1.protocol import map_to_crop
            x_crop, y_crop = map_to_crop(x_norm, y_norm, w, h)
        return {"run_id": "t", "variant": variant, "image_id": image_id, "image_target": variant.split("_mt")[0],
                "max_tokens": int(variant.split("_mt")[1]), "crop_box": [0, 0, w, h], "crop_size": [w, h],
                "sent_size": [w, h], "action": {"kind": kind, "x_norm": x_norm, "y_norm": y_norm, "color": color,
                                                "raw": "", "note": parse_note},
                "action_kind": kind, "x_norm": x_norm, "y_norm": y_norm, "color": color, "parse_note": parse_note,
                "x_crop": x_crop, "y_crop": y_crop, "x_screen": x_crop, "y_screen": y_crop, "wall_ms": 100.0,
                "http_status": 200, "finish_reason": "stop", "error": None, "prompt_tokens": 10,
                "completion_tokens": 4, "cached_tokens": 0, "server_prompt_n": 10, "server_prompt_ms": 80.0,
                "server_predicted_n": 4, "server_predicted_ms": 15.0}

    def test_malformed_n_output_never_scores_as_correct_n(self):
        # GT N but raw output failed protocol regex -> parser records N + parse_note.
        kv = [("gt_action_kind=N" if x.startswith("gt_action_kind=") else x)
              for x in COMPLETE_P if not x.startswith("clickable_boxes=")]
        self.set("img_a", *kv)
        anns = {r["image_id"]: r for r in A.load(self.cfg.path("annotations"))}
        p = self._pred("img_a", "960_mt32", "N", parse_note="regex_mismatch")
        p.update(evaluate_row(p, anns["img_a"]))
        self.assertFalse(p["parse_ok"])
        self.assertFalse(p["kind_ok"])

    def test_zero_annotations_all_na(self):
        anns = {r["image_id"]: r for r in A.load(self.cfg.path("annotations"))}
        pred = [
            dict(self._pred("img_a", "1024_mt32", "P", 300, 700), **evaluate_row(self._pred("img_a", "1024_mt32", "P", 300, 700), anns["img_a"])),
            dict(self._pred("img_b", "1024_mt32", "P", 300, 700), **evaluate_row(self._pred("img_b", "1024_mt32", "P", 300, 700), anns["img_b"])),
        ]
        probe = [{"run_id": "t", "variant": "1024_mt32", "image_id": "img_a", "image_target": "1024", "max_tokens": 192,
                  "raw": "{}", "probe": {"top_card": "绿2", "effective_color": "G", "hand_cards": ["绿1"], "countdown_s": 122, "scene": "normal"},
                  "probe_parsed": True, "wall_ms": 50.0, "error": None, "annotated": False}]
        s = build_summary(pred, probe, [], anns, self.cfg, {"run_id": "t"})
        a = s["variants"]["1024_mt32"]["accuracy"]
        for k in ("action_type_accuracy", "color_accuracy", "coord_hit_rate"):
            self.assertNotIn(k, a)
        self.assertIsNone(s["state_probe"]["1024_mt32"]["top_card_accuracy"])
        self.assertIsNone(s["state_probe"]["1024_mt32"]["ui_state_accuracy"])
        self.assertEqual(s["annotation_status"]["unannotated"], 2)
        md = render_markdown(s)
        self.assertIn("n/a", md)
        self.assertEqual(a["protocol_compliance"], 1.0)

    def test_metrics_with_complete_annotations(self):
        # img_a: P ground truth, box around crop px x=50..80,y=40..80; pred lands inside.
        self.set("img_a", *COMPLETE_P, "split=screening")
        # img_b: C ground truth with gt_color=R; hand 7 => bucket 7-9, hand_cards complete.
        kv_b = ["split=acceptance", "scene=color_select", "hand_count=7",
                'hand_cards=["红4","红8","黄1","万能","绿7","绿禁止","绿Reverse"]', "hand_cards_complete=true",
                "top_card=万能", "effective_color=R", "countdown_s=61",
                "gt_action_kind=C", "gt_color=R", "need_uno=false", "notes=选色弹窗"]
        self.set("img_b", *kv_b)
        anns = {r["image_id"]: r for r in A.load(self.cfg.path("annotations"))}
        v = "1024_mt32"
        # predictions: img_a P at normalized (300,700) -> crop x=60,y=69 inside box; img_b P (wrong kind, no color)
        p_a = self._pred("img_a", v, "P", 300, 700); p_a.update(evaluate_row(p_a, anns["img_a"]))
        p_b = self._pred("img_b", v, "P", 300, 700); p_b.update(evaluate_row(p_b, anns["img_b"]))
        self.assertTrue(p_a["kind_ok"]); self.assertTrue(p_a["coord_hit"])
        self.assertFalse(p_b["kind_ok"]); self.assertFalse(p_b["color_ok"]); self.assertNotIn("coord_hit", p_b)
        # second variant gets everything right for C but wrong coordinate for a second image is not tested
        v2 = "960_mt32"
        q_a = self._pred("img_a", v2, "D"); q_a.update(evaluate_row(q_a, anns["img_a"]))
        q_b = self._pred("img_b", v2, "C", color="R"); q_b.update(evaluate_row(q_b, anns["img_b"]))
        self.assertFalse(q_a["kind_ok"]); self.assertTrue(q_b["kind_ok"]); self.assertTrue(q_b["color_ok"])
        pred = [p_a, p_b, q_a, q_b]
        probes = []
        def add_probe(variant, img, top, ec, cards, cd, scene):
            probes.append({"run_id": "t", "variant": variant, "image_id": img, "image_target": variant.split("_mt")[0],
                           "max_tokens": 192, "raw": "{}",
                           "probe": {"top_card": top, "effective_color": ec, "hand_cards": cards, "countdown_s": cd, "scene": scene},
                           "probe_parsed": True, "wall_ms": 50.0, "error": None})
        # variant 1024: img_a all correct; img_b top wrong, color wrong, countdown "01:01" correct, scene wrong, hand count wrong, cards partial
        add_probe(v, "img_a", "绿2", "G", ["绿Reverse", "绿禁止", "黄9", "绿1"], 122, "normal")
        add_probe(v, "img_b", "红4", "B", ["红4", "红8"], 61, "normal")
        # variant 960: img_a countdown wrong, scene typo normalized equal; img_b all correct
        add_probe(v2, "img_a", "绿2", "G", ["黄9", "绿1", "绿禁止", "绿Reverse"], 999, "NORMAL")
        add_probe(v2, "img_b", "万能", "R", ["红4", "红8", "黄1", "万能", "绿7", "绿禁止", "绿Reverse"], "01:01", "color_select")
        s = build_summary(pred, probes, [], anns, self.cfg, {"run_id": "t"})
        # variant 1024 accuracy: img_a kind right, img_b wrong => 50%; color only img_b scored wrong => 0%; coord only img_a scored hit => 100%
        a = s["variants"][v]["accuracy"]
        self.assertEqual(a["action_type_accuracy"], 0.5); self.assertEqual(a["action_type_scored"], 2)
        self.assertEqual(a["color_accuracy"], 0.0); self.assertEqual(a["color_scored"], 1)
        self.assertEqual(a["coord_hit_rate"], 1.0); self.assertEqual(a["coord_hit_scored"], 1)
        # buckets: img_a ≤6; img_b 7-9; img_b 10-14 absent
        self.assertIn("≤6", s["buckets"][v]); self.assertIn("7-9", s["buckets"][v]); self.assertNotIn("10-14", s["buckets"][v])
        self.assertEqual(s["buckets"][v]["7-9"]["action_type_accuracy"], 0.0)
        # variant 960: kind 50%, color 100% (img_b), coord 0% scored img_a (D has no coords) => wait D pred has no x_crop -> coord_hit False
        a2 = s["variants"][v2]["accuracy"]
        self.assertEqual(a2["action_type_accuracy"], 0.5)
        self.assertEqual(a2["color_accuracy"], 1.0)
        self.assertEqual(a2["coord_hit_rate"], 0.0); self.assertEqual(a2["coord_hit_scored"], 1)
        # probe 1024: top_card 1/2; effective color 1/2; countdown 2/2; ui state 1/2; hand count 1/2; key cards exact 1/2
        sp = s["state_probe"][v]
        self.assertEqual(sp["top_card_accuracy"], 0.5); self.assertEqual(sp["top_card_scored"], 2)
        self.assertEqual(sp["effective_color_accuracy"], 0.5)
        self.assertEqual(sp["countdown_accuracy"], 1.0); self.assertEqual(sp["countdown_scored"], 2)
        self.assertEqual(sp["ui_state_accuracy"], 0.5); self.assertEqual(sp["ui_state_scored"], 2)
        self.assertEqual(sp["hand_count_accuracy"], 0.5); self.assertEqual(sp["hand_count_scored"], 2)
        self.assertEqual(sp["key_hand_cards_exact_accuracy"], 0.5); self.assertEqual(sp["key_hand_cards_scored"], 2)
        # img_a recall 4/4=1, precision 4/4=1; img_b recall 2/7, precision 2/2=1 => mean recall (1+2/7)/2=0.6429, precision 1.0
        self.assertAlmostEqual(sp["key_hand_cards_mean_recall"], round((1 + 2 / 7) / 2, 4), places=4)
        self.assertAlmostEqual(sp["key_hand_cards_mean_precision"], 1.0)
        # probe 960: countdown 1/2; ui_state: img_a NORMAL==normal, img_b correct => 100%; top 2/2; key cards: img_a exact, img_b exact => 1.0
        sp2 = s["state_probe"][v2]
        self.assertEqual(sp2["top_card_accuracy"], 1.0)
        self.assertEqual(sp2["effective_color_accuracy"], 1.0)
        self.assertEqual(sp2["countdown_accuracy"], 0.5)
        self.assertEqual(sp2["ui_state_accuracy"], 1.0)
        self.assertEqual(sp2["hand_count_accuracy"], 1.0)
        self.assertEqual(sp2["key_hand_cards_exact_accuracy"], 1.0)
        md = render_markdown(s)
        self.assertIn("Annotation status now: 2 complete", md)
        self.assertIn("50.0% (2)", md)   # action acc with scored n
        self.assertIn("UI state (n)", md)
        self.assertIn("Key cards recall / precision", md)


if __name__ == "__main__":
    unittest.main()
