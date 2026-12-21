"""Read-only Waydroid frame capture backends + RAW RGBA vs PNG benchmark.

This module intentionally has no dependency on inference packages (for example
``track_a_v3``); the optional end-to-end v3 benchmark lives in
``track_a_v3.capture_benchmark`` and depends on this module, not vice versa.

ONLY read-only device commands are implemented here: ``adb devices`` and
``adb -s <serial> exec-out screencap [-p]``.  This module contains zero input /
tap / swipe / keyevent / shell commands and never modifies device state.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import statistics
import struct
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

SERIAL_ENV_VARS = ("WAYDROID_ADB_SERIAL", "ANDROID_SERIAL")


def _env_serial() -> str | None:
    for name in SERIAL_ENV_VARS:
        val = os.environ.get(name)
        if val and val.strip():
            return val.strip()
    return None


# Resolved lazily via resolve_serial() / overridable with --serial.
DEFAULT_SERIAL: str | None = _env_serial()
EXPECTED_W, EXPECTED_H = 1706, 960
ADB_BIN = shutil.which("adb") or "/usr/bin/adb"


class CaptureError(RuntimeError):
    pass


def resolve_serial(serial: str | None = None) -> str:
    """Return an explicit serial, WAYDROID_ADB_SERIAL/ANDROID_SERIAL, or raise."""
    value = (serial or _env_serial() or "").strip()
    if not value:
        raise CaptureError(
            "ADB device serial not configured; set WAYDROID_ADB_SERIAL "
            "(or ANDROID_SERIAL) or pass --serial"
        )
    return value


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


def is_device_online(serial: str | None = None, timeout: float = 5.0) -> bool:
    """Read-only ``adb devices -l`` online check."""
    try:
        target = resolve_serial(serial)
        out = _run_adb(["devices", "-l"], serial=None, timeout=timeout).decode("utf-8", "replace")
    except Exception:
        return False
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == target and parts[1] == "device":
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


def capture_raw(serial: str | None = None, timeout: float = 10.0) -> np.ndarray:
    """Read-only uncompressed RAW capture (one exec-out screencap)."""
    data = _run_adb(["exec-out", "screencap"], serial=resolve_serial(serial), timeout=timeout)
    return parse_raw_screencap(data)


def capture_png(serial: str | None = None, timeout: float = 15.0) -> np.ndarray:
    """Read-only PNG capture (exec-out screencap -p)."""
    data = _run_adb(["exec-out", "screencap", "-p"], serial=resolve_serial(serial), timeout=timeout)
    return parse_png_bytes(data)


def capture_rgb(serial: str | None = None, mode: str = "raw", timeout: float = 10.0) -> np.ndarray:
    if mode == "raw":
        return capture_raw(serial, timeout=timeout)
    if mode == "png":
        return capture_png(serial, timeout=timeout)
    raise ValueError(f"unknown capture mode {mode}")


def benchmark_backend(
    serial: str | None = None,
    *,
    n_runs: int = 20,
    warmup: int = 2,
    preferred: str = "raw",
    timeout: float = 15.0,
) -> dict:
    """Read-only benchmark: RAW RGBA vs PNG capture latency."""
    try:
        serial = resolve_serial(serial)
    except CaptureError as exc:
        return {"serial": serial, "device_online": False, "error": str(exc)}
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", default=DEFAULT_SERIAL,
                    help="ADB serial (default: WAYDROID_ADB_SERIAL / ANDROID_SERIAL env)")
    ap.add_argument("--benchmark", action="store_true")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--mode", choices=["raw", "png"], default="raw")
    ap.add_argument("--out", default=None)
    ap.add_argument("--preview", default=None)
    args = ap.parse_args(argv)
    try:
        serial = resolve_serial(args.serial)
    except CaptureError as exc:
        print(f"[capture] {exc}")
        return 2
    if args.benchmark:
        res = benchmark_backend(serial, n_runs=args.runs, warmup=args.warmup, preferred=args.mode)
        txt = json.dumps(res, ensure_ascii=False, indent=2)
        print(txt)
        if args.out:
            p = Path(args.out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(txt, encoding="utf-8")
        return 0 if res.get("device_online") else 2
    if not is_device_online(serial):
        print(f"device offline: {serial}")
        return 2
    t0 = time.perf_counter()
    arr = capture_rgb(serial, args.mode)
    ms = (time.perf_counter() - t0) * 1000.0
    print(f"captured {arr.shape} mode={args.mode} in {ms:.1f} ms")
    if args.preview:
        Path(args.preview).parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(arr).save(args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
