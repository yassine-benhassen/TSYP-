"""Guided hardware trials for the sensor board (SDM monitor sketch). No typing needed.

    python tools/guided_trials.py --port COM8

It records every board line to logs/trials_<stamp>.log ("<unix time> <line>") and walks you
through the tests: it says what to do, beeps at the moment to act, and writes the labels
("# MARK ...") into the log itself. Press Enter to start each test, or type "s" + Enter to
skip it, or "n" + Enter to add a note to the log (e.g. "electrode was loose").
"""

from __future__ import annotations

import argparse
import threading
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COUNTDOWN_S = 3

# (label, how many, instruction, [(seconds from start, what to do now)...], length s)
TESTS = [
    ("squeeze", 10, "Hold the wheel normally with both hands.",
     [(0, "hold normally"), (3, "SQUEEZE TWICE NOW"), (6, "relax, hold normally")], 8),
    ("weak", 5, "Hold the wheel normally with both hands.",
     [(0, "hold normally"), (3, "RELAX YOUR RIGHT HAND completely"), (8, "hold normally again")], 10),
    ("leadoff", 8, "Electrodes on, hands on the ECG pads.",
     [(0, "keep still"), (3, "PULL ONE ELECTRODE OFF NOW"), (6, "PUT IT BACK NOW"), (9, "keep still")], 11),
    ("tremor", 5, "Hold the wheel normally.",
     [(0, "hold normally"), (3, "SHAKE THE WHEEL quickly and lightly"), (8, "stop, hold normally")], 10),
    ("normal", 2, "Drive normally: hold the wheel, talk, move a little. Do NOT squeeze hard.",
     [(0, "drive normally for 60 s"), (30, "30 s left"), (55, "5 s left")], 60),
]


def beep(freq: int = 1000, ms: int = 200) -> None:
    try:
        import winsound
        winsound.Beep(freq, ms)
    except Exception:
        print("\a", end="", flush=True)


def main() -> None:
    import serial  # pyserial

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    a = ap.parse_args()
    out = REPO / "logs" / f"trials_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    out.parent.mkdir(exist_ok=True)
    ser = serial.Serial(a.port, a.baud, timeout=0.2)
    lock = threading.Lock()
    f = open(out, "a", encoding="utf-8")
    lines = [0]
    stop = threading.Event()

    def write(line: str) -> None:
        with lock:
            f.write(line + "\n")
            f.flush()

    def mark(text: str) -> None:
        write(f"{time.time():.3f} # MARK {text}")

    def reader() -> None:
        buf = b""
        while not stop.is_set():
            buf += ser.read(256)
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                write(f"{time.time():.3f} {raw.decode('ascii', 'replace').rstrip()}")
                lines[0] += 1

    threading.Thread(target=reader, daemon=True).start()
    time.sleep(2)
    if lines[0] == 0:
        print("No data from the board. Is the sdm_monitor sketch flashed, and the Serial Monitor closed?")
    else:
        print(f"Board OK ({lines[0]} lines received).")
    print(f"Recording to {out}\n")
    print("Get ready: sit at the wheel, electrodes on, hands on the grips.")
    input(">>> Press Enter when you are ready to begin... ")

    n = 0
    try:
        for label, count, setup, steps, length in TESTS:
            print(f"\n=== {label.upper()} test, {count} times ===\n{setup}\n")
            for i in range(1, count + 1):
                n += 1
                ans = input(f"[{label} {i}/{count}] Press Enter to start (s = skip, n = note): ").strip().lower()
                if ans == "n":
                    note = input("note: ")
                    mark(f"NOTE {note}")
                    ans = input(f"[{label} {i}/{count}] Press Enter to start (s = skip): ").strip().lower()
                if ans == "s":
                    mark(f"T{n:02d} {label} SKIPPED")
                    continue
                for c in range(COUNTDOWN_S, 0, -1):          # time to get in position
                    print(f"   starting in {c}...", flush=True)
                    beep(600, 120)
                    time.sleep(1)
                mark(f"T{n:02d} {label} start")
                t0 = time.time()
                for at, what in steps:
                    while time.time() - t0 < at:
                        time.sleep(0.02)
                    mark(f"T{n:02d} {label} {what}")
                    if what.split()[0].isupper():
                        beep()
                    print(f"   {at:>3} s  >>> {what}", flush=True)
                while time.time() - t0 < length:
                    time.sleep(0.02)
                mark(f"T{n:02d} {label} end")
                print("   done\n")
        print("All tests done.")
    except KeyboardInterrupt:
        print("\nStopped early (that is fine).")
    stop.set()
    time.sleep(0.3)
    f.close()
    print(f"\nSaved {out} ({lines[0]} sensor lines). Send this file.")


if __name__ == "__main__":
    main()
