"""Run log (always on, no raw biometrics) and optional signal recording (consented drives).

Run log lines: "<unix time> <seconds since start> <source> <text>", sources SDM, PI, TEL.
The unix time lets tools/logs_to_results.py line the Pi log up with the car log captured
on the laptop (keep both clocks NTP-synchronised).
"""

from __future__ import annotations

import gzip
import json
import threading
import time
from pathlib import Path
from typing import TextIO

from .events import FaceFrame, SensorFrame


class RunLog:
    """Thread-safe text log of decisions and messages."""

    def __init__(self, directory: Path, stamp: str) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"run_{stamp}.log"
        self._f: TextIO = open(self.path, "a", encoding="utf-8")
        self._t0 = time.monotonic()
        self._lock = threading.Lock()
        self.tail: list[str] = []

    def write(self, source: str, text: str) -> None:
        """Append one line."""
        line = f"{time.time():.3f} {time.monotonic() - self._t0:.3f} {source} {text}"
        with self._lock:
            self._f.write(line + "\n")
            self._f.flush()
            self.tail = (self.tail + [line.split(" ", 1)[1]])[-10:]

    def close(self) -> None:
        """Close the file."""
        self._f.close()


class SignalRecorder:
    """Records sensor and face-feature frames (never images or audio) for replay."""

    def __init__(self, directory: Path, stamp: str) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"session_{stamp}.jsonl.gz"
        self._f = gzip.open(self.path, "wt", encoding="utf-8")
        self._lock = threading.Lock()

    def add(self, e: SensorFrame | FaceFrame) -> None:
        """Append one frame."""
        with self._lock:
            self._f.write(json.dumps(e.to_dict(), separators=(",", ":")) + "\n")

    def close(self) -> None:
        """Close the file."""
        with self._lock:
            self._f.close()
