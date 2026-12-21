"""Public deterministic vision gate (OpenCV/HSV-style, numpy-only)."""
from .gate import GateConfig, analyze_path, analyze_rgb, classify_effective_color, classify_scene, extract_features, load_rgb
from .rois import CANVAS_H, CANVAS_W, FENCE_Y_NORM, ROIS, norm_from_pixel, pixel_from_norm, roi_box

__all__ = [
    "GateConfig", "analyze_path", "analyze_rgb", "classify_effective_color",
    "classify_scene", "extract_features", "load_rgb", "ROIS", "CANVAS_W",
    "CANVAS_H", "FENCE_Y_NORM", "norm_from_pixel", "pixel_from_norm", "roi_box",
]
