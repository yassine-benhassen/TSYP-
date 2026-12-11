"""Stroke sign: sustained horizontal gaze deviation without a turn signal.

Rule (configurable):
    (|head yaw + eye yaw| >= combined_deg  OR  |head yaw| >= head_deg)
    held for >= sustain_s, with no turn signal (and not within signal_grace_s after it).

Eye-in-head angle comes from the iris position inside the eye, relative to the
baseline:  eye_yaw = asin(eye_gain * (iris_h - iris_h0)).
"""
from __future__ import annotations

import math

from ..timers import SustainTimer


class GazeMonitor:
    def __init__(self, cfg: dict):
        self.c = cfg["gaze"]
        self.timer = SustainTimer(gap_s=0.5)
        self.side: str | None = None
        self.head = self.eye = self.combined = 0.0
        self.suppressed = False

    def eye_yaw(self, iris_h: float, iris_h0: float) -> float:
        x = max(-1.0, min(1.0, self.c["eye_gain"] * (iris_h - iris_h0)))
        return math.degrees(math.asin(x))

    def update(self, t: float, rel_yaw: float, eye_yaw: float | None,
               signal: str | None, last_signal_t: float | None) -> dict:
        """rel_yaw: head yaw minus baseline (+ = driver's left). eye_yaw None if eyes closed."""
        c = self.c
        self.head = rel_yaw
        self.eye = eye_yaw if eye_yaw is not None else 0.0
        self.combined = rel_yaw + self.eye

        if abs(rel_yaw) >= c["head_deg"]:
            dev, ref = True, rel_yaw
        elif abs(self.combined) >= c["combined_deg"]:
            dev, ref = True, self.combined
        else:
            dev, ref = False, 0.0
        side = ("left" if ref > 0 else "right") if dev else None
        if dev and self.side is not None and side != self.side:
            self.timer.reset()  # deviation switched sides -> start over
        if dev:
            self.side = side

        in_grace = last_signal_t is not None and t - last_signal_t <= c["signal_grace_s"]
        if c.get("signal_must_match_side"):
            self.suppressed = bool(side) and (signal == side or (in_grace and signal is None))
        else:
            self.suppressed = signal is not None or in_grace

        held = self.timer.update(dev and not self.suppressed, t)
        if not dev:
            self.side = None
        return self.state(t, held)

    def face_lost(self, t: float):
        self.timer.reset()
        self.side = None

    def state(self, t: float, held: float | None = None) -> dict:
        held = self.timer.elapsed(t) if held is None else held
        return {
            "head_yaw": round(self.head, 1),
            "eye_yaw": round(self.eye, 1),
            "combined_yaw": round(self.combined, 1),
            "deviated_s": round(held, 2),
            "side": self.side,
            "suppressed_by_signal": self.suppressed,
            "alert": held >= self.c["sustain_s"],
        }
