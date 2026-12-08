"""OpenCV dashboard: state banner, class, confidence, latency, 4 live graphs, status, log.

The camera preview is shown on the local screen only; nothing here is stored.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

STATE_NAMES = {0: "IDLE", 1: "WATCH", 2: "ADVISORY", 3: "VERIFY", 4: "VERIFY (COLLAPSE)",
               5: "RESPONSIVE", 6: "EMERGENCY - MRM"}
EVENT_NAMES = {"N": "normal", "H": "hypoglycemia", "S": "stroke-suspected", "F": "fatigue",
               "U": "unresponsive", "G": "gradual impairment", "I": "indeterminate"}
STATE_BGR = {0: (90, 140, 60), 1: (140, 120, 60), 2: (0, 170, 230), 3: (0, 120, 240),
             4: (0, 90, 230), 5: (0, 200, 200), 6: (30, 30, 210)}


@dataclass
class View:
    """Everything the dashboard shows, filled by the app each frame."""

    mode: str = "LIVE"
    sdm_state: int = 0
    event: str = "N"
    confidence: float = 0.0
    uncertain: bool = False
    pi_state: int = 0
    pi_reason: str = ""
    latency: str = ""
    ecu: str = "ECU: no data"
    security: str = "no session"
    psap: str = ""
    can: str = ""
    verify: str = ""
    log: list[str] = field(default_factory=list)
    preview: np.ndarray | None = None


class Trace:
    """Ring buffer of one signal."""

    def __init__(self, n: int) -> None:
        self.buf: deque[float] = deque(maxlen=n)

    def add(self, v: float) -> None:
        """Append one value (NaN allowed)."""
        self.buf.append(float(v))


class Dashboard:
    """Renders a View plus four traces into one OpenCV window."""

    def __init__(self, width: int, height: int) -> None:
        import cv2

        self.cv2 = cv2
        self.w, self.h = width, height
        self.ecg = Trace(1250)        # 5 s at 250 Hz
        self.grip_l = Trace(1250)     # 10 s at 125 Hz
        self.grip_r = Trace(1250)
        self.gsr = Trace(600)         # 60 s at 10 Hz
        self.angle = Trace(300)       # 30 s at 10 Hz
        cv2.namedWindow("CabinGuard-ADI", cv2.WINDOW_NORMAL)
        cv2.resizeWindow("CabinGuard-ADI", width, height)

    def _text(self, img: np.ndarray, s: str, x: int, y: int, scale: float = 0.6,
              color: tuple[int, int, int] = (230, 230, 230), thick: int = 1) -> None:
        self.cv2.putText(img, s, (x, y), self.cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, self.cv2.LINE_AA)

    def _graph(self, img: np.ndarray, x: int, y: int, w: int, h: int, title: str,
               traces: list[tuple[Trace, tuple[int, int, int]]], unit: str) -> None:
        cv2 = self.cv2
        cv2.rectangle(img, (x, y), (x + w, y + h), (70, 70, 70), 1)
        vals = np.concatenate([np.asarray(t.buf, dtype=float) for t, _ in traces if t.buf] or [np.zeros(1)])
        vals = vals[np.isfinite(vals)]
        lo, hi = (float(vals.min()), float(vals.max())) if len(vals) else (0.0, 1.0)
        if hi - lo < 1e-6:
            lo, hi = lo - 1.0, hi + 1.0
        for tr, color in traces:
            v = np.asarray(tr.buf, dtype=float)
            if len(v) < 2:
                continue
            xs = x + 5 + np.arange(len(v)) * (w - 10) / max(tr.buf.maxlen - 1, 1)  # type: ignore[operator]
            ys = y + h - 8 - (np.nan_to_num(v, nan=lo) - lo) / (hi - lo) * (h - 36)
            pts = np.stack([xs, ys], axis=1).astype(np.int32)
            cv2.polylines(img, [pts], False, color, 1, cv2.LINE_AA)
        last = traces[0][0].buf[-1] if traces[0][0].buf else float("nan")
        self._text(img, f"{title}  {last:.1f} {unit}", x + 6, y + 20, 0.55)

    def render(self, v: View) -> bool:
        """Draw one frame; returns False when the user pressed q."""
        cv2 = self.cv2
        img = np.full((self.h, self.w, 3), 25, np.uint8)
        color = STATE_BGR.get(v.sdm_state, (80, 80, 80))
        cv2.rectangle(img, (0, 0), (self.w, 78), color, -1)
        self._text(img, f"s{v.sdm_state} {STATE_NAMES.get(v.sdm_state, '?')}", 16, 50, 1.3, (255, 255, 255), 3)
        cls = EVENT_NAMES.get(v.event, v.event)
        self._text(img, f"class: {cls}   confidence {v.confidence:.2f}" + ("   UNCERTAIN" if v.uncertain else ""),
                   470, 32, 0.7, (255, 255, 255), 2)
        self._text(img, f"latency: {v.latency or '-'}", 470, 62, 0.65, (255, 255, 255), 2)
        self._text(img, v.mode, self.w - 330, 32, 0.6, (255, 255, 255), 2)
        self._text(img, f"Pi proposes s{v.pi_state}: {v.pi_reason}", 16, 104, 0.55)
        self._text(img, v.verify, 16, 128, 0.55)
        self._text(img, v.ecu, 16, 152, 0.55)
        self._text(img, v.security, 520, 104, 0.55)
        self._text(img, v.can, 520, 128, 0.55)
        self._text(img, v.psap, 520, 152, 0.55)
        gw, gh, gy = (self.w - 340) // 2 - 10, (self.h - 180) // 2 - 10, 170
        self._graph(img, 10, gy, gw, gh, "ECG", [(self.ecg, (80, 220, 80))], "counts")
        self._graph(img, 20 + gw, gy, gw, gh, "Grip L / R", [(self.grip_l, (255, 180, 60)),
                                                               (self.grip_r, (60, 180, 255))], "counts")
        self._graph(img, 10, gy + gh + 10, gw, gh, "GSR", [(self.gsr, (200, 120, 255))], "counts")
        self._graph(img, 20 + gw, gy + gh + 10, gw, gh, "Steering angle", [(self.angle, (240, 240, 120))], "deg")
        px = self.w - 330
        if v.preview is not None:
            small = cv2.resize(v.preview, (320, 240))
            img[170:410, px:px + 320] = cv2.cvtColor(small, cv2.COLOR_RGB2BGR)
        else:
            self._text(img, "camera: off", px + 10, 200)
        for i, line in enumerate(v.log[-10:]):
            self._text(img, line[-48:], px, 440 + 26 * i, 0.45, (200, 200, 200))
        cv2.imshow("CabinGuard-ADI", img)
        return (cv2.waitKey(1) & 0xFF) != ord("q")

    def close(self) -> None:
        """Close the window."""
        self.cv2.destroyAllWindows()
