"""Seeded synthetic NORMAL drive, used only as a test fixture (never as a result).

It stands in for a team recording so that the replay pipeline and the detectors can be
tested in CI. Real results come only from real recordings (see docs/EVIDENCE_INDEX.md).
"""

from __future__ import annotations

import math

import numpy as np

from pi.events import FaceFrame, SensorFrame


def normal_drive(seconds: float, seed: int = 1, stroke_at: float | None = None,
                 stroke_side: str = "left") -> list[SensorFrame | FaceFrame]:
    """Generate sensor frames (125 Hz) and face frames (15 Hz).

    stroke_at: if set, from that time the mouth corner on stroke_side droops by 0.12 IOD
    and the grip on that side drops to 5 % (an acted stroke, as in the live demo).
    """
    rng = np.random.default_rng(seed)
    n = int(seconds * 125)
    t = np.arange(n) / 125.0
    # heart beats around 70 bpm with mild variability
    beats = []
    tb = 0.3
    while tb < seconds + 1:
        beats.append(tb)
        tb += 60.0 / 70.0 + rng.normal(0, 0.02)
    beats_a = np.asarray(beats)
    te = np.repeat(t, 2)
    te[0::2] -= 0.004
    idx = np.searchsorted(beats_a, te)
    near = np.minimum(np.abs(te - beats_a[np.clip(idx - 1, 0, len(beats_a) - 1)]),
                      np.abs(te - beats_a[np.clip(idx, 0, len(beats_a) - 1)]))
    ecg = 2048 + 700 * np.exp(-0.5 * (near / 0.012) ** 2) + rng.normal(0, 6, len(te))
    # steering: small corrections
    freqs = rng.uniform(0.05, 0.3, 4)
    ph = rng.uniform(0, 2 * math.pi, 4)
    ang = sum(0.8 * np.sin(2 * math.pi * f * t + p) for f, p in zip(freqs, ph)) + rng.normal(0, 0.05, n)
    rate = np.gradient(ang, 1 / 125.0)
    grip_l = 8000 + rng.normal(0, 60, n)
    grip_r = 8000 + rng.normal(0, 60, n)
    if stroke_at is not None:
        drop = t >= stroke_at
        if stroke_side == "left":
            grip_l[drop] = 400 + rng.normal(0, 30, int(drop.sum()))
        else:
            grip_r[drop] = 400 + rng.normal(0, 30, int(drop.sum()))
    gsr = 12000 + rng.normal(0, 15, n)
    events: list[SensorFrame | FaceFrame] = []
    for i in range(n):
        th = math.radians(ang[i])
        acc = (int(16384 * math.sin(th) + rng.normal(0, 40)), int(16384 * math.cos(th) + rng.normal(0, 40)),
               int(rng.normal(0, 40)))
        gyr = (int(rng.normal(0, 20)), int(rng.normal(0, 20)), int(rate[i] * 131 + rng.normal(0, 15)))
        events.append(SensorFrame(t=float(t[i]), seq=i & 0xFFFF, flags=0b1100,
                                  ecg=(int(ecg[2 * i]), int(ecg[2 * i + 1])), gsr=int(gsr[i]),
                                  fsr_l=int(grip_l[i]), fsr_r=int(grip_r[i]), acc=acc, gyr=gyr))
    next_blink = 2.0
    for k in range(int(seconds * 15)):
        tf = k / 15.0
        ear = 0.30 + rng.normal(0, 0.01)
        if next_blink <= tf < next_blink + 0.13:
            ear = 0.08
        elif tf >= next_blink + 0.13:
            next_blink = tf + rng.uniform(3.0, 5.0)
        gap = rng.normal(0, 0.004)
        if stroke_at is not None and tf >= stroke_at:
            gap += 0.12 if stroke_side == "left" else -0.12
        events.append(FaceFrame(t=tf, ok=True, gap=float(gap), ear=float(ear),
                                pitch=float(rng.normal(0, 1)), yaw=float(rng.normal(0, 1.5))))
    return sorted(events, key=lambda e: e.t)
