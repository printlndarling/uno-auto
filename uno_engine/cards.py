"""Card model and Chinese label parser for the UNO Duo screenshots."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

COLORS = ("R", "B", "G", "Y")
COLOR_MAP = {
    "红": "R", "红色": "R", "R": "R", "RED": "R",
    "蓝": "B", "蓝色": "B", "B": "B", "BLUE": "B",
    "黄": "Y", "黄色": "Y", "Y": "Y", "YELLOW": "Y",
    "绿": "G", "绿色": "G", "G": "G", "GREEN": "G",
}
ACTION_KINDS = ("skip", "reverse", "draw2")
WILD_KINDS = ("wild", "wild4")
_COLOR_PREFIX_RE = re.compile(r"^(红色|蓝色|黄色|绿色|红|蓝|黄|绿|[RBGYrbg y])", re.UNICODE)


@dataclass(frozen=True)
class Card:
    color: Optional[str]       # R/B/G/Y, None for wild / unknown
    kind: str                  # number | skip | reverse | draw2 | wild | wild4
    value: Optional[int] = None
    raw: str = ""

    @property
    def is_wild(self) -> bool:
        return self.kind in WILD_KINDS

    @property
    def is_action(self) -> bool:
        return self.kind in ACTION_KINDS

    @property
    def cost(self) -> int:
        """End-of-round deduction magnitude used for stop-loss shedding."""
        if self.kind == "number":
            return int(self.value or 0)
        if self.kind in ACTION_KINDS:
            return 20
        return 50  # wild / wild4

    def label(self) -> str:
        return self.raw or format_card(self)


def format_card(color: Optional[str], kind: str, value: Optional[int] = None) -> str:
    cn = {"R": "红", "B": "蓝", "Y": "黄", "G": "绿"}
    if kind == "wild":
        return "万能"
    if kind == "wild4":
        return "万能+4"
    if color not in cn:
        return "unknown"
    prefix = cn[color]
    if kind == "number":
        return f"{prefix}{value}"
    if kind == "skip":
        return f"{prefix}禁止"
    if kind == "reverse":
        return f"{prefix}Reverse"
    if kind == "draw2":
        return f"{prefix}+2"
    return "unknown"


def normalize_color(value: object) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() == "unknown":
        return None
    up = s.upper()
    if up in COLORS:
        return up
    return COLOR_MAP.get(s) or COLOR_MAP.get(up)


def parse_card(label: object) -> Optional[Card]:
    """Parse a human-annotated card label such as 红9 / 绿Reverse / 万能+4.

    Returns None for non-card strings (unknown, multi-card animation notes...).
    """
    if label is None:
        return None
    if isinstance(label, Card):
        return label
    s = str(label).strip()
    if not s:
        return None
    low = s.lower()
    if low.startswith("unknown") or "看不清" in s:
        return None
    # Wild cards.  "万能+4" (and defensive 红+4 variants) are wild +4.
    if s.startswith("万能"):
        rest = s[len("万能"):]
        if rest.startswith("+4"):
            return Card(None, "wild4", None, s)
        if rest == "":
            return Card(None, "wild", None, s)
        if rest.startswith("（") or rest.startswith("("):
            # e.g. 万能（变色牌） -> ordinary wild
            if "+4" in rest:
                return Card(None, "wild4", None, s)
            return Card(None, "wild", None, s)
        return None
    if "+4" in s:
        return Card(None, "wild4", None, s)

    color = None
    rest = s
    for token in ("红色", "蓝色", "黄色", "绿色", "红", "蓝", "黄", "绿"):
        if s.startswith(token):
            color = {"红": "R", "蓝": "B", "黄": "Y", "绿": "G"}[token[0]]
            rest = s[len(token):]
            break
    if color is None:
        up = s[:1].upper() if s else ""
        if up in COLORS:
            color = up
            rest = s[1:]
    if color is None or rest == "":
        return None
    if rest.isdigit():
        v = int(rest)
        if 0 <= v <= 9:
            return Card(color, "number", v, s)
        return None
    rl = rest.lower()
    if rest in ("禁止", "跳过", "Ø", "ø") or rl in ("skip", "forbid"):
        return Card(color, "skip", None, s)
    if rl in ("reverse", "转向", "反转"):
        return Card(color, "reverse", None, s)
    if rest in ("+2", "＋2") or rl in ("draw2", "draw2"):
        return Card(color, "draw2", None, s)
    return None
