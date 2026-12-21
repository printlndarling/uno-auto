"""Track A v3 top-card trainer: dual decoupled heads on cleaned/procedural data."""
from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, WeightedRandomSampler
from PIL import Image, ImageEnhance

from track_a_v3.features import (
    IMAGENET_MEAN,
    IMAGENET_STD,
    TOP_V2_INPUT,
    preprocess_symbol_pil,
)
from track_a_v3.preprocess import preprocess_pil
from track_a_v3.models_v2 import (
    COLOR_CLASSES,
    COLOR_TO_IDX,
    SYMBOL_CLASSES,
    SYMBOL_TO_IDX,
    SingleHeadNet,
    save_checkpoint,
)
from legacy.track_a_v2.train_top_v2 import (
    TopV2Dataset,
    _augment_geometry,
    _load_manifest,
    _predict,
    _sampler_weights,
    _worker_init,
    evaluate_real_val,
)


class TopV3Dataset(TopV2Dataset):
    """v3 dataset adds random central zoom (0.80-1.0) matching real card scale."""

    def __getitem__(self, idx: int):
        r = self.rows[idx]
        with Image.open(self.data_dir / r["crop_rel"]) as im0:
            im = im0.convert("RGB")
        if self.train:
            rng = random.Random(self.seed + idx * (977 if self.mode == "color" else 613) + random.randrange(1 << 30))
            if rng.random() < 0.65:
                zoom = rng.uniform(0.80, 1.0)
                w, h = im.size
                cw, ch = max(16, int(round(w * zoom))), max(16, int(round(h * zoom)))
                x0, y0 = (w - cw) // 2, (h - ch) // 2
                im = im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.Resampling.BICUBIC)
            im = _augment_geometry(im, rng, full_rotation_prob=0.35)
            im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.78, 1.22))
            im = ImageEnhance.Contrast(im).enhance(rng.uniform(0.82, 1.20))
            if self.mode == "color":
                im = ImageEnhance.Color(im).enhance(rng.uniform(0.9, 1.1))
        if self.mode == "color":
            x = preprocess_pil(im, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD)
            label = COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"])
        else:
            x = preprocess_symbol_pil(im, TOP_V2_INPUT)
            label = SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"])
        return x, label, idx


def _sampler_weights_v3(rows, n_classes, label_key, real_boost=2.0):
    counts = Counter(r[label_key] for r in rows)
    present = {k: v for k, v in counts.items() if k != "UNKNOWN" and v > 0}
    max_c = max(present.values()) if present else 1
    out = []
    for r in rows:
        base = float(real_boost) if str(r.get("source", "")).startswith("real_top") else 1.0
        c = counts[r[label_key]]
        cls_w = (max_c / max(1, c)) ** 0.35 if r[label_key] != "UNKNOWN" else 1.0
        out.append(base * cls_w)
    return out

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "runs/track_a_v3_train_20261218/top_v3"
CROP_BOX = [730, 310, 320, 320]


