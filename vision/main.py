"""Driver monitoring - computer vision module.

Examples
  python main.py                        # auto camera (Pi camera on the Pi, webcam on a laptop)
  python main.py --source webcam
  python main.py --source recordings/test1.mp4 --log logs/test1.jsonl
  python main.py --headless             # Raspberry Pi without screen (prints a summary line)
  python main.py --recalibrate          # ignore the saved calibration

Start-up (calibration.mode: passive, the default): nothing is asked of the driver.
Every run starts fresh: ~5 s rough baseline, then 3 min of learning the driver's
normal driving (personal thresholds + the hand zones), then full detection.
--reuse-profile skips that when the SAME driver restarts the module.

Keys (preview window): q quit, c recalibrate, r draw steering-wheel area,
                       a / d turn signal left / right, s signal off.
"""
from __future__ import annotations

import argparse
import time

import cv2

from dms.calibration import Baseline
from dms.camera import open_source
from dms.config import load_config, resolve
from dms.output import Publisher
from dms.pipeline import DriverMonitor
from dms.ui import draw


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--source", help="auto | webcam | picamera | rpicam | path/to/video")
    ap.add_argument("--headless", action="store_true", help="no preview window")
    ap.add_argument("--recalibrate", action="store_true")
    ap.add_argument("--reuse-profile", action="store_true",
                    help="passive mode: reuse the saved driver profile instead of learning the driver again")
    ap.add_argument("--no-adapt", action="store_true",
                    help="skip the 3 min per-driver learning (use the standard thresholds)")
    ap.add_argument("--relearn", action="store_true",
                    help="keep the calibration but learn this driver's thresholds again")
    ap.add_argument("--calibrate-hands", action="store_true",
                    help="arm.method zones: redo only the hands-on / hands-off calibration")
    ap.add_argument("--no-hands", action="store_true", help="disable the hand model (faster)")
    ap.add_argument("--log", help="write every published state to this JSONL file")
    ap.add_argument("--save-frames", metavar="DIR",
                    help="debug: save the raw camera frame every 0.5 s to DIR (for tuning, e.g. hand zones)")
    ap.add_argument("--stream", type=int, metavar="PORT",
                    help="serve the annotated view at http://<this-device>:PORT (Pi without screen)")
    return ap.parse_args()


def select_wheel_roi(frame, mon: DriverMonitor, cal_path):
    h, w = frame.shape[:2]
    win = "Draw the steering-wheel area, ENTER to confirm, c to cancel"
    x, y, rw, rh = cv2.selectROI(win, frame, showCrosshair=False)
    cv2.destroyWindow(win)
    if rw > 10 and rh > 10 and mon.baseline is not None:
        mon.baseline.wheel_roi = [x / w, y / h, (x + rw) / w, (y + rh) / h]
        mon.baseline.save(cal_path)
        print(f"[wheel] area saved: {mon.baseline.wheel_roi}")


def summary(st: dict) -> str:
    if st.get("status") == "camera_fault":
        return f"[{st['t']:7.1f}s] CAMERA FAULT ({st['fault']}) no frame for {st['camera_silent_s']:.1f}s"
    if "calibrating" in st:
        c = st["calibrating"]
        return f"[{st['t']:7.1f}s] CALIBRATING {c['phase']} {c['progress'] * 100:3.0f}%  fps {st['fps']}"
    e, g, d, a = st["eyes"], st["gaze"], st["droop"], st["arm"]
    al, sk = st["alertness"], st["stroke"]
    lrn = f" LEARNING {st['learning']['remaining_s']:.0f}s left |" if "learning" in st else ""
    return (f"[{st['t']:7.1f}s] fps {st['fps']:4.1f} {st['proc_ms']:3.0f}ms {st['status']} |{lrn} "
            f"ALERT lvl {al['level']} conf {al['confidence']:.2f} {al['signs']} perclos {e['perclos']:.2f} | "
            f"STROKE lvl {sk['level']} conf {sk['confidence']:.2f} {sk['signs']} droop {d['score']:.2f} "
            f"gaze {g['combined_yaw']:+.0f} ({g['deviated_s']:.1f}s) arm off {a['off_s']:.1f}s")


