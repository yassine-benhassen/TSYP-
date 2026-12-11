"""Head-nod / head-drop detection from pitch relative to the driver's baseline.

A nod = the head drops at least `down_deg` below baseline and comes back above
`-recover_deg` within `max_nod_s`. A head drop is a deeper pitch, at least
`head_drop_deg`, held for `head_down_s`: an immediate alert. The two are kept
apart so that glancing down at the radio or a phone (~15 deg) is not a head drop.
"""
from __future__ import annotations

from ..timers import EventWindow


class NodMonitor:
    def __init__(self, cfg: dict):
        self.c = cfg["nod"]
        self.nods = EventWindow(self.c["window_s"])
        self.down_since: float | None = None
        self.drop_since: float | None = None
        self.t_first: float | None = None
        self.rel_pitch = 0.0

    def update(self, t: float, rel_pitch: float) -> dict:
        """rel_pitch = pitch - baseline pitch (deg), negative = head down."""
        if self.t_first is None:
            self.t_first = t
        c = self.c
        self.rel_pitch = rel_pitch
        if self.down_since is None:
            if rel_pitch <= -c["down_deg"]:
                self.down_since = t
        elif rel_pitch >= -c["recover_deg"]:
            if t - self.down_since <= c["max_nod_s"]:
                self.nods.add(t)
            self.down_since = None
        if rel_pitch <= -c["head_drop_deg"]:
            if self.drop_since is None:
                self.drop_since = t
        elif rel_pitch > -c["head_drop_deg"] + c["drop_hysteresis_deg"]:
            self.drop_since = None
        return self.state(t)

    def face_lost(self, t: float):
        # The face often disappears when the head drops completely: keep "down" state.
        pass

    def state(self, t: float) -> dict:
        c = self.c
        elapsed = t - (self.t_first if self.t_first is not None else t)
        down_s = 0.0 if self.drop_since is None else t - self.drop_since
        rate = self.nods.per_min(t, elapsed)
        return {
            "rel_pitch": round(self.rel_pitch, 1),
            "nods_per_min": round(rate, 1),
            "nod_alert": rate >= c["alert_per_min"],
            "head_down_s": round(down_s, 2),
            "head_down_alert": down_s >= c["head_down_s"],
        }