def train_top_v3(
    dataset_dir: str | Path = DEFAULT_OUT / "dataset",
    out_dir: str | Path = DEFAULT_OUT,
    *,
    epochs_color: int = 12,
    epochs_symbol: int = 16,
    batch_size: int = 96,
    skip_color: bool = False,
    real_boost: float = 2.0,
) -> dict:
    dataset_dir = Path(dataset_dir)
    out_dir = Path(out_dir)
    ckpt_dir = out_dir / "checkpoints"
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(20261220)
    random.seed(20261220)
    np.random.seed(20261220)

    real_train = _load_manifest(dataset_dir / "top_train_real.jsonl")
    real_val = _load_manifest(dataset_dir / "top_val_real.jsonl")
    synth_train = _load_manifest(dataset_dir / "top_train_synth.jsonl")
    synth_val = _load_manifest(dataset_dir / "top_val_synth.jsonl")
    train_rows = real_train + synth_train
    val_rows = real_val + synth_val
    print(f"[top_v3] train={len(train_rows)} (real={len(real_train)} synth={len(synth_train)}) val={len(val_rows)} device={device}", flush=True)

    train_syms = Counter(r["symbol"] for r in train_rows)
    missing = [s for s in SYMBOL_CLASSES if train_syms[s] == 0]
    if missing:
        raise RuntimeError(f"empty symbol classes in train: {missing}")

    summary: dict = {
        "model_name": "top_card_cls_v3",
        "crop_box": CROP_BOX,
        "input_size": list(TOP_V2_INPUT),
        "train_counts": {
            "real": len(real_train),
            "synth": len(synth_train),
            "symbols": dict(sorted(train_syms.items())),
        },
        "val_counts": {
            "real": len(real_val),
            "synth": len(synth_val),
            "symbols": dict(sorted(Counter(r["symbol"] for r in val_rows).items())),
        },
        "color_head": {},
        "symbol_head": {},
        "joint_val": {},
    }

    def _run_head(mode: str, epochs: int, seed: int, ckpt_name: str) -> tuple[SingleHeadNet, dict]:
        n_classes = len(COLOR_CLASSES) if mode == "color" else len(SYMBOL_CLASSES)
        cls_to_idx = COLOR_TO_IDX if mode == "color" else SYMBOL_TO_IDX
        label_key = "color" if mode == "color" else "symbol"
        if device == "cuda":
            torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        model = SingleHeadNet(n_classes, pretrained=True, dropout=0.2).to(device)
        tr_ds = TopV3Dataset(train_rows, dataset_dir, mode=mode, train=True, seed=seed)
        va_ds = TopV3Dataset(val_rows, dataset_dir, mode=mode, train=False, seed=seed + 1)
        weights = _sampler_weights_v3(train_rows, n_classes, label_key, real_boost=real_boost)
        sampler = WeightedRandomSampler(weights, num_samples=len(train_rows), replacement=True)
        tr_loader = DataLoader(tr_ds, batch_size=batch_size, sampler=sampler, num_workers=4, worker_init_fn=_worker_init)
        va_loader = DataLoader(va_ds, batch_size=128, shuffle=False, num_workers=4, worker_init_fn=_worker_init)
        opt = torch.optim.AdamW(model.parameters(), lr=5e-4, weight_decay=1e-4)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs))
        loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.05)
        curves = []
        best = {"score": -1.0, "epoch": -1, "metrics": {}}
        for ep in range(1, epochs + 1):
            model.train()
            tr_loss, tr_ok, tr_n = 0.0, 0, 0
            for x, y, _idx in tr_loader:
                x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
                opt.zero_grad(set_to_none=True)
                logits = model(x)
                loss = loss_fn(logits, y)
                loss.backward()
                opt.step()
                tr_loss += float(loss.item()) * x.shape[0]
                tr_ok += int((logits.argmax(1) == y).sum().item())
                tr_n += x.shape[0]
            sched.step()
            preds = _predict(model, va_loader, device, mode)
            pos_ok, unk_ok = [], []
            for p, r in zip(preds, val_rows):
                if r["symbol"] == "UNKNOWN" or r["color"] == "UNKNOWN":
                    unk_ok.append(p["pred"] == cls_to_idx["UNKNOWN"])
                else:
                    pos_ok.append(p["pred"] == cls_to_idx[r[label_key]])
            pos_acc = float(np.mean(pos_ok)) if pos_ok else 0.0
            unk_acc = float(np.mean(unk_ok)) if unk_ok else 0.0
            # macro present-class recall on definite val samples
            per_cls = {}
            for r, p in zip(val_rows, preds):
                if r["symbol"] == "UNKNOWN" or r["color"] == "UNKNOWN":
                    continue
                if r[label_key] == "wild" or r[label_key] == "wild4":
                    pass
                k = r[label_key]
                per_cls.setdefault(k, [0, 0])
                per_cls[k][1] += 1
                if p["pred"] == cls_to_idx[k]:
                    per_cls[k][0] += 1
            recalls = [v[0] / v[1] for v in per_cls.values() if v[1] > 0]
            macro = float(np.mean(recalls)) if recalls else 0.0
            score = 0.70 * pos_acc + 0.20 * unk_acc + 0.10 * macro
            rec = {
                "epoch": ep,
                "train_loss": round(tr_loss / max(1, tr_n), 5),
                "train_acc": round(tr_ok / max(1, tr_n), 4),
                f"val_{mode}_acc_pos": round(pos_acc, 4),
                "val_unknown_acc": round(unk_acc, 4),
                "val_macro_recall_present": round(macro, 4),
                "val_per_class": {k: {"n": v[1], "correct": v[0]} for k, v in sorted(per_cls.items())},
                "score": round(score, 5),
            }
            curves.append(rec)
            print(f"[top_v3_{mode}] ep{ep} pos={rec[f'val_{mode}_acc_pos']} unk={rec['val_unknown_acc']} macro={rec['val_macro_recall_present']}", flush=True)
            if score > best["score"]:
                best = {"score": score, "epoch": ep, "metrics": rec}
                save_checkpoint(
                    model,
                    ckpt_dir / ckpt_name,
                    {
                        "model_name": f"top_{mode}_cls_v3",
                        "num_classes": n_classes,
                        "classes": list(COLOR_CLASSES if mode == "color" else SYMBOL_CLASSES),
                        "input_size": list(TOP_V2_INPUT),
                        "crop_box": CROP_BOX,
                        "feature": "rgb_imagenet_norm" if mode == "color" else "color_invariant_glyph_masks",
                        "mean": list(IMAGENET_MEAN),
                        "std": list(IMAGENET_STD),
                        "best_epoch": ep,
                        "val_metrics": rec,
                    },
                )
        elapsed = time.perf_counter() - t0
        vram = float(torch.cuda.max_memory_allocated() / 1e6) if device == "cuda" else 0.0
        (out_dir / f"curves_{mode}.json").write_text(json.dumps(curves, indent=2), encoding="utf-8")
        info = {"best": best, "curves_path": f"curves_{mode}.json", "train_time_s": round(elapsed, 2), "peak_vram_alloc_mb": round(vram, 2)}
        return model, info

    if skip_color:
        from track_a_v3.models_v2 import load_single_model
        color_model, _cm = load_single_model(ckpt_dir / "top_color_best.pt", device=device)
        old_sum_p = out_dir / "top_v3_summary.json"
        old_c = {}
        if old_sum_p.exists():
            try:
                old_c = json.loads(old_sum_p.read_text(encoding="utf-8")).get("color_head", {})
            except Exception:
                old_c = {}
        cinfo = old_c or {"reused": True, "checkpoint": "top_color_best.pt"}
    else:
        color_model, cinfo = _run_head("color", epochs_color, 101, "top_color_best.pt")
    summary["color_head"] = cinfo
    symbol_model, sinfo = _run_head("symbol", epochs_symbol, 201, "top_symbol_best.pt")
    summary["symbol_head"] = sinfo

    # Joint r03 real validation with frozen gate effective-colour consistency.
    joint = evaluate_real_val(color_model, symbol_model, real_val, dataset_dir, device)
    summary["joint_val"] = {"real_r03": joint}
    summary["train_counts"]["symbol_coverage"] = {s: int(train_syms[s]) for s in SYMBOL_CLASSES}
    summary["empty_symbol_classes"] = []
    (out_dir / "top_v3_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"[top_v3] joint r03 real: joint={joint['joint_accuracy']} sym={joint['symbol_accuracy']} col={joint['color_accuracy']} unk={joint['unknown_recall']}", flush=True)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset-dir", default=str(DEFAULT_OUT / "dataset"))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--epochs-color", type=int, default=12)
    ap.add_argument("--epochs-symbol", type=int, default=16)
    ap.add_argument("--batch-size", type=int, default=96)
    ap.add_argument("--skip-color", action="store_true")
    ap.add_argument("--real-boost", type=float, default=2.0)
    args = ap.parse_args()
    s = train_top_v3(args.dataset_dir, args.out_dir, epochs_color=args.epochs_color, epochs_symbol=args.epochs_symbol, batch_size=args.batch_size, skip_color=args.skip_color, real_boost=args.real_boost)
    print(json.dumps({"color": s["color_head"]["best"], "symbol": {k: v for k, v in s["symbol_head"]["best"]["metrics"].items() if k != "val_per_class"}, "joint": {k: v for k, v in s["joint_val"]["real_r03"].items() if k != "errors"}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
