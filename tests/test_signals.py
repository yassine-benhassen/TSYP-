"""Signal processing and statistics on synthetic signals with known answers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from pi.signals import ECG_FS, HeartRate, Tremor, reversal_count
from pi.stats import Baseline, Held, cusum_step, mann_kendall


def ecg_wave(bpm: float, seconds: float) -> tuple[np.ndarray, np.ndarray]:
    t = np.arange(int(seconds * ECG_FS)) / ECG_FS
    beats = np.arange(0.3, seconds, 60.0 / bpm)
    d = np.min(np.abs(t[:, None] - beats[None, :]), axis=1)
    return t, 2048 + 700 * np.exp(-0.5 * (d / 0.012) ** 2)


def test_heart_rate() -> None:
    for bpm in (60.0, 75.0, 110.0):
        hr = HeartRate()
        for ti, v in zip(*ecg_wave(bpm, 20)):
            hr.add(float(ti), float(v))
        assert abs(hr.bpm - bpm) < 2.0


def test_robust_baseline_frozen() -> None:
    b = Baseline(learn_s=10, sigma_min=1.0)
    rng = np.random.default_rng(0)
    for t in range(20):
        b.add(float(t), 70 + rng.normal(0, 2))
    med = b.median
    b.add(30.0, 500.0)  # after freezing: ignored
    assert b.median == med
    assert b.z(med + 3 * b.scale) == pytest.approx(3.0)


def test_held() -> None:
    h = Held(2.0)
    assert not h.update(0.0, True) and not h.update(1.9, True) and h.update(2.0, True)
    assert not h.update(2.1, False) and not h.update(3.0, True)


def test_reversals() -> None:
    assert reversal_count(np.array([0, 3, 0, 3, 0, 1, 0.0]), 2.0) == 3
    assert reversal_count(np.array([0, 1, 0, 1, 0.0]), 2.0) == 0


def test_tremor_ratio_rises_with_8hz() -> None:
    t = np.arange(250) / 125.0
    rng = np.random.default_rng(1)
    def ratio(amp: float) -> float:
        tr = Tremor()
        out = None
        for ti in t:
            acc = np.array([0, 16384, 0]) + rng.normal(0, 40, 3)
            acc[2] += amp * 16384 * math.sin(2 * math.pi * 8 * ti)
            out = tr.add(acc) or out
        return out
    assert ratio(0.03) > ratio(0.0) + 2.0


def test_onset_tests() -> None:
    rng = np.random.default_rng(2)
    ramp = np.linspace(0, 3, 60) + rng.normal(0, 0.5, 60)
    z, p = mann_kendall(ramp)
    assert z > 0 and p < 0.01
    z, p = mann_kendall(rng.normal(0, 1, 60))
    assert p > 0.01
    step = np.concatenate([rng.normal(0, 1, 40), rng.normal(4, 1, 20)])
    assert 38 <= cusum_step(step) <= 45
