"""Lightweight dual-head CNN models for Track A v1 (color + symbol).

Both task models share the same MobileNetV3-Small backbone and decoupled heads:
  * hand_slot_cls : one hand-slot crop -> color logits + symbol logits
  * top_card_cls  : compact top-card crop -> color logits + symbol logits

The symbol/color vocabularies are strictly aligned with the frozen schema in
``track_a.schema_v1``.  Requested shorthand aliases are normalised as:
``plus2 -> draw2`` and ``plus4 -> wild4``.  ``all_color`` is not part of the
frozen Track A v1 card enum or ``uno_engine.cards`` (there are zero silver or
human examples), so it is deliberately not emitted as a model class.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
import torch
from PIL import Image
from torch import nn
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

from . import schema_v1 as S

COLOR_CLASSES: tuple[str, ...] = tuple(S.COLOR_VALUES)  # R,Y,G,B,WILD,UNKNOWN
SYMBOL_CLASSES: tuple[str, ...] = tuple(S.SYMBOL_VALUES)  # 0..9,skip,reverse,draw2,wild,wild4,UNKNOWN
COLOR_TO_IDX = {c: i for i, c in enumerate(COLOR_CLASSES)}
SYMBOL_TO_IDX = {s: i for i, s in enumerate(SYMBOL_CLASSES)}
SYMBOL_ALIASES = {"plus2": "draw2", "plus4": "wild4"}

# Input dimensions are (W, H) for PIL and (H, W) for tensors.
HAND_INPUT_W, HAND_INPUT_H = 96, 192
TOP_INPUT_W, TOP_INPUT_H = 160, 160
HAND_INPUT_SIZE = (HAND_INPUT_W, HAND_INPUT_H)
TOP_INPUT_SIZE = (TOP_INPUT_W, TOP_INPUT_H)
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)

# Valid definite (color, symbol) pairs under the frozen schema.
DEFINITE_COMBOS: tuple[tuple[str, str], ...] = tuple(
    [(c, s) for c in S.STANDARD_COLORS for s in S.STANDARD_SYMBOLS]
    + [(c, s) for c in ("WILD",) for s in S.WILD_SYMBOLS]
)
_COMBO_COLOR_IDX = torch.tensor([COLOR_TO_IDX[c] for c, _ in DEFINITE_COMBOS], dtype=torch.long)
_COMBO_SYMBOL_IDX = torch.tensor([SYMBOL_TO_IDX[s] for _, s in DEFINITE_COMBOS], dtype=torch.long)


def canonical_symbol(symbol: str) -> str:
    return SYMBOL_ALIASES.get(str(symbol), str(symbol))


class DualHeadNet(nn.Module):
    """Two lightweight MobileNetV3-Small trunks feeding color and symbol heads.

    The color head sees the RGB crop.  The symbol head sees an internal
    luminance-normalised (grayscale) copy, which prevents the small silver
    dataset from learning spurious color<->symbol correlations (e.g. train
    only has yellow 2s while val has red/green 2s).  Gradient flow still gives
    a clean, coupled forward signature ``(color_logits, symbol_logits)``.
    """

    def __init__(
        self,
        num_colors: int = len(COLOR_CLASSES),
        num_symbols: int = len(SYMBOL_CLASSES),
        *,
        pretrained: bool = False,
        dropout: float = 0.25,
        hidden_dim: int = 256,
    ) -> None:
        super().__init__()
        weights = MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
        color_backbone = mobilenet_v3_small(weights=weights)
        symbol_backbone = mobilenet_v3_small(weights=weights)
        self.color_features = color_backbone.features
        self.symbol_features = symbol_backbone.features
        self.pool = nn.AdaptiveAvgPool2d(1)
        feat_dim = 576  # MobileNetV3-Small final feature channels
        self.color_trunk = nn.Sequential(
            nn.Linear(feat_dim, hidden_dim),
            nn.Hardswish(inplace=True),
            nn.Dropout(p=dropout),
        )
        self.symbol_trunk = nn.Sequential(
            nn.Linear(feat_dim, hidden_dim),
            nn.Hardswish(inplace=True),
            nn.Dropout(p=dropout),
        )
        self.color_head = nn.Linear(hidden_dim, num_colors)
        self.symbol_head = nn.Linear(hidden_dim, num_symbols)
        self.register_buffer("_im_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1))
        self.register_buffer("_im_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1))

    def _gray_normalized(self, x: torch.Tensor) -> torch.Tensor:
        rgb = x * self._im_std + self._im_mean
        gray = 0.299 * rgb[:, 0:1] + 0.587 * rgb[:, 1:2] + 0.114 * rgb[:, 2:3]
        # Per-image instance normalisation removes card-colour luminance shifts
        # (red vs blue background) while preserving black/white symbol strokes.
        mean = gray.mean(dim=(2, 3), keepdim=True)
        std = gray.std(dim=(2, 3), keepdim=True, unbiased=False).clamp_min(1e-5)
        gray = (gray - mean) / std
        return gray.expand(-1, 3, -1, -1)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        cf = self.color_features(x)
        ch = self.color_trunk(torch.flatten(self.pool(cf), 1))
        sf = self.symbol_features(self._gray_normalized(x))
        sh = self.symbol_trunk(torch.flatten(self.pool(sf), 1))
        return self.color_head(ch), self.symbol_head(sh)


def preprocess_pil(
    images: Sequence[Image.Image] | Image.Image,
    size: tuple[int, int],
    *,
    mean: Sequence[float] = IMAGENET_MEAN,
    std: Sequence[float] = IMAGENET_STD,
) -> torch.Tensor:
    """Resize + ImageNet-normalise PIL image(s) into a float NCHW tensor.

    ``size`` is (W, H), matching PIL.  This exact helper is used for both
    training data loading and inference so there is no train/serve skew.
    """
    single = isinstance(images, Image.Image)
    items = [images] if single else list(images)
    w, h = int(size[0]), int(size[1])
    arrs = []
    m = np.asarray(mean, dtype=np.float32).reshape(3, 1, 1)
    s = np.asarray(std, dtype=np.float32).reshape(3, 1, 1)
    for im in items:
        im = im.convert("RGB")
        if im.size != (w, h):
            im = im.resize((w, h), Image.Resampling.BILINEAR)
        a = np.asarray(im, dtype=np.float32) / 255.0
        a = np.transpose(a, (2, 0, 1))
        a = (a - m) / s
        arrs.append(a)
    out = torch.from_numpy(np.stack(arrs, axis=0))
    return out[0] if single else out


def _softmax(x: torch.Tensor) -> torch.Tensor:
    return torch.softmax(x.float(), dim=-1)


@torch.inference_mode()
def decode_top_logits(
    color_logits: torch.Tensor,
    symbol_logits: torch.Tensor,
    *,
    unknown_threshold: float = 0.5,
) -> list[dict]:
    """Decode top-card logits with schema-valid joint combinations.

    Returns a list of dicts with ``color``, ``symbol``, ``raw_color``,
    ``raw_symbol``, ``unknown_conf`` and ``confidence``.  ``unknown_conf`` is
    ``1 - sum(probability over all definite valid color/symbol pairs)``;
    predictions with unknown_conf >= threshold degrade to UNKNOWN/UNKNOWN so
    the deterministic engine safely emits N.
    """
    if color_logits.ndim == 1:
        color_logits = color_logits.unsqueeze(0)
        symbol_logits = symbol_logits.unsqueeze(0)
    pc = _softmax(color_logits).cpu()
    ps = _softmax(symbol_logits).cpu()
    c_idx = _COMBO_COLOR_IDX
    s_idx = _COMBO_SYMBOL_IDX
    combo_probs = pc[:, c_idx] * ps[:, s_idx]  # (B, 58)
    best_i = combo_probs.argmax(dim=1)
    best_prob = combo_probs.gather(1, best_i.unsqueeze(1)).squeeze(1)
    unknown_conf = (1.0 - combo_probs.sum(dim=1)).clamp(0.0, 1.0)
    raw_c = pc.argmax(dim=1).tolist()
    raw_s = ps.argmax(dim=1).tolist()
    out: list[dict] = []
    for i in range(color_logits.shape[0]):
        c, s = DEFINITE_COMBOS[int(best_i[i])]
        unk = float(unknown_conf[i].item())
        if unk >= unknown_threshold:
            c, s = "UNKNOWN", "UNKNOWN"
        out.append(
            {
                "color": c,
                "symbol": s,
                "raw_color": COLOR_CLASSES[int(raw_c[i])],
                "raw_symbol": SYMBOL_CLASSES[int(raw_s[i])],
                "unknown_conf": round(unk, 6),
                "confidence": round(float(best_prob[i].item()), 6),
            }
        )
    return out


@torch.inference_mode()
def decode_hand_logits(color_logits: torch.Tensor, symbol_logits: torch.Tensor) -> list[dict]:
    """Decode per-slot color and symbol heads independently."""
    if color_logits.ndim == 1:
        color_logits = color_logits.unsqueeze(0)
        symbol_logits = symbol_logits.unsqueeze(0)
    pc = _softmax(color_logits).cpu()
    ps = _softmax(symbol_logits).cpu()
    cp, ci = pc.max(dim=1)
    sp, si = ps.max(dim=1)
    out: list[dict] = []
    for i in range(color_logits.shape[0]):
        c = COLOR_CLASSES[int(ci[i])]
        s = SYMBOL_CLASSES[int(si[i])]
        p = float(cp[i].item()) * float(sp[i].item())
        if c == "UNKNOWN" or s == "UNKNOWN":
            p = 0.0
        out.append(
            {
                "color": c,
                "symbol": s,
                "color_conf": round(float(cp[i].item()), 6),
                "symbol_conf": round(float(sp[i].item()), 6),
                "confidence": round(p, 6),
            }
        )
    return out


def load_model(checkpoint_path: str | Path, device: str | torch.device = "cpu") -> tuple[DualHeadNet, dict]:
    ckpt = torch.load(str(checkpoint_path), map_location="cpu", weights_only=False)
    meta = ckpt.get("metadata", {})
    model = DualHeadNet(
        len(meta.get("color_classes", COLOR_CLASSES)),
        len(meta.get("symbol_classes", SYMBOL_CLASSES)),
        pretrained=False,
    )
    state = ckpt.get("state_dict", ckpt.get("model_state_dict", ckpt))
    model.load_state_dict(state)
    model.to(device)
    model.eval()
    return model, meta


def export_onnx(
    model: DualHeadNet,
    path: str | Path,
    input_size: tuple[int, int],
    *,
    opset: int = 17,
) -> dict:
    """Export a model to ONNX with dynamic batch axis and verify with ORT."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    model_cpu = model.to("cpu").eval()
    w, h = int(input_size[0]), int(input_size[1])
    dummy = torch.randn(1, 3, h, w)
    kwargs = dict(
        input_names=["image"],
        output_names=["color_logits", "symbol_logits"],
        opset_version=opset,
        dynamic_axes={"image": {0: "batch"}, "color_logits": {0: "batch"}, "symbol_logits": {0: "batch"}},
    )
    try:
        torch.onnx.export(model_cpu, (dummy,), str(path), dynamo=False, **kwargs)
    except TypeError:
        torch.onnx.export(model_cpu, (dummy,), str(path), **kwargs)
    info = {"path": str(path), "bytes": path.stat().st_size, "opset": opset}
    try:
        import onnxruntime as ort

        providers = ort.get_available_providers()
        info["ort_providers"] = providers
        sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        outs = sess.run(None, {"image": torch.randn(3, 3, h, w).numpy()})
        info["verified_batch3_shapes"] = [list(o.shape) for o in outs]
    except Exception as exc:  # pragma: no cover - optional runtime diagnostic
        info["ort_error"] = f"{type(exc).__name__}: {exc}"
    return info
