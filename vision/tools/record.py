"""Record test videos (acted scenarios) with exact timestamps.

    python tools/record.py recordings/droop_left_01.mp4 --source webcam

Writes <name>.mp4 plus <name>.csv with one timestamp per frame. main.py uses
the .csv when replaying, so all time rules (5 s gaze, 5 s arm, PERCLOS...) are
evaluated with the real timing even if the Pi recorded at an irregular rate.
Press q to stop.

For the benchmark (tools/benchmark.py), give the class and mark the onset:
    python tools/record.py recordings/stroke_droop_left_01.mp4 --label stroke
The preview first guides the calibration (look straight, then close the eyes),
then you drive normally. Press m at the moment you START acting the symptom:
the onset is saved in <name>.label.json.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dms.camera import open_source  # noqa: E402
from dms.config import load_config  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("output", help="e.g. recordings/test.mp4")
    ap.add_argument("--source", default=None)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--seconds", type=float, default=0, help="stop automatically after N seconds")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--label", choices=["normal", "alertness", "hypoglycemia", "stroke"],
                    help="class of this recording (writes <name>.label.json for the benchmark)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    src = open_source(cfg, args.source)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = None
    stamps = []
    t0 = None
    onset = None
    cc = cfg["calibration"]
    cal_end = cc["neutral_s"] + cc["eyes_closed_s"]
    try:
        while True:
            frame, t = src.read()
            if frame is None:
                if not src.live:
                    break
                continue
            if writer is None:
                h, w = frame.shape[:2]
                writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), cfg["camera"]["fps"], (w, h))
                t0 = t
            writer.write(frame)
            stamps.append(t - t0)
            if not args.headless:
                el = t - t0
                view = cv2.flip(frame, 1)
                if el < cc["neutral_s"]:
                    msg, col = f"CALIBRATION: look straight, relaxed face ({cc['neutral_s'] - el:.0f}s)", (0, 255, 255)
                elif el < cal_end:
                    msg, col = f"CALIBRATION: CLOSE your eyes ({cal_end - el:.0f}s)", (0, 255, 255)
                elif onset is None:
                    msg, col = "Drive normally. Press m when you START the symptom", (0, 255, 0)
                else:
                    msg, col = f"Onset marked at {onset:.1f}s - acting", (0, 0, 255)
                cv2.putText(view, f"{el:5.1f}s  {msg}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)
                cv2.imshow("recording - q to stop", view)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
                if key == ord("m") and onset is None:
                    onset = round(el, 2)
                    print(f"[onset] marked at {onset:.2f}s")
            if args.seconds and t - t0 >= args.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        src.close()
        if writer:
            writer.release()
        cv2.destroyAllWindows()
    with open(out.with_suffix(".csv"), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["t"])
        wr.writerows([[f"{s:.4f}"] for s in stamps])
    if args.label:
        lab = {"class": args.label, "onset_s": onset, "end_s": None}
        if args.label != "normal" and onset is None:
            print("WARNING: no onset marked (press m) - edit onset_s in the .label.json")
        out.with_suffix(".label.json").write_text(json.dumps(lab, indent=1), encoding="utf-8")
    if stamps:
        dur = stamps[-1]
        print(f"saved {out} : {len(stamps)} frames, {dur:.1f} s, {len(stamps) / max(dur, 1e-6):.1f} fps")


if __name__ == "__main__":
    main()
