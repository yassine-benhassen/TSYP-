"""Hands-on-wheel detection by appearance ("hand zones").

Used when the camera sees the steering-wheel rim only at the bottom edge of the
image: the hands are cut off there and the MediaPipe hand model cannot find them.

Calibration (after the face calibration):
  1. "hands_on"  - hold the wheel like driving   -> mean image A
  2. "hands_off" - hands in the lap               -> mean image B
The pixels that change between A and B are where the hands rest. The image is
split in two halves: the image-LEFT half holds the driver's RIGHT hand (camera
not mirrored). In each half the strongest changed region becomes that hand's
zone, and the zone's look with and without the hand is stored as two small
references.

At run time each zone (a small Lab-colour thumbnail) is projected onto the
line from its "no hand" look to its "hand" look: the position along the line
is the on-score (>= 0.5 = hand on). If the zone is far from that line - it
looks like neither (lighting changed, something blocks it) - the hand is
UNKNOWN, never "off".

Zones can also be fixed by hand in config.yaml (arm.hand_zones); then only the
two references are learned.
"""
from __future__ import annotations

import cv2
import numpy as np

THUMB = 16          # zone thumbnail size (pixels) for the comparison
WORK_W = 160        # working width for finding the zones


def _lab(img_bgr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)


def _crop_thumb(img_bgr: np.ndarray, zone) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    x1, y1, x2, y2 = zone
    c = img_bgr[int(y1 * h):max(int(y2 * h), int(y1 * h) + 1), int(x1 * w):max(int(x2 * w), int(x1 * w) + 1)]
    return _lab(cv2.resize(c, (THUMB, THUMB), interpolation=cv2.INTER_AREA))


class HandZones:
    """Classifies each hand zone as on / off / unknown.

    Two kinds of zone:
      * two references (guided calibration: hands on AND hands off) -> projection rule;
      * one reference (passive learning: only the NORMAL look, hand on the wheel most of the
        time) -> distance rule: off when the zone differs from its normal look by more than
        `thr` (median + k robust SD of the distances seen while learning).
    """

    def __init__(self, zones: dict, refs_on: dict, refs_off: dict | None = None, unknown_factor: float = 2.0,
                 thr: dict | None = None):
        self.zones = zones            # side -> (x1, y1, x2, y2) fractions; side = driver's "right" / "left"
        self.on = {k: np.asarray(v, np.float32) for k, v in refs_on.items()}
        self.off = {k: np.asarray(v, np.float32) for k, v in (refs_off or {}).items()}
        self.thr = dict(thr or {})
        self.unknown_factor = unknown_factor
        self.last: dict = {}          # side -> {"on": bool | None, "score": float}

    @staticmethod
    def distance(thumb: np.ndarray, ref: np.ndarray) -> float:
        return float(np.linalg.norm(thumb.ravel() - ref.ravel())) / np.sqrt(ref.size)

    def classify(self, frame_bgr: np.ndarray) -> dict:
        out = {}
        for side, zone in self.zones.items():
            cur = _crop_thumb(frame_bgr, zone)
            if side not in self.off:       # one reference: distance from the normal look
                d, thr = self.distance(cur, self.on[side]), self.thr[side]
                out[side] = {"on": bool(d <= thr), "score": round(max(0.0, 1.0 - d / (2 * thr)), 2),
                             "distance": round(d, 1)}
                continue
            # two references: project onto the line off-reference -> on-reference. score = position on
            # that line; residual = distance from it (looks like neither: blocked / light) -> unknown
            cur, on, off = cur.ravel(), self.on[side].ravel(), self.off[side].ravel()
            axis = on - off
            sep2 = float(axis @ axis) + 1e-6
            proj = float((cur - off) @ axis) / sep2
            residual = float(np.linalg.norm(cur - (off + proj * axis))) / np.sqrt(sep2)
            score = min(1.0, max(0.0, proj))
            known = residual <= self.unknown_factor * 0.5 and -0.5 <= proj <= 1.5
            out[side] = {"on": (score >= 0.5) if known else None, "score": round(score, 2),
                         "residual": round(residual, 2)}
        self.last = out
        return out

    @classmethod
    def learn_normal(cls, zones: dict, thumbs: dict, k: float, min_thr: float) -> "HandZones":
        """Passive learning of each zone's "hand on" look from normal driving.

        The hands are on the wheel MOST of the time, but not always (steering, gear, phone), so the
        samples are split at their natural gap (Otsu on the distance to the current reference,
        repeated): the bigger group is "hand on". If the other group is clearly apart (real "off"
        moments were seen) the limit is half-way between the two groups; otherwise (hands on all the
        time) it is median + k x spread, the spread taken from the closer half of the samples only, so
        hand movements on the wheel do not inflate it. Pi data: 97-100 % of frames right, on and off.
        """
        refs, thr = {}, {}
        for side, ts in thumbs.items():
            refs[side], thr[side] = _learn_one(np.asarray(ts, np.float32), k, min_thr)
        return cls({s: zones[s] for s in refs}, refs, None, thr=thr)

    def to_dict(self) -> dict:
        return {"zones": {k: [round(float(x), 4) for x in v] for k, v in self.zones.items()},
                "on": {k: np.round(v, 1).tolist() for k, v in self.on.items()},
                "off": {k: np.round(v, 1).tolist() for k, v in self.off.items()},
                "thr": {k: round(float(v), 2) for k, v in self.thr.items()}}

    @classmethod
    def from_dict(cls, d: dict, unknown_factor: float = 2.0) -> "HandZones":
        return cls({k: tuple(v) for k, v in d["zones"].items()}, d["on"], d.get("off"), unknown_factor,
                   d.get("thr"))


