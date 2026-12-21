"""End-to-end capture + Track A v3 debounce benchmark (optional diagnostic).

Lives in ``track_a_v3`` so the dependency direction is one-way:
``track_a_v3`` -> ``runtime``.  The runtime capture module itself stays free of
inference imports.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from runtime.waydroid_capture import DEFAULT_SERIAL, _stats, benchmark_backend, capture_rgb


def measure_debounce_plus_v3(
    serial: str = DEFAULT_SERIAL,
    capture_mode: str = "raw",
    *,
    timeout: float = 15.0,
) -> dict:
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
        rows.append({
            "total_ms": round(total_ms, 2),
            "stable": stable,
            "key1": key1,
            "key2": key2,
            "compute_ms": round(res2["timings_ms"]["compute_total"], 2),
        })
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


def benchmark_capture_and_v3(
    serial: str = DEFAULT_SERIAL,
    *,
    n_runs: int = 20,
    warmup: int = 2,
    preferred: str = "raw",
    timeout: float = 15.0,
) -> dict:
    """Run raw/png capture benchmark, then append the optional v3 end-to-end result."""
    results = benchmark_backend(
        serial,
        n_runs=n_runs,
        warmup=warmup,
        preferred=preferred,
        timeout=timeout,
    )
    if not results.get("device_online"):
        return results
    try:
        results["end_to_end_debounce_plus_v3"] = measure_debounce_plus_v3(
            serial, preferred, timeout=timeout,
        )
    except Exception as exc:
        results["end_to_end_debounce_plus_v3"] = {"ok": False, "error": str(exc)[:300]}
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", default=DEFAULT_SERIAL,
                    help="ADB serial (default: WAYDROID_ADB_SERIAL / ANDROID_SERIAL env)")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--mode", choices=["raw", "png"], default="raw")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    res = benchmark_capture_and_v3(
        args.serial,
        n_runs=args.runs,
        warmup=args.warmup,
        preferred=args.mode,
    )
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    print(txt)
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return 0 if res.get("device_online") else 2


if __name__ == "__main__":
    raise SystemExit(main())
