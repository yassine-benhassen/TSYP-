"""Configuration loading."""
from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_config(path: str | Path = "config.yaml") -> dict:
    path = Path(path)
    if not path.is_absolute() and not path.exists():
        path = PROJECT_ROOT / path
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["_path"] = str(path)
    return cfg


def resolve(path: str | Path) -> Path:
    """Resolve a path from the config relative to the project root."""
    p = Path(path)
    return p if p.is_absolute() else PROJECT_ROOT / p