def _dists(th: np.ndarray, ref: np.ndarray) -> np.ndarray:
    return np.sqrt(((th - ref) ** 2).reshape(len(th), -1).mean(1))


def _otsu(v: np.ndarray) -> float:
    """Cut that best splits v into two groups (each >= 5 % of the samples)."""
    v = np.sort(v)
    n, best, cut = len(v), -1.0, float(v[-1])
    for i in range(max(1, int(0.05 * n)), max(2, int(0.95 * n))):
        a, b = v[:i], v[i:]
        score = len(a) * len(b) * (a.mean() - b.mean()) ** 2
        if score > best:
            best, cut = score, float(v[i - 1] + v[i]) / 2
    return cut


def _learn_one(th: np.ndarray, k: float, min_thr: float):
    ref = np.median(th, axis=0)
    on = np.ones(len(th), bool)
    for _ in range(5):
        d = _dists(th, ref)
        on = d <= _otsu(d)
        if on.sum() < len(on) / 2:
            on = ~on
        ref = np.median(th[on], axis=0)
    d = _dists(th, ref)
    d_on, d_off = d[on], d[~on]
    if (len(d_off) >= 10 and np.percentile(d_off, 5) > np.percentile(d_on, 95)
            and np.median(d_off) > 1.5 * np.percentile(d_on, 95)):          # two clear groups
        t = (np.percentile(d_on, 95) + np.percentile(d_off, 5)) / 2
    else:                                                                  # one group
        p10, med = np.percentile(d, [10, 50])
        t = med + k * (med - p10) / 1.2816
    return ref, max(min_thr, float(t))


