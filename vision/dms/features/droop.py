"""Stroke sign: facial droop (one-sided).

Main sign: the mouth-corner height asymmetry (pose-compensated, normalised by
the eye-corner distance) changes from the driver's own baseline.
Supporting sign: the eye-opening asymmetry changes in the same direction
(drooping eyelid on the same side).

Measured only when the face is roughly frontal and the eyes are open; the
result is median-smoothed and must persist for `sustain_s`.
"""
from __future__ import annotations

from ..timers import RollingMedian, SustainTimer


class DroopMonitor:
    def __init__(self, cfg: dict):
        self.c = cfg["droop"]
        self.mouth = RollingMedian(self.c["smooth_s"])
        self.eye = RollingMedian(self.c["smooth_s"])
        self.timer = SustainTimer(gap_s=1.0)
        self.d_mouth = self.d_eye = 0.0
        self.side: str | None = None
        self.measurable = False
        self.score = 0.0

    def update(self, t: float, mouth_asym: float, eye_asym: float, base_mouth: float, base_eye: float,
               rel_yaw: float, rel_pitch: float, eyes_open: bool) -> dict:
        c = self.c
        self.measurable = abs(rel_yaw) <= c["max_yaw_deg"] and abs(rel_pitch) <= c["max_pitch_deg"]
        if not self.measurable:
            # cannot judge now: keep the timer as is (do not grow, do not reset before the gap)
            self.timer.update(False, t)
            return self.state(t)

        # lowering / raising the head shifts the measured mouth asymmetry a little (perspective):
        # remove that part (pitch_slope per degree, measured / learned per driver)
        mouth_asym = mouth_asym - c.get("pitch_slope", 0.0) * rel_pitch
        self.d_mouth = self.mouth.add(t, mouth_asym) - base_mouth
        if eyes_open:
            self.d_eye = self.eye.add(t, eye_asym) - base_eye

        mouth_side = "left" if self.d_mouth < 0 else "right"   # negative = left corner lower
        eye_side = "left" if self.d_eye < 0 else "right"       # negative = left eye smaller
        m = abs(self.d_mouth) / c["mouth_threshold"]
        e = abs(self.d_eye) / c["eye_threshold"]
        same_side = mouth_side == eye_side
        # mouth alone above threshold, or mouth half-way + eye on the same side
        cond = m >= 1.0 or (m >= 0.5 and e >= 1.0 and same_side)
        self.score = round(max(m, (m + e) / 2 if same_side else m), 2)
        self.side = mouth_side if cond else None
        self.timer.update(cond, t)
        return self.state(t)

    def face_lost(self, t: float):
        self.timer.update(False, t)

    def state(self, t: float) -> dict:
        held = self.timer.elapsed(t)
        return {
            "mouth_delta": round(self.d_mouth, 3),
            "eye_delta": round(self.d_eye, 3),
            "score": self.score,               # >= 1.0 means above threshold
            "measurable": self.measurable,
            "side": self.side,
            "held_s": round(held, 2),
            "alert": held >= self.c["sustain_s"],              # counts as a stroke sign
            "alone_alert": held >= self.c["alone_alert_s"],    # priority sign: ALERT by itself
        }
