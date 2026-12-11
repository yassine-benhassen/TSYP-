"""Analyse the steering-wheel IMU log -> results/imu_bench.json.

    python -m tools.imu_trials logs/steering_wheel_imu_20261211.csv

Input columns: timestamp_s, accel_[xyz]_m_s2, gyro_[xyz]_deg_s, roll/pitch/yaw_deg,
steering_angle_deg, scenario (label written during the recording, 50 Hz).
Per scenario: duration, steering-rate RMS and peak (gyro z), steering-angle range,
steering reversals per second (sign changes of the rate above 5 deg/s), and the share of
gyro-z power in the 8-12 Hz tremor band.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def band_share(x: np.ndarray, fs: float, lo: float = 8.0, hi: float = 12.0) -> float:
    x = x - x.mean()
    p = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / fs)
    tot = p[(f > 0.2)].sum()
    return float(p[(f >= lo) & (f <= hi)].sum() / tot) if tot > 0 else 0.0


def reversals(rate: np.ndarray, dead: float = 5.0) -> int:
    s = np.sign(np.where(np.abs(rate) > dead, rate, 0))
    s = s[s != 0]
    return int(np.sum(s[1:] != s[:-1]))


def analyse(path: Path) -> dict:
    d = pd.read_csv(path)
    fs = 1.0 / float(np.median(np.diff(d.timestamp_s)))
    out = {"what": "steering-wheel IMU recording supplied by the team (bench, labelled manoeuvres)",
           "log": path.name, "samples": int(len(d)), "sample_rate_hz": round(fs, 1),
           "duration_s": round(float(d.timestamp_s.iloc[-1] - d.timestamp_s.iloc[0]), 2), "scenarios": {}}
    for name, g in d.groupby("scenario", sort=False):
        dur = len(g) / fs
        gz = g.gyro_z_deg_s.to_numpy()
        out["scenarios"][name] = {
            "seconds": round(dur, 2),
            "steer_rate_rms_deg_s": round(float(np.sqrt(np.mean(gz ** 2))), 2),
            "steer_rate_peak_deg_s": round(float(np.max(np.abs(gz))), 1),
            "steering_angle_range_deg": [round(float(g.steering_angle_deg.min()), 1),
                                         round(float(g.steering_angle_deg.max()), 1)],
            "reversals_per_s": round(reversals(gz) / dur, 2),
            "tremor_band_8_12hz_share": round(band_share(gz, fs), 3) if len(g) > 2 * fs else None,
        }
    return out


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "logs" / "steering_wheel_imu_20261211.csv"
    res = analyse(path)
    out = ROOT / "results" / "imu_bench.json"
    out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
