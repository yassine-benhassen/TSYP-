"""Calibrated fusion of the signs into class probabilities (N, H, S, F).

The weights are set from the literature (config.fusion), NOT trained: no public dataset
combines these signals during hypoglycemia or stroke. The fused probability can only
BLOCK an escalation at the SDM gates (0.70 verify, 0.90 emergency); rules decide.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import Cfg
from .events import Signs

CLASSES = ("N", "H", "S", "F")
SOURCES = {"camera": ("face", "gaze", "eye"), "ecg": ("hr_up", "hr_down"), "fsr": ("arm",),
           "imu": ("steer", "tremor"), "gsr": ("gsr",)}


@dataclass(frozen=True)
class Fused:
    """Fusion output."""

    probs: dict[str, float]
    top: str
    uncertain: bool
    reason: str


class Fusion:
    """Logistic scores per class, softmax with temperature, uncertainty rules."""

    def __init__(self, cfg: Cfg) -> None:
        f = cfg.fusion
        self.t = float(f.temperature)
        self.bias = {c: float(f.bias.get(c, 0.0)) for c in CLASSES}
        self.w = {c: dict(f.weights.get(c, {})) for c in CLASSES}

    def __call__(self, s: Signs) -> Fused:
        """Fuse one sign snapshot."""
        x = {n: 1.0 if getattr(s, n) else 0.0 for n in
             ("face", "arm", "gaze", "steer", "eye", "hr_up", "hr_down", "gsr", "tremor")}
        scores = {c: self.bias[c] + sum(float(w) * x.get(k, 0.0) for k, w in self.w[c].items())
                  for c in CLASSES}
        m = max(scores.values())
        e = {c: math.exp((v - m) / self.t) for c, v in scores.items()}
        z = sum(e.values())
        probs = {c: v / z for c, v in e.items()}
        ranked = sorted(probs, key=probs.get, reverse=True)  # type: ignore[arg-type]
        top = ranked[0]
        missing = [src for src in SOURCES if not s.avail.get(src, False)]
        stroke_like = s.face or s.arm or s.gaze
        hypo_like = s.steer and s.eye
        reasons = []
        if probs[ranked[0]] - probs[ranked[1]] < 0.2:
            reasons.append("top-2 close")
        if len(missing) > len(SOURCES) / 2:
            reasons.append("most sources missing")
        if stroke_like and hypo_like:
            reasons.append("sources disagree")
        return Fused(probs, top, bool(reasons), ", ".join(reasons))
