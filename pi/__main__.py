"""Command line of the Pi software.

    python -m pi run [--record] [--no-camera] [--no-can] [--no-dashboard]
    python -m pi enrol [--n 3]
    python -m pi replay --session logs/session_<id>.jsonl.gz [--speed 10] [--to-sdm] [--no-inject]
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from .config import load


def main() -> None:
    """Parse arguments and run the chosen mode."""
    ap = argparse.ArgumentParser(prog="python -m pi", description="CabinGuard-ADI Raspberry Pi software")
    ap.add_argument("--config", type=Path, help="alternative config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="live operation with the SDM, camera, CAN monitor and dashboard")
    r.add_argument("--record", action="store_true", help="record sensor + face-feature frames (consented drives)")
    r.add_argument("--no-camera", action="store_true")
    r.add_argument("--no-can", action="store_true")
    r.add_argument("--no-dashboard", action="store_true")
    e = sub.add_parser("enrol", help="record the driver's speech enrolment through the SDM")
    e.add_argument("--n", type=int, default=3)
    p = sub.add_parser("replay", help="hypoglycemia replay of a recorded normal drive through the same pipeline")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--speed", type=float, default=10.0, help="x real time (0 = as fast as possible)")
    p.add_argument("--to-sdm", action="store_true", help="send the proposals to the live SDM")
    p.add_argument("--no-inject", action="store_true", help="replay the normal drive unchanged (false-alarm check)")
    p.add_argument("--save", type=Path, help="also write the injected session to this file")
    p.add_argument("--no-dashboard", action="store_true")
    args = ap.parse_args()
    cfg = load(args.config)

    from .app import App

    if args.cmd == "run":
        app = App(cfg, mode="LIVE", use_sdm=True, camera=not args.no_camera, can=not args.no_can,
                  dashboard=not args.no_dashboard, record=args.record)
        app.run_live()
    elif args.cmd == "enrol":
        app = App(cfg, mode="ENROL", use_sdm=True, camera=False, can=False, dashboard=False, record=False)
        print(f"profile saved to {app.enrol(args.n)}")
    else:
        from .hypo_replay import inject, load_profile, read_session, write_session

        events = read_session(args.session)
        label = "normal drive, no injection" if args.no_inject else "hypoglycemia injected into a recorded normal drive"
        if not args.no_inject:
            events = inject(events, load_profile())
            if args.save:
                write_session(args.save, events)
        speed = args.speed if args.speed > 0 else math.inf
        mode = f"REPLAY x{args.speed:g} - {label}" if args.speed > 0 else f"REPLAY - {label}"
        app = App(cfg, mode=mode, use_sdm=args.to_sdm, camera=False, can=False,
                  dashboard=not args.no_dashboard, record=False)
        app.run_replay(events, label, speed)


if __name__ == "__main__":
    main()
