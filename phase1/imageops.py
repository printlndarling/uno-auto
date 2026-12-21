"""Aspect-ratio-preserving image preparation (PROJECT_SPEC.md §3.2).

Never stretches an image.  The long-edge target is applied proportionally;
optional padding only appends neutral pixels on the right/bottom so the
cropped canvas origin stays at (0,0).
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageOps

RESAMPLE = {"lanczos": Image.Resampling.LANCZOS,
            "bicubic": Image.Resampling.BICUBIC,
            "bilinear": Image.Resampling.BILINEAR,
            "nearest": Image.Resampling.NEAREST}


@dataclass
class PreparedImage:
    path: Path
    crop_box: tuple[int, int, int, int]   # x, y, w, h in the raw screenshot
    crop_size: tuple[int, int]            # W_c, H_c
    sent_size: tuple[int, int]            # W_sent, H_sent
    target: str
    scale: float
    pad: tuple[int, int]                  # right/bottom padding
    mime: str
    data: bytes
    image: Image.Image                    # cropped image at sent size, for overlay

    def data_uri(self) -> str:
        return f"data:{self.mime};base64," + base64.b64encode(self.data).decode("ascii")


def _resize(img: Image.Image, target: str, allow_upscale: bool,
            resample: str) -> tuple[Image.Image, float]:
    if target == "original":
        return img.copy(), 1.0
    try:
        long_edge = int(target)
    except ValueError as exc:
        raise ValueError(f"invalid image target: {target!r}") from exc
    if long_edge <= 0:
        raise ValueError("image target must be positive")
    w, h = img.size
    longest = max(w, h)
    if longest <= long_edge and not allow_upscale:
        return img.copy(), 1.0
    scale = long_edge / float(longest)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    return img.resize((nw, nh), RESAMPLE.get(resample, Image.Resampling.LANCZOS)), scale


def _pad(img: Image.Image, multiple: int) -> tuple[Image.Image, tuple[int, int]]:
    if multiple <= 0:
        return img, (0, 0)
    w, h = img.size
    pw = (-w) % multiple
    ph = (-h) % multiple
    if not pw and not ph:
        return img, (0, 0)
    canvas = Image.new("RGB", (w + pw, h + ph), (32, 32, 32))
    canvas.paste(img, (0, 0))
    return canvas, (pw, ph)


def prepare(
    path: str | Path,
    target: str = "1024",
    crop: Optional[tuple[int, int, int, int]] = None,
    *,
    allow_upscale: bool = False,
    pad_to_multiple: int = 0,
    resample: str = "lanczos",
    fmt: str = "png",
) -> PreparedImage:
    """Load, crop (optional), resize proportionally and encode.

    crop is (x, y, w, h) in the raw screenshot.  All returned coordinates are
    relative to that crop, matching PROJECT_SPEC.md §5.3's (W_c, H_c).
    """
    path = Path(path)
    with Image.open(path) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
        if crop is not None:
            x, y, w, h = crop
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > img.width or y + h > img.height:
                raise ValueError(f"crop {crop} outside image {img.size} for {path}")
            img = img.crop((x, y, x + w, y + h))
        crop_w, crop_h = img.size
        resized, scale = _resize(img, target, allow_upscale, resample)
        padded, pad = _pad(resized, pad_to_multiple)

    buf = io.BytesIO()
    if fmt.lower() in ("jpg", "jpeg"):
        padded.save(buf, format="JPEG", quality=95, subsampling=0)
        mime = "image/jpeg"
    else:
        padded.save(buf, format="PNG")
        mime = "image/png"
    return PreparedImage(
        path=path,
        crop_box=crop if crop is not None else (0, 0, crop_w, crop_h),
        crop_size=(crop_w, crop_h),
        sent_size=padded.size,
        target=target,
        scale=scale,
        pad=pad,
        mime=mime,
        data=buf.getvalue(),
        image=padded,
    )


def draw_overlay(
    prepared: PreparedImage,
    out_path: str | Path,
    *,
    action_kind: str,
    x_crop: Optional[int] = None,
    y_crop: Optional[int] = None,
    label: str = "",
    gt_boxes: Optional[list[dict]] = None,
    fence: Optional[tuple[float, float, float, float]] = None,
    color_hint: Optional[str] = None,
) -> Path:
    """Draw prediction + human clickable boxes + hard fence on the sent image.

    Coordinates are in crop space; since padding is right/bottom only and the
    fence is normalized to the crop, no offset is needed.  Boxes are drawn in
    green (human ground truth), the prediction in red.
    """
    img = prepared.image.copy()
    d = ImageDraw.Draw(img)
    w, h = img.size
    cw, ch = prepared.crop_size
    pw, ph = prepared.pad
    # Crop-space -> sent-image space (padding only on right/bottom).
    sx = (w - pw - 1) / float(max(1, cw - 1)) if (w - pw) > 1 else 1.0
    sy = (h - ph - 1) / float(max(1, ch - 1)) if (h - ph) > 1 else 1.0

    def to_sent(x: float, y: float) -> tuple[float, float]:
        return x * sx, y * sy

    if fence is not None:
        x0, y0, x1, y1 = fence
        d.rectangle([x0 * w, y0 * h, x1 * w - 1, y1 * h - 1], outline=(255, 200, 0), width=2)
    for box in gt_boxes or []:
        bx, by, bw, bh = box.get("x", 0), box.get("y", 0), box.get("w", 0), box.get("h", 0)
        ax, ay = to_sent(bx, by)
        bx2, by2 = to_sent(bx + bw - 1, by + bh - 1)
        d.rectangle([ax, ay, bx2, by2], outline=(0, 200, 0), width=2)
        if box.get("label"):
            d.text((ax + 3, ay + 2), str(box["label"])[:24], fill=(0, 160, 0))
    if x_crop is not None and y_crop is not None:
        px, py = to_sent(x_crop, y_crop)
        r = 10
        d.line([px - r, py, px + r, py], fill=(255, 0, 0), width=3)
        d.line([px, py - r, px, py + r], fill=(255, 0, 0), width=3)
        d.ellipse([px - 4, py - 4, px + 4, py + 4], outline=(255, 0, 0), width=2)
    text = label or action_kind
    if color_hint:
        text += f" [{color_hint}]"
    d.rectangle([0, 0, min(w, 8 + 7 * len(text)), 18], fill=(0, 0, 0))
    d.text((4, 3), text, fill=(255, 255, 255))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path
