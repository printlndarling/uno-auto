"""Shared color-invariant symbol preprocessing for Track A v2.

The symbol stream deliberately drops hue completely.  It encodes three
colour-agnostic glyph-mask channels built from HSV V/S thresholds:
  ch0 = white glyph mask   : V high AND S low  (white digit on any saturated card)
  ch1 = black outline mask : V low             (black stroke around white glyph)
  ch2 = high-pass of ch0   : glyph edge geometry
Every saturated card colour (red / yellow / green / blue / wild) maps to the
same dark background in these masks, so 红7 / 蓝7 / 绿7 / 黄7 are effectively
identical to the symbol head.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np
import cv2
import torch
from PIL import Image, ImageFilter

HAND_COLOR_INPUT = (64, 128)   # W, H
HAND_SYMBOL_INPUT = (96, 192)  # W, H
TOP_V2_INPUT = (160, 160)      # W, H
TOP_V2_CROP_BOX = (730, 310, 320, 320)

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
SYMBOL_MEAN = (0.5, 0.5, 0.5)
SYMBOL_STD = (0.5, 0.5, 0.5)


def symbol_channels_from_rgb(rgb_u8: np.ndarray) -> np.ndarray:
    """Fast float32 (3, H, W) color-invariant channels from RGB uint8 array."""
    rgb = rgb_u8.astype(np.float32) / 255.0
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    v = mx
    s = 1.0 - mn / (mx + 1e-4)
    white = np.clip((v - 0.5) / 0.3, 0.0, 1.0) * np.clip((0.5 - s) / 0.3, 0.0, 1.0)
    black = np.clip((0.45 - v) / 0.3, 0.0, 1.0)
    w8 = np.clip(white * 255.0, 0, 255).astype(np.uint8)
    blur = cv2.GaussianBlur(w8, (0, 0), 3.0).astype(np.float32) / 255.0
    hp = np.clip(2.0 * (white - blur), -1.0, 1.0) * 0.5 + 0.5
    arr = np.stack([white, black, hp], axis=0).astype(np.float32)
    # Per-image per-channel instance normalisation removes residual card-colour
    # brightness shifts while preserving the white-digit/black-outline geometry.
    mean = arr.mean(axis=(1, 2), keepdims=True)
    std = arr.std(axis=(1, 2), keepdims=True) + 1e-4
    arr = (arr - mean) / std
    return arr.astype(np.float32)


def symbol_channels_array(im: Image.Image) -> np.ndarray:
    """Return float32 (3, H, W) color-invariant symbol channels in [-1, 1]."""
    rgb_u8 = np.asarray(im.convert("RGB"), dtype=np.uint8)
    return symbol_channels_from_rgb(rgb_u8)


def preprocess_symbol_pil(
    images: Image.Image | Sequence[Image.Image],
    size: tuple[int, int] = HAND_SYMBOL_INPUT,
) -> torch.Tensor:
    """Resize + color-invariant channel encode PIL image(s) -> float NCHW."""
    if isinstance(images, Image.Image):
        items = [images]
        single = True
    else:
        items = list(images)
        single = False
    w, h = int(size[0]), int(size[1])
    arrs = []
    for im in items:
        a = np.asarray(im.convert("RGB"), dtype=np.uint8)
        if a.shape[1] != w or a.shape[0] != h:
            a = cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR)
        arrs.append(a)
    rgb_b = np.stack(arrs, axis=0).astype(np.float32) / 255.0  # N,H,W,3
    r, g, b = rgb_b[..., 0], rgb_b[..., 1], rgb_b[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    s = 1.0 - mn / (mx + 1e-4)
    white = np.clip((mx - 0.5) / 0.3, 0.0, 1.0) * np.clip((0.5 - s) / 0.3, 0.0, 1.0)
    black = np.clip((0.45 - mx) / 0.3, 0.0, 1.0)
    w8 = np.clip(white * 255.0, 0, 255).astype(np.uint8)
    hp = np.empty_like(white)
    for i in range(w8.shape[0]):
        blur_i = cv2.GaussianBlur(w8[i], (0, 0), 3.0).astype(np.float32) / 255.0
        hp[i] = np.clip(2.0 * (white[i] - blur_i), -1.0, 1.0) * 0.5 + 0.5
    arr = np.stack([white, black, hp], axis=1).astype(np.float32)  # N,3,H,W
    mean = arr.mean(axis=(2, 3), keepdims=True)
    std = arr.std(axis=(2, 3), keepdims=True) + 1e-4
    arr = ((arr - mean) / std).astype(np.float32)
    out = torch.from_numpy(arr)
    return out[0] if single else out
