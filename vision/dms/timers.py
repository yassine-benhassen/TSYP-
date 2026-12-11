"""Small time-based helpers. All of them work on timestamps (seconds), never on
frame counts, so behaviour is identical at 8 fps on the Pi and 30 fps on a laptop."""
from __future__ import annotations

from collections import deque

import numpy as np


class SustainTimer:
    """How long has a condition been continuously true?

    `gap_s` tolerates short dropouts (e.g. one noisy frame) without resetting.
    """

    def __init__(self, gap_s: float = 0.3):
        self.gap_s = gap_s
        self.start: float | None = None
        self.last_true: float | None = None
        self.active = False

    def update(self, cond: bool, t: float) -> float:
        self.active = cond
        if cond:
            if self.start is None:
                self.start = t
            self.last_true = t
        elif self.start is not None and t - self.last_true > self.gap_s:
            self.start = None
        return self.elapsed(t)

    def elapsed(self, t: float) -> float:
        """Time the condition has held. During a tolerated gap it does NOT keep growing:
        it stays at the last moment the condition was true."""
        if self.start is None:
            return 0.0
        end = t if self.active else self.last_true
        return max(0.0, end - self.start)

    def reset(self):
        self.start = self.last_true = None
        self.active = False


class EventWindow:
    """Events in a sliding time window (e.g. blinks per minute)."""

    def __init__(self, window_s: float):
        self.window_s = window_s
        self.events: deque = deque()  # (t, value)

    def add(self, t: float, value: float = 1.0):
        self.events.append((t, value))

    def _trim(self, t):
        while self.events and t - self.events[0][0] > self.window_s:
            self.events.popleft()

    def count(self, t: float) -> int:
        self._trim(t)
        return len(self.events)

    def per_min(self, t: float, elapsed_s: float) -> float:
        """Rate per minute; uses the real observed span while the window is still filling."""
        n = self.count(t)
        span = max(min(self.window_s, elapsed_s), min(30.0, self.window_s))  # no huge rates at start-up
        return n * 60.0 / span

    def mean(self, t: float) -> float | None:
        self._trim(t)
        return float(np.mean([v for _, v in self.events])) if self.events else None


class TimeFraction:
    """Time-weighted fraction of a sliding window during which a flag was true (PERCLOS)."""

    def __init__(self, window_s: float, max_dt: float = 0.25):
        self.window_s = window_s
        self.max_dt = max_dt
        self.samples: deque = deque()  # (t, dt, flag)
        self.total = 0.0
        self.true = 0.0
        self.last_t: float | None = None

    def add(self, t: float, flag: bool):
        if self.last_t is not None:
            dt = min(t - self.last_t, self.max_dt)  # gaps (face lost) are not counted
            if dt > 0:
                self.samples.append((t, dt, flag))
                self.total += dt
                self.true += dt if flag else 0.0
        self.last_t = t
        while self.samples and t - self.samples[0][0] > self.window_s:
            _, dt0, f0 = self.samples.popleft()
            self.total -= dt0
            self.true -= dt0 if f0 else 0.0

    def gap(self):
        """Call when no measurement is available (face lost)."""
        self.last_t = None

    @property
    def fraction(self) -> float:
        return self.true / self.total if self.total > 1e-6 else 0.0

    @property
    def coverage(self) -> float:
        return self.total / self.window_s


class RollingMedian:
    def __init__(self, window_s: float):
        self.window_s = window_s
        self.buf: deque = deque()

    def add(self, t: float, v: float) -> float:
        self.buf.append((t, v))
        while self.buf and t - self.buf[0][0] > self.window_s:
            self.buf.popleft()
        return self.value

    @property
    def value(self) -> float:
        return float(np.median([v for _, v in self.buf])) if self.buf else 0.0

    def clear(self):
        self.buf.clear()


class LatchedAlert:
    """Turns on immediately, stays on for at least `hold_s` after the cause disappears."""

    def __init__(self, hold_s: float):
        self.hold_s = hold_s
        self.until = -1.0

    def update(self, cond: bool, t: float) -> bool:
        if cond:
            self.until = t + self.hold_s
        return t <= self.until
