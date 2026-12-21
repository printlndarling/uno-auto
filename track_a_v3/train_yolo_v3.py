"""Track A v3 trainer: yolo11n 2-class card_strip + top_card (single forward)."""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_YOLO_DIR = ROOT / "runs/track_a_v3_train_20261218/yolo"
DEFAULT_DATA = ROOT / "runs/track_a_v3_train_20261218/yolo_dataset/data.yaml"
DEFAULT_WEIGHTS = ROOT / "runs/track_a_v2_train_20261218/yolo/weights/yolo11n.pt"


def train_yolo_v3(
    data_yaml: str | Path = DEFAULT_DATA,
    weights: str | Path = DEFAULT_WEIGHTS,
    out_dir: str | Path = DEFAULT_YOLO_DIR,
    *,
    epochs: int = 25,
    imgsz: int = 960,
    batch: int = 16,
    device: str = "0",
    seed: int = 20261220,
) -> dict:
    from ultralytics import YOLO, settings

    settings.update({"sync": False})
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    train_proj = out_dir / "train"
    t0 = time.perf_counter()
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    model = YOLO(str(weights))
    res = model.train(
        data=str(data_yaml),
        epochs=epochs,
        imgsz=imgsz,
        batch=batch,
        device=device,
        workers=4,
        cache=True,
        seed=seed,
        deterministic=True,
        project=str(train_proj),
        name="card_top_yolo11n",
        exist_ok=True,
        plots=False,
        verbose=True,
        val=True,
        save=True,
        close_mosaic=5,
        fliplr=0.0,
        flipud=0.0,
        degrees=2.0,
        translate=0.05,
        scale=0.3,
        hsv_h=0.0,
        hsv_s=0.2,
        hsv_v=0.25,
        mosaic=0.3,
        mixup=0.0,
        copy_paste=0.0,
    )
    train_time = time.perf_counter() - t0
    save_dir = Path(getattr(res, "save_dir", train_proj / "card_top_yolo11n"))
    best_pt = save_dir / "weights/best.pt"
    last_pt = save_dir / "weights/last.pt"
    if not best_pt.exists():
        best_pt = last_pt
    if not best_pt.exists():
        raise RuntimeError(f"best weights not found under {save_dir}")
    ckpt_dir = out_dir / "checkpoints"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    best_copy = ckpt_dir / "card_top_yolo_best.pt"
    shutil.copy2(best_pt, best_copy)

    best_model = YOLO(str(best_copy))
    val_metrics = best_model.val(data=str(data_yaml), imgsz=imgsz, batch=batch, device=device, plots=False)
    metrics = {}
    if hasattr(val_metrics, "results_dict"):
        metrics = {k: float(v) for k, v in val_metrics.results_dict.items()}
    speed = {}
    if hasattr(val_metrics, "speed"):
        speed = {k: float(v) for k, v in val_metrics.speed.items()}
    map50 = float(getattr(val_metrics.box, "map50", 0.0))
    map = float(getattr(val_metrics.box, "map", 0.0))
    mp = float(getattr(val_metrics.box, "mp", 0.0))
    mr = float(getattr(val_metrics.box, "mr", 0.0))
    # Per-class AP if available
    per_class = {}
    try:
        names = best_model.names
        ap50s = [float(v) for v in getattr(val_metrics.box, "ap50", [])]
        aps = [float(v) for v in getattr(val_metrics.box, "ap", [])]
        for i, cid in enumerate(sorted(names.keys())):
            per_class[str(names[cid])] = {
                "ap50": round(ap50s[i], 4) if i < len(ap50s) else None,
                "ap50_95": round(aps[i], 4) if i < len(aps) else None,
            }
    except Exception:
        pass

    onnx_path = best_model.export(format="onnx", imgsz=imgsz, opset=17, dynamic=False)
    onnx_path = Path(onnx_path)
    onnx_copy = out_dir / "card_top_yolo.onnx"
    shutil.copy2(onnx_path, onnx_copy)

    vram_alloc = float(torch.cuda.max_memory_allocated() / 1e6) if torch.cuda.is_available() else 0.0
    summary = {
        "model_name": "card_top_yolo11n",
        "class_names": ["card_strip", "top_card"],
        "base_weights": str(weights),
        "base_weights_mb": round(Path(weights).stat().st_size / 1e6, 3),
        "epochs": epochs,
        "imgsz": imgsz,
        "batch": batch,
        "train_time_s": round(train_time, 2),
        "peak_vram_alloc_mb": round(vram_alloc, 2),
        "val_r03_real": {
            "map50": map50,
            "map50_95": map,
            "precision": mp,
            "recall": mr,
            "per_class": per_class,
            "metrics": metrics,
            "speed_ms": speed,
        },
        "checkpoint": str(best_copy.resolve().relative_to(ROOT.resolve())),
        "onnx": str(onnx_copy.resolve().relative_to(ROOT.resolve())),
        "onnx_mb": round(onnx_copy.stat().st_size / 1e6, 3),
        "train_dir": str(save_dir.resolve().relative_to(ROOT.resolve())),
        "flip_policy": "fliplr=0.0 flipud=0.0 (strict no horizontal/vertical flip)",
    }
    (out_dir / "training_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default=str(DEFAULT_DATA))
    ap.add_argument("--weights", default=str(DEFAULT_WEIGHTS))
    ap.add_argument("--out-dir", default=str(DEFAULT_YOLO_DIR))
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--imgsz", type=int, default=960)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--device", default="0")
    args = ap.parse_args()
    s = train_yolo_v3(args.data, args.weights, args.out_dir, epochs=args.epochs, imgsz=args.imgsz, batch=args.batch, device=args.device)
    print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
