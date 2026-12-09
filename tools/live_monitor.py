"""Live view of every steering-wheel sensor, from the sensor-monitor sketch.

Flash arduino/cabinguard_sdm_monitor (or firmware/tests/sdm_monitor) on the sensor
ESP32, close the Arduino Serial Monitor/Plotter, then:

    python tools/live_monitor.py --port COM5          (Windows)
    python tools/live_monitor.py --port /dev/ttyACM0  (Linux / Raspberry Pi)
    python tools/live_monitor.py                      (lists the serial ports)

Needs only:  pip install pyserial matplotlib
"""

from __future__ import annotations

import argparse
import threading
import time
from collections import deque

FIELDS = ("ecg", "lo", "gsr", "fsrL", "fsrR", "ax", "ay", "az", "gx", "gy", "gz", "mic")
RATE_HZ = 250  # one line per ECG sample


def parse_line(line: str) -> dict[str, float] | None:
    """Parse 'ecg:2048,lo:0,...' into a dict; None for comments or broken lines."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    out: dict[str, float] = {}
    for part in line.split(","):
        key, sep, value = part.partition(":")
        if not sep:
            return None
        try:
            out[key] = float(value)
        except ValueError:
            return None
    return out if all(f in out for f in FIELDS) else None


class Reader:
    """Background serial reader keeping the last `seconds` of every field."""

    def __init__(self, port: str, seconds: float) -> None:
        import serial  # pyserial

        self.ser = serial.Serial(port, 115200, timeout=0.2)
        n = int(seconds * RATE_HZ)
        self.data = {f: deque(maxlen=n) for f in FIELDS}
        self.lines = 0
        self.header = ""
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        buf = b""
        while True:
            buf += self.ser.read(4096)
            *lines, buf = buf.split(b"\n")
            for raw in lines:
                text = raw.decode("ascii", "replace")
                if text.startswith("#"):
                    self.header = text.lstrip("# ").strip()
                    continue
                row = parse_line(text)
                if row is None:
                    continue
                with self.lock:
                    for f in FIELDS:
                        self.data[f].append(row[f])
                    self.lines += 1

    def snapshot(self) -> dict[str, list[float]]:
        """Copy of the buffers."""
        with self.lock:
            return {f: list(v) for f, v in self.data.items()}


def list_ports() -> None:
    """Print the serial ports and exit."""
    from serial.tools import list_ports as lp

    ports = list(lp.comports())
    if not ports:
        print("no serial port found: plug the ESP32 in with a data USB cable")
    for p in ports:
        print(f"{p.device:15s} {p.description}")
    print("\nrun again with --port <device>")


def main() -> None:
    """Open the window and refresh it ~20 times per second."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port of the sensor ESP32 (COM5, /dev/ttyACM0, ...)")
    ap.add_argument("--seconds", type=float, default=10.0, help="time window shown")
    args = ap.parse_args()
    if not args.port:
        list_ports()
        return

    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation

    rd = Reader(args.port, args.seconds)
    panels = [
        ("ECG (AD8232, GPIO1)", ["ecg"], "ADC counts"),
        ("Grips (FSR, ADS1115 A1 / A2)", ["fsrL", "fsrR"], "counts"),
        ("Skin conductance (GSR, ADS1115 A0)", ["gsr"], "counts"),
        ("Acceleration (MPU-6050)", ["ax", "ay", "az"], "g"),
        ("Rotation (MPU-6050)", ["gx", "gy", "gz"], "deg/s"),
        ("Microphone level (INMP441)", ["mic"], "RMS"),
    ]
    fig, axes = plt.subplots(3, 2, figsize=(13, 8))
    fig.canvas.manager.set_window_title("CabinGuard - live sensors")
    lines = {}
    for ax, (title, keys, unit) in zip(axes.flat, panels):
        ax.set_title(title, fontsize=10)
        ax.set_ylabel(unit, fontsize=8)
        ax.grid(alpha=0.3)
        for k in keys:
            (lines[k],) = ax.plot([], [], lw=1, label=k)
        if len(keys) > 1:
            ax.legend(loc="upper left", fontsize=8)
    status = fig.text(0.01, 0.005, "", fontsize=9)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    t0, n0 = time.monotonic(), 0

    def update(_frame: int) -> list:
        nonlocal t0, n0
        snap = rd.snapshot()
        for ax, (_, keys, _) in zip(axes.flat, panels):
            lo = hi = None
            for k in keys:
                y = snap[k]
                x = [i / RATE_HZ for i in range(len(y))]
                lines[k].set_data(x, y)
                if y:
                    lo = min(y) if lo is None else min(lo, min(y))
                    hi = max(y) if hi is None else max(hi, max(y))
            if lo is not None:
                pad = (hi - lo) * 0.1 or 1.0
                ax.set_xlim(0, args.seconds)
                ax.set_ylim(lo - pad, hi + pad)
        now = time.monotonic()
        rate = (rd.lines - n0) / (now - t0) if now > t0 else 0.0
        if now - t0 > 2:
            t0, n0 = now, rd.lines
        leads = snap["lo"][-1] if snap["lo"] else 1
        header = rd.header or "press RESET on the ESP32 to see which sensors answered"
        status.set_text(f"{header}   |   ECG electrodes: {'OFF - touch them' if leads else 'on'}"
                        f"   |   {rate:.0f} lines/s (expected {RATE_HZ})")
        status.set_color("red" if leads else "green")
        return list(lines.values()) + [status]

    _anim = FuncAnimation(fig, update, interval=50, cache_frame_data=False)  # noqa: F841 (kept alive)
    plt.show()


if __name__ == "__main__":
    main()
