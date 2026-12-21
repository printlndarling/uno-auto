"""Load the Phase 1 TOML configuration."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    raw: dict
    root: Path

    @property
    def server(self) -> dict: return self.raw["server"]
    @property
    def inference(self) -> dict: return self.raw["inference"]
    @property
    def game(self) -> dict: return self.raw["game"]
    @property
    def image(self) -> dict: return self.raw["image"]
    @property
    def protocol(self) -> dict: return self.raw["protocol"]
    @property
    def paths(self) -> dict: return self.raw["paths"]
    @property
    def benchmark(self) -> dict: return self.raw["benchmark"]

    def path(self, key: str) -> Path:
        return self.root / self.paths[key]

    @property
    def fence(self):
        if not self.game.get("fence_enabled", True):
            return None
        f = self.game["fence"]
        return (float(f[0]), float(f[1]), float(f[2]), float(f[3]))


def load_config(path: str | Path = "config/phase1.toml", root: str | Path | None = None) -> Config:
    p = Path(path)
    if root is None:
        # config/ lives directly under the project root
        root = p.resolve().parent.parent if p.resolve().parent.name == "config" else Path.cwd()
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    return Config(raw=raw, root=Path(root))
