"""Sign detectors (Table I starting thresholds) over the sensor and face streams."""

from __future__ import annotations

import math

import numpy as np

from .config import Cfg
from .events import FaceFrame, Signs, SensorFrame
from .signals import HeartRate, SteeringAngle, Smoother, Tremor, reversal_count
from .stats import Baseline, Held, Window, mann_kendall


class Detector:
    """Turns raw frames into signs; every threshold comes from config.signs."""

    def __init__(self, cfg: Cfg) -> None:
        s, b = cfg.signs, cfg.baseline
        self.s = s
        learn = float(b.learn_s)
        sm = b.sigma_min
        self.hr = HeartRate()
        self.steer = SteeringAngle(cfg.steering.column_axis, list(cfg.steering.plane_axes),
                                   float(cfg.steering.complementary_alpha))
        self.trem = Tremor()
        self.gsr_s = Smoother(2.0)
        self.grip = [Smoother(0.2), Smoother(0.2)]
        self.b_hr = Baseline(learn, sm.hr_bpm)
        self.b_gsr = Baseline(learn, sm.gsr)
        self.b_trem = Baseline(learn, sm.tremor)
        self.b_rev = Baseline(learn, sm.reversal)
        self.b_gap = Baseline(learn, sm.gap)
        self.b_grip = [Baseline(learn, 1.0), Baseline(learn, 1.0)]
        self.b_yaw = Baseline(learn, 2.0)
        self.b_pitch = Baseline(learn, 2.0)
        self.angles = Window(float(s.steer_window_s))
        self.rev_hist = Window(300.0)
        self.closed = Window(float(s.perclos_window_s))
        self.h_hr_up = Held(float(s.hr_hold_s))
        self.h_hr_down = Held(float(s.hr_hold_s))
        self.h_gsr = Held(float(s.gsr_hold_s))
        self.h_trem = Held(float(s.tremor_hold_s))
        self.h_face = Held(float(s.face_hold_s))
        self.h_arm = [Held(float(s.arm_hold_s)), Held(float(s.arm_hold_s))]
        self.h_gaze = Held(float(s.gaze_hold_s))
        self.h_eyes = Held(float(s.collapse_eyes_s))
        self.h_head = Held(float(s.collapse_head_s))
        self._t_sec = -1.0
        self._t_angle = -1.0
        self._last_face_t = -math.inf
        self._face: FaceFrame | None = None
        self._face_side: str | None = None
        self._face_now = self._gaze_now = self._collapse_now = False
        self._arm_off = [False, False]
        self._z: dict[str, float] = {"hr": 0.0, "gsr": 0.0, "tremor": 0.0, "steer": 0.0}
        self._trem_z_t = -math.inf
        self._sig = Signs(t=0.0)
        self._ecg_ok = False
        self._ads_ok = False
        self._imu_ok = False

    # ------------------------------------------------------------------ inputs

    def on_sensor(self, f: SensorFrame) -> None:
        """Feed one 125 Hz packet."""
        t = f.t
        self._ecg_ok = not f.lead_off
        self._ads_ok = f.ads_ok
        self._imu_ok = f.imu_ok
        if f.lead_off:
            self.hr.reset()
        else:
            self.hr.add(t - 0.004, float(f.ecg[0]))
            self.hr.add(t, float(f.ecg[1]))
        if f.ads_ok:
            self.gsr_s.add(t, float(f.gsr))
            drop = 1.0 - float(self.s.grip_drop_fraction)
            for h, raw in ((0, f.fsr_l), (1, f.fsr_r)):
                g = self.grip[h].add(t, float(raw))
                base = self.b_grip[h].median
                self._arm_off[h] = self.h_arm[h].update(t, base is not None and base > 0 and g < drop * base)
        else:
            self._arm_off = [False, False]
        if f.imu_ok:
            acc = np.asarray(f.acc, dtype=float)
            angle = self.steer.add(acc, np.asarray(f.gyr, dtype=float))
            if t - self._t_angle >= 0.1:
                self.angles.add(t, angle)
                self._t_angle = t
            ratio = self.trem.add(acc)
            if ratio is not None:
                self.b_trem.add(t, ratio)
                self._z["tremor"] = self.b_trem.z(ratio)
        if t - self._t_sec >= 1.0:
            self._t_sec = t
            self._per_second(t)

    def on_face(self, f: FaceFrame) -> None:
        """Feed one camera frame's features; continuous holds are evaluated per frame."""
        s = self.s
        self._face = f
        if not f.ok:
            for h in (self.h_face, self.h_gaze, self.h_eyes, self.h_head):
                h.update(f.t, False)
            self._face_now = self._gaze_now = self._collapse_now = False
            return
        self._last_face_t = f.t
        self.b_gap.add(f.t, f.gap)
        self.b_yaw.add(f.t, f.yaw)
        self.b_pitch.add(f.t, f.pitch)
        closed = f.ear < float(s.ear_closed)
        self.closed.add(f.t, 1.0 if closed else 0.0)

        fz = self.b_gap.z(f.gap)
        dgap = f.gap - (self.b_gap.median if self.b_gap.ready else f.gap)
        left = dgap >= float(s.face_gap_iod) and fz >= float(s.face_z)
        right = -dgap >= float(s.face_gap_iod) and fz <= -float(s.face_z)
        if left or right:
            self._face_side = "left" if left else "right"
        self._face_now = self.h_face.update(f.t, left or right)
        yaw0 = self.b_yaw.median if self.b_yaw.ready else 0.0
        self._gaze_now = self.h_gaze.update(f.t, abs(f.yaw - yaw0) >= float(s.gaze_deg))
        pitch0 = self.b_pitch.median if self.b_pitch.ready else 0.0
        eyes_shut = self.h_eyes.update(f.t, closed)
        head_drop = self.h_head.update(f.t, f.pitch - pitch0 >= float(s.collapse_head_deg))
        self._collapse_now = eyes_shut or head_drop

    # ---------------------------------------------------------------- per second

    def _per_second(self, t: float) -> None:
        s = self.s
        bpm = self.hr.bpm
        hr_valid = (self.hr.valid_since is not None and t - self.hr.valid_since >= float(s.hr_valid_s)
                    and math.isfinite(bpm))
        if hr_valid:
            self.b_hr.add(t, bpm)
        z_hr = self.b_hr.z(bpm) if hr_valid else 0.0
        delta = bpm - self.b_hr.median if hr_valid and self.b_hr.ready else 0.0
        self._z["hr"] = z_hr
        hr_up = self.h_hr_up.update(t, z_hr > float(s.hr_z) and delta >= float(s.hr_delta_bpm))
        hr_down = self.h_hr_down.update(t, z_hr < -float(s.hr_z) and -delta >= float(s.hr_delta_bpm))

        gsr_v = self.gsr_s.value if self._ads_ok and self.gsr_s.value is not None else float("nan")
        if math.isfinite(gsr_v):
            self.b_gsr.add(t, gsr_v)
        self._z["gsr"] = self.b_gsr.z(gsr_v)
        gsr = self.h_gsr.update(t, self._ads_ok and self._z["gsr"] > float(s.gsr_z))

        tremor = self.h_trem.update(t, self._imu_ok and self._z["tremor"] > float(s.tremor_z))

        angles = self.angles.values()
        steer = False
        steer_rising = False
        if self._imu_ok and self.angles.covered() >= 0.9 * float(s.steer_window_s):
            rev = float(reversal_count(angles, float(s.reversal_deg)))
            self.b_rev.add(t, rev)
            self.rev_hist.add(t, rev)
            self._z["steer"] = self.b_rev.z(rev)
            steer = self._z["steer"] > float(s.steer_z)
            hist = self.rev_hist.values()
            if self.b_rev.ready and len(hist) >= 30:
                zmk, p = mann_kendall(hist)
                steer_rising = zmk > 0 and p < 0.05

        grips = [g.value if g.value is not None else float("nan") for g in self.grip]
        arm_side = None
        arm = False
        if self._ads_ok:
            for h in (0, 1):
                self.b_grip[h].add(t, grips[h])
            if self._arm_off[0] != self._arm_off[1]:  # one-sided only
                arm = True
                arm_side = "left" if self._arm_off[0] else "right"

        cam = t - self._last_face_t <= 1.0 and self._face is not None and self._face.ok
        face = gaze = eye = collapse = False
        face_side = None
        if cam:
            face, gaze, collapse = self._face_now, self._gaze_now, self._collapse_now
            face_side = self._face_side if face else None
            if self.closed.covered() >= 0.9 * float(s.perclos_window_s):
                eye = float(self.closed.values().mean()) >= float(s.perclos)

        prev = self._sig
        sig = Signs(t=t, face=face, face_side=face_side, arm=arm, arm_side=arm_side, gaze=gaze,
                    collapse=collapse, steer=steer, steer_rising=steer_rising, eye=eye, hr_up=hr_up,
                    hr_down=hr_down, gsr=gsr, tremor=tremor)
        for name in sig.active():
            sig.onset[name] = prev.onset.get(name, t)
        sig.avail = {"camera": cam, "ecg": self._ecg_ok and hr_valid, "fsr": self._ads_ok,
                     "imu": self._imu_ok, "gsr": self._ads_ok}
        perclos = float(self.closed.values().mean()) if len(self.closed.items) else 0.0
        sig.values = {"hr": bpm, "gsr": gsr_v, "grip_l": grips[0], "grip_r": grips[1],
                      "angle": self.steer.angle, "perclos": perclos,
                      "gap": self._face.gap if self._face is not None else 0.0,
                      "z_hr": z_hr, "z_gsr": self._z["gsr"], "z_tremor": self._z["tremor"],
                      "z_steer": self._z["steer"]}
        self._sig = sig

    @property
    def signs(self) -> Signs:
        """Latest per-second sign snapshot."""
        return self._sig

    @property
    def baselines_ready(self) -> bool:
        """True once the personal baselines are frozen."""
        return self.b_hr.ready or self.b_rev.ready or self.b_gap.ready
