"""Signal processing of the steering-wheel sensors (data from the SDM at 125 Hz)."""

from __future__ import annotations

import math
from collections import deque

import numpy as np
from scipy.signal import butter, sosfilt, sosfilt_zi, welch

ECG_FS = 250.0
IMU_FS = 125.0
ACC_LSB_G = 16384.0   # +-2 g
GYR_LSB_DPS = 131.0   # +-250 deg/s
AXES = {"x": 0, "y": 1, "z": 2}


class HeartRate:
    """R-peak detector (band-pass, derivative, squaring, integration, adaptive threshold)."""

    def __init__(self) -> None:
        self._sos = butter(2, [5.0, 15.0], btype="bandpass", fs=ECG_FS, output="sos")
        self._zi = sosfilt_zi(self._sos) * 0.0
        self._prev = 0.0
        self._integ: deque[float] = deque(maxlen=int(0.15 * ECG_FS))
        self._thr = 0.0
        self._peak = 0.0
        self._n = 0
        self._last_beat: float | None = None
        self._rr: deque[float] = deque(maxlen=8)
        self.valid_since: float | None = None

    def reset(self) -> None:
        """Forget beats (electrodes off)."""
        self._rr.clear()
        self._last_beat = None
        self.valid_since = None

    def add(self, t: float, sample: float) -> None:
        """Feed one 250 Hz sample at data time t."""
        y, self._zi = sosfilt(self._sos, [sample], zi=self._zi)
        d = float(y[0]) - self._prev
        self._prev = float(y[0])
        self._integ.append(d * d)
        e = sum(self._integ) / len(self._integ)
        self._n += 1
        self._peak = max(self._peak * 0.999, e)
        self._thr = 0.4 * self._peak
        if self._n < ECG_FS * 2:
            return  # let the filter and threshold settle
        if e > self._thr and (self._last_beat is None or t - self._last_beat > 0.25):
            if self._last_beat is not None:
                rr = t - self._last_beat
                if 0.3 <= rr <= 2.0:
                    self._rr.append(rr)
                    if self.valid_since is None:
                        self.valid_since = t
            self._last_beat = t
        if self._last_beat is not None and t - self._last_beat > 3.0:
            self.reset()

    @property
    def bpm(self) -> float:
        """Median heart rate over the last beats; NaN if unknown."""
        if len(self._rr) < 3:
            return float("nan")
        return 60.0 / float(np.median(self._rr))


class SteeringAngle:
    """Wheel angle from the rim IMU: gyro integration about the column, corrected by gravity."""

    def __init__(self, column_axis: str, plane_axes: list[str], alpha: float) -> None:
        self.col = AXES[column_axis]
        self.ax = (AXES[plane_axes[0]], AXES[plane_axes[1]])
        self.alpha = alpha
        self.angle = 0.0
        self._zero: float | None = None
        self._init: list[float] = []

    def _gravity_angle(self, acc: np.ndarray) -> float:
        return math.degrees(math.atan2(float(acc[self.ax[0]]), float(acc[self.ax[1]])))

    def add(self, acc: np.ndarray, gyr: np.ndarray) -> float:
        """Feed one 125 Hz IMU sample (raw counts); returns the angle in degrees."""
        g_angle = self._gravity_angle(acc)
        if self._zero is None:
            self._init.append(g_angle)
            if len(self._init) >= IMU_FS:  # 1 s at rest defines straight ahead
                self._zero = float(np.median(self._init))
            return 0.0
        rate = float(gyr[self.col]) / GYR_LSB_DPS
        ref = g_angle - self._zero
        ref = (ref + 180.0) % 360.0 - 180.0
        self.angle = self.alpha * (self.angle + rate / IMU_FS) + (1 - self.alpha) * ref
        return self.angle


def reversal_count(angles: np.ndarray, gap_deg: float) -> int:
    """Steering reversals: direction changes of at least gap_deg (hysteresis on extrema)."""
    if len(angles) < 2:
        return 0
    count = 0
    direction = 0
    extreme = float(angles[0])
    for a in map(float, angles[1:]):
        if direction == 0:
            if abs(a - extreme) >= gap_deg:
                direction = 1 if a > extreme else -1
                extreme = a
        elif direction == 1:
            if a > extreme:
                extreme = a
            elif extreme - a >= gap_deg:
                count += 1
                direction, extreme = -1, a
        else:
            if a < extreme:
                extreme = a
            elif a - extreme >= gap_deg:
                count += 1
                direction, extreme = 1, a
    return count


class Tremor:
    """log(P 4-14 Hz / P 15-50 Hz) of the wheel acceleration over 2 s windows.

    Band powers are summed over the three axes after removing each axis' mean, so a
    tremor across gravity counts as much as one along it.
    """

    def __init__(self) -> None:
        self._buf: deque[np.ndarray] = deque(maxlen=int(2 * IMU_FS))

    def add(self, acc: np.ndarray) -> float | None:
        """Feed one sample; returns the ratio every full window, else None."""
        self._buf.append(np.asarray(acc, dtype=float) / ACC_LSB_G)
        if len(self._buf) < self._buf.maxlen:  # type: ignore[operator]
            return None
        x = np.vstack(self._buf)
        self._buf.clear()
        f, p = welch(x - x.mean(axis=0), fs=IMU_FS, nperseg=len(x), axis=0)
        p = p.sum(axis=1)
        lo = p[(f >= 4) & (f <= 14)].sum()
        hi = p[(f >= 15) & (f <= 50)].sum()
        if lo <= 0 or hi <= 0:
            return None
        return float(math.log(lo / hi))


class Smoother:
    """Exponential smoothing with a time constant in seconds."""

    def __init__(self, tau_s: float) -> None:
        self.tau = tau_s
        self.value: float | None = None
        self._t: float | None = None

    def add(self, t: float, x: float) -> float:
        """Feed x at time t; returns the smoothed value."""
        if self.value is None or self._t is None:
            self.value, self._t = x, t
            return x
        a = 1.0 - math.exp(-max(t - self._t, 0.0) / self.tau)
        self.value += a * (x - self.value)
        self._t = t
        return self.value
