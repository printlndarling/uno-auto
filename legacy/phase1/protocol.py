"""Compatibility shim for the shared action protocol.

The active implementation now lives in :mod:`uno_engine.protocol`.
"""
from __future__ import annotations

from uno_engine.protocol import (  # noqa: F401
    COORD_KINDS,
    PROTOCOL_RE,
    VALID_KINDS,
    Action,
    clean_first_line,
    in_fence,
    map_to_crop,
    map_to_screen,
    parse_action,
)

__all__ = [
    "COORD_KINDS",
    "PROTOCOL_RE",
    "VALID_KINDS",
    "Action",
    "clean_first_line",
    "in_fence",
    "map_to_crop",
    "map_to_screen",
    "parse_action",
]
