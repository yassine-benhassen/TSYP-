"""One CV pipeline for every indicator.

Per frame:  camera frame -> face landmarks (once) -> measurements -> all face
indicators;  every Nth frame -> hand landmarks -> arm indicator.
Output: one JSON-ready state dict.

Two groups of indicators are produced. The CV module does NOT diagnose; it
reports signs, and the fusion module combines them with the other sensors:
  * "alertness" (hypoglycemia CV signs): PERCLOS, long eye
    closures, head nods / head drop. NOTE: on camera these look the same as
    drowsiness - the CGM / physiological sensors tell the two apart.
  * "stroke" (FAST-style signs): face droop, gaze deviation, one arm off wheel.
"""
from __future__ import annotations

import copy
import time

import cv2

from .adaptation import DriverAdaptation
from .assess import EpisodeTracker, QualityTracker, combine, evidence, stroke_sides_consistent
from .calibration import Baseline, Calibrator
from .config import resolve
from .features import ArmMonitor, DroopMonitor, EyeMonitor, GazeMonitor, NodMonitor
from .geometry import Measurements, measure
from .handzones import HandZoneCalibrator, HandZones, _crop_thumb
from .landmarks import FaceObs, FaceTracker, HandTracker
from .timers import LatchedAlert
from .turn_signal import TurnSignal


