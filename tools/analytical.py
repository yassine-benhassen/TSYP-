"""Analytical values (formulas, not measurements) -> results/analytical.json.

- forgery bound: a forged frame passes the 32-bit MAC with probability 2^-32 and the
  8th MAC failure of an ignition cycle latches SECURITY-DEGRADED, so P <= 8 * 2^-32;
- worst-case classic-CAN data frame with bit stuffing (8n + 44 + floor((34 + 8n - 1) / 4)
  bits, plus 3 bits of interframe space) and the bus load of the safety frames;
- stopping time and distance of a constant-deceleration stop of a full-size car.
"""

from __future__ import annotations

import json
from pathlib import Path

from cgproto import frames

OUT = Path(__file__).resolve().parents[1] / "results" / "analytical.json"


def worst_case_frame_bits(n_bytes: int = 8) -> int:
    """Classic CAN, 11-bit ID, worst-case stuffing, including the 3-bit interframe space."""
    return 8 * n_bytes + 44 + (34 + 8 * n_bytes - 1) // 4 + 3


def compute(speed_kmh: float = 100.0, decel: float = 2.0, bitrate: int = 500_000) -> dict:
    """All analytical values with their formulas."""
    bits = worst_case_frame_bits()
    rates = frames.FRAME_RATES_HZ
    safety_fps = sum(rates.values())
    v = speed_kmh / 3.6
    return {
        "note": "Analytical values computed from formulas; they are not measurements.",
        "forgery": {
            "mac_bits": 32,
            "mac_fail_limit": frames.MAC_FAIL_LIMIT,
            "p_per_frame": 2.0 ** -32,
            "p_per_cycle_bound": frames.MAC_FAIL_LIMIT * 2.0 ** -32,
        },
        "bus_load": {
            "worst_case_frame_bits": bits,
            "bitrate_bps": bitrate,
            "safety_frames_per_s": safety_fps,
            "safety_rates_hz": {frames.NAMES[k]: r for k, r in rates.items()},
            "safety_load_percent": 100.0 * safety_fps * bits / bitrate,
        },
        "stop": {
            "speed_kmh": speed_kmh,
            "decel_ms2": decel,
            "time_s": v / decel,
            "distance_m": v * v / (2 * decel),
            "formula": "t = v / a, d = v^2 / (2 a), constant deceleration, jerk limit ignored",
        },
        "freshness": {"window": frames.FRESH_WINDOW, "lost_frames_tolerated": frames.FRESH_WINDOW - 1,
                      "lease_ms": frames.LEASE_MS},
    }


def main() -> None:
    """Write results/analytical.json."""
    res = compute()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    f, b, s = res["forgery"], res["bus_load"], res["stop"]
    print(f"forgery bound per ignition cycle: {f['p_per_cycle_bound']:.2e}")
    print(f"safety bus load: {b['safety_load_percent']:.2f} % ({b['safety_frames_per_s']} frames/s, "
          f"{b['worst_case_frame_bits']} bits/frame)")
    print(f"stop from {s['speed_kmh']:g} km/h at {s['decel_ms2']:g} m/s2: {s['time_s']:.1f} s, "
          f"{s['distance_m']:.0f} m")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
