"""Task 3 trainer: decoupled top_card_v2 (RGB color head + hue-cut symbol head)."""
from __future__ import annotations

import argparse
import json
import random
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageEnhance
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

from legacy.track_a import schema_v1 as S
from legacy.track_a_v2.features import (
    IMAGENET_MEAN,
    IMAGENET_STD,
    TOP_V2_INPUT,
    preprocess_symbol_pil,
)
from legacy.track_a.models import preprocess_pil
from legacy.track_a_v2.models_v2 import (
    COLOR_CLASSES,
    COLOR_TO_IDX,
    SYMBOL_CLASSES,
    SYMBOL_TO_IDX,
    SingleHeadNet,
    decode_top_v2,
    load_single_model,
    save_checkpoint,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "runs/track_a_v2_train_20261218/top_v2"


def _border_fill(im: Image.Image) -> tuple[int, int, int]:
    arr = np.asarray(im.convert("RGB"), dtype=np.float32)
    border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]], axis=0)
    return tuple(int(v) for v in border.mean(axis=0))


def _augment_geometry(im: Image.Image, rng: random.Random, full_rotation_prob: float = 0.35) -> Image.Image:
    """Rotation-only orientation augmentation; never a horizontal/vertical flip."""
    if rng.random() < full_rotation_prob:
        angle = rng.uniform(0.0, 360.0)
    else:
        angle = rng.uniform(-18.0, 18.0)
    if abs(angle) < 1e-3:
        return im
    fill = _border_fill(im)
    return im.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=fill)


class TopV2Dataset(Dataset):
    """mode='color' -> RGB ImageNet-normalised tensor; mode='symbol' -> glyph masks."""

    def __init__(
        self,
        rows: list[dict],
        data_dir: Path,
        *,
        mode: str,
        train: bool,
        seed: int = 0,
    ) -> None:
        self.rows = rows
        self.data_dir = Path(data_dir)
        self.mode = mode
        self.train = train
        self.seed = seed

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int):
        r = self.rows[idx]
        with Image.open(self.data_dir / r["crop_rel"]) as im0:
            im = im0.convert("RGB")
        if self.mode == "color":
            if self.train:
                rng = random.Random(self.seed + idx * 977 + random.randrange(1 << 30))
                frp = 0.35
                im = _augment_geometry(im, rng, full_rotation_prob=frp)
                im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.78, 1.22))
                im = ImageEnhance.Contrast(im).enhance(rng.uniform(0.82, 1.20))
                im = ImageEnhance.Color(im).enhance(rng.uniform(0.9, 1.1))
            x = preprocess_pil(im, TOP_V2_INPUT, mean=IMAGENET_MEAN, std=IMAGENET_STD)
            label = COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"])
        else:
            if self.train:
                rng = random.Random(self.seed + idx * 613 + random.randrange(1 << 30))
                frp = 0.35
                im = _augment_geometry(im, rng, full_rotation_prob=frp)
                im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.78, 1.22))
                im = ImageEnhance.Contrast(im).enhance(rng.uniform(0.82, 1.20))
            x = preprocess_symbol_pil(im, TOP_V2_INPUT)
            label = SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"])
        return x, label, idx


def _sampler_weights(rows: list[dict], num_classes: int, label_key: str) -> list[float]:
    counts = Counter(r[label_key] for r in rows)
    present = {k: v for k, v in counts.items() if k != "UNKNOWN" and v > 0}
    max_c = max(present.values()) if present else 1
    out = []
    for r in rows:
        base = 2.0 if str(r.get("source", "")).startswith("real_top") else 1.0
        c = counts[r[label_key]]
        cls_w = (max_c / max(1, c)) ** 0.35 if r[label_key] != "UNKNOWN" else 1.0
        out.append(base * cls_w)
    return out


