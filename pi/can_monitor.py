"""Bus monitor on can0 (MCP2515 #3, listen-only): candump-format log and a live view.

The Pi holds no key, so what it shows is the *unauthenticated* bus view; the trusted
vehicle state is the one the SDM forwards after checking the MAC.
"""

from __future__ import annotations

import threading
import time
from collections import Counter, deque
from pathlib import Path

from cgproto import frames


class CanMonitor:
    """Listen-only reader; writes every frame to a candump -L style log."""

    def __init__(self, channel: str, log_path: Path) -> None:
        import can  # python-can

        self.bus = can.Bus(interface="socketcan", channel=channel)
        self.channel = channel
        self.log_path = log_path
        self.counts: Counter[int] = Counter()
        self.recent: deque[tuple[float, int, bytes]] = deque(maxlen=12)
        self.last_status: frames.EcuStatus | None = None
        self.last_rx = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="can-monitor", daemon=True)

    def start(self) -> None:
        """Start reading."""
        self._thread.start()

    def stop(self) -> None:
        """Stop reading."""
        self._stop.set()
        self._thread.join(timeout=1.0)
        self.bus.shutdown()

    @property
    def ok(self) -> bool:
        """A frame was seen in the last second."""
        return time.monotonic() - self.last_rx < 1.0

    def _run(self) -> None:
        with open(self.log_path, "a", encoding="ascii") as log:
            while not self._stop.is_set():
                msg = self.bus.recv(timeout=0.2)
                if msg is None:
                    continue
                data = bytes(msg.data)
                log.write(f"({msg.timestamp:.6f}) {self.channel} {msg.arbitration_id:03X}#{data.hex().upper()}\n")
                self.last_rx = time.monotonic()
                self.counts[msg.arbitration_id] += 1
                self.recent.append((msg.timestamp, msg.arbitration_id, data))
                if msg.arbitration_id == frames.ID_ECU_STATUS and len(data) == 8:
                    self.last_status = frames.EcuStatus.unpack(data[:3])
