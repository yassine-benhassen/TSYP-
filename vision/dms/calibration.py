"""Per-driver calibration.

Every face is a little asymmetric and the camera is never perfectly centred, so
all stroke / head-pose rules are measured RELATIVE to the driver's own neutral
baseline, recorded at start-up:

  phase 1 "neutral"      - look at the road, relaxed face (head angles, eye
                           opening, iris position, mouth & eye asymmetry)
  phase 2 "eyes_closed"  - close the eyes (EAR of a closed eye -> PERCLOS scale)

In "passive" mode (default) nothing is asked: phase 1 is the first few seconds of
normal driving, phase 2 is skipped (closed-eye level = a standard ratio of the open
level) and the 3 min learning (adaptation.py) re-centres everything on the real
driving posture.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .geometry import Measurements


@dataclass
class Baseline:
    yaw: float
    pitch: float
    roll: float
    ear_open: float
    ear_closed: float
    iris_h: float
    mouth_asym: float
    eye_asym: float
    wheel_roi: list | None = None  # optional per-mounting override of config arm.wheel_roi
    extra: dict = field(default_factory=dict)

    def save(self, path):
        Path(path).write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def load(cls, path):
        p = Path(path)
        if not p.exists():
            return None
        return cls(**json.loads(p.read_text()))


class Calibrator:
    def __init__(self, cfg: dict):
        c = cfg["calibration"]
        self.passive = c.get("mode", "guided") == "passive"
        self.neutral_s = c["neutral_s"]
        self.closed_s = c["eyes_closed_s"]
        self.settle_s = c["settle_s"]
        self.min_face_ratio = c["min_face_ratio"]
        self.max_yaw_std = c["max_yaw_std_deg"]
        if self.passive:   # no prompts: a short rough baseline from normal driving, refined by the learning
            p = c.get("passive", {})
            self.neutral_s = float(p.get("baseline_s", 5.0))
            self.closed_s = 0
            self.min_face_ratio = float(p.get("min_face_ratio", 0.5))
            self.max_yaw_std = float(p.get("max_yaw_std_deg", 15.0))
        self.default_closed_ratio = cfg["eyes"]["default_closed_ear_ratio"]
        self.reset()

    def reset(self):
        self.phase = "neutral"
        self.t0 = None
        self.samples: list[Measurements] = []
        self.closed: list[float] = []
        self.frames = 0
        self.face_frames = 0
        self.message = "Starting - drive normally" if self.passive else "Look straight at the road, relaxed face"
        self.result: Baseline | None = None
        self.failed_reason = ""

    @property
    def done(self) -> bool:
        return self.result is not None

    def progress(self, t: float) -> float:
        if self.t0 is None:
            return 0.0
        dur = self.neutral_s if self.phase == "neutral" else self.closed_s
        return min(1.0, (t - self.t0) / dur)

    def update(self, t: float, m: Measurements | None):
        if self.done:
            return
        if self.t0 is None:
            self.t0 = t
        el = t - self.t0
        if el >= self.settle_s:
            self.frames += 1
            if m is not None:
                self.face_frames += 1
                if self.phase == "neutral":
                    self.samples.append(m)
                else:
                    self.closed.append(m.ear)

        if self.phase == "neutral" and el >= self.neutral_s:
            if not self._check_neutral():
                self.reset()
                return
            if self.closed_s > 0:
                self.phase, self.t0, self.frames, self.face_frames = "eyes_closed", t, 0, 0
                self.message = "Now CLOSE your eyes"
            else:
                self._finish()
        elif self.phase == "eyes_closed" and el >= self.closed_s:
            self._finish()

    def _check_neutral(self) -> bool:
        if self.frames == 0 or self.face_frames / self.frames < self.min_face_ratio or len(self.samples) < 5:
            self.failed_reason = "face not visible enough - retrying"
        elif np.std([s.yaw for s in self.samples]) > self.max_yaw_std:
            self.failed_reason = "keep your head still - retrying"
        else:
            return True
        if not self.passive:
            print(f"[calibration] {self.failed_reason}")
        return False

    def _finish(self):
        med = lambda k: float(np.median([getattr(s, k) for s in self.samples]))  # noqa: E731
        ear_open = med("ear")
        ear_closed = float(np.median(self.closed)) if len(self.closed) >= 3 else None
        # a "closed" EAR that is not clearly smaller than open means the driver did not close the eyes
        if ear_closed is None or ear_closed > 0.7 * ear_open:
            ear_closed = self.default_closed_ratio * ear_open
        self.result = Baseline(
            yaw=med("yaw"), pitch=med("pitch"), roll=med("roll"),
            ear_open=ear_open, ear_closed=ear_closed,
            iris_h=med("iris_h"), mouth_asym=med("mouth_asym"), eye_asym=med("eye_asym"),
        )
        self.message = "Calibration done"
