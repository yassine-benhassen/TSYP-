"""Software-in-the-loop benchmarks -> results/sil_security.json, results/sil_detection.json.

Everything here runs the real project code, not a model of it:
- security: the native protocol library (protocol/src, the same C that runs on both ESP32s)
  through cgproto. Each trial is a fresh receiver fed authenticated frames, then attack
  frames: forged (random, and counter-aware with a guessed MAC), replayed (a captured valid frame resent
  later), and tampered (one random bit flipped in a valid frame). Counts get exact 95 %
  Clopper-Pearson intervals. The lease and the link-loss rule are measured the same way.
- detection: the Pi pipeline (pi/pipeline.py) on seeded synthetic drives from
  tests/synthetic_drive.py (normal, acted stroke) and on the hypoglycemia injection of
  pi/hypo_replay.py. Inputs are synthetic, so these are pipeline-behaviour and latency
  results, not clinical performance; the hardware trials are in results/detection.json.

Usage: python -m tools.sil_bench [--trials N] [--seeds N]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import sys
import time
from pathlib import Path
from typing import Any

from cgproto import frames
from cgproto.frames import ID_CMD, Cmd, CmacKey, Lease, Phase, Receiver, RxResult
from tools.ci_binomial import clopper_pearson

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


def ci(k: int, n: int) -> dict[str, Any]:
    lo, hi = clopper_pearson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 6) if n else None, "ci95": [round(lo, 6), round(hi, 6)]}


def _payload(rng: random.Random) -> bytes:
    c = Cmd(phase=int(Phase.MRM_DECEL), hazards=True, event=2, state=3, acoustic=True, pullover=True)
    p = bytearray(c.pack())
    p[2] ^= rng.getrandbits(1)  # vary the payload a little between trials
    return bytes(p)


def security(trials: int, seed: int = 2026) -> dict[str, Any]:
    rng = random.Random(seed)
    legit_ok = legit_n = 0
    forged_rej = forged_n = 0
    replay_rej = replay_n = 0
    tamper_rej = tamper_n = 0
    degraded_at_8 = 0
    aware_rej = aware_n = 0
    degraded_n = 0
    t0 = time.perf_counter()
    for _ in range(trials):
        key = CmacKey(rng.randbytes(16))
        rx = Receiver(0)
        fv, now = 1, 0
        captured: list[bytes] = []
        # 20 legitimate frames at 10 Hz
        for _ in range(20):
            now += 100
            f = frames.seal(key, ID_CMD, _payload(rng), fv)
            captured.append(f)
            legit_n += 1
            legit_ok += rx.accept(key, ID_CMD, f, now) == RxResult.OK
            fv += 1
        # replay: resend a captured frame (valid MAC, old counter)
        now += 100
        replay_n += 1
        replay_rej += rx.accept(key, ID_CMD, rng.choice(captured[:-1]), now) != RxResult.OK
        # tamper: flip one bit of the next valid frame
        now += 100
        good = bytearray(frames.seal(key, ID_CMD, _payload(rng), fv))
        bit = rng.randrange(64)
        good[bit // 8] ^= 1 << (bit % 8)
        tamper_n += 1
        tamper_rej += rx.accept(key, ID_CMD, bytes(good), now) != RxResult.OK
        # forged: attacker without the key sends random frames (most fail freshness first)
        for _ in range(16):
            now += 10
            forged_n += 1
            forged_rej += rx.accept(key, ID_CMD, rng.randbytes(8), now) != RxResult.OK
        # counter-aware forger (reads the counter off the bus, guesses the MAC) on a fresh
        # receiver: every frame passes freshness, fails the MAC; find which one latches
        rx2 = Receiver(0)
        latch_at = None
        for i in range(1, 17):
            now += 10
            f = bytearray(rng.randbytes(8))
            f[3] = (rx2.fv_last + 1) & 0xFF
            aware_n += 1
            aware_rej += rx2.accept(key, ID_CMD, bytes(f), now) != RxResult.OK
            if latch_at is None and rx2.degraded:
                latch_at = i
        degraded_n += 1
        degraded_at_8 += latch_at == frames.MAC_FAIL_LIMIT
    elapsed = time.perf_counter() - t0

    # lease: first millisecond at which a renewed lease reads expired
    lease = Lease()
    lease.renew(0)
    expiry_ms = next(t for t in range(0, 2000) if lease.expired(t))
    link_loss = {Phase(p).name: frames.on_link_loss(Phase(p)).name for p in range(7)}

    return {
        "what": "native protocol library (same C as the ESP32 firmware), software-in-the-loop",
        "trials": trials,
        "seed": seed,
        "legit_frames_accepted": ci(legit_ok, legit_n),
        "replayed_frames_rejected": ci(replay_rej, replay_n),
        "tampered_frames_rejected": ci(tamper_rej, tamper_n),
        "forged_frames_rejected": ci(forged_rej, forged_n),
        "forged_counter_aware_rejected": ci(aware_rej, aware_n),
        "security_degraded_latched_exactly_at_8th_mac_fail": ci(degraded_at_8, degraded_n),
        "mac_fail_limit": frames.MAC_FAIL_LIMIT,
        "lease_expires_after_ms": expiry_ms - 1,
        "lease_configured_ms": frames.LEASE_MS,
        "link_loss_action_by_phase": link_loss,
        "frames_checked_per_s_host": round((legit_n + replay_n + tamper_n + forged_n) / elapsed),
    }


def _timeline(events: list) -> tuple[list[tuple[float, int, str]], float]:
    from pi.config import load
    from pi.pipeline import Pipeline
    pipe = Pipeline(load())
    out: list[tuple[float, int, str]] = []
    t0 = time.perf_counter()
    for e in events:
        p = pipe.feed(e)
        if p is not None and (not out or (p.state, p.event) != out[-1][1:]):
            out.append((p.t, p.state, p.event))
    return out, time.perf_counter() - t0


def detection(seeds: int) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "tests"))
    from synthetic_drive import normal_drive
    from pi.hypo_replay import inject, load_profile

    prof = load_profile()
    normal_s = 600
    normal_false = 0
    stroke_lat: list[float] = []
    stroke_correct = 0
    hypo_lat: list[float] = []
    hypo_correct = 0
    sim_s = wall_s = 0.0

    for s in range(seeds):
        tl, w = _timeline(normal_drive(normal_s, seed=100 + s))
        sim_s += normal_s; wall_s += w
        normal_false += any(st >= 2 for _, st, _ in tl)

        onset = 200.0
        tl, w = _timeline(normal_drive(280, seed=200 + s, stroke_at=onset, stroke_side="right" if s % 2 else "left"))
        sim_s += 280; wall_s += w
        first3 = next(((t, e) for t, st, e in tl if st >= 3), None)
        if first3 and first3[0] >= onset:
            stroke_lat.append(first3[0] - onset)
            stroke_correct += first3[1] == "S"

        drive = normal_drive(prof["onset_s"] + 600, seed=300 + s)
        tl, w = _timeline(inject(drive, prof))
        sim_s += drive[-1].t; wall_s += w
        first3 = next(((t, e) for t, st, e in tl if st >= 3), None)
        if first3 and first3[0] >= prof["onset_s"]:
            hypo_lat.append(first3[0] - prof["onset_s"])
            hypo_correct += first3[1] in ("H", "G")

    def stats(x: list[float]) -> dict[str, Any]:
        if not x:
            return {"n": 0}
        y = sorted(x)
        return {"n": len(y), "median_s": round(y[len(y) // 2], 2), "min_s": round(y[0], 2), "max_s": round(y[-1], 2)}

    return {
        "what": "Pi pipeline on seeded synthetic drives (pipeline behaviour, not clinical performance)",
        "seeds": seeds,
        "normal": {"drive_s_each": normal_s, "false_escalations_s2_or_more": ci(normal_false, seeds)},
        "stroke": {"onset_s": 200, "confirmed_s3_and_class_S": ci(stroke_correct, seeds),
                   "latency_onset_to_s3": stats(stroke_lat)},
        "hypoglycemia": {"onset_s": prof["onset_s"], "confirmed_s3_and_class_H_or_G": ci(hypo_correct, seeds),
                         "latency_onset_to_s3": stats(hypo_lat)},
        "realtime_factor_host": round(sim_s / wall_s, 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--seeds", type=int, default=10)
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    host = {"python": platform.python_version(), "machine": platform.machine(), "cpus": os.cpu_count()}
    sec = {**security(a.trials), "host": host}
    (RESULTS / "sil_security.json").write_text(json.dumps(sec, indent=2) + "\n")
    print(json.dumps(sec, indent=2))
    det = {**detection(a.seeds), "host": host}
    (RESULTS / "sil_detection.json").write_text(json.dumps(det, indent=2) + "\n")
    print(json.dumps(det, indent=2))


if __name__ == "__main__":
    main()
