"""Per-driver adaptation: learn how THIS driver normally drives, then set the thresholds.

After the calibration (face, eyes closed, hands) the module watches normal driving
for `learn_s` seconds (default 3 min) before the full detection starts. Every
person blinks, moves the head and holds the face differently; a fixed threshold
that is right for one driver gives false alarms (or misses) for another.

For each signal it measures the driver's normal distribution and sets

    personal threshold = clip(normal level + k * robust SD,  standard value,  ceiling)

  * robust SD = 1.4826 * MAD (median absolute deviation), so a few odd moments
    (a sneeze, a mirror check) do not inflate it;
  * the STANDARD value (config.yaml, from the literature) is the floor: a very
    calm driver never gets a more sensitive rule than the standard one;
  * the CEILING caps it: a driver who is already drowsy or impaired at start-up
    cannot push the thresholds up without limit (they "cannot become the new normal").

Windowed rules use windowed statistics: gaze uses the 5 s median of the yaw
(only a SUSTAINED deviation counts, so mirror checks do not raise it), droop uses
the 1 s median of the asymmetry, exactly like the rules themselves.

It also re-centres the baseline on the real driving posture (head pose, mouth /
eye asymmetry, open-eye level), which is more representative than the 6 s
calibration.

During learning the collapse rules stay ACTIVE (eyes closed 3 s, head drop,
both hands off, driver not visible); the other signs are only collected.
"""
from __future__ import annotations

import numpy as np


def robust(values) -> tuple[float, float]:
    """(median, robust SD = 1.4826 * MAD)."""
    v = np.asarray(values, dtype=float)
    med = float(np.median(v))
    return med, float(1.4826 * np.median(np.abs(v - med)))


def rolling_median(ts, vs, win: float, step: float = 1.0) -> np.ndarray:
    """Median of the values in each [t - win, t] window, every `step` seconds."""
    ts, vs = np.asarray(ts, float), np.asarray(vs, float)
    if len(ts) == 0:
        return np.array([])
    out = []
    for t in np.arange(ts[0] + win, ts[-1] + 1e-9, step):
        m = (ts > t - win) & (ts <= t)
        if m.sum() >= 3:
            out.append(np.median(vs[m]))
    return np.asarray(out)


def personal(level: float, sd: float, k: float, floor: float, ceiling: float) -> float:
    return float(min(ceiling, max(floor, level + k * sd)))