def main():
    args = parse_args()
    cfg = load_config(args.config)
    if args.no_adapt:
        cfg["adaptation"]["enabled"] = False
    cal_path = resolve(cfg["calibration"]["file"])
    passive = cfg["calibration"].get("mode", "guided") == "passive"
    # passive: every drive may be a different driver -> learn from scratch unless told it is the same one
    fresh = args.recalibrate or (passive and not args.reuse_profile)
    baseline = None if fresh else Baseline.load(cal_path)
    if passive and baseline is None:
        print("[start] passive start: drive normally - learning this driver for "
              f"{cfg['adaptation']['learn_s']:.0f} s, no action needed")
    if baseline is not None and args.relearn:
        baseline.extra.pop("adapted", None)
    if baseline:
        print(f"[calibration] loaded {cal_path} (press 'c' to redo)")

    mon = DriverMonitor(cfg, baseline, hands=False if args.no_hands else None)

    def on_calibrated(b: Baseline):
        b.save(cal_path)
        print(f"[calibration] saved to {cal_path}")
    mon.on_calibrated = on_calibrated
    if args.calibrate_hands and baseline is not None:
        if passive:
            print("[calibration] --calibrate-hands is for calibration.mode guided; passive learns the hands")
        else:
            mon.start_hand_calibration()

    src = open_source(cfg, args.source)
    print(f"[camera] using {src.name}")
    fault_after = cfg["processing"]["camera_fault_s"]
    restart_after = cfg["processing"].get("camera_restart_s", 3.0)
    last_frame_wall = time.monotonic()
    last_reopen = 0.0
    alert_seen = {"alertness": None, "stroke": None}
    pub = Publisher(cfg, args.log)
    show = cfg["display"]["enabled"] and not args.headless
    streamer = None
    if args.stream:
        from dms.stream import FrameStreamer
        streamer = FrameStreamer(args.stream)
        print(f"[stream] open http://<this-device-ip>:{args.stream} in a browser")
    last_print = 0.0
    last_saved = -1e9
    if args.save_frames:
        import os
        os.makedirs(args.save_frames, exist_ok=True)
    last_stream = 0.0
    win = "Driver Monitor (TSYP VTS)"

    try:
        while True:
            fault = None
            try:
                frame, t = src.read(min(fault_after, 2.0)) if src is not None else (None, None)
            except RuntimeError as e:  # camera died: keep publishing, try to reopen
                fault, frame = str(e), None
                print(f"[camera] {e}")
                src.close()
                src = None
            if frame is None:
                if src is not None and not src.live:
                    break  # end of video
                now = time.monotonic()
                silent = now - last_frame_wall
                if fault or silent >= fault_after:
                    st = mon.fault_state(now, fault or ("camera disconnected" if src is None else "no frames"),
                                         silent)
                    pub.publish(st)
                    if now - last_print >= 1.0:
                        print(summary(st), flush=True)
                        last_print = now
                # Camera hung (process alive, no frames): restart it instead of waiting forever.
                if src is not None and src.live and now - max(last_frame_wall, last_reopen) >= restart_after:
                    print(f"[camera] no frame for {silent:.1f}s - restarting the camera", flush=True)
                    try:
                        src.close()
                    except Exception:  # noqa: BLE001
                        pass
                    src = None
                if src is None and now - last_reopen >= 2.0:
                    last_reopen = now
                    try:
                        src = open_source(cfg, args.source)
                        print(f"[camera] reopened {src.name}")
                    except Exception as e:  # noqa: BLE001 - any failure: retry later
                        print(f"[camera] reopen failed: {e}")
                if show and cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
                if src is None:
                    time.sleep(0.05)  # no camera: do not spin (heartbeat is rate-limited anyway)
                continue
            last_frame_wall = time.monotonic()
            st = mon.process(frame, t)
            if args.save_frames and t - last_saved >= 0.5:
                last_saved = t
                cv2.imwrite(f"{args.save_frames}/f{t:010.2f}.jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            # frame-to-output latency: capture time is monotonic for live cameras
            st["latency_ms"] = round((time.monotonic() - t) * 1000, 1) if src.live else st["proc_ms"]
            pub.publish(st)
            for grp in ("alertness", "stroke"):
                la = st.get(grp, {}).get("last_alert")
                if la and la is not alert_seen[grp]:
                    alert_seen[grp] = la
                    print(f"[alert] {grp.upper()} at {la['t']:.1f}s  signs {la['signs']}  "
                          f"latency {la['latency_s']:.1f}s from first sign  conf {st[grp]['confidence']:.2f}",
                          flush=True)

            view = None
            now = time.monotonic()
            if streamer is not None and now - last_stream >= 0.1:  # stream at most 10 fps
                view = draw(frame, mon, st, cfg["display"]["mirror"], cfg["display"]["draw_landmarks"])
                streamer.push(view)
                last_stream = now
            if show:
                if view is None:
                    view = draw(frame, mon, st, cfg["display"]["mirror"], cfg["display"]["draw_landmarks"])
                cv2.imshow(win, view)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
                    break  # window closed with the X button
                if key == ord("c"):
                    mon.start_calibration()
                elif key == ord("r"):
                    if mon.calibrating:
                        print("[wheel] finish the calibration first")
                    else:
                        select_wheel_roi(frame, mon, cal_path)
                elif key != 255:
                    mon.turn.handle_key(key)
            now = time.monotonic()
            if not show and now - last_print >= 1.0:
                print(summary(st), flush=True)
                last_print = now
    except KeyboardInterrupt:
        pass
    finally:
        if src is not None:
            src.close()
        pub.close()
        if streamer is not None:
            streamer.close()
        mon.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
