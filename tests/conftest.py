"""pytest set-up: make the repository packages and the protocol binding importable.

The protocol tests call protocol/ through ctypes, so build it first:
    cmake -S . -B build && cmake --build build
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "protocol" / "python", ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
