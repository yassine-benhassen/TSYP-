"""Bridge from the computer-vision module (vision/, the `dms` package) to the Pi pipeline.

The CV module runs as its own process (python vision/main.py) and publishes one JSON
state per 100 ms over UDP (output.udp_port, default 5005). This receiver turns each state
into the FaceFrame the detectors already use, so the rest of the pipeline is unchanged:

- ok     <- state["face"] (and status not camera_fault)
- pitch, yaw <- state["head"]
- ear    <- open-eye level from state["eyes"]["closure"] (0 open .. 1 closed), scaled to a
            typical open EAR of 0.30
- gap    <- state["droop"]["mouth_delta"], signed by the drooping side (driver's left lower
            = positive, as in FaceFrame)

The full CV state (stroke and alertness signs, confidence, hands on wheel) is kept in
`last_state` for the dashboard and the logs.
"""

from __future__ import annotations

import json
import socket
import threading
from typing import Any, Callable

from .events import FaceFrame

OPEN_EAR = 0.30


def to_face(state: dict[str, Any], t: float) -> FaceFrame:
    """Convert one CV-module state to a FaceFrame."""
    head = state.get("head") or {}
    if not state.get("face") or state.get("status") == "camera_fault" or not head:
        return FaceFrame(t=t, ok=False)
    eyes = state.get("eyes") or {}
    droop = state.get("droop") or {}
    closure = float(eyes.get("closure") or 0.0)
    delta = float(droop.get("mouth_delta") or 0.0)
    side = droop.get("side")
    gap = -abs(delta) if side == "right" else abs(delta) if side == "left" else 0.0
    return FaceFrame(t=t, ok=True, gap=gap, ear=OPEN_EAR * (1.0 - min(max(closure, 0.0), 1.0)),
                     pitch=float(head.get("pitch", 0.0)), yaw=float(head.get("yaw", 0.0)))


class DmsReceiver:
    """UDP listener with the same start/stop interface as vision.Camera."""

    def __init__(self, port: int, on_face: Callable[[FaceFrame], None], clock: Callable[[], float],
                 host: str = "0.0.0.0") -> None:
        self.on_face, self.clock = on_face, clock
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(0.5)
        self.last_state: dict[str, Any] | None = None
        self._stop = threading.Event()
        self._th = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._th.start()

    def stop(self) -> None:
        self._stop.set()
        self._th.join(timeout=2)
        self.sock.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                state = json.loads(data)
            except ValueError:
                continue
            self.last_state = state
            self.on_face(to_face(state, self.clock()))
