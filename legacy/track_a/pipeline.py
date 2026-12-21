"""Offline Track A v1 end-to-end inference pipeline (zero GUI / no paid APIs).

Chain:
  raw 1706x960 RGB
    -> vision_gate.analyze_rgb (frozen HSV gate: scene/effective_color/ring_self)
    -> hand_slot_cv_spike.detect_border_stripes/build_slots (frozen geometry)
    -> top_card_cls (compact crop [710,290,360,360], dual-head model)
    -> hand_slot_cls batch (1..15 standardized left-band slot crops)
    -> uno_engine.decide (frozen deterministic policy)
    -> phase1.protocol.parse_action (frozen v1.50 protocol validation)
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import torch
from PIL import Image

from legacy.phase1.protocol import map_to_crop, parse_action
from legacy.track_a import schema_v1 as S
from legacy.track_a.crops import TOP_CROP_BOX, hand_slot_crop_box
from legacy.track_a.models import (
    HAND_INPUT_SIZE,
    TOP_INPUT_SIZE,
    decode_hand_logits,
    decode_top_logits,
    load_model,
    preprocess_pil,
)
from legacy.track_a.prototypes import hand_slot_cv_spike as HSV
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import analyze_rgb

FENCE = (0.0, 0.55, 1.0, 1.0)


class TrackAPredictor:
    def __init__(
        self,
        hand_ckpt: str | Path,
        top_ckpt: str | Path,
        *,
        device: str | None = None,
        unknown_threshold: float | None = None,
    ) -> None:
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.hand_model, self.hand_meta = load_model(hand_ckpt, self.device)
        self.top_model, self.top_meta = load_model(top_ckpt, self.device)
        self.hand_model.eval()
        self.top_model.eval()
        self.unknown_threshold = float(
            unknown_threshold if unknown_threshold is not None else self.top_meta.get("unknown_threshold", 0.5)
        )
        self.hand_input = tuple(self.hand_meta.get("input_size", HAND_INPUT_SIZE))
        self.top_input = tuple(self.top_meta.get("input_size", TOP_INPUT_SIZE))

    @staticmethod
    def _top_crop(rgb: np.ndarray) -> Image.Image:
        im = Image.fromarray(rgb)
        x, y, w, h = TOP_CROP_BOX
        return im.crop((x, y, x + w, y + h))

    @staticmethod
    def _hand_crops(rgb: np.ndarray, slots: list[dict]) -> list[Image.Image]:
        im = Image.fromarray(rgb)
        crops: list[Image.Image] = []
        for s in slots:
            cx, cy, cw, ch = hand_slot_crop_box(s["visible_box"])
            crops.append(im.crop((cx, cy, cx + cw, cy + ch)))
        return crops

    def predict_rgb(self, rgb: np.ndarray, *, timings: bool = False) -> dict:
        assert rgb.ndim == 3 and rgb.shape[2] == 3 and rgb.dtype == np.uint8
        stage_ms: dict[str, float] = {}

        # 1) vision gate
        t0 = time.perf_counter()
        gate = analyze_rgb(rgb)
        stage_ms["vision_gate"] = (time.perf_counter() - t0) * 1000.0

        # 2) hand-slot geometry
        t0 = time.perf_counter()
        stripes = HSV.detect_border_stripes(rgb)
        raw_slots = HSV.build_slots(stripes)
        stage_ms["hand_slot_cv"] = (time.perf_counter() - t0) * 1000.0

        # 3) top-card classifier
        t0 = time.perf_counter()
        top_crop = self._top_crop(rgb)
        top_tensor = preprocess_pil(top_crop, self.top_input, mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225))
        top_tensor = top_tensor.unsqueeze(0).to(self.device, non_blocking=False)
        with torch.inference_mode():
            tc_logits, ts_logits = self.top_model(top_tensor)
            top_dec = decode_top_logits(tc_logits, ts_logits, unknown_threshold=self.unknown_threshold)[0]
        if self.device.type == "cuda" and timings:
            torch.cuda.synchronize()
        stage_ms["top_card_cls"] = (time.perf_counter() - t0) * 1000.0

        # 4) hand-slot classifier (batch 0..15)
        t0 = time.perf_counter()
        hand_preds: list[dict] = []
        if raw_slots:
            crops = self._hand_crops(rgb, raw_slots)
            hx = preprocess_pil(crops, self.hand_input, mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225))
            hx = hx.to(self.device, non_blocking=False)
            with torch.inference_mode():
                hc_logits, hs_logits = self.hand_model(hx)
                hand_preds = decode_hand_logits(hc_logits, hs_logits)
            if self.device.type == "cuda" and timings:
                torch.cuda.synchronize()
        stage_ms["hand_slot_cls_batch"] = (time.perf_counter() - t0) * 1000.0

        # Assemble slots + labels.
        slots_out: list[dict] = []
        hand_cards: list[dict] = []
        for i, (slot, pred) in enumerate(zip(raw_slots, hand_preds)):
            color, symbol = pred["color"], pred["symbol"]
            confidence = pred["confidence"]
            invalid = not S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=True)
            if invalid:
                color, symbol, confidence = "UNKNOWN", "UNKNOWN", 0.0
            label = S.format_card_label(color, symbol)
            cb = [int(v) for v in slot["clickable_box"]]
            slots_out.append(
                {
                    "slot": int(slot["slot"]),
                    "visible_box": [int(v) for v in slot["visible_box"]],
                    "clickable_box": cb,
                    "visible_width_px": int(slot["visible_width_px"]),
                    "color": color,
                    "symbol": symbol,
                    "label": label,
                    "confidence": confidence,
                    "color_conf": pred.get("color_conf", 0.0),
                    "symbol_conf": pred.get("symbol_conf", 0.0),
                    "invalid_combo": bool(invalid),
                }
            )
            hand_cards.append({"card": label, "box": cb})

        # Top-card label.
        top_color, top_symbol = top_dec["color"], top_dec["symbol"]
        top_label = S.format_card_label(top_color, top_symbol)
        gate_scene = str(gate.get("scene") or "other")
        effective_color = str(gate.get("effective_color") or "UNKNOWN")
        if effective_color not in S.EFFECTIVE_COLOR_VALUES:
            effective_color = "UNKNOWN"

        # 5) deterministic UNO engine + frozen protocol parser
        t0 = time.perf_counter()
        # turn_owner is derived ONLY from frozen vision_gate flags; no GT input.
        turn_owner = "self" if gate.get("gate_operable") else "unknown"
        state = GameState(
            ui_state=gate_scene,
            top_card=top_label,
            active_color=effective_color,
            hand_cards=hand_cards,
            teammate_cards=[],
            opponent_counts=[],
            countdown_s=None,
            game_mode="duo",
            same_color_all_out=False,
            turn_owner=turn_owner,
            hand_cards_complete=True,
        )
        decision = decide(state)
        parsed = parse_action(decision.line, fence=FENCE)
        protocol_ok = bool(
            parsed.kind == decision.kind
            and parsed.x_norm == decision.x_norm
            and parsed.y_norm == decision.y_norm
            and parsed.color == decision.color
            and not (parsed.kind == "N" and parsed.note)
        )
        x_crop = y_crop = None
        if parsed.x_norm is not None and parsed.y_norm is not None:
            x_crop, y_crop = map_to_crop(parsed.x_norm, parsed.y_norm, S.CANVAS_W, S.CANVAS_H)
        stage_ms["uno_engine"] = (time.perf_counter() - t0) * 1000.0

        decision_dict = {
            "kind": decision.kind,
            "x_norm": decision.x_norm,
            "y_norm": decision.y_norm,
            "color": decision.color,
            "line": decision.line,
            "reason": decision.reason,
            "selected_card": decision.selected_card,
            "legal_cards": decision.legal_cards,
            "flags": decision.flags,
        }
        if timings:
            stage_ms["compute_total"] = float(
                stage_ms["vision_gate"]
                + stage_ms["hand_slot_cv"]
                + stage_ms["top_card_cls"]
                + stage_ms["hand_slot_cls_batch"]
                + stage_ms["uno_engine"]
            )
        return {
            "scene": gate_scene,
            "ui_state": gate_scene,
            "effective_color": effective_color,
            "gate": {
                "scene": gate_scene,
                "gate_operable": bool(gate.get("gate_operable")),
                "effective_color": effective_color,
                "flags": gate.get("flags", {}),
            },
            "top_card": {
                "color": top_color,
                "symbol": top_symbol,
                "label": top_label,
                "unknown_conf": top_dec["unknown_conf"],
                "confidence": top_dec["confidence"],
            },
            "top_card_label": top_label,
            "hand_slots": slots_out,
            "hand_cards": [s["label"] for s in slots_out],
            "hand_count": len(slots_out),
            "hand_cards_complete": True,
            "turn_owner": turn_owner,
            "state": {
                "ui_state": gate_scene,
                "top_card": top_label,
                "active_color": effective_color,
                "hand_cards": [s["label"] for s in slots_out],
                "hand_count": len(slots_out),
                "turn_owner": turn_owner,
            },
            "decision": decision_dict,
            "action_kind": parsed.kind,
            "action_line": decision.line,
            "x_norm": parsed.x_norm,
            "y_norm": parsed.y_norm,
            "color": parsed.color,
            "x_crop": x_crop,
            "y_crop": y_crop,
            "protocol_ok": protocol_ok,
            "parse_note": parsed.note,
            "timings_ms": stage_ms if timings else None,
        }

    def predict_path(self, path: str | Path, *, timings: bool = False) -> dict:
        t0 = time.perf_counter()
        with Image.open(path) as im:
            rgb = np.asarray(im.convert("RGB"))
        decode_ms = (time.perf_counter() - t0) * 1000.0
        res = self.predict_rgb(rgb, timings=timings)
        if timings:
            res["timings_ms"]["decode"] = decode_ms
            res["timings_ms"]["total_with_decode"] = decode_ms + res["timings_ms"]["compute_total"]
        return res


def load_rgb_array(path: str | Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))
