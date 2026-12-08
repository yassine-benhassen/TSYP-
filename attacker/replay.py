"""Replay captured frames (all of them, or only the commands of an emergency).

    python -m attacker.replay --capture logs/capture_X.log [--only cmd|s6|sync] [--rate 50]

Every replayed frame carries an old freshness value, so the ECU must log
"REJECTED stale counter" (or "REJECTED MAC fail" when the rebuilt counter differs).
"""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

from cgproto import frames

from .common import AttackLog, open_bus, send

LINE = re.compile(r"\(([\d.]+)\) \S+ ([0-9A-Fa-f]{3})#([0-9A-Fa-f]{16})")


def load(path: Path) -> list[tuple[float, int, bytes]]:
    """Parse a candump-style capture."""
    out = []
    for line in path.read_text(encoding="ascii").splitlines():
        m = LINE.match(line.strip())
        if m:
            out.append((float(m.group(1)), int(m.group(2), 16), bytes.fromhex(m.group(3))))
    return out


def select(frames_: list[tuple[float, int, bytes]], only: str) -> list[tuple[float, int, bytes]]:
    """Keep the frames a given replay attack uses."""
    if only == "cmd":
        return [f for f in frames_ if f[1] == frames.ID_CMD]
    if only == "sync":
        return [f for f in frames_ if f[1] == frames.ID_SYNC]
    if only == "s6":  # the frames that once started a minimum-risk manoeuvre
        keep = []
        for f in frames_:
            if f[1] == frames.ID_DETECT and (d := frames.Detect.unpack(f[2][:3])) and d.state == 6:
                keep.append(f)
            if f[1] == frames.ID_CMD and (c := frames.Cmd.unpack(f[2][:3])) and c.phase == frames.Phase.MRM_DECEL:
                keep.append(f)
        return keep
    return frames_


def main() -> None:
    """Replay at a fixed rate."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channel", default="can0")
    ap.add_argument("--capture", type=Path, required=True)
    ap.add_argument("--only", choices=["all", "cmd", "s6", "sync"], default="all")
    ap.add_argument("--rate", type=float, default=50.0, help="frames per second")
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()
    chosen = select(load(args.capture), args.only)
    if not chosen:
        raise SystemExit("nothing to replay with this selection")
    bus = open_bus(args.channel)
    log = AttackLog(f"replay-{args.only}")
    for _ in range(args.repeat):
        for _, can_id, data in chosen:
            send(bus, can_id, data)
            log.frame(f"replay-{args.only}", can_id, data)
            time.sleep(1.0 / args.rate)
    log.close()
    bus.shutdown()
    print(f"replayed {log.count} frames; log {log.path}")


if __name__ == "__main__":
    main()
