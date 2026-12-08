"""Forge, tamper and flood frames. The attacker has no key: it watches the bus and
crafts frames whose freshness byte looks right.

    python -m attacker.forge --attack wrong-key --n 200
    attacks: wrong-key, bad-mac, tamper, phase-jump, stale, keyx, flood

Expected ECU log: "REJECTED MAC fail" (8th -> SECURITY-DEGRADED), "REJECTED stale
counter", "REJECTED phase jump ...", "REJECTED key confirmation"; a flood starves the
bus so the lease expires: "lease expired -> driver control" before the commit.
"""

from __future__ import annotations

import argparse
import os
import time

from cgproto import frames

from .common import AttackLog, observe, open_bus, send

ATTACKS = ("wrong-key", "bad-mac", "tamper", "phase-jump", "stale", "keyx", "flood")


def next_fv(last: dict[int, bytes]) -> int:
    """Guess the SDM's next counter from the highest low byte seen (the attacker's best guess)."""
    lows = [last[i][3] for i in (frames.ID_CMD, frames.ID_DETECT) if i in last]
    return (max(lows) + 1) & 0xFF if lows else 1


def mrm_cmd() -> bytes:
    """Payload of a forged emergency command (MRM, hazards, horn, pull-over)."""
    c = frames.Cmd()
    c.phase, c.hazards, c.event, c.state, c.acoustic, c.pullover = int(frames.Phase.MRM_DECEL), True, 2, 6, True, True
    return c.pack()


def s6_detect() -> bytes:
    """Payload of a forged s6 detection."""
    d = frames.Detect()
    d.event, d.state, d.confidence, d.uncertain, d.avail = 2, 6, 99, False, 0xFF
    return d.pack()


def main() -> None:
    """Run one attack."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channel", default="can0")
    ap.add_argument("--attack", choices=ATTACKS, required=True)
    ap.add_argument("--n", type=int, default=100, help="frames to send (flood: seconds x 1000)")
    ap.add_argument("--rate", type=float, default=50.0, help="frames per second (not for flood)")
    ap.add_argument("--seconds", type=float, default=3.0, help="flood duration")
    args = ap.parse_args()
    bus = open_bus(args.channel)
    log = AttackLog(args.attack)
    if args.attack == "flood":
        end = time.monotonic() + args.seconds
        zero = bytes(8)
        while time.monotonic() < end:
            try:
                send(bus, 0x000, zero)
                log.frame("flood", 0x000, zero)
            except Exception:  # noqa: BLE001 - TX queue full is expected while flooding
                pass
    else:
        obs = observe(bus, 1.0)
        wrong = frames.CmacKey(os.urandom(16))
        for i in range(args.n):
            fv_low = next_fv(obs.last) + i
            if args.attack == "wrong-key":
                payload = mrm_cmd() if i % 2 == 0 else s6_detect()
                can_id = frames.ID_CMD if i % 2 == 0 else frames.ID_DETECT
                data = frames.seal(wrong, can_id, payload, fv_low)
            elif args.attack == "bad-mac":
                can_id, data = frames.ID_CMD, mrm_cmd() + bytes([fv_low & 0xFF]) + os.urandom(4)
            elif args.attack in ("tamper", "phase-jump"):
                base = obs.last.get(frames.ID_CMD)
                if base is None:
                    raise SystemExit("no CG_CMD seen on the bus: start the SDM first")
                payload = mrm_cmd() if args.attack == "phase-jump" else bytes([base[0] ^ 0x08, base[1], base[2]])
                can_id, data = frames.ID_CMD, payload + bytes([fv_low & 0xFF]) + base[4:8]
            elif args.attack == "stale":
                hist = obs.history.get(frames.ID_CMD, [])
                if not hist:
                    raise SystemExit("no CG_CMD seen on the bus: start the SDM first")
                can_id, data = frames.ID_CMD, hist[i % len(hist)]
            else:  # keyx: fake nonce, then a fake confirmation
                can_id = frames.ID_KEYX_SDM
                data = (bytes([0x01]) + os.urandom(7)) if i % 2 == 0 else (bytes([0x03]) + os.urandom(4) + bytes(3))
            send(bus, can_id, data)
            log.frame(args.attack, can_id, data)
            time.sleep(1.0 / args.rate)
    log.close()
    bus.shutdown()
    print(f"{args.attack}: sent {log.count} frames; log {log.path}")


if __name__ == "__main__":
    main()
