"""Shared helpers: bus access, observation of the live stream, attack log."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from cgproto import frames

REPO = Path(__file__).resolve().parents[1]


def open_bus(channel: str) -> Any:
    """Open can0 through python-can (socketcan). The link must be in normal mode to send."""
    import can

    return can.Bus(interface="socketcan", channel=channel)


def send(bus: Any, can_id: int, data: bytes) -> None:
    """Send one standard data frame (blocks briefly if the TX queue is full)."""
    import can

    bus.send(can.Message(arbitration_id=can_id, data=data, is_extended_id=False), timeout=0.2)


@dataclass
class Observed:
    """Latest authentic-looking frames seen on the bus, per ID."""

    last: dict[int, bytes] = field(default_factory=dict)
    history: dict[int, list[bytes]] = field(default_factory=dict)


def observe(bus: Any, seconds: float) -> Observed:
    """Listen for a while and keep what an attacker on the bus would see."""
    obs = Observed()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        msg = bus.recv(timeout=0.1)
        if msg is None or msg.arbitration_id not in frames.CG_IDS:
            continue
        data = bytes(msg.data)
        obs.last[msg.arbitration_id] = data
        obs.history.setdefault(msg.arbitration_id, []).append(data)
    return obs


class AttackLog:
    """JSON-lines log of every frame the attacker sends (read by tools/logs_to_results.py)."""

    def __init__(self, name: str) -> None:
        logdir = REPO / "logs"
        logdir.mkdir(exist_ok=True)
        self.path = logdir / f"attack_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{name}.jsonl"
        self._f = open(self.path, "a", encoding="utf-8")
        self.count = 0

    def frame(self, attack: str, can_id: int, data: bytes, **extra: Any) -> None:
        """Record one sent frame."""
        rec = {"t": time.time(), "attack": attack, "id": can_id, "data": data.hex(), **extra}
        self._f.write(json.dumps(rec) + "\n")
        self.count += 1

    def close(self) -> None:
        """Close the log."""
        self._f.close()
