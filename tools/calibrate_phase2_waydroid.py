#!/usr/bin/env python3
"""Phase-2 controlled single-point calibration for Waydroid UNO (1706x960).

DEFAULT MODE IS PURE READ-ONLY PREVIEW: captures one frame (read-only
exec-out screencap) and draws every configured button marker + 0..1000 grid;
zero device taps are possible without explicit ``--allow-tap``.

With ``--allow-tap`` the built-in 5-item micro-experiment wizard may send a
tap, but EVERY single tap first prints the exact pixel target ``(X, Y)`` and
waits for the operator to type ``y`` + Enter.  Anything else aborts that tap.
Production policy is CHALLENGE_POLICY = DO_NOT_CHALLENGE (never tap challenge).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from runtime.waydroid_capture import ADB_BIN, CaptureError as SerialError, DEFAULT_SERIAL, capture_rgb, is_device_online, resolve_serial

DEFAULT_CONFIG = ROOT / "config/waydroid_buttons_1706x960.json"
CANVAS_W, CANVAS_H = 1706, 960
EXPERIMENT_ITEMS = [
    ("1", "play_single_vs_confirm", "Single tap on a playable card: capture before/after; verify single-tap play vs second confirmation."),
    ("2", "uno_button_hand_shift", "Before/after UNO button tap + hand_strip_yolo hand-centre shift; auto-decide fast vs protected mode for UP/UPC."),
    ("3", "draw_pile", "Tap draw pile candidate; capture before/after response."),
    ("4", "color_wheel_4", "Verify 4-color wheel color_R/B/G/Y buttons with before/after captures."),
    ("5", "plus2_penalty", "Verify +2 penalty position response with before/after captures."),
]


STATE_BUTTONS = {
    "normal": ["draw_pile", "uno_btn"],
    "challenge_prompt": ["plus4_decline_btn", "plus4_challenge_btn"],
    "color_select": ["color_R", "color_B", "color_G", "color_Y"],
    "draw_result": ["draw_result_keep_btn", "draw_result_play_btn"],
}
STATE_ORDER = ("normal", "challenge_prompt", "color_select", "draw_result")
STATE_SOURCE_DEFAULTS = {
    "normal": "data/screenshots/game/uno_duo_g11.png",
    "challenge_prompt": "data/screenshots/game/uno_duo_g42.png",
    "color_select": "data/captures_track_a_v1/frames/r20261218_04/cap_000312_f00.png",
    "draw_result": "data/screenshots/game/uno_duo_g10.png",
}
BUTTON_PALETTE = {
    "draw_pile": (0, 220, 255),
    "uno_btn": (255, 60, 60),
    "color_R": (240, 50, 50),
    "color_B": (60, 110, 255),
    "color_G": (40, 210, 80),
    "color_Y": (245, 220, 40),
    "plus4_challenge_btn": (255, 120, 0),
    "plus4_decline_btn": (160, 255, 80),
    "draw_result_keep_btn": (200, 80, 255),
    "draw_result_play_btn": (0, 255, 180),
    "plus2_penalty_pos": (255, 0, 200),
}


class TapNotAllowed(PermissionError):
    pass


class UserAbortedTap(RuntimeError):
    pass


def load_config(path: str | Path = DEFAULT_CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def norm_to_pixel(x_norm: int | float, y_norm: int | float, w: int = CANVAS_W, h: int = CANVAS_H) -> tuple[int, int]:
    x = int(round(float(x_norm) / 1000.0 * (w - 1)))
    y = int(round(float(y_norm) / 1000.0 * (h - 1)))
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError(f"pixel target out of bounds: ({x}, {y})")
    return x, y


def pixel_to_norm(x: float, y: float, w: int = CANVAS_W, h: int = CANVAS_H) -> tuple[int, int]:
    return int(round(float(x) / (w - 1) * 1000.0)), int(round(float(y) / (h - 1) * 1000.0))


class AdbTapBackend:
    """Tap sender locked behind allow_tap; command is ONLY adb shell input tap."""

    def __init__(
        self,
        serial: str = DEFAULT_SERIAL,
        *,
        adb_bin: str = ADB_BIN,
        allow_tap: bool = False,
        runner: Callable[..., Any] = subprocess.run,
    ) -> None:
        self.serial = serial
        self.adb_bin = adb_bin
        self.allow_tap = bool(allow_tap)
        self.runner = runner

    def command_for(self, x: int, y: int) -> list[str]:
        return [self.adb_bin, "-s", self.serial, "shell", "input", "tap", str(int(x)), str(int(y))]

    def tap(self, x: int, y: int) -> Any:
        if not self.allow_tap:
            raise TapNotAllowed("taps are disabled; run preview mode or pass --allow-tap explicitly")
        if not (0 <= int(x) < CANVAS_W and 0 <= int(y) < CANVAS_H):
            raise ValueError(f"tap pixel out of canvas: ({x}, {y})")
        cmd = self.command_for(int(x), int(y))
        return self.runner(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10.0, check=False)


def confirm_and_tap(
    backend: AdbTapBackend,
    x: int,
    y: int,
    *,
    label: str = "target",
    confirm_fn: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
    x_norm: int | None = None,
    y_norm: int | None = None,
) -> bool:
    if not backend.allow_tap:
        raise TapNotAllowed("--allow-tap not enabled")
    if x_norm is None or y_norm is None:
        x_norm, y_norm = pixel_to_norm(x, y)
    out(f"[TAP CONFIRM] label={label} exact pixel target ({x}, {y}) normalized=({x_norm}, {y_norm}) canvas={CANVAS_W}x{CANVAS_H}")
    ans = confirm_fn(f"Send this ONE tap to ({x}, {y})? Type y + Enter to confirm: ")
    if str(ans).strip().lower() != "y":
        raise UserAbortedTap(f"tap cancelled for {label} at ({x}, {y})")
    backend.tap(x, y)
    out(f"[TAP SENT] {label} ({x}, {y})")
    return True


def draw_preview(rgb: np.ndarray, config: dict, *, title: str = "Phase-2 Waydroid calibration preview") -> Image.Image:
    im = Image.fromarray(rgb).convert("RGB")
    d = ImageDraw.Draw(im)
    w, h = im.size
    # Normalized 0..1000 grid every 100.
    for v in range(0, 1001, 100):
        px = int(round(v / 1000.0 * (w - 1)))
        py = int(round(v / 1000.0 * (h - 1)))
        d.line([(px, 0), (px, h - 1)], fill=(60, 60, 60), width=1)
        d.line([(0, py), (w - 1, py)], fill=(60, 60, 60), width=1)
        d.text((px + 3, 8), f"x={v}", fill=(255, 255, 0), stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((8, py + 3), f"y={v}", fill=(255, 255, 0), stroke_width=2, stroke_fill=(0, 0, 0))
    palette = {
        "draw_pile": (0, 220, 255),
        "uno_btn": (255, 60, 60),
        "color_R": (240, 50, 50),
        "color_B": (60, 110, 255),
        "color_G": (40, 210, 80),
        "color_Y": (245, 220, 40),
        "plus4_challenge_btn": (255, 120, 0),
        "plus4_decline_btn": (160, 255, 80),
        "draw_result_keep_btn": (200, 80, 255),
        "draw_result_play_btn": (0, 255, 180),
        "plus2_penalty_pos": (255, 0, 200),
    }
    buttons = config.get("buttons", {})
    for name, cfg in buttons.items():
        xn, yn = int(cfg["x_norm"]), int(cfg["y_norm"])
        px, py = norm_to_pixel(xn, yn, w, h)
        col = palette.get(name, (255, 255, 255))
        d.ellipse([px - 16, py - 16, px + 16, py + 16], outline=col, width=4)
        d.line([(px - 22, py), (px + 22, py)], fill=col, width=3)
        d.line([(px, py - 22), (px, py + 22)], fill=col, width=3)
        label = f"{name} n=({xn},{yn}) px=({px},{py})" + ("" if cfg.get("verified") else " [UNVERIFIED]")
        ty = max(2, py - 42)
        d.text((max(2, px - 70), ty), label, fill=col, stroke_width=2, stroke_fill=(0, 0, 0))
    policy = config.get("CHALLENGE_POLICY", "DO_NOT_CHALLENGE")
    d.text((12, h - 28), f"{title} | CHALLENGE_POLICY={policy} | preview-mode: zero taps sent", fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    return im


def _preview_font(size: int = 14):
    for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
               "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def draw_state_preview(rgb: np.ndarray, config: dict, state: str) -> Image.Image:
    """Clean zero-text-overlap preview: geometric markers on screenshot +
    legend below the image (no text ever drawn over game pixels)."""
    if state not in STATE_BUTTONS:
        raise ValueError(f"unknown state {state}")
    im = Image.fromarray(rgb).convert("RGB")
    w, h = im.size
    d = ImageDraw.Draw(im)
    buttons = config.get("buttons", {})
    names = STATE_BUTTONS[state]
    for name in names:
        cfg = buttons.get(name) or {}
        if "x_norm" not in cfg:
            continue
        px, py = norm_to_pixel(int(cfg["x_norm"]), int(cfg["y_norm"]), w, h)
        col = BUTTON_PALETTE.get(name, (255, 255, 255))
        d.ellipse([px - 24, py - 24, px + 24, py + 24], outline=(255, 255, 255), width=8)
        d.ellipse([px - 24, py - 24, px + 24, py + 24], outline=col, width=4)
        d.ellipse([px - 7, py - 7, px + 7, py + 7], fill=col, outline=(255, 255, 255), width=2)
        d.line([(px - 32, py), (px + 32, py)], fill=col, width=3)
        d.line([(px, py - 32), (px, py + 32)], fill=col, width=3)
    legend_h = 104
    out = Image.new("RGB", (w, h + legend_h), (245, 245, 245))
    out.paste(im, (0, 0))
    dl = ImageDraw.Draw(out)
    dl.rectangle([0, h, w, h + legend_h], fill=(24, 28, 36))
    policy = config.get("CHALLENGE_POLICY", "DO_NOT_CHALLENGE")
    f_title = _preview_font(16)
    f_body = _preview_font(14)
    dl.text(
        (14, h + 10),
        f"STATE={state} | markers={len(names)} | verified=false | CHALLENGE_POLICY={policy} | read-only preview (zero taps sent)",
        fill=(255, 255, 255), font=f_title,
    )
    for i, name in enumerate(names):
        cfg = buttons.get(name) or {}
        xn, yn = int(cfg.get("x_norm", 0)), int(cfg.get("y_norm", 0))
        px, py = norm_to_pixel(xn, yn, w, h)
        col = BUTTON_PALETTE.get(name, (255, 255, 255))
        col_x = 16 + (i % 2) * (w // 2)
        row_y = h + 40 + (i // 2) * 30
        dl.rectangle([col_x, row_y + 4, col_x + 18, row_y + 20], fill=col, outline=(255, 255, 255))
        text = f"#{i + 1} {name}  norm=({xn},{yn})  px=({px},{py})"
        dl.text((col_x + 26, row_y), text, fill=(255, 255, 255), font=f_body)
    return out


def run_per_state_preview(
    config: dict,
    *,
    out_dir: str | Path | None = None,
    images: dict[str, str | Path] | None = None,
    serial: str = DEFAULT_SERIAL,
) -> list[Path]:
    """Write 4 independent clean per-state preview PNGs (2-4 markers each)."""
    out_dir = Path(out_dir) if out_dir else ROOT / "runs/phase2_preview_clean"
    out_dir.mkdir(parents=True, exist_ok=True)
    configured = ((config.get("calibration") or {}).get("sources") or {})
    written: list[Path] = []
    for state in STATE_ORDER:
        image_path = None
        if images and images.get(state):
            image_path = Path(images[state])
        else:
            cand = configured.get(state) or STATE_SOURCE_DEFAULTS.get(state)
            if cand:
                p = Path(cand)
                image_path = p if p.is_absolute() else ROOT / p
        if image_path is not None and Path(image_path).exists():
            with Image.open(image_path) as im:
                rgb = np.asarray(im.convert("RGB"))
        else:
            rgb = capture_rgb(serial, "png")
        preview = draw_state_preview(rgb, config, state)
        out_path = out_dir / f"{state}.png"
        preview.save(out_path)
        written.append(out_path)
    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "output_dir": str(out_dir),
        "states": {
            s: {
                "file": f"{s}.png",
                "buttons": STATE_BUTTONS[s],
            }
            for s in STATE_ORDER
        },
        "read_only": True,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return written


def frame_diff(before: np.ndarray, after: np.ndarray) -> dict:
    if before.shape != after.shape:
        return {"same_shape": False, "mean_abs_diff": None, "changed_fraction": None}
    diff = np.abs(before.astype(np.int16) - after.astype(np.int16))
    per_pixel = diff.max(axis=-1)
    return {
        "same_shape": True,
        "mean_abs_diff": round(float(diff.mean()), 3),
        "changed_fraction": round(float((per_pixel > 18).mean()), 5),
    }


def detect_hand_slots(rgb: np.ndarray, predictor: Any = None) -> dict:
    """Run hand_strip_yolo (v3 2-class or v2 single-class) and compute hand centre."""
    if predictor is None:
        from tools.shadow_mode_waydroid import build_predictor

        predictor = build_predictor("yolo")
    if hasattr(predictor, "_detect_yolo_multi"):
        from track_a_v3.yolo_data_v3 import ROI_H, ROI_W, ROI_X, ROI_Y

        roi = rgb[ROI_Y : ROI_Y + ROI_H, ROI_X : ROI_X + ROI_W]
        dets, ms = predictor._detect_yolo_multi(roi)
        boxes = []
        for d in dets:
            if d["class_id"] != 0:
                continue
            rx, ry, rw, rh = d["roi_box"]
            boxes.append([rx + ROI_X, ry + ROI_Y, rw, rh])
    else:
        import torch  # noqa: F401
        from legacy.track_a_v2.pipeline_v2 import (
            ROI_H,
            ROI_W,
            ROI_X,
            ROI_Y,
            decode_yolo_output,
            letterbox_yolo,
        )

        roi = rgb[ROI_Y : ROI_Y + ROI_H, ROI_X : ROI_X + ROI_W]
        x_in, r, left, top = letterbox_yolo(roi, predictor._yolo_size)
        out = predictor._yolo_session.run(None, {predictor._yolo_input: x_in})[0]
        dets = decode_yolo_output(out, r, left, top, conf=predictor.yolo_conf, iou=predictor.yolo_iou)
        boxes = []
        ms = 0.0
        for d in dets:
            rx, ry, rw, rh = d["roi_box"]
            boxes.append([rx + ROI_X, ry + ROI_Y, rw, rh])
    boxes.sort(key=lambda b: b[0])
    if not boxes:
        center = None
        union = None
    else:
        xs0 = min(b[0] for b in boxes)
        ys0 = min(b[1] for b in boxes)
        xs1 = max(b[0] + b[2] for b in boxes)
        ys1 = max(b[1] + b[3] for b in boxes)
        union = [round(xs0, 2), round(ys0, 2), round(xs1 - xs0, 2), round(ys1 - ys0, 2)]
        center = [round((xs0 + xs1) / 2.0, 2), round((ys0 + ys1) / 2.0, 2)]
    return {
        "hand_count": len(boxes),
        "boxes": [[round(float(v), 2) for v in b] for b in boxes],
        "union_box": union,
        "center_px": center,
        "inference_ms": round(float(ms), 2),
    }


def decide_uno_interaction_mode(before: dict, after: dict, *, threshold_px: float = 8.0) -> dict:
    c0, c1 = before.get("center_px"), after.get("center_px")
    count_same = int(before.get("hand_count", 0)) == int(after.get("hand_count", 0))
    if c0 is None or c1 is None:
        shift = None
        dx = dy = None
        mode = "protected"
        reason = "hand detection missing before/after; protect with re-detect"
    else:
        dx = round(float(c1[0]) - float(c0[0]), 2)
        dy = round(float(c1[1]) - float(c0[1]), 2)
        shift = round(float((dx * dx + dy * dy) ** 0.5), 2)
        if count_same and shift <= float(threshold_px):
            mode = "fast"
            reason = f"hand count unchanged and centre shift {shift}px <= {threshold_px}px: direct P/UP after UNO tap"
        else:
            mode = "protected"
            reason = f"hand count changed or centre shift {'>'+str(threshold_px)+'px' if shift > threshold_px else 'mismatch'}: re-detect hand crops after UNO tap"
    return {
        "threshold_px": threshold_px,
        "dx_px": dx,
        "dy_px": dy,
        "shift_px": shift,
        "hand_count_same": count_same,
        "mode_decision": mode,
        "reason": reason,
    }


def _save_rgb(path: Path, rgb: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb).save(path)


def _button_pixel(config: dict, name: str) -> tuple[int, int, int, int]:
    cfg = config["buttons"][name]
    xn, yn = int(cfg["x_norm"]), int(cfg["y_norm"])
    px, py = norm_to_pixel(xn, yn)
    return px, py, xn, yn


def _parse_target(text: str) -> tuple[int, int]:
    parts = [p for p in str(text).replace(",", " ").split() if p]
    if len(parts) != 2:
        raise ValueError("expected two normalized integers x y")
    xn, yn = int(parts[0]), int(parts[1])
    if not (0 <= xn <= 1000 and 0 <= yn <= 1000):
        raise ValueError("normalized coords must be 0..1000")
    return xn, yn


def run_experiment(
    name: str,
    config: dict,
    *,
    backend: AdbTapBackend,
    capture_fn: Callable[[], np.ndarray],
    out_dir: Path,
    confirm_fn: Callable[[str], str] = input,
    ask_fn: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
    sleep_fn: Callable[[float], None] = time.sleep,
    hand_detector: Callable[[np.ndarray], dict] | None = None,
    target_norm: tuple[int, int] | None = None,
    wait_s: float = 0.8,
) -> dict:
    """Run one controlled micro-experiment (every tap goes through confirm_and_tap)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    det = hand_detector or (lambda rgb: detect_hand_slots(rgb))
    result: dict[str, Any] = {"experiment": name, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")}

    def _snap(tag: str) -> np.ndarray:
        arr = capture_fn()
        _save_rgb(out_dir / f"{name}_{tag}.png", arr)
        return arr

    if name == "play_single_vs_confirm":
        if target_norm is None:
            raw = ask_fn("Enter normalized target x y for playable card tap [default 500 800]: ")
            target_norm = _parse_target(raw) if raw.strip() else (500, 800)
        xn, yn = target_norm
        px, py = norm_to_pixel(xn, yn)
        before = _snap("before")
        confirm_and_tap(backend, px, py, label="play_probe", confirm_fn=confirm_fn, out=out, x_norm=xn, y_norm=yn)
        sleep_fn(wait_s)
        after1 = _snap("after_first_tap")
        d1 = frame_diff(before, after1)
        ans = ask_fn("Did the first tap already complete the play/action? [y/n]: ").strip().lower()
        result.update(
            {
                "target_pixel": [px, py],
                "target_norm": [xn, yn],
                "diff_after_first_tap": d1,
                "first_tap_completed": ans == "y",
                "interaction_mode": "single_tap" if ans == "y" else "needs_second_confirm_or_more",
                "wait_s": wait_s,
            }
        )
        if ans != "y":
            out(f"[play] first tap did not complete; optionally testing second confirm tap at ({px}, {py})")
            try:
                confirm_and_tap(backend, px, py, label="play_probe_second_confirm", confirm_fn=confirm_fn, out=out, x_norm=xn, y_norm=yn)
                sleep_fn(wait_s)
                after2 = _snap("after_second_tap")
                d2 = frame_diff(before, after2)
                result["diff_after_second_tap"] = d2
                result["second_confirm_tap_sent"] = True
            except UserAbortedTap as exc:
                result["second_confirm_tap_sent"] = False
                result["second_confirm_aborted"] = str(exc)
        else:
            result["second_confirm_tap_sent"] = False
        return result

    if name == "uno_button_hand_shift":
        px, py, xn, yn = _button_pixel(config, "uno_btn")
        before = _snap("before")
        hb = det(before)
        confirm_and_tap(backend, px, py, label="uno_btn", confirm_fn=confirm_fn, out=out, x_norm=xn, y_norm=yn)
        sleep_fn(wait_s)
        after = _snap("after")
        ha = det(after)
        decision = decide_uno_interaction_mode(hb, ha)
        result.update(
            {
                "button": "uno_btn",
                "target_pixel": [px, py],
                "target_norm": [xn, yn],
                "hand_before": hb,
                "hand_after": ha,
                "diff": frame_diff(before, after),
                **decision,
            }
        )
        out(f"[uno] shift_px={decision['shift_px']} decision={decision['mode_decision']} ({decision['reason']})")
        return result

    if name == "draw_pile":
        px, py, xn, yn = _button_pixel(config, "draw_pile")
        before = _snap("before")
        confirm_and_tap(backend, px, py, label="draw_pile", confirm_fn=confirm_fn, out=out, x_norm=xn, y_norm=yn)
        sleep_fn(wait_s)
        after = _snap("after")
        result.update({"button": "draw_pile", "target_pixel": [px, py], "target_norm": [xn, yn], "diff": frame_diff(before, after)})
        return result

    if name == "color_wheel_4":
        probes = []
        for cname in ("color_R", "color_B", "color_G", "color_Y"):
            px, py, xn, yn = _button_pixel(config, cname)
            before = capture_fn()
            _save_rgb(out_dir / f"{name}_{cname}_before.png", before)
            try:
                confirm_and_tap(backend, px, py, label=cname, confirm_fn=confirm_fn, out=out, x_norm=xn, y_norm=yn)
            except UserAbortedTap as exc:
                probes.append({"button": cname, "target_pixel": [px, py], "target_norm": [xn, yn], "aborted": str(exc)})
                continue
            sleep_fn(wait_s)
            after = capture_fn()
            _save_rgb(out_dir / f"{name}_{cname}_after.png", after)
            probes.append({"button": cname, "target_pixel": [px, py], "target_norm": [xn, yn], "diff": frame_diff(before, after)})
        result.update({"buttons": ["color_R", "color_B", "color_G", "color_Y"], "probes": probes})
        return result

    if name == "plus2_penalty":
        px, py, xn, yn = _button_pixel(config, "plus2_penalty_pos")
        before = _snap("before")
        confirm_and_tap(backend, px, py, label="plus2_penalty_pos", confirm_fn=confirm_fn, out=out, x_norm=xn, y_norm=yn)
        sleep_fn(wait_s)
        after = _snap("after")
        result.update({"button": "plus2_penalty_pos", "target_pixel": [px, py], "target_norm": [xn, yn], "diff": frame_diff(before, after)})
        return result

    raise ValueError(f"unknown experiment {name}")


def run_wizard(
    config: dict,
    *,
    backend: AdbTapBackend,
    capture_fn: Callable[[], np.ndarray],
    out_dir: Path,
    selected: list[str] | None = None,
    confirm_fn: Callable[[str], str] = input,
    ask_fn: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
    sleep_fn: Callable[[float], None] = time.sleep,
    hand_detector: Callable[[np.ndarray], dict] | None = None,
    targets: dict[str, tuple[int, int]] | None = None,
) -> dict:
    if not backend.allow_tap:
        raise TapNotAllowed("wizard requires explicit --allow-tap")
    names = ["play_single_vs_confirm", "uno_button_hand_shift", "draw_pile", "color_wheel_4", "plus2_penalty"]
    if selected:
        names = [n for n in names if n in selected or any(n.startswith(s) for s in selected)]
    out("=" * 70)
    out("Phase-2 5-item micro-experiment wizard (every tap needs y+Enter confirmation)")
    for idx, (num, nm, desc) in enumerate(EXPERIMENT_ITEMS, 1):
        out(f"  {num}) {nm}: {desc}")
    out(f"CHALLENGE_POLICY={config.get('CHALLENGE_POLICY', 'DO_NOT_CHALLENGE')} -> challenge button is never auto-tapped")
    out("=" * 70)
    results = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for nm in names:
        out(f"\n--- Running experiment: {nm} ---")
        try:
            res = run_experiment(
                nm,
                config,
                backend=backend,
                capture_fn=capture_fn,
                out_dir=out_dir,
                confirm_fn=confirm_fn,
                ask_fn=ask_fn,
                out=out,
                sleep_fn=sleep_fn,
                hand_detector=hand_detector,
                target_norm=(targets or {}).get(nm),
            )
        except UserAbortedTap as exc:
            res = {"experiment": nm, "aborted": str(exc)}
        results.append(res)
    summary = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"), "challenge_policy": config.get("CHALLENGE_POLICY"), "results": results}
    (out_dir / "results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    out(f"[wizard] saved results -> {out_dir / 'results.json'}")
    return summary


def make_preview(
    config: dict,
    *,
    image_path: str | Path | None = None,
    serial: str = DEFAULT_SERIAL,
    out_path: str | Path,
) -> Path:
    if image_path is not None:
        with Image.open(image_path) as im:
            rgb = np.asarray(im.convert("RGB"))
    else:
        rgb = capture_rgb(serial, "png")
    preview = draw_preview(rgb, config)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    preview.save(out_path)
    return out_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", default=DEFAULT_SERIAL,
                    help="ADB serial (default: WAYDROID_ADB_SERIAL / ANDROID_SERIAL env)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--preview-out", default=None)
    ap.add_argument("--image", default=None, help="offline image for preview only")
    ap.add_argument("--allow-tap", action="store_true", help="explicit opt-in enabling confirmed single taps")
    ap.add_argument("--wizard", action="store_true")
    ap.add_argument("--experiment", default=None, help="comma separated experiment names/ids")
    ap.add_argument("--tap", default=None, help="single confirmed tap on a named config button (requires --allow-tap)")
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--per-state-preview", action="store_true",
                    help="write 4 independent clean per-state preview PNGs to runs/phase2_preview_clean/")
    ap.add_argument("--per-state-out", default=None)
    args = ap.parse_args(argv)
    serial_arg = args.serial
    if args.image is None or args.allow_tap:
        try:
            serial_arg = resolve_serial(args.serial)
        except SerialError as exc:
            print(f"[calibrate] {exc}")
            return 2
    config = load_config(args.config)
    if args.per_state_preview:
        ps_out = Path(args.per_state_out) if args.per_state_out else ROOT / "runs/phase2_preview_clean"
        written = run_per_state_preview(config, out_dir=ps_out)
        for wp in written:
            print(f"[preview-clean] {wp}")
        print(f"[preview-clean] 4 clean per-state previews saved -> {ps_out} (zero taps sent)")
        if not args.allow_tap:
            return 0
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / f"runs/phase2_calibration_{ts}"
    out_dir.mkdir(parents=True, exist_ok=True)
    preview_out = Path(args.preview_out) if args.preview_out else out_dir / "preview_buttons.png"

    # Preview is read-only and is the default action.
    if not args.no_preview:
        if args.image is None and not is_device_online(serial_arg):
            print(f"[calibrate] device offline: {serial_arg}; use --image for offline preview")
            return 2
        p = make_preview(config, image_path=args.image, serial=serial_arg, out_path=preview_out)
        print(f"[preview] read-only preview saved -> {p} (zero taps sent)")
    if not args.allow_tap:
        if args.wizard or args.experiment or args.tap:
            print("[calibrate] --allow-tap not set: staying in pure preview mode (zero taps possible).")
        return 0

    backend = AdbTapBackend(serial_arg, allow_tap=True)
    if args.tap:
        if args.tap not in config["buttons"]:
            print(f"unknown button {args.tap}")
            return 2
        if args.tap == "plus4_challenge_btn":
            print("[calibrate] refused: CHALLENGE_POLICY=DO_NOT_CHALLENGE forbids tapping challenge button")
            return 3
        xn, yn = int(config["buttons"][args.tap]["x_norm"]), int(config["buttons"][args.tap]["y_norm"])
        px, py = norm_to_pixel(xn, yn)
        try:
            confirm_and_tap(backend, px, py, label=args.tap, x_norm=xn, y_norm=yn)
        except UserAbortedTap as exc:
            print(f"[calibrate] {exc}")
            return 1
        return 0
    if args.experiment or args.wizard:
        selected = None
        if args.experiment:
            id_to_name = {num: nm for num, nm, _ in EXPERIMENT_ITEMS}
            selected = [id_to_name.get(s.strip(), s.strip()) for s in args.experiment.split(",") if s.strip()]
        res = run_wizard(
            config,
            backend=backend,
            capture_fn=lambda: capture_rgb(serial_arg, "png"),
            out_dir=out_dir,
            selected=selected,
        )
        return 0
    print("[calibrate] --allow-tap set but no --wizard/--experiment/--tap requested; preview only done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
