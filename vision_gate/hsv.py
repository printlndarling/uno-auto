"""Pure-numpy HSV helpers using OpenCV conventions (H: 0..179, S/V: 0..255).

The project venv intentionally has no OpenCV installed.  This module follows
OpenCV's byte HSV layout so thresholds can be ported to cv2 directly if it is
later installed.  Inputs are RGB uint8 arrays (PIL order); callers must NOT
pass BGR arrays.
"""
from __future__ import annotations

import numpy as np


def rgb_to_hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert an RGB uint8 array (H, W, 3) to OpenCV-style HSV uint8 arrays.

    H is hue in [0, 179] (degrees / 2), S and V are in [0, 255].
    """
    if rgb.ndim != 3 or rgb.shape[2] < 3:
        raise ValueError("rgb must be an (H, W, 3) array")
    a = rgb[..., :3].astype(np.float32) / 255.0
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(axis=-1)
    mn = a.min(axis=-1)
    df = mx - mn
    h = np.zeros_like(mx)
    m = df > 1e-6
    rm = m & (mx == r)
    gm = m & (mx == g) & ~rm
    bm = m & (mx == b) & ~rm & ~gm
    h[rm] = ((g[rm] - b[rm]) / df[rm]) % 6.0
    h[gm] = (b[gm] - r[gm]) / df[gm] + 2.0
    h[bm] = (r[bm] - g[bm]) / df[bm] + 4.0
    h = h * 30.0  # 6 sectors * 60 deg / 2 = half-degrees (OpenCV H)
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    v = mx
    h_u8 = np.clip(np.rint(h), 0, 179).astype(np.uint8)
    s_u8 = np.clip(np.rint(s * 255.0), 0, 255).astype(np.uint8)
    v_u8 = np.clip(np.rint(v * 255.0), 0, 255).astype(np.uint8)
    return h_u8, s_u8, v_u8


def crop_rgb(rgb: np.ndarray, roi: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = roi
    return rgb[y:y + h, x:x + w]