class DriverMonitor:
    def __init__(self, cfg: dict, baseline: Baseline | None = None, hands: bool | None = None):
        # cfg_default keeps the standard thresholds; self.cfg is this driver's copy (personal thresholds)
        self.cfg_default = cfg
        self.cfg = copy.deepcopy(cfg)
        self.learner: DriverAdaptation | None = None
        self.face_tracker = FaceTracker(resolve(cfg["models"]["face"]))
        use_hands = cfg["processing"]["hands_enabled"] if hands is None else hands
        # "landmarks": MediaPipe hand model + wheel_roi. "zones": appearance of two calibrated hand zones
        # (for a camera that sees only the bottom edge of the wheel rim, where the hand model fails).
        self.hand_method = cfg["arm"].get("method", "landmarks") if use_hands else None
        self.hand_tracker = HandTracker(resolve(cfg["models"]["hand"])) if self.hand_method == "landmarks" else None
        self.zones: HandZones | None = None
        self.hand_cal: HandZoneCalibrator | None = None
        self.hand_every = max(1, int(cfg["processing"]["hand_every_n_frames"]))
        self.turn = TurnSignal(cfg)
        self.calibrator = Calibrator(cfg)
        # passive: nothing is asked of the driver; the hand zones' normal look is learned while driving
        self.passive = self.calibrator.passive
        self.zone_samples: dict | None = None
        self.baseline = baseline
        if baseline is not None and self.hand_method == "zones":
            hz = baseline.extra.get("hand_zones")
            if hz:
                self.zones = HandZones.from_dict(hz, float(cfg["arm"].get("zone_unknown_factor", 2.0)))
            elif self.passive:
                baseline.extra.pop("adapted", None)       # zones are learned with the driver: learn again
            else:
                self.hand_cal = HandZoneCalibrator(cfg)   # face calibrated but hands not yet
        if baseline is not None and self.hand_cal is None:
            self._start_adaptation(baseline)
        self._reset_monitors()
        self.frame_idx = 0
        self.face_last_t: float | None = None
        self.t_start: float | None = None
        self.quality = QualityTracker()
        self.fps = 0.0
        self._fps_t = time.monotonic()
        self._fps_n = 0
        # for the UI
        self.face: FaceObs | None = None
        self.m: Measurements | None = None
        self.hands: list = []

    # ------------------------------------------------------------------ setup
    def _reset_monitors(self):
        cfg = self.cfg
        self.eyes, self.nod = EyeMonitor(cfg), NodMonitor(cfg)
        self.gaze, self.droop, self.arm = GazeMonitor(cfg), DroopMonitor(cfg), ArmMonitor(cfg)
        hold = cfg["alerts"]["hold_s"]
        self.latch = {k: LatchedAlert(hold) for k in ("alertness", "stroke")}
        self.episodes = {k: EpisodeTracker() for k in ("alertness", "stroke")}

    def start_calibration(self):
        self.calibrator.reset()
        self.hand_cal = None
        self.learner = None
        if self.passive:
            self.zones = None          # new driver: hand zones are learned again
        self.baseline_prev = self.baseline
        self.baseline = None

    def start_hand_calibration(self):
        """Redo only the hand zones (same driver): the learned personal thresholds are kept."""
        if self.hand_method == "zones":
            self.hand_cal = HandZoneCalibrator(self.cfg)
            self._hands_only = True

    @property
    def calibrating(self) -> bool:
        return self.baseline is None or self.hand_cal is not None

    @property
    def active_calibrator(self):
        return self.calibrator if self.baseline is None else (self.hand_cal or self.calibrator)

    def _finish_calibration(self, b: Baseline):
        b.extra.pop("adapted", None)            # new calibration = new driver: learn again
        self._start_adaptation(b)
        self.on_calibrated(b)

    def _start_adaptation(self, b: Baseline):
        """Apply saved personal thresholds, or start learning this driver's normal driving."""
        self.cfg = copy.deepcopy(self.cfg_default)
        self.learner = None
        saved = b.extra.get("adapted")
        if saved:
            for sec, vals in saved["thresholds"].items():
                self.cfg[sec].update(vals)
        elif self.cfg["adaptation"]["enabled"]:
            self.learner = DriverAdaptation(self.cfg, self.cfg_default)
        self._start_zone_learning()
        self._reset_monitors()

    def _passive_zone_sides(self) -> dict:
        """Passive + zones: the fixed zones (config arm.hand_zones) whose normal look must be learned."""
        if not (self.passive and self.hand_method == "zones" and self.learner is not None):
            return {}
        fixed = self.cfg["arm"].get("hand_zones") or {}
        return {s: tuple(z) for s, z in fixed.items() if z}

    def _start_zone_learning(self):
        sides = self._passive_zone_sides()
        self.zone_samples = {s: [] for s in sides} if sides else None
        if sides:
            self.zones = None

    def _finish_zone_learning(self):
        if not self.zone_samples:
            return
        ca, sides = self.cfg["arm"], self._passive_zone_sides()
        thumbs = {s: v for s, v in self.zone_samples.items() if len(v) >= 30}
        self.zone_samples = None
        if not thumbs:
            print("[adaptation] hand zones: too few frames - hands stay unknown", flush=True)
            return
        hz = HandZones.learn_normal({s: sides[s] for s in thumbs}, thumbs,
                                    float(ca.get("zone_k", 4.0)), float(ca.get("zone_min_thr", 12.0)))
        max_thr = float(ca.get("zone_max_thr", 40.0))
        bad = [s for s, v in hz.thr.items() if v > max_thr]
        for s in bad:   # unstable zone: unknown (honest) rather than a limit that is never reached
            print(f"[adaptation] {s} hand zone unstable while learning (limit {hz.thr[s]:.0f} > {max_thr:.0f}: "
                  "camera moved or hand rarely there) - that hand stays unknown; press c / restart to relearn",
                  flush=True)
            for d in (hz.zones, hz.on, hz.thr):
                d.pop(s, None)
        if not hz.zones:
            return
        self.zones = hz
        self.baseline.extra["hand_zones"] = self.zones.to_dict()
        print("[adaptation] hand zones learned: " + ", ".join(
            f"{s} off above {v:.1f}" for s, v in self.zones.thr.items()), flush=True)

    @property
    def learning(self) -> bool:
        return self.learner is not None

    def _finish_adaptation(self, t: float):
        b = self.baseline
        res = self.learner.finish(self.cfg, b)
        if "note" in res:  # driver hardly visible: do not save an empty profile, learn again
            print(f"[adaptation] {res['note']} - learning again", flush=True)
            self.learner = DriverAdaptation(self.cfg, self.cfg_default)
            self._start_zone_learning()
            return
        self._finish_zone_learning()
        thresholds: dict = {}
        for name, v in res["changed"].items():
            sec, key = name.split(".")
            thresholds.setdefault(sec, {})[key] = v["personal"]
        b.extra["adapted"] = {"thresholds": thresholds, "report": res}
        self.learner = None
        print(f"[adaptation] personal thresholds after {res['learned_s']:.0f} s: "
              + ", ".join(f"{k} {v['standard']}->{v['personal']}" for k, v in res["changed"].items()), flush=True)
        self.on_calibrated(b)

    def wheel_roi_px(self, w: int, h: int):
        roi = (self.baseline.wheel_roi if self.baseline and self.baseline.wheel_roi else None) \
            or self.cfg["arm"]["wheel_roi"]
        x1, y1, x2, y2 = roi
        return (x1 * w, y1 * h, x2 * w, y2 * h)

    # -------------------------------------------------------------- per frame
    def process(self, frame_bgr, t: float) -> dict:
        """Run every indicator on one frame. Adds `proc_ms`: the CV processing time."""
        t0 = time.perf_counter()
        st = self._process(frame_bgr, t)
        st["proc_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return st

    def _process(self, frame_bgr, t: float) -> dict:
        h, w = frame_bgr.shape[:2]
        if self.t_start is None:
            self.t_start = t
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        self.face = self.face_tracker.process(rgb, t)
        self.m = measure(self.face) if self.face is not None else None
        signal = self.turn.update(t)

        hands_ran = False
        if self.hand_tracker is not None and self.frame_idx % self.hand_every == 0:
            self.hands = self.hand_tracker.process(rgb, t)
            hands_ran = True
        self.frame_idx += 1
        self._tick_fps()
        self.quality.add(t, self.m is not None)

        if self.baseline is None:
            self.calibrator.update(t, self.m)
            if self.calibrator.done:
                b = self.calibrator.result
                prev = getattr(self, "baseline_prev", None)
                if prev is not None and prev.wheel_roi:
                    b.wheel_roi = prev.wheel_roi  # keep a wheel region drawn earlier
                self.baseline = b
                if self.hand_method == "zones" and not self.passive:
                    self.hand_cal = HandZoneCalibrator(self.cfg)   # next: learn the hand zones
                else:
                    self._finish_calibration(b)
            return self._state(t, signal, calibrating=True)
        if self.hand_cal is not None:
            self.hand_cal.update(t, frame_bgr)
            if self.hand_cal.done:
                self.zones = self.hand_cal.result
                self.baseline.extra["hand_zones"] = self.zones.to_dict()
                self.hand_cal = None
                if getattr(self, "_hands_only", False):
                    self._hands_only = False
                    self.on_calibrated(self.baseline)       # same driver: keep what was learned
                else:
                    self._finish_calibration(self.baseline)
            return self._state(t, signal, calibrating=True)

        b = self.baseline
        if self.m is not None:
            m = self.m
            self.face_last_t = t
            rel_yaw, rel_pitch = m.yaw - b.yaw, m.pitch - b.pitch
            eye_state = self.eyes.update(t, m.ear, b.ear_open, b.ear_closed)
            eyes_open = eye_state["closure"] < 0.4
            self.nod.update(t, rel_pitch)
            eye_yaw = self.gaze.eye_yaw(m.iris_h, b.iris_h) if eyes_open else None
            self.gaze.update(t, rel_yaw, eye_yaw, signal, self.turn.last_active_t)
            self.droop.update(t, m.mouth_asym, m.eye_asym, b.mouth_asym, b.eye_asym,
                              rel_yaw, rel_pitch, eyes_open)
            if self.learner is not None:
                self.learner.update(t, m, rel_yaw, rel_pitch, self.gaze.combined, eyes_open, self.eyes)
        else:
            self.eyes.face_lost()
            self.nod.face_lost(t)
            self.droop.face_lost(t)
            lost_for = t - self.face_last_t if self.face_last_t is not None else 1e9
            if lost_for > self.cfg["processing"]["face_lost_reset_s"]:
                self.gaze.face_lost(t)
            if self.learner is not None:
                self.learner.update(t, None, 0.0, 0.0, 0.0, False, self.eyes)

        if self.zone_samples is not None and self.m is not None:   # passive: learn the zones' normal look
            for side, zone in self._passive_zone_sides().items():
                self.zone_samples[side].append(_crop_thumb(frame_bgr, zone))

        face_ok = self.face_last_t is not None and t - self.face_last_t <= self.cfg["processing"]["face_lost_reset_s"]
        if not face_ok:
            # driver not visible (blocked camera, out of the seat): the hand timers must not keep running,
            # otherwise a hands-off alert fires the moment the face comes back, with a false long delay
            self.arm.timer.update(False, t)
            self.arm.both_timer.update(False, t)
        elif hands_ran:
            face_cx = self.m.face_cx if self.m is not None else w / 2
            self.arm.update(t, self.hands, face_cx, self.wheel_roi_px(w, h))
        elif self.zones is not None:
            z = self.zones.classify(frame_bgr)
            self.arm.update_flags(t, z.get("left", {}).get("on"), z.get("right", {}).get("on"))

        st = self._state(t, signal)
        if self.learner is not None and self.learner.ready(t):
            self._finish_adaptation(t)
        return st

    def on_calibrated(self, b: Baseline):
        """Hook (main.py saves the baseline to disk)."""

    def _tick_fps(self):
        self._fps_n += 1
        now = time.monotonic()
        if now - self._fps_t >= 1.0:
            self.fps = self._fps_n / (now - self._fps_t)
            self._fps_t, self._fps_n = now, 0

    # ----------------------------------------------------------------- output
    def _state(self, t: float, signal, calibrating: bool = False) -> dict:
        m = self.m
        st = {
            "t": round(t, 3),
            "fps": round(self.fps, 1),
            "face": m is not None,
            "status": "calibrating" if calibrating else "ok",
            "turn_signal": signal,
            "head": None if m is None else {"yaw": round(m.yaw, 1), "pitch": round(m.pitch, 1),
                                            "roll": round(m.roll, 1)},
        }
        if calibrating:
            cal = self.active_calibrator
            st["calibrating"] = {"phase": cal.phase, "message": cal.message,
                                 "progress": round(cal.progress(t), 2)}
            return st

        eyes, nod = self.eyes.state(t), self.nod.state(t)
        gaze, droop, arm = self.gaze.state(t), self.droop.state(t), self.arm.state(t)
        cfg = self.cfg

        # ---- data quality and status (missing data is UNKNOWN, never "normal")
        qc = cfg["confidence"]
        face_ratio, data_fps = self.quality.face_ratio(), self.quality.fps()
        if data_fps is None:  # less than 1 s of data: do not judge the frame rate yet
            data_fps = qc["min_fps"]
        quality = face_ratio * min(1.0, data_fps / qc["min_fps"])
        since = self.face_last_t if self.face_last_t is not None else self.t_start
        missing_s = 0.0 if m is not None else t - since
        face_valid = missing_s <= cfg["processing"]["face_lost_reset_s"]
        # while the hand zones are still being learned the hands are not judged yet (not a fault)
        hands_valid = self.hand_method is None or arm["valid"] or self.zone_samples is not None
        if not face_valid:
            status = "face_missing"
        elif data_fps < qc["min_fps"] * 0.5:
            status = "low_fps"
        elif not hands_valid:
            status = "hands_unknown"
        else:
            status = "ok"
        learning = self.learner is not None
        if learning and status == "ok":
            status = "learning"
        st["status"] = status
        if learning:
            st["learning"] = {"progress": round(self.learner.progress(t), 2),
                              "remaining_s": round(max(0.0, self.learner.learn_s - self.learner.elapsed(t)), 1)}
        st["driver_not_visible"] = {"missing_s": round(missing_s, 2),
                                    "alert": missing_s >= cfg["processing"]["face_missing_alert_s"]}

        # ---- alertness (hypoglycemia CV signs)
        alert_signs = [k for k, on in (
            ("perclos", eyes["perclos_alert"]),
            ("eyes_closed", eyes["eyes_closed_alert"]),
            ("sleep", eyes["sleep_alert"]),
            ("head_nods", nod["nod_alert"]),
            ("head_down", nod["head_down_alert"]),
        ) if on]
        if learning:  # while learning the driver, only the collapse rules are active
            alert_signs = [k for k in alert_signs if k in ("sleep", "head_down")]
        # eyes closed >= sleep_s (3 s) or a deep head drop for seconds: immediate alert on its own.
        # A shorter closure (microsleep, 1.5 s) is a sign that needs a second sign.
        immediate = eyes["sleep_alert"] or nod["head_down_alert"]
        a_level = 2 if (len(alert_signs) >= 2 or immediate) else (1 if alert_signs else 0)
        a_latched = self.latch["alertness"].update(a_level == 2, t)
        ce, cn = cfg["eyes"], cfg["nod"]
        g = 0.0 if learning else 1.0   # sign gate: 0 while learning
        a_conf = combine([
            (0.6 * g, evidence(eyes["perclos"], ce["perclos_alert"]) if eyes["perclos_valid"] else 0.0),
            (0.5 * g, evidence(nod["nods_per_min"], cn["alert_per_min"])),
            (0.6 * g, evidence(eyes["eyes_closed_s"], ce["long_closure_s"])),
            (0.9, evidence(eyes["eyes_closed_s"], ce["sleep_s"])),
            (0.9, evidence(nod["head_down_s"], cn["head_down_s"])),
        ]) * quality
        self.episodes["alertness"].update(t, a_level == 2, alert_signs, {
            "eyes_closed": self.eyes.closing_since, "sleep": self.eyes.closing_since,
            "head_down": self.nod.drop_since})

        # ---- stroke (FAST-style signs)
        # Hand signs only count while the face is tracked: with no face AND no hands the camera may be
        # blocked or dark. A driver out of view is reported as "driver_not_visible", never as a stroke.
        arm_one = arm["alert"] and face_valid
        arm_both = arm["both_off_alert"] and face_valid
        stroke_signs = [k for k, on in (("face_droop", droop["alert"]), ("gaze_deviation", gaze["alert"]),
                                        ("arm", arm_one), ("both_hands_off", arm_both)) if on]
        if learning:  # only "both hands off" (collapse) is active while learning
            stroke_signs = [k for k in stroke_signs if k == "both_hands_off"]
            droop_on = gaze_on = arm_one = False
        else:
            droop_on, gaze_on = droop["alert"], gaze["alert"]
        sides = {s for s in (droop["side"] if droop_on else None,
                             gaze["side"] if gaze_on else None,
                             arm["off_side"] if arm_one else None) if s}
        n_min = cfg["alerts"]["stroke_min_signs"]
        # Face droop is the priority stroke sign and both hands off is critical: each gives an ALERT by
        # itself. Otherwise FAST logic: >= n_min signs together.
        critical = (droop["alone_alert"] and not learning) or arm_both
        s_level = 2 if (len(stroke_signs) >= n_min or critical) else (1 if stroke_signs else 0)
        s_latched = self.latch["stroke"].update(s_level == 2, t)
        cd, cg, ca = cfg["droop"], cfg["gaze"], cfg["arm"]
        consistent = stroke_sides_consistent(droop["side"] if droop_on else None,
                                             arm["off_side"] if arm_one else None,
                                             gaze["side"] if gaze_on else None)
        s_conf = combine([
            ((0.9 if droop["alone_alert"] else 0.7) * g, evidence(droop["held_s"], cd["sustain_s"])),
            (0.6 * g, evidence(gaze["deviated_s"], cg["sustain_s"])),
            (0.5 * g, evidence(arm["off_s"], ca["off_s"]) if face_valid else 0.0),
            (0.9, evidence(arm["both_off_s"], ca["both_off_s"]) if face_valid else 0.0),
        ]) * quality * (1.0 if consistent else qc["side_conflict_factor"])
        self.episodes["stroke"].update(t, s_level == 2, stroke_signs, {
            "face_droop": self.droop.timer.start, "gaze_deviation": self.gaze.timer.start,
            "arm": self.arm.timer.start, "both_hands_off": self.arm.both_timer.start})

        uncertain_q = quality < qc["uncertain_below"]
        st.update({
            "eyes": eyes,
            "nod": nod,
            "gaze": gaze,
            "droop": droop,
            "arm": dict(arm, zones=self.zones.last) if self.zones is not None else arm,
            "alertness": {"level": max(a_level, 2 if a_latched else 0), "signs": alert_signs,
                          "confidence": round(a_conf, 2), "quality": round(quality, 2),
                          "valid": face_valid, "uncertain": uncertain_q or not face_valid,
                          "last_alert": self.episodes["alertness"].last},
            "stroke": {"level": max(s_level, 2 if s_latched else 0), "signs": stroke_signs,
                       "sides": sorted(sides), "sides_consistent": consistent,
                       "confidence": round(s_conf, 2), "quality": round(quality, 2),
                       "valid": face_valid, "uncertain": uncertain_q or not face_valid or not consistent,
                       "last_alert": self.episodes["stroke"].last},
        })
        return st

    def fault_state(self, t: float, reason: str, silent_s: float) -> dict:
        """Heartbeat published while the camera delivers no frames. Every sign is unknown."""
        unknown = {"level": None, "signs": [], "confidence": 0.0, "quality": 0.0,
                   "valid": False, "uncertain": True}
        return {"t": round(t, 3), "status": "camera_fault", "fault": reason,
                "camera_silent_s": round(silent_s, 2), "face": False,
                "alertness": dict(unknown), "stroke": dict(unknown)}

    def close(self):
        self.face_tracker.close()
        if self.hand_tracker:
            self.hand_tracker.close()