def find_zones(mean_on: np.ndarray, mean_off: np.ndarray, min_y: float = 0.4, min_area: float = 0.004):
    """Zones (fractions) where the two mean images differ, one per image half.

    Returns {"right": zone or None, "left": zone or None} (driver's sides).
    """
    h, w = mean_on.shape[:2]
    diff = np.abs(_lab(mean_on) - _lab(mean_off)).sum(axis=2)
    diff = cv2.GaussianBlur(diff, (5, 5), 0)
    diff[: int(min_y * h)] = 0                      # hands rest on the lower part of the image
    thr = max(20.0, 0.35 * float(np.percentile(diff, 99.5)))
    mask = (diff >= thr).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    out = {}
    for side, (xa, xb) in (("right", (0, w // 2)), ("left", (w // 2, w))):  # image-left = driver's right
        m = np.zeros_like(mask)
        m[:, xa:xb] = mask[:, xa:xb]
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
        best, best_score = None, 0.0
        for i in range(1, n):
            x, y, bw, bh, area = stats[i]
            if area < min_area * h * w:
                continue
            score = float(diff[lab == i].sum())
            if score > best_score:
                best, best_score = (x, y, x + bw, y + bh), score
        if best is None:
            out[side] = None
            continue
        x1, y1, x2, y2 = best
        px, py = 0.1 * (x2 - x1), 0.1 * (y2 - y1)    # small margin
        out[side] = (max(0, x1 - px) / w, max(0, y1 - py) / h, min(w, x2 + px) / w, min(h, y2 + py) / h)
    return out


class HandZoneCalibrator:
    """Two short phases: hands on the wheel, then hands off. Same interface as Calibrator."""

    def __init__(self, cfg: dict):
        c = cfg["arm"]
        self.phase_s = float(c.get("zone_calibration_s", 4.0))
        self.settle_s = float(cfg["calibration"]["settle_s"])
        self.fixed = c.get("hand_zones")              # optional fixed zones {right: [..] | null, left: ..}
        self.unknown_factor = float(c.get("zone_unknown_factor", 2.0))
        self.failed_reason = ""
        self.reset()

    def reset(self):
        self.phase = "hands_on"
        self.message = "Hold the wheel with BOTH hands, like driving"
        self.t0 = None
        self.frames = {"hands_on": [], "hands_off": []}
        self.result: HandZones | None = None

    @property
    def done(self) -> bool:
        return self.result is not None

    def progress(self, t: float) -> float:
        return 0.0 if self.t0 is None else min(1.0, (t - self.t0) / self.phase_s)

    def update(self, t: float, frame_bgr: np.ndarray):
        if self.done:
            return
        if self.t0 is None:
            self.t0 = t
        el = t - self.t0
        if el >= self.settle_s:
            h, w = frame_bgr.shape[:2]
            small = cv2.resize(frame_bgr, (WORK_W, int(WORK_W * h / w)), interpolation=cv2.INTER_AREA)
            self.frames[self.phase].append(small.astype(np.float32))
        if el < self.phase_s:
            return
        if self.phase == "hands_on":
            self.phase, self.t0 = "hands_off", t
            self.message = "Now take BOTH hands OFF the wheel (in your lap)"
        else:
            self._finish()

    def _finish(self):
        on, off = self.frames["hands_on"], self.frames["hands_off"]
        if len(on) < 3 or len(off) < 3:
            return self._fail("too few frames - retrying")
        mean_on = np.mean(on, axis=0).astype(np.uint8)
        mean_off = np.mean(off, axis=0).astype(np.uint8)
        if self.fixed:   # a side with null is not visible to the camera: it stays unknown
            zones = {s: tuple(z) for s, z in self.fixed.items() if z}
        else:
            zones = find_zones(mean_on, mean_off)
            missing = [s for s, z in zones.items() if z is None]
            if missing:
                return self._fail(f"{' and '.join(missing)} hand not seen on the wheel - retrying")
        refs_on = {s: _crop_thumb(mean_on, z) for s, z in zones.items()}
        refs_off = {s: _crop_thumb(mean_off, z) for s, z in zones.items()}
        self.result = HandZones(zones, refs_on, refs_off, self.unknown_factor)
        self.message = "Hands calibrated - hands back on the wheel"

    def _fail(self, reason: str):
        print(f"[calibration] {reason}")
        self.reset()
        self.failed_reason = reason
