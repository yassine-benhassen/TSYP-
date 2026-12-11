"""Stroke sign: one hand off the steering wheel for >= off_s seconds.

Hands are assigned to the driver's left / right by their position relative to
the face (camera not mirrored: the driver's RIGHT hand is on the image LEFT of
the face). MediaPipe's own "handedness" label is not used: it is unreliable for
a camera facing the driver.

A hand is "on the wheel" when any of its palm points lies inside the wheel
region (wheel_roi). A hand that is not detected at all counts as off the wheel
(it may have dropped into the lap, which is exactly the sign we look for).
"""
from __future__ import annotations

import numpy as np

from ..timers import SustainTimer

PALM = [0, 5, 9, 13, 17]  # wrist + finger bases


def in_roi(pt, roi_px) -> bool:
    x1, y1, x2, y2 = roi_px
    return x1 <= pt[0] <= x2 and y1 <= pt[1] <= y2


class ArmMonitor:
    def __init__(self, cfg: dict):
        self.c = cfg["arm"]
        self.timer = SustainTimer(gap_s=0.6)        # exactly one hand off
        self.both_timer = SustainTimer(gap_s=0.6)   # both hands off
        self.left_on = self.right_on = False
        self.n_hands = 0
        self.last_update: float | None = None
        self.off_side: str | None = None

    def update(self, t: float, hands: list[np.ndarray], face_cx: float, roi_px) -> dict:
        self.last_update = t
        self.n_hands = len(hands)
        left_on = right_on = False
        # sort by x so that two hands on the same side of the face are still split correctly
        hands = sorted(hands, key=lambda h: float(h[PALM, 0].mean()))
        for i, h in enumerate(hands):
            cx = float(h[PALM, 0].mean())
            if len(hands) == 2:
                is_right = i == 0           # image-left hand = driver's right hand
            else:
                is_right = cx < face_cx
            on = any(in_roi(h[j], roi_px) for j in PALM)
            if is_right:
                right_on = right_on or on
            else:
                left_on = left_on or on
        self.left_on, self.right_on = left_on, right_on

        one_off = left_on != right_on
        self.off_side = ("right" if left_on else "left") if one_off else None
        self.timer.update(one_off, t)
        self.both_timer.update(not (left_on or right_on), t)
        return self.state(t)

    def update_flags(self, t: float, left_on: bool | None, right_on: bool | None) -> dict:
        """Hand-zone mode: on/off per hand already decided; None = unknown.

        Both unknown -> no update (goes stale). Only ONE hand visible to the camera -> that hand
        alone is judged: off = "one hand off" on its side. "Both hands off" then cannot be told
        and is never raised (it is unknown, not assumed).
        """
        if left_on is None and right_on is None:
            return self.state(t)
        self.last_update = t
        if left_on is None or right_on is None:
            known_side, on = ("right", right_on) if left_on is None else ("left", left_on)
            self.left_on = left_on if left_on is not None else False
            self.right_on = right_on if right_on is not None else False
            self.n_hands = int(bool(on))
            self.off_side = None if on else known_side
            self.timer.update(not on, t)
            self.both_timer.update(False, t)
            return self.state(t)
        self.n_hands = int(left_on) + int(right_on)
        self.left_on, self.right_on = left_on, right_on
        one_off = left_on != right_on
        self.off_side = ("right" if left_on else "left") if one_off else None
        self.timer.update(one_off, t)
        self.both_timer.update(not (left_on or right_on), t)
        return self.state(t)

    def state(self, t: float) -> dict:
        stale = self.last_update is None or t - self.last_update > self.c["hand_stale_s"]
        held = 0.0 if stale else self.timer.elapsed(t)
        both_held = 0.0 if stale else self.both_timer.elapsed(t)
        return {
            "hands_detected": self.n_hands,
            "left_on_wheel": self.left_on,
            "right_on_wheel": self.right_on,
            "both_off": (not stale) and not (self.left_on or self.right_on),
            "off_side": self.off_side,
            "off_s": round(held, 2),
            "both_off_s": round(both_held, 2),
            "valid": not stale,
            "alert": held >= self.c["off_s"],                    # one hand off  -> stroke sign
            "both_off_alert": both_held >= self.c["both_off_s"],  # both hands off -> ALERT on its own
        }
