"""Load pi/config.yaml into a plain nested dictionary with attribute access."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT = Path(__file__).with_name("config.yaml")
REPO = Path(__file__).resolve().parents[1]


class Cfg(dict):
    """A dict whose keys can also be read as attributes (cfg.signs.face_z)."""

    def __getattr__(self, name: str) -> Any:
        try:
            value = self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc
        return Cfg(value) if isinstance(value, dict) else value


def load(path: str | Path | None = None) -> Cfg:
    """Read a YAML configuration (defaults to pi/config.yaml)."""
    with open(path or DEFAULT, encoding="utf-8") as f:
        return Cfg(yaml.safe_load(f))


def repo_path(p: str | Path) -> Path:
    """Resolve a configured path relative to the repository root."""
    q = Path(p)
    return q if q.is_absolute() else REPO / q
