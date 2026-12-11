"""Capture a board's USB serial log with wall-clock time.

    python -m tools.serial_capture --port COM8 [--name sdm] [--quiet]

Writes logs/<name>_<stamp>.log, one line per board line: "<unix time> <board line>".
A line you type and Enter is written to the log as "<unix time> # MARK <text>"
(e.g. "T01 squeeze") and also sent to the board. Ctrl-C to stop.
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
    """Copy board lines to the log file (and the console unless --quiet)."""
    import serial  # pyserial

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--name", default="ecu")
    ap.add_argument("--quiet", action="store_true", help="do not echo board lines (markers still shown)")
    args = ap.parse_args()
    out = REPO / "logs" / f"{args.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    out.parent.mkdir(exist_ok=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    lock = threading.Lock()
    f = open(out, "a", encoding="utf-8")

    def write(line: str) -> None:
        with lock:
            f.write(line + "\n")
            f.flush()

    def keyboard() -> None:
        for line in sys.stdin:
            text = line.strip()
            if not text:
                continue
            write(f"{time.time():.3f} # MARK {text}")
            print(f"marked: {text}", flush=True)
            ser.write(text.encode() + b"\n")

    threading.Thread(target=keyboard, daemon=True).start()
    buf = b""
    n = 0
    print(f"logging to {out} - type a marker (e.g. T01 squeeze) + Enter, Ctrl-C to stop", flush=True)
    try:
        while True:
            buf += ser.read(256)
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("ascii", "replace").rstrip("\r")
                write(f"{time.time():.3f} {line}")
                n += 1
                if not args.quiet:
                    print(line, flush=True)
                elif n % 1250 == 0:
                    print(f"  {n} lines", flush=True)
    except KeyboardInterrupt:
        f.close()
        print(f"\nsaved {out} ({n} lines)")


if __name__ == "__main__":
    main()
