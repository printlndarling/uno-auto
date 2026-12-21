"""Lightweight single-head MobileNetV3-Small classifiers for Track A v2."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import torch
from torch import nn
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

from track_a_v3 import schema_v1 as S

COLOR_CLASSES = tuple(S.COLOR_VALUES)
SYMBOL_CLASSES = tuple(S.SYMBOL_VALUES)
COLOR_TO_IDX = {c: i for i, c in enumerate(COLOR_CLASSES)}
SYMBOL_TO_IDX = {s: i for i, s in enumerate(SYMBOL_CLASSES)}
SYMBOL_ALIASES = {"plus2": "draw2", "plus4": "wild4"}


class SingleHeadNet(nn.Module):
    """MobileNetV3-Small feature trunk + pool + hidden trunk + linear head."""

    def __init__(
        self,
        num_classes: int,
        *,
        pretrained: bool = True,
        dropout: float = 0.2,
        hidden_dim: int = 256,
    ) -> None:
        super().__init__()
        weights = MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
        backbone = mobilenet_v3_small(weights=weights)
        self.features = backbone.features
        self.pool = nn.AdaptiveAvgPool2d(1)
        self.trunk = nn.Sequential(
            nn.Linear(576, hidden_dim),
            nn.Hardswish(inplace=True),
            nn.Dropout(p=dropout),
        )
        self.head = nn.Linear(hidden_dim, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        f = self.features(x)
        h = self.trunk(torch.flatten(self.pool(f), 1))
        return self.head(h)


def save_checkpoint(model: SingleHeadNet, path: Path, meta: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"metadata": meta, "state_dict": model.state_dict()}, path)


def load_single_model(
    checkpoint_path: str | Path,
    device: str | torch.device = "cpu",
) -> tuple[SingleHeadNet, dict]:
    ckpt = torch.load(str(checkpoint_path), map_location="cpu", weights_only=False)
    meta = ckpt.get("metadata", {})
    model = SingleHeadNet(int(meta.get("num_classes", 6)), pretrained=False)
    model.load_state_dict(ckpt["state_dict"])
    model.to(device)
    model.eval()
    return model, meta


@torch.inference_mode()
def decode_color_single(logits: torch.Tensor) -> list[dict]:
    if logits.ndim == 1:
        logits = logits.unsqueeze(0)
    probs = torch.softmax(logits.float(), dim=-1).cpu()
    p, idx = probs.max(dim=1)
    return [
        {"color": COLOR_CLASSES[int(idx[i])], "probability": float(p[i]), "probs": probs[i].tolist()}
        for i in range(logits.shape[0])
    ]


@torch.inference_mode()
def decode_symbol_single(logits: torch.Tensor) -> list[dict]:
    if logits.ndim == 1:
        logits = logits.unsqueeze(0)
    probs = torch.softmax(logits.float(), dim=-1).cpu()
    p, idx = probs.max(dim=1)
    out = []
    for i in range(logits.shape[0]):
        sym = SYMBOL_CLASSES[int(idx[i])]
        out.append(
            {
                "symbol": sym,
                "probability": float(p[i]),
                "unknown_prob": float(probs[i, SYMBOL_TO_IDX["UNKNOWN"]]),
                "probs": probs[i].tolist(),
            }
        )
    return out


@torch.inference_mode()
def decode_top_v2(
    color_logits: torch.Tensor,
    symbol_logits: torch.Tensor,
    *,
    effective_color: str | None = None,
    unknown_threshold: float = 0.5,
    wild_color_threshold: float = 0.5,
) -> dict:
    """Decode decoupled top-card heads with color-invariant symbol stream.

    Rules:
      * First decide whether the card itself is wild (black/wild card):
        symbol head predicts wild/wild4, or color head predicts WILD with
        probability >= wild_color_threshold.  Wild cards -> color WILD.
      * Otherwise, if vision_gate.effective_color is a confident RGB color,
        use it as the top-card color (non-wild top-card consistency constraint).
      * unknown_conf combines symbol UNKNOWN probability and (for non-wild)
        color UNKNOWN probability.
    """
    c_logits = color_logits.reshape(-1, len(COLOR_CLASSES))
    s_logits = symbol_logits.reshape(-1, len(SYMBOL_CLASSES))
    cp = torch.softmax(c_logits.float(), dim=-1).cpu()
    sp = torch.softmax(s_logits.float(), dim=-1).cpu()
    c_prob, c_idx = cp.max(dim=1)
    s_prob, s_idx = sp.max(dim=1)
    raw_color = COLOR_CLASSES[int(c_idx[0])]
    raw_symbol = SYMBOL_CLASSES[int(s_idx[0])]
    p_wild_color = float(cp[0, COLOR_TO_IDX["WILD"]])
    p_unknown_color = float(cp[0, COLOR_TO_IDX["UNKNOWN"]])
    p_unknown_symbol = float(sp[0, SYMBOL_TO_IDX["UNKNOWN"]])
    sym_prob = float(s_prob[0])

    is_wild_symbol = raw_symbol in ("wild", "wild4")
    is_wild_color = p_wild_color >= wild_color_threshold
    eff = (effective_color or "").upper()
    eff_valid = eff in ("R", "Y", "G", "B")

    if is_wild_symbol or is_wild_color:
        color = "WILD"
        if not is_wild_symbol:
            # color head says wild but symbol head did not: pick wild vs wild4
            # from wild symbol mass if available (else keep raw symbol).
            pw = float(sp[0, SYMBOL_TO_IDX["wild"]])
            pw4 = float(sp[0, SYMBOL_TO_IDX["wild4"]])
            if pw + pw4 >= 0.5:
                raw_symbol = "wild" if pw >= pw4 else "wild4"
            symbol = raw_symbol
        else:
            symbol = raw_symbol
        unknown_conf = p_unknown_symbol * 0.5 + p_unknown_color * 0.5
        confidence = (1.0 - p_unknown_symbol) * max(sym_prob, p_wild_color)
    else:
        color = eff if eff_valid else raw_color
        symbol = raw_symbol
        unknown_conf = 1.0 - (1.0 - p_unknown_symbol) * (1.0 - p_unknown_color)
        confidence = (1.0 - p_unknown_symbol) * (1.0 - p_unknown_color) * sym_prob * float(c_prob[0])

    unknown_conf = max(0.0, min(1.0, unknown_conf))
    if unknown_conf >= unknown_threshold or symbol == "UNKNOWN" or color == "UNKNOWN":
        color, symbol = "UNKNOWN", "UNKNOWN"
    return {
        "color": color,
        "symbol": symbol,
        "raw_color": raw_color,
        "raw_symbol": raw_symbol,
        "effective_color_used": eff if eff_valid else None,
        "wild_color_prob": round(p_wild_color, 6),
        "unknown_conf": round(float(unknown_conf), 6),
        "confidence": round(float(confidence), 6),
        "color_conf": round(float(c_prob[0]), 6),
        "symbol_conf": round(sym_prob, 6),
    }
