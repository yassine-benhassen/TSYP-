"""Example receiver for the CV output (what the fusion module will do).

    python tools/udp_listen.py            # prints a compact line per message
    python tools/udp_listen.py --raw      # prints the full JSON
"""
from __future__ import annotations

import argparse
import json
import socket


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--raw", action="store_true")
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    print(f"listening on udp://{args.host}:{args.port}")
    while True:
        data, _ = sock.recvfrom(65535)
        st = json.loads(data)
        if args.raw:
            print(json.dumps(st, indent=1))
        elif st.get("status") == "camera_fault":
            print(f"t={st['t']:.1f} CAMERA FAULT: {st['fault']} ({st['camera_silent_s']:.1f}s) - all signs unknown")
        elif "calibrating" in st:
            print(f"t={st['t']:.1f} calibrating {st['calibrating']['phase']}")
        else:
            a, s = st["alertness"], st["stroke"]
            print(f"t={st['t']:.1f} [{st['status']}] latency={st.get('latency_ms')}ms "
                  f"alertness={a['level']} conf={a['confidence']:.2f} {a['signs']} "
                  f"stroke={s['level']} conf={s['confidence']:.2f} {s['signs']} {s['sides']}"
                  f"{' UNCERTAIN' if s['uncertain'] or a['uncertain'] else ''}"
                  f"{' DRIVER NOT VISIBLE' if st['driver_not_visible']['alert'] else ''}")


if __name__ == "__main__":
    main()
