"""Analyse a guided hardware trial log (tools/guided_trials.py) -> results/sdm_hardware.json.

    python -m tools.sdm_trials logs/trials_20261211_195740.log.gz

Input: one line per sample "<unix time> ecg:..,lo:..,gsr:..,fsrL:..,fsrR:..,ax:..,...,mic:.."
from the sdm_monitor sketch (250 Hz), plus "# MARK Txx <test> <step>" lines.

Per test (the detectors are the ones used on the demo dashboard):
- squeeze: grip = max(fsrL, fsrR); baseline = median of the 3 s before the cue; a squeeze is
  a rise above baseline + max(35 % of (peak - baseline), 1500 counts), released below half
  of that; detected when >= 2 squeezes occur within 5 s of the cue; latency to the first.
- leadoff: AD8232 LO flag; detected if it rises between "pull" and "put back"; latency from
  the cue; recovery = time until it first reads 0 after "put back".
- weak: median right/left grip before vs during "relax your right hand".
- normal: squeeze-detector triggers and LO flags during 60 s of normal holding (false alarms).
- tremor: needs the MPU-6050; reported as not evaluable when the IMU reads all zeros.
The sensor health (which channels carried data) is reported first, so a dead sensor is
visible instead of hidden.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np

from tools.ci_binomial import clopper_pearson

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["ecg", "lo", "gsr", "fsrL", "fsrR", "ax", "ay", "az", "gx", "gy", "gz", "mic"]


def read(path: Path) -> tuple[np.ndarray, dict[str, dict[str, Any]]]:
    op = gzip.open if path.suffix == ".gz" else open
    rows, trials = [], {}
    with op(path, "rt", encoding="utf-8", errors="replace") as f:
        for ln in f:
            t, _, rest = ln.partition(" ")
            if rest.startswith("# MARK"):
                m = re.match(r"# MARK (T\d+) (\w+) (.*)", rest.strip())
                if m:
                    trials.setdefault(m.group(1), {"kind": m.group(2)})[m.group(3)] = float(t)
                continue
            d = dict(kv.split(":", 1) for kv in rest.strip().split(",") if ":" in kv)
            try:
                rows.append([float(t)] + [float(d[k]) for k in KEYS])
            except (KeyError, ValueError):
                continue
    return np.asarray(rows), trials


def ci(k: int, n: int) -> dict[str, Any]:
    lo, hi = clopper_pearson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 3), "ci95": [round(lo, 3), round(hi, 3)]}


def squeezes(x: np.ndarray, base: float) -> list[int]:
    """Indices where a squeeze starts (rising edge with hysteresis)."""
    thr = base + max(0.35 * (x.max() - base), 1500.0)
    rel = base + 0.5 * (thr - base)
    out, pressed = [], False
    for i, v in enumerate(x):
        if not pressed and v > thr:
            pressed = True
            out.append(i)
        elif pressed and v < rel:
            pressed = False
    return out


def analyse(path: Path) -> dict[str, Any]:
    a, trials = read(path)
    t = a[:, 0]
    col = {k: a[:, i + 1] for i, k in enumerate(KEYS)}
    grip = np.maximum(col["fsrL"], col["fsrR"])

    def win(t0: float, t1: float) -> np.ndarray:
        return (t >= t0) & (t < t1)

    health = {k: {"min": float(v.min()), "max": float(v.max()), "carries_data": bool(v.max() - v.min() > 50)}
              for k, v in col.items() if k != "lo"}
    imu_ok = any(health[k]["carries_data"] for k in ("ax", "ay", "az", "gx", "gy", "gz"))
    res: dict[str, Any] = {
        "what": "real hardware bench trials, sensor board (sdm_monitor sketch), one subject",
        "log": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else path.name,
        "samples": int(len(a)), "duration_s": round(float(t[-1] - t[0]), 1),
        "sample_rate_hz": round(len(a) / float(t[-1] - t[0]), 1),
        "sensor_health": health,
        "fsr_right_peak_vs_left": round(health["fsrR"]["max"] / max(1.0, health["fsrL"]["max"]), 3),
    }

    sq = [v for v in trials.values() if v["kind"] == "squeeze" and "SQUEEZE TWICE NOW" in v]
    hits, lat, per = 0, [], []
    for v in sq:
        cue = v["SQUEEZE TWICE NOW"]
        base = float(np.median(grip[win(v["start"], cue)]))
        w = win(cue, cue + 5.0)
        e = squeezes(grip[w], base)
        ok = len(e) >= 2
        hits += ok
        if e:
            lat.append(float(t[w][e[0]] - cue))
        per.append({"baseline": round(base), "squeezes": len(e), "detected": ok})
    res["squeeze"] = {"detected_2_squeezes": ci(hits, len(sq)),
                      "latency_cue_to_first_s": {"median": round(median(lat), 2), "min": round(min(lat), 2),
                                                 "max": round(max(lat), 2)} if lat else None,
                      "trials": per}

    lo = [v for v in trials.values() if v["kind"] == "leadoff" and "PULL ONE ELECTRODE OFF NOW" in v]
    det, dl, rec = 0, [], []
    for v in lo:
        pull, back = v["PULL ONE ELECTRODE OFF NOW"], v["PUT IT BACK NOW"]
        w = win(pull, back)
        flag = col["lo"][w] > 0
        if flag.any():
            det += 1
            dl.append(float(t[w][np.argmax(flag)] - pull))
        p = win(back, v["end"])
        ok = col["lo"][p] == 0
        if ok.any():
            rec.append(float(t[p][np.argmax(ok)] - back))
    res["leadoff"] = {"detected": ci(det, len(lo)),
                      "latency_cue_to_flag_s": {"median": round(median(dl), 2), "min": round(min(dl), 2),
                                                "max": round(max(dl), 2)} if dl else None,
                      "recovery_after_reattach_s": {"median": round(median(rec), 2)} if rec else None,
                      "note": "latency includes the subject's reaction to the cue"}

    wk = [v for v in trials.values() if v["kind"] == "weak" and "RELAX YOUR RIGHT HAND completely" in v]
    rows = []
    for v in wk:
        cue = v["RELAX YOUR RIGHT HAND completely"]
        b, d = win(v["start"], cue), win(cue + 1.0, v.get("hold normally again", cue + 5.0))
        rows.append({"right_before": round(float(np.median(col["fsrR"][b]))),
                     "right_during": round(float(np.median(col["fsrR"][d]))),
                     "left_before": round(float(np.median(col["fsrL"][b]))),
                     "left_during": round(float(np.median(col["fsrL"][d])))})
    right_ok = health["fsrR"]["max"] > 0.2 * health["fsrL"]["max"]
    res["weak_right_hand"] = {"evaluable": right_ok, "trials": rows,
                              "note": None if right_ok else "right FSR peaks far below the left one (bad contact or "
                                                            "divider): a right-hand drop cannot be measured"}

    nm = [v for v in trials.values() if v["kind"] == "normal" and "end" in v]
    secs, false_sq, false_lo = 0.0, 0, 0
    for v in nm:
        w = win(v["start"], v["end"])
        secs += v["end"] - v["start"]
        g = grip[w]
        false_sq += len(squeezes(g, float(np.median(g[: 750]))))
        lf = col["lo"][w] > 0
        false_lo += int(np.sum(lf[1:] & ~lf[:-1]) + lf[0])
    res["normal_holding"] = {"seconds": round(secs), "squeeze_detector_triggers": false_sq,
                             "leadoff_flags": false_lo}
    tr = [v for v in trials.values() if v["kind"] == "tremor"]
    res["tremor"] = {"trials": len(tr), "evaluable": imu_ok,
                     "note": None if imu_ok else "MPU-6050 read all zeros during the session (not detected)"}
    return res


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted((ROOT / "logs").glob("trials_*.log*"))[-1]
    res = analyse(path.resolve())
    out = ROOT / "results" / "sdm_hardware.json"
    out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "sensor_health"}, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