class DriverAdaptation:
    def __init__(self, cfg: dict, standard: dict | None = None):
        """standard: the config with the standard (literature) thresholds = the floors."""
        a = cfg["adaptation"]
        self.standard = standard if standard is not None else cfg
        self.a = a
        self.learn_s = float(a["learn_s"])
        self.k = float(a["k_sigma"])
        self.t0: float | None = None
        self.frames = 0
        self.face_frames = 0
        self.s: dict[str, list] = {k: [] for k in (
            "t", "rel_pitch", "rel_yaw", "combined", "mouth", "eye_asym", "ear_open", "perclos", "t_perclos")}
        self.blinks: dict[float, float] = {}   # blink end time -> duration (s)
        self.result: dict | None = None
        self.message = ""

    # ------------------------------------------------------------ collecting
    def update(self, t: float, m, rel_yaw: float, rel_pitch: float, combined_yaw: float,
               eyes_open: bool, eye_monitor) -> None:
        if self.t0 is None:
            self.t0 = t
        self.frames += 1
        if m is not None:
            self.face_frames += 1
            s = self.s
            s["t"].append(t)
            s["rel_pitch"].append(rel_pitch)
            s["rel_yaw"].append(rel_yaw)
            s["combined"].append(combined_yaw)
            s["mouth"].append(m.mouth_asym)
            s["eye_asym"].append(m.eye_asym if eyes_open else np.nan)
            if eyes_open:
                s["ear_open"].append(m.ear)
            if eye_monitor.perclos.coverage >= eye_monitor.c["perclos_min_coverage"]:
                s["perclos"].append(eye_monitor.perclos.fraction)
        for bt, dur in eye_monitor.blinks.events:   # completed normal blinks (last 60 s)
            self.blinks.setdefault(round(bt, 3), dur)

    def elapsed(self, t: float) -> float:
        return 0.0 if self.t0 is None else t - self.t0

    def progress(self, t: float) -> float:
        return min(1.0, self.elapsed(t) / self.learn_s)

    def ready(self, t: float) -> bool:
        """Learned long enough, with the face visible most of the time (extends up to 2x if not)."""
        el = self.elapsed(t)
        if el < self.learn_s:
            return False
        enough = self.frames > 0 and self.face_frames / self.frames >= self.a["min_face_ratio"]
        return enough or el >= 2 * self.learn_s

    # ------------------------------------------------------------- results
    def finish(self, cfg: dict, baseline) -> dict:
        """Compute the personal thresholds, write them into cfg (in place) and re-centre the baseline."""
        a, k, caps = self.a, self.k, self.a["ceilings"]
        s = {key: np.asarray(v, float) for key, v in self.s.items()}
        res: dict = {"learned_s": round(self.elapsed(s["t"][-1]) if len(s["t"]) else 0.0, 1),
                     "face_ratio": round(self.face_frames / max(self.frames, 1), 2), "changed": {}}
        if len(s["t"]) < 50:
            res["note"] = "too little face data - standard thresholds kept"
            self.result = res
            return res

        # --- re-centre the baseline on the real driving posture (bounded shifts)
        shift = {}
        dp = float(np.median(s["rel_pitch"]))
        dy = float(np.median(s["rel_yaw"]))
        if abs(dp) <= a["max_pose_shift_deg"]:
            baseline.pitch += dp
            shift["pitch"] = round(dp, 1)
        if abs(dy) <= a["max_pose_shift_deg"]:
            baseline.yaw += dy
            shift["yaw"] = round(dy, 1)
        rel_pitch, rel_yaw, comb = s["rel_pitch"] - shift.get("pitch", 0), s["rel_yaw"] - shift.get("yaw", 0), \
            s["combined"] - shift.get("yaw", 0)
        # head pitch shifts the measured mouth asymmetry a little: learn this driver's slope
        # (only if the head moved enough to measure it), then use pitch-corrected values like the rule
        slope = float(cfg["droop"].get("pitch_slope", 0.0))
        if np.std(rel_pitch) >= 2.0:
            fit = float(np.polyfit(rel_pitch, s["mouth"], 1)[0])
            slope = float(np.clip(fit, -a["max_pitch_slope"], a["max_pitch_slope"]))
        cfg["droop"]["pitch_slope"] = round(slope, 5)
        res["changed"]["droop.pitch_slope"] = {"standard": float(self.standard["droop"].get("pitch_slope", 0.0)),
                                               "personal": round(slope, 5), "normal": None, "sd": None}
        mouth_c = s["mouth"] - slope * rel_pitch
        mouth1 = rolling_median(s["t"], mouth_c, cfg["droop"]["smooth_s"])
        ok_eye = ~np.isnan(s["eye_asym"])
        eye1 = rolling_median(s["t"][ok_eye], s["eye_asym"][ok_eye], cfg["droop"]["smooth_s"])
        if len(mouth1):
            baseline.mouth_asym = float(np.median(mouth1))
            shift["mouth_asym"] = round(baseline.mouth_asym, 3)
        if len(eye1):
            baseline.eye_asym = float(np.median(eye1))
            shift["eye_asym"] = round(baseline.eye_asym, 3)
        if len(s["ear_open"]) >= 20:
            ear = float(np.median(s["ear_open"]))
            if 0.7 * baseline.ear_open <= ear <= 1.3 * baseline.ear_open:
                baseline.ear_open = ear
                shift["ear_open"] = round(ear, 3)
        res["baseline_shift"] = shift

        def setp(section: str, key: str, level: float, sd: float):
            std = float(self.standard[section][key])
            val = personal(level, sd, k, std, float(caps[section][key]))
            cfg[section][key] = round(val, 3)
            res["changed"][f"{section}.{key}"] = {"standard": std, "personal": round(val, 3),
                                                  "normal": round(level, 3), "sd": round(sd, 3)}

        # --- eyes
        if len(s["perclos"]) >= 30:
            setp("eyes", "perclos_alert", *robust(s["perclos"]))
        # --- head: how far the head dips in normal driving (downward = negative pitch)
        down = np.clip(-rel_pitch, 0, None)
        setp("nod", "down_deg", float(np.percentile(down, 99)), robust(down)[1])
        setp("nod", "head_drop_deg", float(np.percentile(down, 99)) + 10, robust(down)[1])
        # --- gaze: sustained (5 s median) yaw of normal driving
        win = cfg["gaze"]["sustain_s"]
        yaw5 = np.abs(rolling_median(s["t"], rel_yaw, win))
        comb5 = np.abs(rolling_median(s["t"], comb, win))
        if len(yaw5):
            setp("gaze", "head_deg", *robust(yaw5))
        if len(comb5):
            setp("gaze", "combined_deg", *robust(comb5))
        # --- droop: the largest 1 s asymmetry change of normal driving (talking, expressions):
        #     its 99th percentile becomes the threshold (sd 0: the percentile already covers the spread)
        if len(mouth1):
            setp("droop", "mouth_threshold", float(np.percentile(np.abs(mouth1 - baseline.mouth_asym), 99)), 0.0)
        if len(eye1):
            setp("droop", "eye_threshold", float(np.percentile(np.abs(eye1 - baseline.eye_asym), 99)), 0.0)
        self.result = res
        return res
