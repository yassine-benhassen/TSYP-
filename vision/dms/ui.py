"""Debug / demo display: camera view + indicator panel."""
from __future__ import annotations

import cv2
import numpy as np

from .geometry import DRAW_POINTS

PANEL_W = 340
GREEN, YELLOW, RED = (80, 200, 80), (0, 200, 255), (60, 60, 235)
WHITE, GREY, DARK = (235, 235, 235), (150, 150, 150), (30, 30, 30)
LEVEL_COLOR = {0: GREEN, 1: YELLOW, 2: RED}
LEVEL_TEXT = {0: "normal", 1: "warning", 2: "ALERT"}
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _txt(img, s, x, y, color=WHITE, scale=0.45, thick=1):
    cv2.putText(img, s, (int(x), int(y)), FONT, scale, color, thick, cv2.LINE_AA)


def draw(frame, mon, st: dict, mirror=True, draw_landmarks=True):
    img = frame.copy()
    h, w = img.shape[:2]

    # --- drawings in image coordinates (before mirroring)
    if mon.hand_tracker is not None and not st.get("calibrating"):
        x1, y1, x2, y2 = map(int, mon.wheel_roi_px(w, h))
        cv2.rectangle(img, (x1, y1), (x2, y2), (200, 160, 0), 1)
    if mon.zones is not None and not st.get("calibrating"):
        for side, (x1, y1, x2, y2) in mon.zones.zones.items():
            on = mon.zones.last.get(side, {}).get("on")
            col = (0, 200, 0) if on else ((0, 0, 255) if on is False else (128, 128, 128))
            cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), col, 2)
    if draw_landmarks and mon.face is not None:
        for i in DRAW_POINTS:
            x, y = mon.face.pts[i, :2]
            cv2.circle(img, (int(x), int(y)), 1, (0, 255, 255), -1)
    for hand in mon.hands:
        for x, y in hand[[0, 5, 9, 13, 17]]:
            cv2.circle(img, (int(x), int(y)), 3, (255, 120, 0), -1)

    if mirror:
        img = cv2.flip(img, 1)

    # --- calibration banner
    cal = st.get("calibrating")
    if cal:
        cv2.rectangle(img, (0, 0), (w, 70), DARK, -1)
        _txt(img, "STARTING" if mon.passive else "CALIBRATION", 10, 25, YELLOW, 0.7, 2)
        _txt(img, cal["message"], 10, 52, WHITE, 0.6, 1)
        cv2.rectangle(img, (0, 66), (int(w * cal["progress"]), 70), YELLOW, -1)
        if mon.active_calibrator.failed_reason and not mon.passive:
            _txt(img, mon.active_calibrator.failed_reason, 10, h - 15, RED, 0.55, 1)

    lrn = st.get("learning")
    if lrn and not cal:
        rem = int(lrn["remaining_s"])
        cv2.rectangle(img, (0, 0), (w, 50), DARK, -1)
        _txt(img, f"LEARNING YOUR DRIVING  {rem // 60}:{rem % 60:02d} left", 10, 22, YELLOW, 0.6, 2)
        _txt(img, "drive normally - only collapse alerts are active", 10, 42, WHITE, 0.45, 1)
        cv2.rectangle(img, (0, 46), (int(w * lrn["progress"]), 50), YELLOW, -1)

    panel = np.full((h, PANEL_W, 3), 20, np.uint8)
    _panel(panel, st)
    return np.hstack([img, panel])


def _row(p, y, label, value, alert=False, dim=False):
    _txt(p, label, 12, y, GREY)
    _txt(p, value, 170, y, RED if alert else (GREY if dim else WHITE), 0.45, 2 if alert else 1)


def _panel(p, st):
    y = 22
    sig = st.get("turn_signal") or "off"
    _txt(p, f"FPS {st['fps']:.1f}   face {'OK' if st['face'] else '--'}   signal {sig}", 10, y,
         WHITE if st["face"] else RED)
    y += 22
    hd = st.get("head")
    _txt(p, "yaw %+.0f  pitch %+.0f  roll %+.0f" % (hd["yaw"], hd["pitch"], hd["roll"]) if hd else "no face",
         10, y, GREY)
    if "eyes" not in st:
        _txt(p, "waiting for calibration...", 10, y + 30, YELLOW)
        _help(p)
        return

    e, n, g, d, a = st["eyes"], st["nod"], st["gaze"], st["droop"], st["arm"]
    y = _header(p, y + 30, "ALERTNESS (hypoglycemia signs)", st["alertness"]["level"])
    _row(p, y, "PERCLOS (60 s)", f"{e['perclos'] * 100:.0f} %" + ("" if e["perclos_valid"] else " (warming)"),
         e["perclos_alert"], not e["perclos_valid"]); y += 19
    _row(p, y, "eye closure", f"{e['closure'] * 100:.0f} %"); y += 19
    lb = e["last_blink_ms"]
    _row(p, y, "last blink", "-" if lb is None else f"{lb} ms"); y += 19
    _row(p, y, "eyes closed", f"{e['eyes_closed_s']:.1f} s{'  SLEEP' if e['sleep_alert'] else ''}",
         e["eyes_closed_alert"]); y += 19
    _row(p, y, "nods / min", f"{n['nods_per_min']:.1f}", n["nod_alert"]); y += 19
    _row(p, y, "head drop", f"{n['head_down_s']:.1f} s  ({n['rel_pitch']:+.0f} deg)", n["head_down_alert"])
    y += 19

    y = _header(p, y + 14, "STROKE (FAST signs)", st["stroke"]["level"])
    _row(p, y, "FACE DROOP *", f"{d['score']:.2f}  {d['side'] or ''}  {d['held_s']:.1f}s" +
         ("" if d["measurable"] else " (turned)"), d["alert"], not d["measurable"]); y += 19
    _row(p, y, "gaze head/eye", f"{g['head_yaw']:+.0f} / {g['eye_yaw']:+.0f} deg"); y += 19
    _row(p, y, "gaze deviation", f"{g['deviated_s']:.1f} s  {g['side'] or ''}" +
         ("  (signal)" if g["suppressed_by_signal"] else ""), g["alert"]); y += 19
    if a["valid"]:
        hands = f"L {'on' if a['left_on_wheel'] else 'OFF'}  R {'on' if a['right_on_wheel'] else 'OFF'}"
        _row(p, y, "hands on wheel", hands); y += 19
        _row(p, y, "one hand off", f"{a['off_s']:.1f} s  {a['off_side'] or ''}", a["alert"]); y += 19
        _row(p, y, "both hands off", f"{a['both_off_s']:.1f} s", a["both_off_alert"]); y += 19
    else:
        _row(p, y, "hands on wheel", "n/a", dim=True); y += 19
    _help(p)


def _header(p, y, title, level):
    c = LEVEL_COLOR[level]
    cv2.rectangle(p, (6, y - 15), (PANEL_W - 6, y + 6), c, -1 if level == 2 else 1)
    _txt(p, f"{title}", 12, y, DARK if level == 2 else c, 0.45, 1)
    _txt(p, LEVEL_TEXT[level], PANEL_W - 75, y, DARK if level == 2 else c, 0.45, 2)
    return y + 24


def _help(p):
    h = p.shape[0]
    _txt(p, "q quit | c calibrate | r wheel area", 10, h - 28, GREY, 0.4)
    _txt(p, "a / d turn signal left / right, s off", 10, h - 10, GREY, 0.4)
