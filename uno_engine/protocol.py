"""Strict parser for the frozen Phase 1 action protocol (PROJECT_SPEC.md §5.2).

Only the exact grammar is accepted.  Anything else becomes N; the parser never
guesses an intent.  Coordinate validation against the bottom-hand hard fence is
applied here as well: an out-of-fence P/UP/PC/UPC is downgraded to N.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

# §5.2 reference regex.  Alternation order matters: UPC/PC must precede UP/P.
PROTOCOL_RE = re.compile(
    r"^(UPC|PC)\s+(\d{1,4})\s+(\d{1,4})\s+([RBGY])$"
    r"|^(UP|P)\s+(\d{1,4})\s+(\d{1,4})$"
    r"|^(C)\s+([RBGY])$"
    r"|^(D)$"
    r"|^(N)$"
)

VALID_KINDS = ("P", "UP", "PC", "UPC", "C", "D", "N")
COORD_KINDS = ("P", "UP", "PC", "UPC")


@dataclass(frozen=True)
class Action:
    kind: str                      # P/UP/PC/UPC/C/D/N
    x_norm: Optional[int] = None   # 0..1000, model space
    y_norm: Optional[int] = None
    color: Optional[str] = None    # R/B/G/Y
    raw: str = ""
    note: str = ""                 # why it was downgraded, if applicable

    @property
    def has_coords(self) -> bool:
        return self.x_norm is not None and self.y_norm is not None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "x_norm": self.x_norm,
            "y_norm": self.y_norm,
            "color": self.color,
            "raw": self.raw,
            "note": self.note,
        }


def clean_first_line(text: str) -> str:
    """Strip outer whitespace/backticks and return the first line only.

    This is the only tolerated cleanup.  We do not search later lines for an
    action, because that would be guessing the model's intent.
    """
    if text is None:
        return ""
    s = text.strip()
    lines = s.splitlines()
    first = lines[0].strip() if lines else ""
    # Only the first line may be de-fenced.  A multi-line markdown block is
    # therefore rejected (its first line becomes empty -> N).
    return first.strip("`").strip()


def in_fence(x_norm: int, y_norm: int, fence: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = fence
    return (x0 * 1000.0) <= x_norm <= (x1 * 1000.0) and (y0 * 1000.0) <= y_norm <= (y1 * 1000.0)


def parse_action(
    text: str,
    fence: Optional[tuple[float, float, float, float]] = (0.0, 0.55, 1.0, 1.0),
) -> Action:
    """Parse one model answer strictly.

    fence=None disables the hard-fence check; otherwise (x0,y0,x1,y1) is
    normalized to the cropped canvas.
    """
    line = clean_first_line(text)
    m = PROTOCOL_RE.match(line)
    if not m:
        return Action("N", raw=line, note="regex_mismatch")

    if m.group(1):  # UPC | PC
        kind, x, y, color = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
    elif m.group(5):  # UP | P
        kind, x, y, color = m.group(5), int(m.group(6)), int(m.group(7)), None
    elif m.group(8):  # C
        kind, x, y, color = "C", None, None, m.group(9)
    elif m.group(10):  # D
        kind, x, y, color = "D", None, None, None
    else:  # N
        kind, x, y, color = "N", None, None, None

    if x is not None and not (0 <= x <= 1000 and 0 <= y <= 1000):
        return Action("N", raw=line, note="coord_out_of_range")

    if kind in COORD_KINDS and fence is not None and not in_fence(x, y, fence):
        return Action("N", raw=line, note="coord_outside_bottom_fence")

    return Action(kind, x, y, color, raw=line)


def map_to_crop(x_norm: int, y_norm: int, w_crop: int, h_crop: int) -> tuple[int, int]:
    """§5.3 step 1: normalized model coords -> original cropped-canvas pixels.

    No 32-multiple rounding is ever applied here.
    """
    if not (0 <= x_norm <= 1000 and 0 <= y_norm <= 1000):
        raise ValueError("normalized coordinates must be within 0..1000")
    x_c = round((x_norm / 1000.0) * (w_crop - 1))
    y_c = round((y_norm / 1000.0) * (h_crop - 1))
    return int(x_c), int(y_c)


def map_to_screen(
    x_norm: int, y_norm: int, w_crop: int, h_crop: int, x0: int, y0: int
) -> tuple[int, int]:
    """§5.3 step 2: crop pixels -> absolute screen coordinates."""
    x_c, y_c = map_to_crop(x_norm, y_norm, w_crop, h_crop)
    return x0 + x_c, y0 + y_c
