"""Capture a board's USB serial log with wall-clock time (for the car ECU).

    python -m tools.serial_capture --port /dev/ttyACM1 [--name ecu]

Writes logs/<name>_<stamp>.log, one line per board line: "<unix time> <board line>".
Type a line and press Enter to send it to the board (e.g. OVERRIDE). Ctrl-C to stop.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def main() -> None:
    """Copy board lines to the console and to the log file."""
    import serial  # pyserial

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--name", default="ecu")
    args = ap.parse_args()
    out = REPO / "logs" / f"{args.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    out.parent.mkdir(exist_ok=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)

    def keyboard() -> None:
        for line in sys.stdin:
            ser.write(line.strip().encode() + b"\n")

    threading.Thread(target=keyboard, daemon=True).start()
    buf = b""
    with open(out, "a", encoding="utf-8") as f:
        try:
            while True:
                buf += ser.read(256)
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode("ascii", "replace").rstrip("\r")
                    stamped = f"{time.time():.3f} {line}"
                    print(stamped, flush=True)
                    f.write(stamped + "\n")
                    f.flush()
        except KeyboardInterrupt:
            print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
