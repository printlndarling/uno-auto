#!/usr/bin/env python3
"""Train decoupled hand_slot_cls_v2: separate RGB color_cls + color-invariant symbol_cls.

Uses ONLY the audited v1 training/val hand crops (r01/r04/r05 train, r03 val);
frozen gold-43 and r02 holdout are never used for training/checkpoint selection.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import torch
from PIL import Image, ImageEnhance
from torch import nn
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import transforms as T

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a.models import preprocess_pil  # noqa: E402
from legacy.track_a import schema_v1 as S  # noqa: E402
from legacy.track_a_v2.features import (  # noqa: E402
    HAND_COLOR_INPUT,
    HAND_SYMBOL_INPUT,
    IMAGENET_MEAN,
    IMAGENET_STD,
    preprocess_symbol_pil,
)
from legacy.track_a_v2.models_v2 import (  # noqa: E402
    COLOR_CLASSES,
    COLOR_TO_IDX,
    SYMBOL_CLASSES,
    SYMBOL_TO_IDX,
    SingleHeadNet,
    decode_color_single,
    decode_symbol_single,
    save_checkpoint,
)

DEFAULT_DS_DIR = ROOT / "runs/track_a_v1_train_20261218/dataset"
DEFAULT_OUT = ROOT / "runs/track_a_v2_train_20261218/hand_v2"


def _seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def _load_rows(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


class HandColorDataset(Dataset):
    def __init__(self, rows: list[dict], data_dir: Path, *, train: bool) -> None:
        self.rows = rows
        self.data_dir = data_dir
        self.train = train
        self.tf = T.Compose([
            T.Resize((HAND_COLOR_INPUT[1], HAND_COLOR_INPUT[0])),
            T.RandomAffine(degrees=10, translate=(0.04, 0.04), scale=(0.92, 1.10), shear=3,
                           interpolation=T.InterpolationMode.BILINEAR, fill=0),
            T.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.25, hue=0.03),
            T.ToTensor(),
            T.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
        ])

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int):
        r = self.rows[idx]
        with Image.open(self.data_dir / r["crop_rel"]) as im0:
            im = im0.convert("RGB")
        if self.train:
            x = self.tf(im)
        else:
            x = preprocess_pil(im, HAND_COLOR_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD)
        y = COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"])
        return x, y


class HandSymbolDataset(Dataset):
    def __init__(self, rows: list[dict], data_dir: Path, *, train: bool, seed: int = 0) -> None:
        self.rows = rows
        self.data_dir = data_dir
        self.train = train
        self.rng = random.Random(seed)
        self._paths = [data_dir / r["crop_rel"] for r in rows]

    def __len__(self) -> int:
        return len(self.rows)

    def _occlude_narrow(self, im: Image.Image) -> Image.Image:
        """Simulate 25–75 px exposed strip / slight overlap occlusion from right."""
        idx = self.rng.randrange(len(self._paths))
        with Image.open(self._paths[idx]) as o0:
            other = o0.convert("RGB").resize(im.size, Image.Resampling.BILINEAR)
        frac = self.rng.uniform(0.10, 0.58)  # occlude right 10–58% -> visible ~34–72 px
        x0 = int(im.width * (1.0 - frac))
        if x0 >= im.width:
            x0 = max(0, im.width - 1)
        base = im.copy()
        base.paste(other.crop((x0, 0, im.width, im.height)), (x0, 0))
        return base

    def __getitem__(self, idx: int):
        r = self.rows[idx]
        with Image.open(self.data_dir / r["crop_rel"]) as im0:
            im = im0.convert("RGB")
        if self.train:
            # rotation/scale jitter (no flips), color-invariant preprocessing
            im = T.RandomAffine(
                degrees=12, translate=(0.04, 0.04), scale=(0.90, 1.10), shear=3,
                interpolation=T.InterpolationMode.BILINEAR, fill=0,
            )(im)
            if self.rng.random() < 0.35:
                im = self._occlude_narrow(im)
            im = ImageEnhance.Brightness(im).enhance(self.rng.uniform(0.75, 1.25))
            im = ImageEnhance.Contrast(im).enhance(self.rng.uniform(0.80, 1.25))
        x = preprocess_symbol_pil(im, HAND_SYMBOL_INPUT)
        y = SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"])
        return x, y


def _worker_init(worker_id: int) -> None:
    seed = (torch.initial_seed() + worker_id) % (2**32)
    random.seed(seed)
    np.random.seed(seed)


def _sampler_weights(labels: list[int], num_classes: int, power: float) -> list[float]:
    counts = Counter(labels)
    max_c = max(counts.values())
    return [(max_c / counts[y]) ** power for y in labels]


@torch.inference_mode()
def _eval_color(model, loader, device) -> dict:
    model.eval()
    n = ok = 0
    loss_sum = 0.0
    crit = nn.CrossEntropyLoss()
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        logits = model(x)
        loss_sum += float(crit(logits, y).item()) * len(y)
        pred = logits.argmax(dim=1)
        ok += int((pred == y).sum().item())
        n += len(y)
    return {"n": n, "color_accuracy": round(ok / max(1, n), 4), "val_loss": round(loss_sum / max(1, n), 5)}


@torch.inference_mode()
def _eval_symbol(model, loader, device) -> dict:
    model.eval()
    n = ok = 0
    loss_sum = 0.0
    per = {s: [0, 0] for s in SYMBOL_CLASSES}
    crit = nn.CrossEntropyLoss()
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        logits = model(x)
        loss_sum += float(crit(logits, y).item()) * len(y)
        pred = logits.argmax(dim=1)
        ok += int((pred == y).sum().item())
        n += len(y)
        for t, p in zip(y.tolist(), pred.tolist()):
            s = SYMBOL_CLASSES[t]
            per[s][1] += 1
            if t == p:
                per[s][0] += 1
    per_cls = {
        s: {"n": v[1], "correct": v[0], "recall": round(v[0] / v[1], 4) if v[1] else None}
        for s, v in per.items()
    }
    present = [s for s in SYMBOL_CLASSES if per[s][1] > 0]
    macro_present = round(sum(per[s][0] / per[s][1] for s in present) / max(1, len(present)), 4)
    return {
        "n": n,
        "symbol_accuracy": round(ok / max(1, n), 4),
        "macro_recall_present": macro_present,
        "missing_symbols": [s for s in SYMBOL_CLASSES if per[s][1] == 0],
        "per_symbol": per_cls,
        "val_loss": round(loss_sum / max(1, n), 5),
    }


def train_color(rows_tr, rows_va, data_dir, out_dir, device, epochs=14, seed=20261218):
    _seed(seed)
    ds_tr = HandColorDataset(rows_tr, data_dir, train=True)
    ds_va = HandColorDataset(rows_va, data_dir, train=False)
    labels = [COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"]) for r in rows_tr]
    sampler = WeightedRandomSampler(_sampler_weights(labels, len(COLOR_CLASSES), 0.5), num_samples=len(labels), replacement=True)
    dl_tr = DataLoader(ds_tr, batch_size=128, sampler=sampler, num_workers=2, worker_init_fn=_worker_init, persistent_workers=False)
    dl_va = DataLoader(ds_va, batch_size=128, shuffle=False, num_workers=2, worker_init_fn=_worker_init)
    model = SingleHeadNet(len(COLOR_CLASSES), pretrained=True).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=5e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    crit = nn.CrossEntropyLoss(label_smoothing=0.05)
    best = {"acc": -1.0, "epoch": 0, "metrics": None}
    curves = []
    t0 = time.perf_counter()
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    for ep in range(1, epochs + 1):
        model.train()
        loss_sum = n = corr = 0
        for x, y in dl_tr:
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            logits = model(x)
            loss = crit(logits, y)
            loss.backward()
            opt.step()
            loss_sum += float(loss.item()) * len(y)
            corr += int((logits.argmax(1) == y).sum().item())
            n += len(y)
        sched.step()
        val = _eval_color(model, dl_va, device)
        rec = {
            "epoch": ep,
            "train_loss": round(loss_sum / max(1, n), 5),
            "train_acc": round(corr / max(1, n), 4),
            **val,
        }
        curves.append(rec)
        print(f"[color] ep{ep:02d} train_acc={rec['train_acc']:.4f} val_acc={val['color_accuracy']:.4f} loss={val['val_loss']:.3f}", flush=True)
        if val["color_accuracy"] > best["acc"]:
            best = {"acc": val["color_accuracy"], "epoch": ep, "metrics": val}
            meta = {
                "model_name": "hand_color_cls_v2",
                "arch": "mobilenet_v3_small_single_head_rgb",
                "num_classes": len(COLOR_CLASSES),
                "color_classes": list(COLOR_CLASSES),
                "input_size": list(HAND_COLOR_INPUT),
                "mean": list(IMAGENET_MEAN),
                "std": list(IMAGENET_STD),
                "epochs": epochs,
                "batch_size": 128,
                "lr": 5e-4,
                "best_epoch": ep,
                "val_metrics": val,
            }
            save_checkpoint(model, out_dir / "checkpoints/hand_color_best.pt", meta)
    train_time = time.perf_counter() - t0
    peak_alloc = peak_res = 0.0
    if device.type == "cuda":
        peak_alloc = round(torch.cuda.max_memory_allocated() / 1024 / 1024, 2)
        peak_res = round(torch.cuda.max_memory_reserved() / 1024 / 1024, 2)
    return {
        "name": "hand_color_cls_v2",
        "epochs": epochs,
        "best_epoch": best["epoch"],
        "best_val": best["metrics"],
        "train_time_s": round(train_time, 2),
        "peak_vram_alloc_mb": peak_alloc,
        "peak_vram_reserved_mb": peak_res,
        "curves": curves,
    }


def train_symbol(rows_tr, rows_va, data_dir, out_dir, device, epochs=26, seed=20261218):
    _seed(seed)
    ds_tr = HandSymbolDataset(rows_tr, data_dir, train=True, seed=seed)
    ds_va = HandSymbolDataset(rows_va, data_dir, train=False, seed=seed)
    labels = [SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"]) for r in rows_tr]
    sampler = WeightedRandomSampler(
        _sampler_weights(labels, len(SYMBOL_CLASSES), 0.70),
        num_samples=int(len(labels) * 1.5),
        replacement=True,
    )
    dl_tr = DataLoader(ds_tr, batch_size=128, sampler=sampler, num_workers=2, worker_init_fn=_worker_init, persistent_workers=False)
    dl_va = DataLoader(ds_va, batch_size=128, shuffle=False, num_workers=2, worker_init_fn=_worker_init)
    model = SingleHeadNet(len(SYMBOL_CLASSES), pretrained=True).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=5e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    crit = nn.CrossEntropyLoss(label_smoothing=0.05)
    best = {"acc": -1.0, "epoch": 0, "metrics": None}
    curves = []
    t0 = time.perf_counter()
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    for ep in range(1, epochs + 1):
        model.train()
        loss_sum = n = corr = 0
        for x, y in dl_tr:
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            logits = model(x)
            loss = crit(logits, y)
            loss.backward()
            opt.step()
            loss_sum += float(loss.item()) * len(y)
            corr += int((logits.argmax(1) == y).sum().item())
            n += len(y)
        sched.step()
        val = _eval_symbol(model, dl_va, device)
        rec = {
            "epoch": ep,
            "train_loss": round(loss_sum / max(1, n), 5),
            "train_acc": round(corr / max(1, n), 4),
            **{k: val[k] for k in ("n", "symbol_accuracy", "macro_recall_present", "val_loss")},
        }
        curves.append({**rec, "per_symbol": val["per_symbol"]})
        print(f"[symbol] ep{ep:02d} train_acc={rec['train_acc']:.4f} val_acc={val['symbol_accuracy']:.4f} macro_present={val['macro_recall_present']:.4f}", flush=True)
        if val["symbol_accuracy"] > best["acc"]:
            best = {"acc": val["symbol_accuracy"], "epoch": ep, "metrics": val}
            meta = {
                "model_name": "hand_symbol_cls_v2",
                "arch": "mobilenet_v3_small_single_head_color_invariant",
                "num_classes": len(SYMBOL_CLASSES),
                "symbol_classes": list(SYMBOL_CLASSES),
                "input_size": list(HAND_SYMBOL_INPUT),
                "feature": "HSV V, 1-S, V-highpass; hue invariant",
                "epochs": epochs,
                "batch_size": 128,
                "lr": 5e-4,
                "best_epoch": ep,
                "val_metrics": val,
            }
            save_checkpoint(model, out_dir / "checkpoints/hand_symbol_best.pt", meta)
    train_time = time.perf_counter() - t0
    peak_alloc = peak_res = 0.0
    if device.type == "cuda":
        peak_alloc = round(torch.cuda.max_memory_allocated() / 1024 / 1024, 2)
        peak_res = round(torch.cuda.max_memory_reserved() / 1024 / 1024, 2)
    return {
        "name": "hand_symbol_cls_v2",
        "epochs": epochs,
        "best_epoch": best["epoch"],
        "best_val": best["metrics"],
        "train_time_s": round(train_time, 2),
        "peak_vram_alloc_mb": peak_alloc,
        "peak_vram_reserved_mb": peak_res,
        "curves": curves,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-dir", default=str(DEFAULT_DS_DIR))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--epochs-color", type=int, default=14)
    ap.add_argument("--epochs-symbol", type=int, default=26)
    ap.add_argument("--only-symbol", action="store_true")
    ap.add_argument("--skip-r02-check", action="store_true")
    args = ap.parse_args(argv)

    ds_dir = Path(args.dataset_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    rows_tr = _load_rows(ds_dir / "hand_train.jsonl")
    rows_va = _load_rows(ds_dir / "hand_val.jsonl")
    print(f"[train_hand_v2] device={device} train={len(rows_tr)} val={len(rows_va)}", flush=True)

    prev_summary_path = out_dir / "hand_v2_summary.json"
    prev_summary = json.loads(prev_summary_path.read_text(encoding="utf-8")) if prev_summary_path.exists() else {}
    if args.only_symbol and (out_dir / "checkpoints/hand_color_best.pt").exists():
        color_res = {"curves": [], **prev_summary.get("hand_color_cls_v2", {})}
    else:
        color_res = train_color(rows_tr, rows_va, ds_dir, out_dir, device, epochs=args.epochs_color)
    symbol_res = train_symbol(rows_tr, rows_va, ds_dir, out_dir, device, epochs=args.epochs_symbol)

    summary: dict[str, Any] = {
        "run": "track_a_v2_train_20261218/hand_v2",
        "device": torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu",
        "dataset": {"train": len(rows_tr), "val": len(rows_va)},
        "hand_color_cls_v2": {k: v for k, v in color_res.items() if k != "curves"},
        "hand_symbol_cls_v2": {k: v for k, v in symbol_res.items() if k != "curves"},
    }
    if color_res["curves"]:
        (out_dir / "curves_color.json").write_text(json.dumps(color_res["curves"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "curves_symbol.json").write_text(json.dumps(symbol_res["curves"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "hand_v2_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "color_best": summary["hand_color_cls_v2"],
        "symbol_best": summary["hand_symbol_cls_v2"],
    }, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
