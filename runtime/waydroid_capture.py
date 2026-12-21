"""Read-only Waydroid frame capture backends + RAW RGBA vs PNG benchmark.

ONLY read-only device commands are implemented here: ``adb devices`` and
``adb -s <serial> exec-out screencap [-p]``.  This module contains zero input /
tap / swipe / keyevent / shell commands and never modifies device state.
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import statistics
import struct
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

DEFAULT_SERIAL = "192.168.240.112:5555"
EXPECTED_W, EXPECTED_H = 1706, 960
ADB_BIN = shutil.which("adb") or "/usr/bin/adb"


class CaptureError(RuntimeError):
    pass


def _run_adb(args: list[str], serial: str | None = None, timeout: float = 10.0) -> bytes:
    cmd = [ADB_BIN]
    if serial:
        cmd += ["-s", str(serial)]
    cmd += list(args)
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise CaptureError(f"adb command timed out: {cmd}") from exc
    if proc.returncode != 0:
        raise CaptureError(f"adb failed rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace')[:300]}")
    return proc.stdout


def is_device_online(serial: str = DEFAULT_SERIAL, timeout: float = 5.0) -> bool:
    """Read-only ``adb devices -l`` online check."""
    try:
        out = _run_adb(["devices", "-l"], serial=None, timeout=timeout).decode("utf-8", "replace")
    except Exception:
        return False
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == serial and parts[1] == "device":
            return True
    return False


def parse_raw_screencap(data: bytes) -> np.ndarray:
    """Parse ``screencap`` raw RGBA/RGBX stream -> RGB uint8 ``(H, W, 3)``.

    Android raw header: 3 little-endian uint32 (width, height, format) or
    4 uint32 with trailing colorspace (16-byte header).  The header length is
    inferred from total byte size so both variants work.  Pixel format 1
    (RGBA_8888) / 2 (RGBX_8888) are 4-byte, format 3 (RGB_888) is 3-byte.
    """
    if len(data) < 12:
        raise CaptureError("raw screencap too short")
    w, h, fmt = struct.unpack("<III", data[:12])
    if not (16 <= w <= 8192 and 16 <= h <= 8192):
        raise CaptureError(f"invalid raw header dimensions {w}x{h}")
    if fmt in (1, 2):
        bpp = 4
    elif fmt == 3:
        bpp = 3
    else:
        raise CaptureError(f"unsupported screencap pixel format {fmt}")
    expected = w * h * bpp
    header_len = len(data) - expected
    if header_len not in (12, 16):
        raise CaptureError(f"raw payload size mismatch: len={len(data)} expected={expected} header={header_len}")
    payload = data[header_len:]
    arr = np.frombuffer(payload, dtype=np.uint8).reshape(h, w, bpp)
    return np.ascontiguousarray(arr[..., :3])


def parse_png_bytes(data: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as im:
        return np.asarray(im.convert("RGB"))


def capture_raw(serial: str = DEFAULT_SERIAL, timeout: float = 10.0) -> np.ndarray:
    """Read-only uncompressed RAW capture (one exec-out screencap)."""
    data = _run_adb(["exec-out", "screencap"], serial=serial, timeout=timeout)
    return parse_raw_screencap(data)


def capture_png(serial: str = DEFAULT_SERIAL, timeout: float = 15.0) -> np.ndarray:
    """Read-only PNG capture (exec-out screencap -p)."""
    data = _run_adb(["exec-out", "screencap", "-p"], serial=serial, timeout=timeout)
    return parse_png_bytes(data)


def capture_rgb(serial: str = DEFAULT_SERIAL, mode: str = "raw", timeout: float = 10.0) -> np.ndarray:
    if mode == "raw":
        return capture_raw(serial, timeout=timeout)
    if mode == "png":
        return capture_png(serial, timeout=timeout)
    raise ValueError(f"unknown capture mode {mode}")


def benchmark_backend(
    serial: str = DEFAULT_SERIAL,
    *,
    n_runs: int = 20,
    warmup: int = 2,
    preferred: str = "raw",
    timeout: float = 15.0,
) -> dict:
    """Read-only benchmark: RAW RGBA vs PNG, plus 2-frame debounce + v3 compute."""
    if not is_device_online(serial):
        return {"serial": serial, "device_online": False, "error": "device offline; no capture attempted"}
    env_info = {
        "adb": ADB_BIN,
        "ffmpeg": shutil.which("ffmpeg"),
        "scrcpy": shutil.which("scrcpy"),
        "existing_paths": {
            "scrcpy": bool(shutil.which("scrcpy")),
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "waydroid_screencap": "adb exec-out screencap (read-only)",
        },
    }
    results: dict[str, Any] = {"serial": serial, "device_online": True, "n_runs": n_runs, "warmup": warmup, "tools": env_info, "backends": {}}
    frames: dict[str, np.ndarray] = {}
    for mode in ("raw", "png"):
        fn = capture_raw if mode == "raw" else capture_png
        try:
            for _ in range(warmup):
                fn(serial, timeout=timeout)
            rows = []
            last = None
            for _ in range(n_runs):
                t0 = time.perf_counter()
                arr = fn(serial, timeout=timeout)
                dt = (time.perf_counter() - t0) * 1000.0
                rows.append(dt)
                last = arr
            frames[mode] = last
            results["backends"][mode] = {
                "ok": True,
                "shape": list(last.shape),
                "expected_shape": [EXPECTED_H, EXPECTED_W, 3],
                "matches_canvas": bool(last.shape == (EXPECTED_H, EXPECTED_W, 3)),
                "total_ms": _stats(rows),
            }
        except Exception as exc:
            results["backends"][mode] = {"ok": False, "error": str(exc)[:500]}
    if "raw" in frames and "png" in frames and frames["raw"].shape == frames["png"].shape:
        diff = np.abs(frames["raw"].astype(np.int16) - frames["png"].astype(np.int16))
        results["raw_vs_png_consistency"] = {
            "mean_abs_diff": round(float(diff.mean()), 3),
            "p99_abs_diff": round(float(np.percentile(diff, 99)), 2),
            "same_shape": True,
            "note": "captures are separate frames; small diffs may come from live animation",
        }
    # Optional end-to-end budget check using Track A v3 if models exist.
    try:
        results["end_to_end_debounce_plus_v3"] = measure_debounce_plus_v3(serial, preferred, timeout=timeout)
    except Exception as exc:
        results["end_to_end_debounce_plus_v3"] = {"ok": False, "error": str(exc)[:300]}
    return results


def _stats(rows: list[float]) -> dict:
    s = sorted(rows)
    n = len(s)

    def pct(p: float) -> float:
        if n == 1:
            return float(s[0])
        idx = (n - 1) * p
        lo, hi = int(idx), min(n - 1, int(idx) + 1)
        return float(s[lo] + (s[hi] - s[lo]) * (idx - lo))

    return {
        "p50_ms": round(statistics.median(s), 2),
        "p95_ms": round(pct(0.95), 2),
        "p99_ms": round(pct(0.99), 2),
        "mean_ms": round(statistics.mean(s), 2),
        "min_ms": round(min(s), 2),
        "max_ms": round(max(s), 2),
    }


def measure_debounce_plus_v3(serial: str = DEFAULT_SERIAL, capture_mode: str = "raw", *, timeout: float = 15.0) -> dict:
    """Measure 2-frame stability debounce + Track A v3 compute end-to-end (<500ms)."""
    root = Path(__file__).resolve().parents[1]
    ckpt_root = root / "runs/track_a_v2_train_20261218"
    top_root = root / "runs/track_a_v3_train_20261218/top_v3/checkpoints"
    yolo_onnx = root / "runs/track_a_v3_train_20261218/yolo/card_top_yolo.onnx"
    from track_a_v3.pipeline_v3 import TrackAV3Predictor

    pred = TrackAV3Predictor(
        hand_color_ckpt=ckpt_root / "hand_v2/checkpoints/hand_color_best.pt",
        hand_symbol_ckpt=ckpt_root / "hand_v2/checkpoints/hand_symbol_best.pt",
        top_color_ckpt=top_root / "top_color_best.pt",
        top_symbol_ckpt=top_root / "top_symbol_best.pt",
        yolo_onnx=yolo_onnx,
        top_crop_mode="yolo",
    )
    # Warm up capture + inference.
    cap0 = capture_rgb(serial, capture_mode, timeout=timeout)
    for _ in range(3):
        pred.predict_rgb(cap0, timings=True)

    def debounce_key(res: dict) -> tuple:
        return (
            bool(res["gate"]["gate_operable"]),
            res["scene"],
            res["effective_color"],
            int(res["hand_count"]),
        )

    rows = []
    prev_key = None
    prev_frame = None
    for _ in range(10):
        t0 = time.perf_counter()
        frame = capture_rgb(serial, capture_mode, timeout=timeout)
        # 2-frame debounce: two consecutive captures with identical state key.
        res1 = pred.predict_rgb(frame, timings=True)
        key1 = debounce_key(res1)
        frame2 = capture_rgb(serial, capture_mode, timeout=timeout)
        res2 = pred.predict_rgb(frame2, timings=True)
        key2 = debounce_key(res2)
        stable = key1 == key2
        total_ms = (time.perf_counter() - t0) * 1000.0
        rows.append({"total_ms": round(total_ms, 2), "stable": stable, "key1": key1, "key2": key2, "compute_ms": round(res2["timings_ms"]["compute_total"], 2)})
        prev_key, prev_frame = key2, frame2
    totals = _stats([r["total_ms"] for r in rows])
    return {
        "ok": True,
        "capture_mode": capture_mode,
        "n_runs": len(rows),
        "definition": "2 consecutive read-only captures each run through v3 pipeline; stability key = (gate_operable, scene, effective_color, hand_count)",
        "total_ms": totals,
        "budget_ms": 500.0,
        "under_500ms_p95": bool(totals["p95_ms"] < 500.0),
        "stable_frames": sum(1 for r in rows if r["stable"]),
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", default=DEFAULT_SERIAL)
    ap.add_argument("--benchmark", action="store_true")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--mode", choices=["raw", "png"], default="raw")
    ap.add_argument("--out", default=None)
    ap.add_argument("--preview", default=None)
    args = ap.parse_args(argv)
    if args.benchmark:
        res = benchmark_backend(args.serial, n_runs=args.runs, warmup=args.warmup, preferred=args.mode)
        txt = json.dumps(res, ensure_ascii=False, indent=2)
        print(txt)
        if args.out:
            p = Path(args.out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(txt, encoding="utf-8")
        return 0 if res.get("device_online") else 2
    if not is_device_online(args.serial):
        print("device offline")
        return 2
    t0 = time.perf_counter()
    arr = capture_rgb(args.serial, args.mode)
    ms = (time.perf_counter() - t0) * 1000.0
    print(f"captured {arr.shape} mode={args.mode} in {ms:.1f} ms")
    if args.preview:
        Path(args.preview).parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(arr).save(args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
