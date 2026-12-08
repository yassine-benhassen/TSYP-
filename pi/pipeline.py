"""The detection pipeline shared by live operation and the hypoglycemia replay.

Frames go in (data time), a proposal comes out once per second; the same object is
driven by the serial link live and by hypo_replay at 10x, so both use one code path.
"""

from __future__ import annotations

from cgproto import hostlink

from .config import Cfg
from .detector import Detector
from .events import FaceFrame, SensorFrame
from .fusion import Fusion
from .proposer import EVENT_CODES, Proposal, Proposer

AV_CAMERA = 1 << 0
AV_CAN = 1 << 6


class Pipeline:
    """Detector -> fusion -> proposer."""

    def __init__(self, cfg: Cfg) -> None:
        self.detector = Detector(cfg)
        self.fusion = Fusion(cfg)
        self.proposer = Proposer(cfg)
        self.last: Proposal | None = None
        self._t_signs = -1.0

    def feed(self, ev: SensorFrame | FaceFrame) -> Proposal | None:
        """Feed one frame; returns a new proposal when the per-second signs advance."""
        if isinstance(ev, SensorFrame):
            self.detector.on_sensor(ev)
        else:
            self.detector.on_face(ev)
        signs = self.detector.signs
        if signs.t <= self._t_signs:
            return None
        self._t_signs = signs.t
        self.last = self.proposer.update(signs, self.fusion(signs))
        return self.last


def to_wire(p: Proposal, seq: int, can_ok: bool) -> bytes:
    """Serialise a proposal into the host-link PROPOSAL payload."""
    s = p.signs
    bits = 0
    if s.face:
        bits |= hostlink.SIGN_FACE
        if s.face_side == "right":
            bits |= hostlink.SIGN_FACE_RIGHT
    bits |= hostlink.SIGN_GAZE if s.gaze else 0
    bits |= hostlink.SIGN_COLLAPSE if s.collapse else 0
    bits |= hostlink.SIGN_STEER if s.steer else 0
    bits |= hostlink.SIGN_EYE if s.eye else 0
    bits |= hostlink.SIGN_AUTONOMIC if (s.hr_up or s.gsr or s.tremor) else 0
    w = hostlink.Proposal()
    w.event = EVENT_CODES[p.event]
    w.state = p.state
    w.confidence = max(0, min(100, round(p.confidence * 100)))
    w.uncertain = 1 if p.uncertain else 0
    w.avail = (AV_CAMERA if s.avail.get("camera") else 0) | (AV_CAN if can_ok else 0)
    w.signs = bits
    w.seq = seq & 0xFF
    return hostlink.pack(w)
