"""Capture CabinGuard frames from the bus into a candump-style file for later replay.

    python -m attacker.capture --seconds 30 [--out logs/capture.log]
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime
from pathlib import Path

from cgproto import frames

from .common import REPO, open_bus


def main() -> None:
    """Record frames with IDs 0x0A1-0x0A6."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channel", default="can0")
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    out = args.out or REPO / "logs" / f"capture_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    out.parent.mkdir(exist_ok=True)
    bus = open_bus(args.channel)
    n = 0
    end = time.monotonic() + args.seconds
    with open(out, "w", encoding="ascii") as f:
        while time.monotonic() < end:
            msg = bus.recv(timeout=0.2)
            if msg is None or msg.arbitration_id not in frames.CG_IDS:
                continue
            f.write(f"({msg.timestamp:.6f}) {args.channel} {msg.arbitration_id:03X}#{bytes(msg.data).hex().upper()}\n")
            n += 1
    bus.shutdown()
    print(f"captured {n} frames to {out}")


if __name__ == "__main__":
    main()
