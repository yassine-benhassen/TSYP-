"""Hypoglycemia replay: inject literature-derived effects into a recorded normal drive
and play it through the SAME pipeline as live data, at 10x speed.

    python -m pi replay --session logs/session_<id>.jsonl.gz --speed 10 [--to-sdm]

The recording must be a real normal drive of the team (``python -m pi run --record``).
The injection works on the raw streams (ECG time-warp, GSR level, accelerometer, gyro,
eye aspect ratio), never on the detector's features, so every stage is exercised.
"""

from __future__ import annotations

import gzip
import json
import math
import time
from pathlib import Path
from typing import Iterable, Iterator

import numpy as np
import yaml

from .events import FaceFrame, SensorFrame, from_dict
from .signals import ACC_LSB_G, GYR_LSB_DPS

PROFILE = Path(__file__).with_name("hypo_profile.yaml")
Event = SensorFrame | FaceFrame


def read_session(path: str | Path) -> list[Event]:
    """Read a session log (gzip JSON lines) into events, in time order."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        events = [from_dict(json.loads(line)) for line in f if line.strip()]
    return sorted(events, key=lambda e: e.t)


def write_session(path: str | Path, events: Iterable[Event]) -> None:
    """Write events as gzip JSON lines."""
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e.to_dict(), separators=(",", ":")) + "\n")


def load_profile(path: str | Path = PROFILE) -> dict:
    """Read the injection profile."""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _ramp(t: np.ndarray, t0: float, onset: float, ramp: float) -> np.ndarray:
    return np.clip((t - t0 - onset) / ramp, 0.0, 1.0)


def _estimate_hr(t: np.ndarray, ecg: np.ndarray) -> float:
    """Rough heart rate of the first minutes, used only to scale the time-warp."""
    from .signals import HeartRate

    hr = HeartRate()
    end = t[0] + 120.0
    for ti, v in zip(t, ecg):
        if ti > end:
            break
        hr.add(float(ti), float(v))
    bpm = hr.bpm
    return bpm if math.isfinite(bpm) else 70.0


def inject(events: list[Event], profile: dict) -> list[Event]:
    """Return a new event list with the hypoglycemia effects added."""
    rng = np.random.default_rng(int(profile["seed"]))
    sens = [e for e in events if isinstance(e, SensorFrame)]
    faces = [e for e in events if isinstance(e, FaceFrame)]
    if not sens:
        raise ValueError("the session has no sensor frames")
    t = np.array([e.t for e in sens])
    t0 = float(t[0])
    onset, ramp = float(profile["onset_s"]), float(profile["ramp_s"])
    r = _ramp(t, t0, onset, ramp)

    # ECG: time-warp so the heart rate rises by heart_rate_bpm at full effect.
    te = np.empty(2 * len(sens))
    te[0::2] = t - 0.004
    te[1::2] = t
    ecg = np.array([v for e in sens for v in e.ecg], dtype=float)
    hr0 = _estimate_hr(te, ecg)
    rate = 1.0 + _ramp(te, t0, onset, ramp) * float(profile["heart_rate_bpm"]) / hr0
    phi = te[0] + np.concatenate([[0.0], np.cumsum(rate[:-1] * np.diff(te))])
    ecg_w = np.interp(phi, te, ecg, right=ecg[-1])
    n_ok = int(np.searchsorted(phi, te[-1]))  # samples still inside the recording

    # GSR tonic level, tremor and steering corrections.
    gsr = np.array([e.gsr for e in sens], dtype=float)
    gsr_level = float(np.median(gsr[: max(1, len(gsr) // 10)]))
    gsr_w = gsr + r * float(profile["gsr_rise"]) * gsr_level
    trem = r * float(profile["tremor_g"]) * ACC_LSB_G * np.sin(2 * math.pi * float(profile["tremor_hz"]) * t)
    f_lo, f_hi = profile["steering_hz"]
    phases = rng.uniform(0, 2 * math.pi, 4)
    freqs = rng.uniform(float(f_lo), float(f_hi), 4)
    amp = float(profile["steering_deg"]) / 2.0
    # angle(t) = amp * sum sin(2 pi f t + p)  ->  rate = derivative, in deg/s
    steer_rate = sum(amp * 2 * math.pi * f * np.cos(2 * math.pi * f * t + p) for f, p in zip(freqs, phases))
    gyr_add = r * steer_rate * GYR_LSB_DPS

    out: list[Event] = []
    for i, e in enumerate(sens):
        if 2 * i + 1 >= n_ok:
            break
        acc = (e.acc[0], e.acc[1], int(round(e.acc[2] + trem[i])))
        gyr = list(e.gyr)
        gyr[2] = int(max(-32768, min(32767, round(gyr[2] + gyr_add[i]))))
        out.append(SensorFrame(
            t=e.t, seq=e.seq, flags=e.flags,
            ecg=(int(round(ecg_w[2 * i])), int(round(ecg_w[2 * i + 1]))),
            gsr=int(max(-32768, min(32767, round(gsr_w[i])))), fsr_l=e.fsr_l, fsr_r=e.fsr_r,
            acc=acc, gyr=(gyr[0], gyr[1], gyr[2]),
        ))
    t_end = out[-1].t if out else t0

    # Eyes: closures whose frequency rises with the ramp until PERCLOS reaches the target.
    lo_s, hi_s = profile["closure_s"]
    target = float(profile["perclos"])
    last_start, last_dur = -math.inf, 0.0
    for f in faces:
        if f.t > t_end:
            break
        level = float(np.clip((f.t - t0 - onset) / ramp, 0.0, 1.0))
        ear = f.ear
        if f.ok and level > 0:
            # one closure of last_dur every last_dur / (target * level) seconds
            if f.t < last_start + last_dur:
                ear = min(ear, 0.1)
            elif f.t >= last_start + last_dur / (target * level):
                last_start, last_dur = f.t, float(rng.uniform(lo_s, hi_s))
                ear = min(ear, 0.1)
        out.append(FaceFrame(t=f.t, ok=f.ok, gap=f.gap, ear=ear, pitch=f.pitch, yaw=f.yaw))
    return sorted(out, key=lambda e: e.t)


def play(events: Iterable[Event], speed: float) -> Iterator[Event]:
    """Yield events paced at ``speed`` times real time (inf = as fast as possible)."""
    start_wall = time.monotonic()
    t0: float | None = None
    for e in events:
        if t0 is None:
            t0 = e.t
        if math.isfinite(speed):
            delay = (e.t - t0) / speed - (time.monotonic() - start_wall)
            if delay > 0:
                time.sleep(delay)
        yield e
