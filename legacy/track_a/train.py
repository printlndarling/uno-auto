"""Train Track A v1 lightweight dual-head models on RTX 5060.

Models:
  * hand_slot_cls : MobileNetV3-Small dual head for a single hand-slot crop
  * top_card_cls  : MobileNetV3-Small dual head for compact top-card crop

Both models are trained ONLY on the zero-manual dataset produced by
``track_a.dataset_builder`` (train rounds r01/r04/r05; val round r03); the
r02 holdout and frozen 43-frame human GT are never loaded here.

Checkpoint selection uses r03 validation metrics.  Outputs:
  runs/track_a_v1_train_20261218/
    checkpoints/{hand_slot_cls_best.pt,top_card_cls_best.pt}
    export/{hand_slot_cls.onnx,top_card_cls.onnx,onnx_export.json}
    curves_{hand,top}.json, training_summary.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import transforms as T

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from legacy.track_a import schema_v1 as S  # noqa: E402
from legacy.track_a.dataset_builder import (  # noqa: E402
    CAPTURES_ROOT,
    DEFINITE_SYMBOLS,
    TRAIN_ROUNDS,
    TRAIN_SYNTH_PER_SYMBOL,
    TRAIN_SYNTH_UNKNOWN,
    _load_bg_pool,
    _make_synthetic_top,
    audit_gold,
    load_fused,
)
from legacy.track_a.models import (  # noqa: E402
    COLOR_CLASSES,
    COLOR_TO_IDX,
    HAND_INPUT_SIZE,
    IMAGENET_MEAN,
    IMAGENET_STD,
    SYMBOL_CLASSES,
    SYMBOL_TO_IDX,
    TOP_INPUT_SIZE,
    DualHeadNet,
    decode_hand_logits,
    decode_top_logits,
    export_onnx,
    load_model,
    preprocess_pil,
)


def _seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def _read_manifest(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


_hand_train_tf = T.Compose(
    [
        T.Resize((HAND_INPUT_SIZE[1], HAND_INPUT_SIZE[0])),  # (H, W)
        T.RandomAffine(
            degrees=12,
            translate=(0.05, 0.05),
            scale=(0.9, 1.12),
            shear=4,
            interpolation=T.InterpolationMode.BILINEAR,
            fill=0,
        ),
        T.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.2, hue=0.02),
        T.ToTensor(),
        T.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
    ]
)

_top_common_tf_tail = T.Compose(
    [
        T.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.2, hue=0.02),
        T.ToTensor(),
        T.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
    ]
)


def _augment_top_pil(img: Image.Image, source: str, rng: random.Random) -> Image.Image:
    """Rotation-only orientation augmentation; NEVER a horizontal/vertical flip."""
    w, h = img.size
    if source.startswith("synthetic"):
        angle = rng.uniform(-18.0, 18.0)
    else:
        # Real top-card crops get occasional full-circle orientation jitter;
        # fill colour is the mean border colour to reduce artificial corners.
        angle = rng.uniform(0.0, 360.0) if rng.random() < 0.35 else rng.uniform(-18.0, 18.0)
    if abs(angle) < 1e-3:
        rotated = img
    else:
        arr = np.asarray(img.convert("RGB"), dtype=np.float32)
        border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]], axis=0)
        fill = tuple(int(v) for v in border.mean(axis=0))
        rotated = img.convert("RGB").rotate(
            angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=fill
        )
    return rotated.resize((TOP_INPUT_SIZE[0], TOP_INPUT_SIZE[1]), Image.Resampling.BILINEAR)


class HandDataset(Dataset):
    def __init__(self, rows: list[dict], data_dir: Path, *, train: bool) -> None:
        self.rows = rows
        self.data_dir = data_dir
        self.train = train

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int):
        r = self.rows[idx]
        with Image.open(self.data_dir / r["crop_rel"]) as im0:
            im = im0.convert("RGB")
        if self.train:
            x = _hand_train_tf(im)
        else:
            x = preprocess_pil(im, HAND_INPUT_SIZE)
        c = COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"])
        s = SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"])
        return x, c, s


class TopDataset(Dataset):
    def __init__(self, rows: list[dict], data_dir: Path, *, train: bool, seed: int = 0) -> None:
        self.rows = rows
        self.data_dir = data_dir
        self.train = train
        self.rng = random.Random(seed)

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int):
        r = self.rows[idx]
        with Image.open(self.data_dir / r["crop_rel"]) as im0:
            im = im0.convert("RGB")
        if self.train:
            im = _augment_top_pil(im, r.get("source", ""), self.rng)
            x = _top_common_tf_tail(im)
        else:
            x = preprocess_pil(im, TOP_INPUT_SIZE)
        c = COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"])
        s = SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"])
        return x, c, s


def _worker_init(worker_id: int) -> None:
    seed = (torch.initial_seed() + worker_id) % (2**32)
    random.seed(seed)
    np.random.seed(seed)


class DynamicTopTrainDataset(Dataset):
    """Real top-card crops + on-the-fly synthetic top-card generation.

    Generating a fresh rotation/scale/brightness/background/pile draw every
    epoch prevents the model from memorising the finite static synthetic set.
    No horizontal or vertical flip is ever applied.
    """

    def __init__(
        self,
        real_rows: list[dict],
        synth_specs: list[tuple[str, str | None]],
        tiles_by_symbol: dict[str, list[tuple[Image.Image, str]]],
        all_tiles: list[tuple[Image.Image, str, str]],
        bg_pool: list[Image.Image],
        data_dir: Path,
    ) -> None:
        self.real_rows = real_rows
        self.synth_specs = synth_specs
        self.tiles_by_symbol = tiles_by_symbol
        self.all_tiles = all_tiles
        self.bg_pool = bg_pool
        self.data_dir = data_dir
        self.available_symbols = [s for s in DEFINITE_SYMBOLS if tiles_by_symbol.get(s)]

    def __len__(self) -> int:
        return len(self.real_rows) + len(self.synth_specs)

    def _augment(self, im: Image.Image, source: str) -> torch.Tensor:
        im = _augment_top_pil(im, source, random)
        return _top_common_tf_tail(im)

    def __getitem__(self, idx: int):
        n_real = len(self.real_rows)
        if idx < n_real:
            r = self.real_rows[idx]
            with Image.open(self.data_dir / r["crop_rel"]) as im0:
                im = im0.convert("RGB")
            x = self._augment(im, r.get("source", ""))
            return x, COLOR_TO_IDX.get(r["color"], COLOR_TO_IDX["UNKNOWN"]), SYMBOL_TO_IDX.get(r["symbol"], SYMBOL_TO_IDX["UNKNOWN"])

        kind, target = self.synth_specs[idx - n_real]
        if not self.bg_pool or not self.available_symbols:
            raise RuntimeError("dynamic synthetic dataset has empty background/tile pool")
        bg = self.bg_pool[random.randrange(len(self.bg_pool))]
        if kind == "card" and target is not None:
            tiles = self.tiles_by_symbol.get(target)
            if not tiles:
                target = self.available_symbols[random.randrange(len(self.available_symbols))]
                tiles = self.tiles_by_symbol[target]
            tile, tile_color = tiles[random.randrange(len(tiles))]
            distractors: list[Image.Image] = []
            if random.random() < 0.55:
                for _ in range(random.randint(1, 2)):
                    dt, _dc, ds = self.all_tiles[random.randrange(len(self.all_tiles))]
                    if ds != target:
                        distractors.append(dt)
            img = _make_synthetic_top(tile, bg, random, label_kind="card", distractors=distractors)
            color = "WILD" if target in S.WILD_SYMBOLS else tile_color
            symbol = target
        else:
            if random.random() < 0.5:
                img = _make_synthetic_top(bg, bg, random, label_kind="background_only")
            else:
                tsym = self.available_symbols[random.randrange(len(self.available_symbols))]
                tile, _tc = self.tiles_by_symbol[tsym][random.randrange(len(self.tiles_by_symbol[tsym]))]
                img = _make_synthetic_top(tile, bg, random, label_kind="occluded")
            color, symbol = "UNKNOWN", "UNKNOWN"
        x = self._augment(img, "synthetic_top_card")
        return x, COLOR_TO_IDX.get(color, COLOR_TO_IDX["UNKNOWN"]), SYMBOL_TO_IDX.get(symbol, SYMBOL_TO_IDX["UNKNOWN"])


def _ce(logits: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    return nn.functional.cross_entropy(logits, target, label_smoothing=0.05)


def _make_hand_weights(rows: list[dict]) -> torch.Tensor:
    counts = Counter(r["symbol"] for r in rows)
    max_c = max(counts.values())
    w = [(max_c / max(1, counts[r["symbol"]])) ** 0.6 for r in rows]
    return torch.tensor(w, dtype=torch.float64)


def _make_top_weights(rows: list[dict]) -> torch.Tensor:
    counts = Counter(r["symbol"] for r in rows)
    max_c = max(counts.values())
    w = []
    for r in rows:
        base = (max_c / max(1, counts[r["symbol"]])) ** 0.25
        if str(r.get("source", "")).startswith("real"):
            base *= 2.5
        w.append(base)
    return torch.tensor(w, dtype=torch.float64)


@torch.inference_mode()
def evaluate_hand(model: nn.Module, rows: list[dict], data_dir: Path, device: str, batch_size: int = 256) -> dict:
    ds = HandDataset(rows, data_dir, train=False)
    dl = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=2, pin_memory=True)
    model.eval()
    colors_pred, syms_pred, colors_true, syms_true = [], [], [], []
    total_loss, n = 0.0, 0
    for x, c, s in dl:
        x = x.to(device, non_blocking=True)
        c = c.to(device, non_blocking=True)
        s = s.to(device, non_blocking=True)
        clog, slog = model(x)
        loss = _ce(clog, c) + _ce(slog, s)
        total_loss += float(loss.item()) * x.size(0)
        n += x.size(0)
        dec = decode_hand_logits(clog, slog)
        colors_pred.extend(d["color"] for d in dec)
        syms_pred.extend(d["symbol"] for d in dec)
        colors_true.extend(COLOR_CLASSES[int(i)] for i in c.cpu())
        syms_true.extend(SYMBOL_CLASSES[int(i)] for i in s.cpu())
    joint = [cp == ct and sp == st for cp, sp, ct, st in zip(colors_pred, syms_pred, colors_true, syms_true)]
    color_ok = [cp == ct for cp, ct in zip(colors_pred, colors_true)]
    sym_ok = [sp == st for sp, st in zip(syms_pred, syms_true)]
    present = sorted(set(syms_true))
    recalls = {sym: float(sum(1 for p, t, ok in zip(syms_pred, syms_true, sym_ok) if t == sym and ok) / count)
               for sym in present for count in [syms_true.count(sym)] if count}
    macro = float(sum(recalls.values()) / len(recalls)) if recalls else 0.0
    per_symbol = {}
    for sym in present:
        idx = [i for i, t in enumerate(syms_true) if t == sym]
        per_symbol[sym] = {
            "n": len(idx),
            "recall": round(float(sum(sym_ok[i] for i in idx) / len(idx)), 4),
            "joint_exact": round(float(sum(joint[i] for i in idx) / len(idx)), 4),
        }
    joint_acc = float(sum(joint) / max(1, len(joint)))
    return {
        "n": len(rows),
        "val_loss": round(total_loss / max(1, n), 5),
        "color_accuracy": round(float(sum(color_ok) / max(1, len(color_ok))), 4),
        "symbol_accuracy": round(float(sum(sym_ok) / max(1, len(sym_ok))), 4),
        "joint_accuracy": round(joint_acc, 4),
        "macro_symbol_recall": round(macro, 4),
        "score": round(0.7 * joint_acc + 0.3 * macro, 6),
        "per_symbol": per_symbol,
        "present_symbols": present,
        "missing_symbols": [s for s in SYMBOL_CLASSES if s not in present],
    }


@torch.inference_mode()
def evaluate_top(model: nn.Module, groups: dict[str, list[dict]], data_dir: Path, device: str, batch_size: int = 256) -> dict:
    model.eval()
    group_results: dict[str, list[dict]] = {}
    total_loss = 0.0
    total_n = 0
    for gname, rows in groups.items():
        if not rows:
            group_results[gname] = []
            continue
        ds = TopDataset(rows, data_dir, train=False)
        dl = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=2, pin_memory=True)
        preds = []
        for x, c, s in dl:
            x = x.to(device, non_blocking=True)
            c = c.to(device, non_blocking=True)
            s = s.to(device, non_blocking=True)
            clog, slog = model(x)
            loss = _ce(clog, c) + _ce(slog, s)
            total_loss += float(loss.item()) * x.size(0)
            total_n += x.size(0)
            dec = decode_top_logits(clog, slog)
            for d, ct, st in zip(dec, c.cpu(), s.cpu()):
                d = dict(d)
                d["gt_color"] = COLOR_CLASSES[int(ct)]
                d["gt_symbol"] = SYMBOL_CLASSES[int(st)]
                d["group"] = gname
                preds.append(d)
        group_results[gname] = preds
    all_preds = [p for ps in group_results.values() for p in ps]

    def metrics(preds: list[dict]) -> dict:
        if not preds:
            return {"n": 0}
        exact = [p["color"] == p["gt_color"] and p["symbol"] == p["gt_symbol"] for p in preds]
        color_ok = [p["color"] == p["gt_color"] for p in preds]
        sym_ok = [p["symbol"] == p["gt_symbol"] for p in preds]
        six9_idx = [i for i, p in enumerate(preds) if p["gt_symbol"] in ("6", "9")]
        six9_exact = [exact[i] for i in six9_idx]
        unk_idx = [i for i, p in enumerate(preds) if p["gt_symbol"] == "UNKNOWN" or p["gt_color"] == "UNKNOWN"]
        unk_pred = [p["symbol"] == "UNKNOWN" or p["color"] == "UNKNOWN" for p in preds]
        unknown_tp = sum(1 for i in unk_idx if unk_pred[i])
        unknown_fp = sum(1 for i, p in enumerate(preds) if i not in set(unk_idx) and unk_pred[i])
        six9_by_symbol = {}
        for sym in ("6", "9"):
            idx = [i for i, p in enumerate(preds) if p["gt_symbol"] == sym]
            six9_by_symbol[sym] = {
                "n": len(idx),
                "exact": sum(exact[i] for i in idx),
                "accuracy": round(sum(exact[i] for i in idx) / len(idx), 4) if idx else None,
            }
        exact_rate = float(sum(exact) / len(exact))
        six9_rate = float(sum(six9_exact) / len(six9_exact)) if six9_exact else 0.0
        return {
            "n": len(preds),
            "joint_accuracy": round(exact_rate, 4),
            "color_accuracy": round(float(sum(color_ok) / len(color_ok)), 4),
            "symbol_accuracy": round(float(sum(sym_ok) / len(sym_ok)), 4),
            "six_nine_exact": round(six9_rate, 4),
            "six_nine_n": len(six9_idx),
            "six_nine_by_symbol": six9_by_symbol,
            "unknown_recall": round(unknown_tp / max(1, len(unk_idx)), 4),
            "unknown_false_positive": int(unknown_fp),
            "unknown_gt_n": len(unk_idx),
        }

    combined = metrics(all_preds)
    combined["val_loss"] = round(total_loss / max(1, total_n), 5)
    combined["score"] = round(0.7 * combined["joint_accuracy"] + 0.3 * combined["six_nine_exact"], 6)
    combined["by_group"] = {g: metrics(ps) for g, ps in group_results.items()}
    return combined


def _train_loop(
    model: nn.Module,
    train_loader: DataLoader,
    val_fn,
    *,
    epochs: int,
    lr: float,
    device: str,
    log_prefix: str,
) -> tuple[dict, list[dict]]:
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs), eta_min=lr * 0.03)
    history: list[dict] = []
    best_score = -1e9
    best_state: dict | None = None
    best_val: dict | None = None
    best_epoch = 0
    for epoch in range(1, epochs + 1):
        t0 = time.perf_counter()
        model.train()
        tr_loss, tr_n = 0.0, 0
        for step, (x, c, s) in enumerate(train_loader, start=1):
            x = x.to(device, non_blocking=True)
            c = c.to(device, non_blocking=True)
            s = s.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            clog, slog = model(x)
            loss = _ce(clog, c) + _ce(slog, s)
            loss.backward()
            opt.step()
            tr_loss += float(loss.item()) * x.size(0)
            tr_n += x.size(0)
        sched.step()
        val = val_fn(model)
        rec = {
            "epoch": epoch,
            "lr": round(float(opt.param_groups[0]["lr"]), 7),
            "train_loss": round(tr_loss / max(1, tr_n), 5),
            "val": val,
            "epoch_time_s": round(time.perf_counter() - t0, 2),
        }
        history.append(rec)
        score = float(val.get("score", -1e9))
        improved = score > best_score
        if improved:
            best_score = score
            best_epoch = epoch
            best_val = val
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        print(
            f"[{log_prefix}] ep {epoch:02d}/{epochs} train_loss={rec['train_loss']:.4f} "
            f"val_score={score:.4f} joint={val.get('joint_accuracy')} "
            f"val_loss={val.get('val_loss')} time={rec['epoch_time_s']}s"
            + (" *BEST*" if improved else ""),
            flush=True,
        )
    assert best_state is not None and best_val is not None
    model.load_state_dict(best_state)
    return {"best_epoch": best_epoch, "best_val": best_val, "history": history}, history


def _save_checkpoint(path: Path, model: nn.Module, metadata: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()},
            "metadata": metadata,
        },
        str(path),
    )


def train_all(
    out_dir: str | Path = ROOT / "runs/track_a_v1_train_20261218",
    *,
    data_dir: str | Path | None = None,
    epochs_hand: int = 14,
    epochs_top: int = 16,
    batch_size: int = 128,
    device: str = "cuda",
    seed: int = 20261218,
    num_workers: int = 4,
    lr: float = 5e-4,
    export_onnx_flag: bool = True,
) -> dict:
    out_dir = Path(out_dir)
    data_dir = Path(data_dir) if data_dir else out_dir / "dataset"
    out_dir.mkdir(parents=True, exist_ok=True)
    _seed_everything(seed)
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but torch.cuda.is_available() is False")
    gold_sha = audit_gold()

    hand_train_rows = _read_manifest(data_dir / "hand_train.jsonl")
    hand_val_rows = _read_manifest(data_dir / "hand_val.jsonl")
    top_train_real = _read_manifest(data_dir / "top_train_real.jsonl")
    top_train_synth = _read_manifest(data_dir / "top_train_synth.jsonl")
    top_val_real = _read_manifest(data_dir / "top_val_real.jsonl")
    top_val_synth = _read_manifest(data_dir / "top_val_synth.jsonl")
    top_train_rows = top_train_real + top_train_synth

    # Defensive leakage checks: holdout / gold cannot appear in any training manifest.
    for r in hand_train_rows + hand_val_rows + top_train_real + top_val_real:
        if r["round_id"] in ("r20261218_02",):
            raise RuntimeError("r02 holdout leaked into train/val manifests")
        if "uno_duo_g" in str(r.get("image_id", "")):
            raise RuntimeError("frozen gold leaked into train/val manifests")
    for r in top_train_synth:
        if r["round_id"] != "synthetic_train":
            raise RuntimeError("val synthetic leaked into train")
    for r in top_val_synth:
        if r["round_id"] != "synthetic_val":
            raise RuntimeError("train synthetic leaked into val")

    summary: dict[str, Any] = {
        "run_id": out_dir.name,
        "device": torch.cuda.get_device_name(0) if device == "cuda" else device,
        "torch_version": torch.__version__,
        "torchvision_version": __import__("torchvision").__version__,
        "cuda_version": torch.version.cuda,
        "python": sys.version.split()[0],
        "gold_sha256": gold_sha,
        "seed": seed,
        "dataset": {
            "hand_train": len(hand_train_rows), "hand_val": len(hand_val_rows),
            "top_train_real": len(top_train_real), "top_train_synth": len(top_train_synth),
            "top_val_real": len(top_val_real), "top_val_synth": len(top_val_synth),
        },
        "pretrained_backbone": {
            "name": "torchvision.mobilenet_v3_small",
            "weights": "MobileNet_V3_Small_Weights.DEFAULT",
            "cache_path": str(Path.home() / ".cache/torch/hub/checkpoints/mobilenet_v3_small-047dcff4.pth"),
        },
        "models": {},
    }
    cache_p = Path(summary["pretrained_backbone"]["cache_path"])
    if cache_p.exists():
        summary["pretrained_backbone"]["bytes"] = cache_p.stat().st_size
        summary["pretrained_backbone"]["sha256"] = hashlib.sha256(cache_p.read_bytes()).hexdigest()

    # ---------------- Hand slot model ----------------
    print(f"[hand] train={len(hand_train_rows)} val={len(hand_val_rows)} device={device}", flush=True)
    torch.cuda.reset_peak_memory_stats() if device == "cuda" else None
    t_start = time.perf_counter()
    hand_model = DualHeadNet(pretrained=True).to(device)
    hand_train_ds = HandDataset(hand_train_rows, data_dir, train=True)
    hand_weights = _make_hand_weights(hand_train_rows)
    hand_sampler = WeightedRandomSampler(
        hand_weights, num_samples=int(len(hand_train_rows) * 1.5), replacement=True
    )
    hand_train_dl = DataLoader(
        hand_train_ds, batch_size=batch_size, sampler=hand_sampler,
        num_workers=num_workers, pin_memory=True, persistent_workers=(num_workers > 0),
        worker_init_fn=_worker_init,
    )
    hand_fit, hand_hist = _train_loop(
        hand_model, hand_train_dl,
        lambda m: evaluate_hand(m, hand_val_rows, data_dir, device),
        epochs=epochs_hand, lr=lr, device=device, log_prefix="hand",
    )
    hand_time = time.perf_counter() - t_start
    hand_peak_alloc = torch.cuda.max_memory_allocated() / 1024**2 if device == "cuda" else 0.0
    hand_peak_reserved = torch.cuda.max_memory_reserved() / 1024**2 if device == "cuda" else 0.0
    hand_meta = {
        "model_name": "hand_slot_cls",
        "arch": "mobilenet_v3_small_dual_head",
        "input_size": list(HAND_INPUT_SIZE),  # (W,H)
        "color_classes": list(COLOR_CLASSES),
        "symbol_classes": list(SYMBOL_CLASSES),
        "best_epoch": hand_fit["best_epoch"],
        "val_metrics": hand_fit["best_val"],
        "epochs": epochs_hand,
        "batch_size": batch_size,
        "lr": lr,
    }
    hand_ckpt = out_dir / "checkpoints" / "hand_slot_cls_best.pt"
    _save_checkpoint(hand_ckpt, hand_model, hand_meta)
    (out_dir / "curves_hand.json").write_text(
        json.dumps({"best_epoch": hand_fit["best_epoch"], "best_val": hand_fit["best_val"], "history": hand_hist}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    summary["models"]["hand_slot_cls"] = {
        "checkpoint": str(hand_ckpt.relative_to(ROOT)) if hand_ckpt.is_relative_to(ROOT) else str(hand_ckpt),
        "best_epoch": hand_fit["best_epoch"],
        "best_val": hand_fit["best_val"],
        "train_time_s": round(hand_time, 2),
        "peak_vram_alloc_mb": round(hand_peak_alloc, 1),
        "peak_vram_reserved_mb": round(hand_peak_reserved, 1),
        "curves": "curves_hand.json",
        "metadata": hand_meta,
    }

    # ---------------- Top card model ----------------
    print(
        f"[top] train_real={len(top_train_real)} train_synth={len(top_train_synth)} "
        f"val_real={len(top_val_real)} val_synth={len(top_val_synth)} device={device}",
        flush=True,
    )
    torch.cuda.reset_peak_memory_stats() if device == "cuda" else None
    t_start = time.perf_counter()
    top_model = DualHeadNet(pretrained=True).to(device)
    # On-the-fly synthetic training set (same per-symbol counts as static manifest).
    tiles_by_symbol: dict[str, list[tuple[Image.Image, str]]] = defaultdict(list)
    all_tiles: list[tuple[Image.Image, str, str]] = []
    for r in hand_train_rows:
        if r["color"] == "UNKNOWN" or r["symbol"] == "UNKNOWN":
            continue
        if not S.valid_color_symbol_combo(r["color"], r["symbol"], allow_partial_unknown=False):
            continue
        with Image.open(data_dir / r["crop_rel"]) as im0:
            timg = im0.convert("RGB")
        timg.load()
        tiles_by_symbol[r["symbol"]].append((timg, r["color"]))
        all_tiles.append((timg, r["color"], r["symbol"]))
    bg_pool = _load_bg_pool(load_fused(), TRAIN_ROUNDS, CAPTURES_ROOT, max_frames=64, seed=seed + 31)
    synth_specs: list[tuple[str, str | None]] = []
    for sym in DEFINITE_SYMBOLS:
        synth_specs.extend([("card", sym)] * int(TRAIN_SYNTH_PER_SYMBOL.get(sym, 0)))
    synth_specs.extend([("negative", None)] * int(TRAIN_SYNTH_UNKNOWN))
    if len(synth_specs) != len(top_train_synth):
        raise RuntimeError("dynamic synthetic spec count mismatch")
    top_train_ds = DynamicTopTrainDataset(
        top_train_real, synth_specs, tiles_by_symbol, all_tiles, bg_pool, data_dir
    )
    print(f"[top] dynamic tiles={len(all_tiles)} backgrounds={len(bg_pool)} synth_specs={len(synth_specs)}", flush=True)
    top_weights = _make_top_weights(top_train_rows)
    top_sampler = WeightedRandomSampler(top_weights, num_samples=len(top_train_rows), replacement=True)
    top_train_dl = DataLoader(
        top_train_ds, batch_size=batch_size, sampler=top_sampler,
        num_workers=num_workers, pin_memory=True, persistent_workers=(num_workers > 0),
        worker_init_fn=_worker_init,
    )
    top_groups = {"real": top_val_real, "synthetic": top_val_synth}
    top_fit, top_hist = _train_loop(
        top_model, top_train_dl,
        lambda m: evaluate_top(m, top_groups, data_dir, device),
        epochs=epochs_top, lr=lr, device=device, log_prefix="top",
    )
    top_time = time.perf_counter() - t_start
    top_peak_alloc = torch.cuda.max_memory_allocated() / 1024**2 if device == "cuda" else 0.0
    top_peak_reserved = torch.cuda.max_memory_reserved() / 1024**2 if device == "cuda" else 0.0
    top_meta = {
        "model_name": "top_card_cls",
        "arch": "mobilenet_v3_small_dual_head",
        "input_size": list(TOP_INPUT_SIZE),
        "color_classes": list(COLOR_CLASSES),
        "symbol_classes": list(SYMBOL_CLASSES),
        "best_epoch": top_fit["best_epoch"],
        "val_metrics": top_fit["best_val"],
        "epochs": epochs_top,
        "batch_size": batch_size,
        "lr": lr,
        "unknown_threshold": 0.5,
    }
    top_ckpt = out_dir / "checkpoints" / "top_card_cls_best.pt"
    _save_checkpoint(top_ckpt, top_model, top_meta)
    (out_dir / "curves_top.json").write_text(
        json.dumps({"best_epoch": top_fit["best_epoch"], "best_val": top_fit["best_val"], "history": top_hist}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    summary["models"]["top_card_cls"] = {
        "checkpoint": str(top_ckpt.relative_to(ROOT)) if top_ckpt.is_relative_to(ROOT) else str(top_ckpt),
        "best_epoch": top_fit["best_epoch"],
        "best_val": top_fit["best_val"],
        "train_time_s": round(top_time, 2),
        "peak_vram_alloc_mb": round(top_peak_alloc, 1),
        "peak_vram_reserved_mb": round(top_peak_reserved, 1),
        "curves": "curves_top.json",
        "metadata": top_meta,
    }

    # ---------------- ONNX export + verification ----------------
    onnx_info: dict[str, Any] = {}
    if export_onnx_flag:
        try:
            onnx_dir = out_dir / "export"
            h_model, _ = load_model(hand_ckpt, "cpu")
            onnx_info["hand_slot_cls"] = export_onnx(h_model, onnx_dir / "hand_slot_cls.onnx", HAND_INPUT_SIZE)
            t_model, _ = load_model(top_ckpt, "cpu")
            onnx_info["top_card_cls"] = export_onnx(t_model, onnx_dir / "top_card_cls.onnx", TOP_INPUT_SIZE)
        except Exception as exc:  # keep training artifacts even if exporter unavailable
            onnx_info["error"] = f"{type(exc).__name__}: {exc}"
        (out_dir / "export").mkdir(exist_ok=True)
        (out_dir / "export" / "onnx_export.json").write_text(
            json.dumps(onnx_info, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        summary["onnx_export"] = onnx_info

    summary["gold_sha256_after"] = audit_gold()
    summary["total_train_time_s"] = round(
        summary["models"]["hand_slot_cls"]["train_time_s"] + summary["models"]["top_card_cls"]["train_time_s"], 2
    )
    (out_dir / "training_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    # Human-readable training report
    md = ["# Track A v1 training summary", ""]
    md.append(f"- Device: `{summary['device']}` / torch `{summary['torch_version']}` / CUDA `{summary['cuda_version']}`")
    md.append(f"- Dataset: hand train {len(hand_train_rows)} / val {len(hand_val_rows)}; top train real {len(top_train_real)} + synthetic {len(top_train_synth)}; top val real {len(top_val_real)} + synthetic {len(top_val_synth)}")
    md.append("- Frozen gold SHA256 unchanged: `" + str(gold_sha == summary["gold_sha256_after"]) + "`")
    md.append("")
    for name in ("hand_slot_cls", "top_card_cls"):
        m = summary["models"][name]
        v = m["best_val"]
        md.append(f"## {name}")
        md.append(f"- best epoch: {m['best_epoch']} / {m['metadata']['epochs']}; train time: {m['train_time_s']} s; peak VRAM alloc/reserved: {m['peak_vram_alloc_mb']} / {m['peak_vram_reserved_mb']} MB")
        md.append(f"- val joint={v.get('joint_accuracy')} color={v.get('color_accuracy')} symbol={v.get('symbol_accuracy')} val_loss={v.get('val_loss')} score={v.get('score')}")
        if "six_nine_exact" in v:
            md.append(f"- val 6/9 exact={v.get('six_nine_exact')} (n={v.get('six_nine_n')}); unknown recall={v.get('unknown_recall')} FP={v.get('unknown_false_positive')}")
        md.append("")
    if onnx_info:
        md.append("## ONNX export")
        md.append("```json")
        md.append(json.dumps(onnx_info, ensure_ascii=False, indent=2))
        md.append("```")
    (out_dir / "TRAINING_REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(ROOT / "runs/track_a_v1_train_20261218"))
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--epochs-hand", type=int, default=14)
    ap.add_argument("--epochs-top", type=int, default=16)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--seed", type=int, default=20261218)
    ap.add_argument("--num-workers", type=int, default=4)
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--no-onnx", action="store_true")
    args = ap.parse_args()
    res = train_all(
        args.out_dir, data_dir=args.data_dir,
        epochs_hand=args.epochs_hand, epochs_top=args.epochs_top,
        batch_size=args.batch_size, device=args.device, seed=args.seed,
        num_workers=args.num_workers, lr=args.lr, export_onnx_flag=not args.no_onnx,
    )
    print(json.dumps({
        "hand": res["models"]["hand_slot_cls"]["best_val"],
        "top": res["models"]["top_card_cls"]["best_val"],
        "onnx": res.get("onnx_export"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
