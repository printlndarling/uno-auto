"""Track A v2 end-to-end offline pipeline (Route A = CV slots, Route B = YOLO11n).

Both routes share decoupled hand_slot_cls_v2 (color RGB + color-invariant
symbol) and top_card_cls_v2 (color RGB + color-invariant symbol with
vision_gate.effective_color consistency), frozen vision_gate, deterministic
uno_engine.decide and phase1.protocol.parse_action.
"""
from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
import torchvision.transforms.functional as TF
from PIL import Image

from uno_engine.protocol import map_to_crop, parse_action
from track_a_v3 import schema_v1 as S
from track_a_v3 import cv_hand_slots as HSV
from track_a_v3.crops import hand_slot_crop_box
from track_a_v3.features import (
    HAND_COLOR_INPUT,
    HAND_SYMBOL_INPUT,
    IMAGENET_MEAN,
    IMAGENET_STD,
    TOP_V2_CROP_BOX,
    TOP_V2_INPUT,
    preprocess_symbol_pil,
)
from track_a_v3.models_v2 import (
    decode_color_single,
    decode_symbol_single,
    decode_top_v2,
    load_single_model,
)
from track_a_v3.geometry import (
    HAND_ROI_H as ROI_H,
    HAND_ROI_W as ROI_W,
    HAND_ROI_X as ROI_X,
    HAND_ROI_Y as ROI_Y,
)
from track_a_v3.preprocess import preprocess_pil
from uno_engine.engine import decide
from uno_engine.state import GameState
from vision_gate.gate import analyze_rgb

FENCE = (0.0, 0.55, 1.0, 1.0)
CANVAS_W = int(S.CANVAS_W)
CANVAS_H = int(S.CANVAS_H)
CLICKABLE_BOTTOM_Y = 952
CLICKABLE_INSET_FRAC = 0.10
CLICKABLE_INSET_MIN_PX = 5
DEFAULT_YOLO_CONF = 0.25
DEFAULT_YOLO_IOU = 0.45


def _preload_cuda_libs() -> None:
    """Preload CUDA/cuDNN libs shipped in the venv so ORT CUDA EP can dlopen."""
    roots = [
        Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages" / "nvidia",
    ]
    for r in roots:
        for sub in ("cu13/lib", "cudnn/lib"):
            d = r / sub
            if not d.is_dir():
                continue
            for p in sorted(d.glob("*.so*")):
                try:
                    ctypes.CDLL(str(p), mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


def preprocess_symbol_torch(
    images: list[Image.Image] | Image.Image,
    size: tuple[int, int],
    device: torch.device,
) -> torch.Tensor:
    """Batched GPU/CPU glyph-mask preprocessing (matches features.py math)."""
    single = isinstance(images, Image.Image)
    items = [images] if single else list(images)
    w, h = int(size[0]), int(size[1])
    arrs = []
    for im in items:
        a = np.asarray(im.convert("RGB"), dtype=np.uint8)
        if a.shape[1] != w or a.shape[0] != h:
            a = cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR)
        arrs.append(a)
    x = torch.from_numpy(np.stack(arrs, axis=0)).to(device)
    rgb = x.float() / 255.0
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = torch.maximum(torch.maximum(r, g), b)
    mn = torch.minimum(torch.minimum(r, g), b)
    s = 1.0 - mn / (mx + 1e-4)
    white = torch.clamp((mx - 0.5) / 0.3, 0.0, 1.0) * torch.clamp((0.5 - s) / 0.3, 0.0, 1.0)
    black = torch.clamp((0.45 - mx) / 0.3, 0.0, 1.0)
    hp = torch.clamp(2.0 * (white - TF.gaussian_blur(white.unsqueeze(1), [15, 15], [3.0, 3.0]).squeeze(1)), -1.0, 1.0) * 0.5 + 0.5
    arr = torch.stack([white, black, hp], dim=1).float()
    mean = arr.mean(dim=(2, 3), keepdim=True)
    std = arr.std(dim=(2, 3), keepdim=True, unbiased=False) + 1e-4
    out = (arr - mean) / std
    return out[0] if single else out


