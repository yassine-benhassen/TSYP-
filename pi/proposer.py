"""Escalation rules on the Pi side: they PROPOSE a state (s0..s4) to the SDM.

The SDM owns the safety state, the gates and the verification; s5 and s6 can only come
from the SDM. Rules (design values from config.proposer):

- Collapse (eyes closed >= 2 s or head drop): s4, event U, no model gate.
- Stroke: a face sign alone, or a camera sign plus a non-camera sign, starts
  verification at once (s3, event S). An arm or gaze sign alone only watches (s1).
- Hypoglycemia: two autonomic signs held 120 s -> silent watch (s1), which halves the
  later persistence; a steering AND an eye sign held 60 s -> advisory (s2); 120 s more
  plus a corroborator (autonomic sign, rising steering trend, or no recovery 30 s after
  the advisory) -> verification (s3). Heart rate rising / sweating -> H, falling heart
  rate without sweating -> F (advisory only), otherwise G (gradual, same response as H).
  Uncertain fusion output doubles the persistence.
- No sign for clear_s -> s0.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Cfg
from .events import Signs
from .fusion import Fused
from .stats import Held

EVENT_CODES = {"N": 0, "H": 1, "S": 2, "F": 3, "U": 4, "G": 5, "I": 6}


@dataclass
class Proposal:
    """What the Pi proposes to the SDM, with its explanation."""

    t: float
    event: str
    state: int
    confidence: float
    uncertain: bool
    signs: Signs
    reason: str = ""
    onset: float | None = None
    probs: dict[str, float] = field(default_factory=dict)


class Proposer:
    """Stateful escalation rules."""

    def __init__(self, cfg: Cfg) -> None:
        p = cfg.proposer
        self.cfg = p
        self.state = 0
        self.event = "N"
        self.reason = ""
        self.onset: float | None = None
        self.t_state = 0.0
        self.t_adv: float | None = None
        self.watch = Held(float(p.watch_autonomic_s))
        self.adv_since: float | None = None
        self.quiet = Held(float(p.clear_s))

    def _go(self, t: float, state: int, event: str, reason: str, onset: float | None) -> None:
        if state != self.state or event != self.event:
            self.state, self.event, self.t_state = state, event, t
            self.reason = reason
            if state == 0:
                self.onset = None
                self.t_adv = None
            elif self.onset is None or onset is not None and onset < self.onset:
                self.onset = onset

    @staticmethod
    def _first(s: Signs, names: list[str]) -> float | None:
        times = [s.onset[n] for n in names if n in s.onset]
        return min(times) if times else None

    def update(self, s: Signs, fused: Fused) -> Proposal:
        """Apply the rules to one sign snapshot."""
        t = s.t
        p = self.cfg
        autonomic = sum([s.hr_up, s.gsr, s.tremor])
        watching = self.watch.update(t, autonomic >= 2)
        factor = (0.5 if watching else 1.0) * (2.0 if fused.uncertain else 1.0)

        adv_cond = s.steer and s.eye
        if adv_cond:
            self.adv_since = t if self.adv_since is None else self.adv_since
        else:
            self.adv_since = None
        any_sign = bool(s.active())
        quiet = self.quiet.update(t, not any_sign)

        if s.collapse:
            self._go(t, 4, "U", "collapse sign", self._first(s, ["collapse"]))
        elif s.face:
            why = "face droop" + (" + one hand off" if s.arm else "") + (" + gaze" if s.gaze else "")
            self._go(t, 3, "S", why, self._first(s, ["face", "arm", "gaze"]))
        elif s.gaze and s.arm:
            self._go(t, 3, "S", "gaze + one hand off", self._first(s, ["gaze", "arm"]))
        elif self.adv_since is not None and t - self.adv_since >= float(p.advisory_s) * factor:
            if s.hr_down and not s.gsr:
                ev = "F"
            elif s.hr_up or s.gsr:
                ev = "H"
            else:
                ev = "G"
            onset = self._first(s, ["steer", "eye"])
            if self.state < 2 or (self.state == 2 and self.event != ev):
                self._go(t, 2, ev, "steering + eye signs", onset)
                self.t_adv = t
            corroborated = autonomic > 0 or s.steer_rising or (
                self.t_adv is not None and t - self.t_adv >= float(p.no_recovery_s))
            if (ev in ("H", "G") and self.state == 2 and self.t_adv is not None
                    and t - self.t_adv >= float(p.verify_extra_s) * factor and corroborated):
                self._go(t, 3, ev, "advisory held + corroborator", onset)
        elif (s.arm or s.gaze or watching) and self.state == 0:
            self._go(t, 1, "S" if (s.arm or s.gaze) else "H", "watch", self._first(s, s.active()))
        elif quiet and self.state != 0:
            self._go(t, 0, "N", "no sign", None)

        ev = self.event
        if ev == "U":
            conf = 1.0  # the collapse rule is not gated by the model
        elif ev == "G":
            conf = max(fused.probs["H"], fused.probs["F"])
        else:
            conf = fused.probs.get(ev, 0.0)
        return Proposal(t, ev, self.state, conf, fused.uncertain, s, self.reason, self.onset, fused.probs)
