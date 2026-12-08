"""Robust statistics used by the detectors: robust z (Eq. 1), baselines, onset tests."""

from __future__ import annotations

import math
from collections import deque

import numpy as np


class Baseline:
    """Personal baseline learned during the first ``learn_s`` seconds, then frozen.

    Freezing keeps an impairment that develops later from becoming the new normal.
    z(x) = (x - median(B)) / max(1.4826 * MAD(B), sigma_min).
    """

    def __init__(self, learn_s: float, sigma_min: float) -> None:
        self.learn_s = learn_s
        self.sigma_min = sigma_min
        self._t0: float | None = None
        self._values: list[float] = []
        self.median: float | None = None
        self.scale: float | None = None

    @property
    def ready(self) -> bool:
        """True once the baseline is frozen."""
        return self.median is not None

    def add(self, t: float, x: float) -> None:
        """Offer one value at data time t (ignored once frozen)."""
        if self.ready or not math.isfinite(x):
            return
        if self._t0 is None:
            self._t0 = t
        self._values.append(x)
        if t - self._t0 >= self.learn_s and len(self._values) >= 5:
            v = np.asarray(self._values)
            self.median = float(np.median(v))
            mad = float(np.median(np.abs(v - self.median)))
            self.scale = max(1.4826 * mad, self.sigma_min)
            self._values = []

    def z(self, x: float) -> float:
        """Robust z of x; 0 before the baseline is ready."""
        if not self.ready or not math.isfinite(x):
            return 0.0
        return (x - self.median) / self.scale  # type: ignore[operator]


class Held:
    """True once a condition has been true continuously for ``hold_s`` (data time)."""

    def __init__(self, hold_s: float) -> None:
        self.hold_s = hold_s
        self.since: float | None = None

    def update(self, t: float, cond: bool) -> bool:
        """Feed the condition at time t; returns whether it is held."""
        if not cond:
            self.since = None
            return False
        if self.since is None:
            self.since = t
        return t - self.since >= self.hold_s


class Window:
    """Time-bounded window of (t, value) pairs."""

    def __init__(self, span_s: float) -> None:
        self.span_s = span_s
        self.items: deque[tuple[float, float]] = deque()

    def add(self, t: float, x: float) -> None:
        """Append and drop items older than the span."""
        self.items.append((t, x))
        while self.items and t - self.items[0][0] > self.span_s:
            self.items.popleft()

    def values(self) -> np.ndarray:
        """Values in time order."""
        return np.fromiter((v for _, v in self.items), dtype=float, count=len(self.items))

    def covered(self) -> float:
        """Seconds covered by the window content."""
        return self.items[-1][0] - self.items[0][0] if len(self.items) > 1 else 0.0


def cusum_step(x: np.ndarray, k: float = 0.5, h: float = 5.0) -> int | None:
    """Two-sided CUSUM on a standardised series; index of the first alarm or None."""
    if len(x) < 4:
        return None
    sd = float(np.std(x[: max(4, len(x) // 3)])) or 1.0
    mu = float(np.mean(x[: max(4, len(x) // 3)]))
    hi = lo = 0.0
    for i, v in enumerate((x - mu) / sd):
        hi = max(0.0, hi + v - k)
        lo = max(0.0, lo - v - k)
        if hi > h or lo > h:
            return i
    return None


def mann_kendall(x: np.ndarray) -> tuple[float, float]:
    """Mann-Kendall trend test with lag-1 autocorrelation correction.

    Returns (Z, two-sided p). The variance is inflated by the effective-sample-size
    factor (1 + r1) / (1 - r1) so autocorrelated drifts are not over-called.
    """
    n = len(x)
    if n < 8:
        return 0.0, 1.0
    s = 0.0
    for i in range(n - 1):
        s += float(np.sum(np.sign(x[i + 1 :] - x[i])))
    var = n * (n - 1) * (2 * n + 5) / 18.0
    xc = x - np.mean(x)
    den = float(np.dot(xc, xc))
    r1 = float(np.dot(xc[:-1], xc[1:]) / den) if den > 0 else 0.0
    r1 = min(max(r1, -0.9), 0.9)
    var *= (1 + r1) / (1 - r1)
    z = (s - np.sign(s)) / math.sqrt(var) if s != 0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2))
    return float(z), float(p)
