"""Shared PIL preprocessing helpers for Track A v3 inference and training."""
from __future__ import annotations

from typing import Sequence

import numpy as np
import torch
from PIL import Image

from track_a_v3.features import IMAGENET_MEAN, IMAGENET_STD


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
