"""Hypoglycemia / impaired-alertness eye indicators: PERCLOS, long eye closures (microsleep, sleep).

Eye closure is normalised per driver:
    closure = (EAR_open - EAR) / (EAR_open - EAR_closed),  0 = fully open, 1 = fully closed
"""
from __future__ import annotations

from ..timers import EventWindow, TimeFraction


class EyeMonitor:
    def __init__(self, cfg: dict):
        c = cfg["eyes"]
        self.c = c
        self.perclos = TimeFraction(c["perclos_window_s"])
        self.blinks = EventWindow(c["blink_window_s"])        # value = duration (s)
        self.long_closures = EventWindow(c["blink_window_s"])
        self.t_first: float | None = None
        self.closing_since: float | None = None
        self.last_blink_ms: float | None = None
        self.closure = 0.0

    def closure_of(self, ear: float, ear_open: float, ear_closed: float) -> float:
        span = max(ear_open - ear_closed, 1e-6)
        return min(1.0, max(0.0, (ear_open - ear) / span))

    def update(self, t: float, ear: float, ear_open: float, ear_closed: float) -> dict:
        if self.t_first is None:
            self.t_first = t
        c = self.c
        self.closure = cl = self.closure_of(ear, ear_open, ear_closed)
        self.perclos.add(t, cl >= c["closed_fraction"])

        # blink state machine with hysteresis
        if self.closing_since is None:
            if cl >= c["blink_start_closure"]:
                self.closing_since = t
        elif cl <= c["blink_end_closure"]:
            dur = t - self.closing_since
            self.closing_since = None
            self.last_blink_ms = dur * 1000
            if dur >= c["long_closure_s"]:
                self.long_closures.add(t, dur)
            else:
                self.blinks.add(t, dur)
        return self.state(t)

    def face_lost(self):
        """No face: we cannot see the eyes. Abort the current blink, leave a gap in PERCLOS."""
        self.closing_since = None
        self.perclos.gap()

    def state(self, t: float) -> dict:
        c = self.c
        elapsed = t - (self.t_first if self.t_first is not None else t)
        closed_now = 0.0 if self.closing_since is None else t - self.closing_since
        perclos_valid = self.perclos.coverage >= c["perclos_min_coverage"]
        mean_blink = self.blinks.mean(t)
        return {
            "closure": round(self.closure, 3),
            "perclos": round(self.perclos.fraction, 3),
            "perclos_valid": perclos_valid,
            "perclos_alert": perclos_valid and self.perclos.fraction >= c["perclos_alert"],
            "blinks_per_min": round(self.blinks.per_min(t, elapsed), 1),
            "mean_blink_ms": None if mean_blink is None else round(mean_blink * 1000),
            "last_blink_ms": None if self.last_blink_ms is None else round(self.last_blink_ms),
            "eyes_closed_s": round(closed_now, 2),
            "eyes_closed_alert": closed_now >= c["long_closure_s"],   # microsleep: a sign (level 1)
            "sleep_alert": closed_now >= c["sleep_s"],                # sleep: immediate ALERT
            "long_closures_per_min": round(self.long_closures.per_min(t, elapsed), 1),
        }