def letterbox_yolo(roi_rgb: np.ndarray, new_size: int = 960) -> tuple[np.ndarray, float, int, int]:
    """Ultralytics-style letterbox of ROI RGB uint8 -> float NCHW + transform.

    Fast path: resize/scale only the small ROI, then write into a pre-shaped
    NCHW float32 canvas (identical values to uint8-canvas + astype/255).
    """
    h, w = roi_rgb.shape[:2]
    r = min(new_size / w, new_size / h)
    nw, nh = int(round(w * r)), int(round(h * r))
    resized = cv2.resize(roi_rgb, (nw, nh), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    resized *= 1.0 / 255.0
    dw = (new_size - nw) / 2.0
    dh = (new_size - nh) / 2.0
    top = int(round(dh - 0.1))
    left = int(round(dw - 0.1))
    x = np.empty((1, 3, new_size, new_size), dtype=np.float32)
    x.fill(np.float32(114.0 / 255.0))
    x[0, :, top : top + nh, left : left + nw] = resized.transpose(2, 0, 1)
    return x, r, left, top


def nms_xyxy(boxes: np.ndarray, scores: np.ndarray, iou_thr: float = 0.45) -> list[int]:
    order = scores.argsort()[::-1].tolist()
    keep: list[int] = []
    while order:
        i = order.pop(0)
        keep.append(i)
        if not order:
            break
        bi = boxes[i]
        rest = boxes[order]
        xx1 = np.maximum(bi[0], rest[:, 0])
        yy1 = np.maximum(bi[1], rest[:, 1])
        xx2 = np.minimum(bi[2], rest[:, 2])
        yy2 = np.minimum(bi[3], rest[:, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        area_i = max(0.0, (bi[2] - bi[0]) * (bi[3] - bi[1]))
        area_r = np.clip(rest[:, 2] - rest[:, 0], 0, None) * np.clip(rest[:, 3] - rest[:, 1], 0, None)
        iou = inter / (area_i + area_r - inter + 1e-7)
        order = [o for o, v in zip(order, iou) if v <= iou_thr]
    return keep


def decode_yolo_output(
    out: np.ndarray,
    r: float,
    left: int,
    top: int,
    *,
    conf: float = DEFAULT_YOLO_CONF,
    iou: float = DEFAULT_YOLO_IOU,
    min_w: float = 12.0,
    min_h: float = 40.0,
) -> list[dict]:
    """Decode YOLO11 ONNX output [1,5,N] -> ROI-relative visible strip boxes."""
    arr = np.asarray(out)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.ndim == 2 and arr.shape[0] < arr.shape[1]:
        arr = arr.T  # N x 5
    if arr.ndim != 2 or arr.shape[1] < 5:
        raise ValueError(f"unexpected YOLO output shape {arr.shape}")
    scores = arr[:, 4]
    mask = scores >= conf
    if not np.any(mask):
        return []
    b = arr[mask, :4]
    s = scores[mask]
    cx, cy, w, h = b[:, 0], b[:, 1], b[:, 2], b[:, 3]
    x1 = (cx - w / 2.0 - left) / r
    y1 = (cy - h / 2.0 - top) / r
    x2 = (cx + w / 2.0 - left) / r
    y2 = (cy + h / 2.0 - top) / r
    x1 = np.clip(x1, 0, ROI_W)
    x2 = np.clip(x2, 0, ROI_W)
    y1 = np.clip(y1, 0, ROI_H)
    y2 = np.clip(y2, 0, ROI_H)
    bw = x2 - x1
    bh = y2 - y1
    valid = (bw >= min_w) & (bh >= min_h)
    if not np.any(valid):
        return []
    boxes_xyxy = np.stack([x1, y1, x2, y2], axis=1)[valid]
    scores = s[valid]
    keep = nms_xyxy(boxes_xyxy, scores, iou)
    out_boxes = []
    for k in keep:
        bx1, by1, bx2, by2 = boxes_xyxy[k]
        out_boxes.append(
            {
                "roi_box": [float(bx1), float(by1), float(bx2 - bx1), float(by2 - by1)],
                "score": float(scores[k]),
            }
        )
    return out_boxes


def make_slot_dict(slot_idx: int, visible_box: list[int]) -> dict:
    x, y, w, h = (int(v) for v in visible_box)
    x = max(0, min(CANVAS_W - 1, x))
    y = max(0, min(CANVAS_H - 1, y))
    w = max(1, min(w, CANVAS_W - x))
    h = max(1, min(h, CANVAS_H - y))
    inset = max(CLICKABLE_INSET_MIN_PX, int(round(w * CLICKABLE_INSET_FRAC)))
    cb_x0 = x + inset
    cb_x1 = x + w - inset
    cb_y0 = y
    cb_y1 = min(y + h, CLICKABLE_BOTTOM_Y)
    if cb_x1 <= cb_x0:
        cb_x0, cb_x1 = x, x + w
    return {
        "slot": int(slot_idx),
        "visible_box": [x, y, w, h],
        "clickable_box": [cb_x0, cb_y0, max(1, cb_x1 - cb_x0), max(0, cb_y1 - cb_y0)],
        "visible_width_px": int(w),
    }


class TrackAV2Predictor:
    def __init__(
        self,
        *,
        hand_color_ckpt: str | Path,
        hand_symbol_ckpt: str | Path,
        top_color_ckpt: str | Path,
        top_symbol_ckpt: str | Path,
        yolo_onnx: str | Path | None = None,
        device: str | None = None,
        route: str = "A",
        yolo_conf: float = DEFAULT_YOLO_CONF,
        yolo_iou: float = DEFAULT_YOLO_IOU,
        top_unknown_threshold: float = 0.5,
    ) -> None:
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.route = route
        self.yolo_conf = float(yolo_conf)
        self.yolo_iou = float(yolo_iou)
        self.top_unknown_threshold = float(top_unknown_threshold)
        self.hand_color, self.hand_color_meta = load_single_model(hand_color_ckpt, self.device)
        self.hand_symbol, self.hand_symbol_meta = load_single_model(hand_symbol_ckpt, self.device)
        self.top_color, self.top_color_meta = load_single_model(top_color_ckpt, self.device)
        self.top_symbol, self.top_symbol_meta = load_single_model(top_symbol_ckpt, self.device)
        self._yolo_session = None
        self._yolo_input = "images"
        self._yolo_size = 960
        self.yolo_onnx = Path(yolo_onnx) if yolo_onnx else None
        if self.yolo_onnx is not None and self.yolo_onnx.exists():
            self._init_yolo(self.yolo_onnx)
        elif yolo_onnx is not None:
            raise FileNotFoundError(f"YOLO ONNX not found: {yolo_onnx}")

    def _init_yolo(self, path: Path) -> None:
        _preload_cuda_libs()
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.log_severity_level = 3
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if self.device.type == "cuda" else ["CPUExecutionProvider"]
        self._yolo_session = ort.InferenceSession(str(path), so, providers=providers)
        self._yolo_input = self._yolo_session.get_inputs()[0].name
        shape = self._yolo_session.get_inputs()[0].shape
        if isinstance(shape, (list, tuple)) and len(shape) == 4 and isinstance(shape[2], int):
            self._yolo_size = int(shape[2])
        # Warm up CUDA EP.
        dummy = np.zeros((1, 3, self._yolo_size, self._yolo_size), dtype=np.float32)
        self._yolo_session.run(None, {self._yolo_input: dummy})

    def _detect_yolo(self, roi_rgb: np.ndarray) -> tuple[list[dict], float]:
        if self._yolo_session is None:
            raise RuntimeError("YOLO detector not loaded")
        t0 = time.perf_counter()
        x, r, left, top = letterbox_yolo(roi_rgb, self._yolo_size)
        out = self._yolo_session.run(None, {self._yolo_input: x})[0]
        dets = decode_yolo_output(out, r, left, top, conf=self.yolo_conf, iou=self.yolo_iou)
        return dets, (time.perf_counter() - t0) * 1000.0

    def predict_path(self, path: str | Path, *, route: str | None = None, timings: bool = False) -> dict:
        t0 = time.perf_counter()
        with Image.open(path) as im:
            rgb = np.asarray(im.convert("RGB"))
        decode_ms = (time.perf_counter() - t0) * 1000.0
        res = self.predict_rgb(rgb, route=route, timings=timings)
        if timings:
            res["timings_ms"]["decode"] = decode_ms
            res["timings_ms"]["total_with_decode"] = decode_ms + res["timings_ms"]["compute_total"]
        return res

    def predict_rgb(self, rgb: np.ndarray, *, route: str | None = None, timings: bool = False) -> dict:
        assert rgb.ndim == 3 and rgb.shape[2] == 3 and rgb.dtype == np.uint8
        route = (route or self.route).upper()
        stage_ms: dict[str, float] = {}

        # 1) frozen vision gate
        t0 = time.perf_counter()
        gate = analyze_rgb(rgb)
        stage_ms["vision_gate"] = (time.perf_counter() - t0) * 1000.0

        # 2) hand slot detection
        raw_slots: list[dict] = []
        if route == "A":
            t0 = time.perf_counter()
            stripes = HSV.detect_border_stripes(rgb)
            raw_slots = HSV.build_slots(stripes)
            stage_ms["hand_slot_cv"] = (time.perf_counter() - t0) * 1000.0
        elif route == "B":
            roi = rgb[ROI_Y : ROI_Y + ROI_H, ROI_X : ROI_X + ROI_W]
            dets, det_ms = self._detect_yolo(roi)
            stage_ms["hand_strip_yolo"] = det_ms
            dets_sorted = sorted(dets, key=lambda d: d["roi_box"][0])
            for i, d in enumerate(dets_sorted):
                rx, ry, rw, rh = d["roi_box"]
                vb = [int(round(rx)) + ROI_X, int(round(ry)) + ROI_Y, int(round(rw)), int(round(rh))]
                s = make_slot_dict(i, vb)
                s["det_score"] = round(d["score"], 4)
                raw_slots.append(s)
        else:
            raise ValueError(f"unknown route {route}")

        # 3) top-card v2 classifiers (decoupled RGB color + color-invariant symbol)
        t0 = time.perf_counter()
        img = Image.fromarray(rgb)
        tx, ty, tw, th = TOP_V2_CROP_BOX
        top_crop = img.crop((tx, ty, tx + tw, ty + th))
        tc_in = preprocess_pil(top_crop, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD).unsqueeze(0).to(self.device)
        ts_in = preprocess_symbol_torch([top_crop], TOP_V2_INPUT, self.device)
        effective_color = str(gate.get("effective_color") or "UNKNOWN")
        if effective_color not in S.EFFECTIVE_COLOR_VALUES:
            effective_color = "UNKNOWN"
        with torch.inference_mode():
            tc_logits = self.top_color(tc_in)
            ts_logits = self.top_symbol(ts_in)
            top_dec = decode_top_v2(
                tc_logits,
                ts_logits,
                effective_color=effective_color,
                unknown_threshold=self.top_unknown_threshold,
            )
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        stage_ms["top_card_cls"] = (time.perf_counter() - t0) * 1000.0
        top_color, top_symbol = top_dec["color"], top_dec["symbol"]
        if not (
            top_color == "UNKNOWN"
            or top_symbol == "UNKNOWN"
            or S.valid_color_symbol_combo(top_color, top_symbol, allow_partial_unknown=True)
        ):
            top_color, top_symbol = "UNKNOWN", "UNKNOWN"
        top_label = S.format_card_label(top_color, top_symbol)

        # 4) hand_slot_cls_v2 batch (color RGB + color-invariant symbol)
        t0 = time.perf_counter()
        hand_preds: list[dict] = []
        if raw_slots:
            crops = []
            for s in raw_slots:
                cx, cy, cw, ch = hand_slot_crop_box(s["visible_box"])
                crops.append(img.crop((cx, cy, cx + cw, cy + ch)))
            hx = preprocess_pil(crops, HAND_COLOR_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD).to(self.device)
            hs = preprocess_symbol_torch(crops, HAND_SYMBOL_INPUT, self.device)
            with torch.inference_mode():
                hc_logits = self.hand_color(hx)
                hs_logits = self.hand_symbol(hs)
                cp = decode_color_single(hc_logits)
                sp = decode_symbol_single(hs_logits)
            for c, s in zip(cp, sp):
                color = c["color"]
                symbol = s["symbol"]
                if symbol in S.WILD_SYMBOLS:
                    color = "WILD"
                valid = S.valid_color_symbol_combo(color, symbol, allow_partial_unknown=True)
                if not valid:
                    color, symbol = "UNKNOWN", "UNKNOWN"
                hand_preds.append(
                    {
                        "color": color,
                        "symbol": symbol,
                        "color_conf": c["probability"],
                        "symbol_conf": s["probability"],
                        "confidence": (c["probability"] * s["probability"]) if (color != "UNKNOWN" and symbol != "UNKNOWN") else 0.0,
                        "invalid_combo": not valid,
                    }
                )
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        stage_ms["hand_slot_cls"] = (time.perf_counter() - t0) * 1000.0

        slots_out: list[dict] = []
        hand_cards: list[dict] = []
        for i, (slot, pred) in enumerate(zip(raw_slots, hand_preds)):
            color, symbol = pred["color"], pred["symbol"]
            label = S.format_card_label(color, symbol)
            cb = [int(v) for v in slot["clickable_box"]]
            entry = {
                "slot": int(i),
                "visible_box": [int(v) for v in slot["visible_box"]],
                "clickable_box": cb,
                "visible_width_px": int(slot.get("visible_width_px", slot["visible_box"][2])),
                "color": color,
                "symbol": symbol,
                "label": label,
                "confidence": float(pred["confidence"]),
                "color_conf": float(pred["color_conf"]),
                "symbol_conf": float(pred["symbol_conf"]),
                "invalid_combo": bool(pred["invalid_combo"]),
            }
            if "det_score" in slot:
                entry["det_score"] = slot["det_score"]
            slots_out.append(entry)
            hand_cards.append({"card": label, "box": cb})

        # 5) deterministic engine + protocol parser
        gate_scene = str(gate.get("scene") or "other")
        turn_owner = "self" if gate.get("gate_operable") else "unknown"
        t0 = time.perf_counter()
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
            x_crop, y_crop = map_to_crop(parsed.x_norm, parsed.y_norm, CANVAS_W, CANVAS_H)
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
            stage_ms["compute_total"] = float(sum(v for k, v in stage_ms.items() if k in (
                "vision_gate", "hand_slot_cv", "hand_strip_yolo", "top_card_cls", "hand_slot_cls", "uno_engine"
            )))
            stage_ms["hand_total"] = float(
                stage_ms.get("hand_slot_cv", 0.0)
                + stage_ms.get("hand_strip_yolo", 0.0)
                + stage_ms.get("hand_slot_cls", 0.0)
            )
        return {
            "route": route,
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
                "raw_color": top_dec.get("raw_color"),
                "raw_symbol": top_dec.get("raw_symbol"),
                "wild_color_prob": top_dec.get("wild_color_prob"),
                "color_conf": top_dec.get("color_conf"),
                "symbol_conf": top_dec.get("symbol_conf"),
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