def _load_manifest(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def _worker_init(worker_id: int) -> None:
    seed = (torch.initial_seed() + worker_id) % (2**32)
    random.seed(seed)
    np.random.seed(seed)


@torch.inference_mode()
def _predict(self_model, loader, device, mode):
    self_model.eval()
    items: list[dict] = []
    for x, y, idx in loader:
        x = x.to(device, non_blocking=True)
        logits = self_model(x)
        probs = torch.softmax(logits.float(), dim=-1).cpu()
        p, pred = probs.max(dim=1)
        for i in range(x.shape[0]):
            items.append(
                {
                    "idx": int(idx[i].item()),
                    "gt": int(y[i].item()),
                    "pred": int(pred[i].item()),
                    "prob": float(p[i]),
                    "unknown_prob": float(probs[i, (COLOR_TO_IDX if mode == "color" else SYMBOL_TO_IDX)["UNKNOWN"]]),
                }
            )
    return items


def evaluate_real_val(color_model, symbol_model, val_rows: list[dict], data_dir: Path, device: str) -> dict:
    """Joint decode on r03 real validation with gate effective colour constraint."""
    color_ds = TopV2Dataset(val_rows, data_dir, mode="color", train=False)
    symbol_ds = TopV2Dataset(val_rows, data_dir, mode="symbol", train=False)
    color_model.eval()
    symbol_model.eval()
    dec = []
    raw_color_ok, raw_symbol_ok = [], []
    unk_ok = []
    with torch.inference_mode():
        for i in range(0, len(val_rows), 64):
            batch_rows = val_rows[i : i + 64]
            cx = torch.stack([color_ds[j][0] for j in range(i, min(i + 64, len(val_rows)))]).to(device)
            sx = torch.stack([symbol_ds[j][0] for j in range(i, min(i + 64, len(val_rows)))]).to(device)
            clog = color_model(cx)
            slog = symbol_model(sx)
            cp = torch.softmax(clog.float(), -1).cpu()
            sp = torch.softmax(slog.float(), -1).cpu()
            for k, row in enumerate(batch_rows):
                c_idx = int(cp[k].argmax())
                s_idx = int(sp[k].argmax())
                raw_c, raw_s = COLOR_CLASSES[c_idx], SYMBOL_CLASSES[s_idx]
                out = decode_top_v2(
                    clog[k : k + 1],
                    slog[k : k + 1],
                    effective_color=row.get("gate_effective_color"),
                )
                is_unknown = row["symbol"] == "UNKNOWN" or row["color"] == "UNKNOWN"
                if is_unknown:
                    unk_ok.append(out["symbol"] == "UNKNOWN" and out["color"] == "UNKNOWN")
                else:
                    raw_color_ok.append(raw_c == row["color"])
                    raw_symbol_ok.append(raw_s == row["symbol"])
                    dec.append(
                        {
                            "image_id": row["image_id"],
                            "gt_color": row["color"],
                            "gt_symbol": row["symbol"],
                            "pred_color": out["color"],
                            "pred_symbol": out["symbol"],
                            "raw_color": raw_c,
                            "raw_symbol": raw_s,
                            "unknown_conf": out["unknown_conf"],
                            "color_conf": out["color_conf"],
                            "symbol_conf": out["symbol_conf"],
                            "correct": out["color"] == row["color"] and out["symbol"] == row["symbol"],
                        }
                    )
    n_pos = max(1, len(dec))
    joint = sum(1 for d in dec if d["correct"]) / n_pos
    sym = sum(1 for d in dec if d["pred_symbol"] == d["gt_symbol"]) / n_pos
    col = sum(1 for d in dec if d["pred_color"] == d["gt_color"]) / n_pos
    unk_recall = float(np.mean(unk_ok)) if unk_ok else 0.0
    per_sym = {}
    for s in SYMBOL_CLASSES:
        sub = [d for d in dec if d["gt_symbol"] == s]
        if sub:
            per_sym[s] = {"n": len(sub), "correct": sum(1 for d in sub if d["pred_symbol"] == s)}
    return {
        "n_pos": len(dec),
        "n_unknown": len(unk_ok),
        "joint_accuracy": round(joint, 4),
        "symbol_accuracy": round(sym, 4),
        "color_accuracy": round(col, 4),
        "unknown_recall": round(unk_recall, 4),
        "raw_head_color_accuracy_pos": round(float(np.mean(raw_color_ok)), 4) if raw_color_ok else 0.0,
        "raw_head_symbol_accuracy_pos": round(float(np.mean(raw_symbol_ok)), 4) if raw_symbol_ok else 0.0,
        "per_symbol": per_sym,
        "score": round(0.4 * joint + 0.35 * sym + 0.25 * unk_recall, 5),
        "errors": [d for d in dec if not d["correct"]],
    }


def _eval_head(model, rows, data_dir, mode, device):
    ds = TopV2Dataset(rows, data_dir, mode=mode, train=False)
    loader = DataLoader(ds, batch_size=128, shuffle=False, num_workers=4, worker_init_fn=_worker_init)
    preds = _predict(model, loader, device, mode)
    ok, unk_ok, unk_pred = [], [], []
    for p, r in zip(preds, rows):
        if r["symbol"] == "UNKNOWN" or r["color"] == "UNKNOWN":
            unk_pred.append(p["pred"] == (COLOR_TO_IDX if mode == "color" else SYMBOL_TO_IDX)["UNKNOWN"])
        else:
            gt = (COLOR_TO_IDX if mode == "color" else SYMBOL_TO_IDX)[r["color" if mode == "color" else "symbol"]]
            ok.append(p["pred"] == gt)
    return {
        "accuracy_pos": round(float(np.mean(ok)), 4) if ok else 0.0,
        "unknown_accuracy": round(float(np.mean(unk_pred)), 4) if unk_pred else 0.0,
    }


def train_top_v2(
    dataset_dir: str | Path = DEFAULT_OUT / "dataset",
    out_dir: str | Path = DEFAULT_OUT,
    *,
    epochs_color: int = 10,
    epochs_symbol: int = 14,
    batch_size: int = 96,
) -> dict:
    dataset_dir = Path(dataset_dir)
    out_dir = Path(out_dir)
    ckpt_dir = out_dir / "checkpoints"
    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(20261219)
    random.seed(20261219)
    np.random.seed(20261219)

    real_train = _load_manifest(dataset_dir / "top_train_real.jsonl")
    real_val = _load_manifest(dataset_dir / "top_val_real.jsonl")
    synth_train = _load_manifest(dataset_dir / "top_train_synth.jsonl")
    synth_val = _load_manifest(dataset_dir / "top_val_synth.jsonl")
    train_rows = real_train + synth_train
    val_rows = real_val + synth_val
    print(
        f"[top_v2] train={len(train_rows)} (real={len(real_train)} synth={len(synth_train)}) "
        f"val={len(val_rows)} (real={len(real_val)} synth={len(synth_val)}) device={device}",
        flush=True,
    )

    summary: dict = {
        "model_name": "top_card_cls_v2",
        "crop_box": [730, 310, 320, 320],
        "input_size": list(TOP_V2_INPUT),
        "train_counts": {
            "real": len(real_train),
            "synth": len(synth_train),
            "symbols": dict(sorted(Counter(r["symbol"] for r in train_rows).items())),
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

    # ---------------- Color head (RGB, window/colour + wild detector) --------
    torch.cuda.reset_peak_memory_stats() if device == "cuda" else None
    t0 = time.perf_counter()
    color_model = SingleHeadNet(len(COLOR_CLASSES), pretrained=True, dropout=0.2).to(device)
    c_train_ds = TopV2Dataset(train_rows, dataset_dir, mode="color", train=True, seed=101)
    c_val_ds = TopV2Dataset(val_rows, dataset_dir, mode="color", train=False, seed=102)
    c_weights = _sampler_weights(train_rows, len(COLOR_CLASSES), "color")
    c_sampler = WeightedRandomSampler(c_weights, num_samples=len(train_rows), replacement=True)
    c_train = DataLoader(c_train_ds, batch_size=batch_size, sampler=c_sampler, num_workers=4, worker_init_fn=_worker_init)
    c_val = DataLoader(c_val_ds, batch_size=128, shuffle=False, num_workers=4, worker_init_fn=_worker_init)
    opt = torch.optim.AdamW(color_model.parameters(), lr=5e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs_color))
    _loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.05)
    curves_color = []
    best = {"score": -1.0, "epoch": -1, "metrics": {}}
    for ep in range(1, epochs_color + 1):
        color_model.train()
        tr_loss, tr_ok, tr_n = 0.0, 0, 0
        for x, y, _idx in c_train:
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            logits = color_model(x)
            loss = _loss_fn(logits, y)
            loss.backward()
            opt.step()
            tr_loss += float(loss.item()) * x.shape[0]
            tr_ok += int((logits.argmax(1) == y).sum().item())
            tr_n += x.shape[0]
        sched.step()
        val_preds = _predict(color_model, c_val, device, "color")
        def_ok = []
        unk_ok = []
        for p, r in zip(val_preds, val_rows):
            if r["symbol"] == "UNKNOWN" or r["color"] == "UNKNOWN":
                unk_ok.append(p["pred"] == COLOR_TO_IDX["UNKNOWN"])
            else:
                def_ok.append(p["pred"] == COLOR_TO_IDX[r["color"]])
        val_acc = float(np.mean(def_ok)) if def_ok else 0.0
        val_unk = float(np.mean(unk_ok)) if unk_ok else 0.0
        score = 0.75 * val_acc + 0.25 * val_unk
        rec = {
            "epoch": ep,
            "train_loss": round(tr_loss / max(1, tr_n), 5),
            "train_acc": round(tr_ok / max(1, tr_n), 4),
            "val_color_acc_pos": round(val_acc, 4),
            "val_unknown_acc": round(val_unk, 4),
            "score": round(score, 5),
        }
        curves_color.append(rec)
        print(f"[top_color] ep{ep} {rec}", flush=True)
        if score > best["score"]:
            best = {"score": score, "epoch": ep, "metrics": rec}
            save_checkpoint(
                color_model,
                ckpt_dir / "top_color_best.pt",
                {
                    "model_name": "top_color_cls_v2",
                    "num_classes": len(COLOR_CLASSES),
                    "classes": list(COLOR_CLASSES),
                    "input_size": list(TOP_V2_INPUT),
                    "crop_box": [730, 310, 320, 320],
                    "feature": "rgb_imagenet_norm",
                    "mean": list(IMAGENET_MEAN),
                    "std": list(IMAGENET_STD),
                    "best_epoch": ep,
                    "val_metrics": rec,
                },
            )
    color_time = time.perf_counter() - t0
    color_vram = float(torch.cuda.max_memory_allocated() / 1e6) if device == "cuda" else 0.0
    summary["color_head"] = {
        "best": best,
        "curves_path": "curves_color.json",
        "train_time_s": round(color_time, 2),
        "peak_vram_alloc_mb": round(color_vram, 2),
    }
    (out_dir / "curves_color.json").write_text(json.dumps(curves_color, indent=2), encoding="utf-8")

    # ---------------- Symbol head (color-invariant glyph masks) --------------
    torch.cuda.reset_peak_memory_stats() if device == "cuda" else None
    t0 = time.perf_counter()
    symbol_model = SingleHeadNet(len(SYMBOL_CLASSES), pretrained=True, dropout=0.2).to(device)
    s_train_ds = TopV2Dataset(train_rows, dataset_dir, mode="symbol", train=True, seed=201)
    s_val_ds = TopV2Dataset(val_rows, dataset_dir, mode="symbol", train=False, seed=202)
    s_weights = _sampler_weights(train_rows, len(SYMBOL_CLASSES), "symbol")
    s_sampler = WeightedRandomSampler(s_weights, num_samples=int(len(train_rows) * 1.3), replacement=True)
    s_train = DataLoader(s_train_ds, batch_size=batch_size, sampler=s_sampler, num_workers=4, worker_init_fn=_worker_init)
    s_val = DataLoader(s_val_ds, batch_size=128, shuffle=False, num_workers=4, worker_init_fn=_worker_init)
    opt = torch.optim.AdamW(symbol_model.parameters(), lr=5e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs_symbol))
    _loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.05)
    curves_symbol = []
    best = {"score": -1.0, "epoch": -1, "metrics": {}}
    for ep in range(1, epochs_symbol + 1):
        symbol_model.train()
        tr_loss, tr_ok, tr_n = 0.0, 0, 0
        for x, y, _idx in s_train:
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            logits = symbol_model(x)
            loss = _loss_fn(logits, y)
            loss.backward()
            opt.step()
            tr_loss += float(loss.item()) * x.shape[0]
            tr_ok += int((logits.argmax(1) == y).sum().item())
            tr_n += x.shape[0]
        sched.step()
        val_preds = _predict(symbol_model, s_val, device, "symbol")
        def_ok, unk_ok = [], []
        per_sym = Counter()
        per_sym_ok = Counter()
        for p, r in zip(val_preds, val_rows):
            if r["symbol"] == "UNKNOWN" or r["color"] == "UNKNOWN":
                unk_ok.append(p["pred"] == SYMBOL_TO_IDX["UNKNOWN"])
            else:
                gt = SYMBOL_TO_IDX[r["symbol"]]
                per_sym[r["symbol"]] += 1
                if p["pred"] == gt:
                    def_ok.append(True)
                    per_sym_ok[r["symbol"]] += 1
                else:
                    def_ok.append(False)
        val_acc = float(np.mean(def_ok)) if def_ok else 0.0
        val_unk = float(np.mean(unk_ok)) if unk_ok else 0.0
        # Only real-val + synth combined; score weights symbol acc and unknown recall.
        score = 0.75 * val_acc + 0.25 * val_unk
        rec = {
            "epoch": ep,
            "train_loss": round(tr_loss / max(1, tr_n), 5),
            "train_acc": round(tr_ok / max(1, tr_n), 4),
            "val_symbol_acc_pos": round(val_acc, 4),
            "val_unknown_acc": round(val_unk, 4),
            "score": round(score, 5),
        }
        curves_symbol.append(rec)
        print(f"[top_symbol] ep{ep} {rec}", flush=True)
        if score > best["score"]:
            best = {"score": score, "epoch": ep, "metrics": rec}
            save_checkpoint(
                symbol_model,
                ckpt_dir / "top_symbol_best.pt",
                {
                    "model_name": "top_symbol_cls_v2",
                    "num_classes": len(SYMBOL_CLASSES),
                    "classes": list(SYMBOL_CLASSES),
                    "input_size": list(TOP_V2_INPUT),
                    "crop_box": [730, 310, 320, 320],
                    "feature": "color_invariant_glyph_masks_white_black_hp",
                    "best_epoch": ep,
                    "val_metrics": rec,
                },
            )
    symbol_time = time.perf_counter() - t0
    symbol_vram = float(torch.cuda.max_memory_allocated() / 1e6) if device == "cuda" else 0.0
    summary["symbol_head"] = {
        "best": best,
        "curves_path": "curves_symbol.json",
        "train_time_s": round(symbol_time, 2),
        "peak_vram_alloc_mb": round(symbol_vram, 2),
    }
    (out_dir / "curves_symbol.json").write_text(json.dumps(curves_symbol, indent=2), encoding="utf-8")

    # Load best checkpoints and run joint decode on r03 real val.
    cm, _ = load_single_model(ckpt_dir / "top_color_best.pt", device)
    sm, _ = load_single_model(ckpt_dir / "top_symbol_best.pt", device)
    rv = evaluate_real_val(cm, sm, real_val, dataset_dir, device)
    sv = evaluate_real_val(cm, sm, synth_val, dataset_dir, device)
    summary["joint_val"] = {"real_r03": rv, "synth_val": sv}
    summary["real_val_head_metrics"] = {
        "color": _eval_head(cm, real_val, dataset_dir, "color", device),
        "symbol": _eval_head(sm, real_val, dataset_dir, "symbol", device),
    }
    print("[top_v2] real val joint:", json.dumps({k: v for k, v in rv.items() if k != "errors"}, ensure_ascii=False), flush=True)
    (out_dir / "top_v2_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset-dir", default=str(DEFAULT_OUT / "dataset"))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--epochs-color", type=int, default=10)
    ap.add_argument("--epochs-symbol", type=int, default=14)
    ap.add_argument("--batch-size", type=int, default=96)
    args = ap.parse_args()
    train_top_v2(
        args.dataset_dir,
        args.out_dir,
        epochs_color=args.epochs_color,
        epochs_symbol=args.epochs_symbol,
        batch_size=args.batch_size,
    )


if __name__ == "__main__":
    main()
