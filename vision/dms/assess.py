"""Confidence, data quality and detection-latency tracking.

Confidence (0..1) answers "how sure is the CV module that this group's event is
present right now". It is a transparent rule, not a trained model:

  1. Each sign gives an evidence value e in [0, 1]: 0 below half of its own
     threshold, rising linearly to 1 at the threshold (`evidence`).
  2. Signs are combined as independent votes: conf = 1 - prod(1 - w_i * e_i)
     (`combine`). The weight w_i says how much one fully-met sign is worth on
     its own; the critical signs that alert by themselves get 0.9.
  3. The result is multiplied by the data quality q (face tracked, frame rate).
  4. For stroke, the sides must be consistent with one brain hemisphere: face
     droop and the dropped arm on the SAME side, and the gaze turned to the
     OPPOSITE side (the eyes deviate toward the lesion, away from the weak
     side). Inconsistent sides lower the confidence and set `uncertain`.

All weights and limits are design values (config.yaml -> confidence).
"""
from __future__ import annotations

from collections import deque

OPPOSITE = {"left": "right", "right": "left"}


def evidence(x: float, thr: float) -> float:
    """0 below thr/2, 1 at or above thr, linear in between."""
    if thr <= 0:
        return 0.0
    return max(0.0, min(1.0, (x / thr - 0.5) / 0.5))


def combine(items) -> float:
    """items: iterable of (weight, evidence). Noisy-OR of the weighted votes."""
    p = 1.0
    for w, e in items:
        p *= 1.0 - max(0.0, min(1.0, w * e))
    return 1.0 - p


def stroke_sides_consistent(droop_side, arm_side, gaze_side) -> bool:
    """True if the active one-sided signs point to the same hemisphere."""
    weak = {s for s in (droop_side, arm_side) if s}
    if gaze_side:
        weak.add(OPPOSITE[gaze_side])
    return len(weak) <= 1


class QualityTracker:
    """Fraction of recent frames with a face, and the frame rate in data time."""

    def __init__(self, window_s: float = 3.0):
        self.window_s = window_s
        self.hist: deque = deque()  # (t, face_found)

    def add(self, t: float, face: bool):
        self.hist.append((t, face))
        while self.hist and t - self.hist[0][0] > self.window_s:
            self.hist.popleft()

    def face_ratio(self) -> float:
        return sum(f for _, f in self.hist) / len(self.hist) if self.hist else 0.0

    def span(self) -> float:
        return self.hist[-1][0] - self.hist[0][0] if len(self.hist) >= 2 else 0.0

    def fps(self) -> float | None:
        """Frame rate over the window, None until at least 1 s of data exists."""
        span = self.span()
        return (len(self.hist) - 1) / span if span >= 1.0 else None


class EpisodeTracker:
    """Detection latency: from the onset of the first sign to the alert.

    `onsets` gives, for each active sign, when its underlying condition began
    (e.g. when the eyes closed, not when the 1.5 s rule fired). Signs without a
    raw onset (rates such as PERCLOS) use the time the sign itself became active.
    """

    def __init__(self):
        self.active_since: dict[str, float] = {}
        self.alerting = False
        self.last: dict | None = None

    def update(self, t: float, alert: bool, signs: list[str], onsets: dict[str, float | None]) -> bool:
        """Returns True on the frame where a new alert starts."""
        for s in list(self.active_since):
            if s not in signs:
                del self.active_since[s]
        for s in signs:
            self.active_since.setdefault(s, t)

        new = alert and not self.alerting
        self.alerting = alert
        if new:
            starts = [onsets.get(s) if onsets.get(s) is not None else self.active_since[s] for s in signs]
            onset = min(starts) if starts else t
            self.last = {"t": round(t, 3), "onset_t": round(onset, 3),
                         "latency_s": round(t - onset, 2), "signs": list(signs)}
        return new
