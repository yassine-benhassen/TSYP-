"""Scoring of recorded scenarios (used by tools/benchmark.py).

Each recording has a label: its class (normal, alertness/hypoglycemia, stroke) and,
for an event, the onset time in seconds from the start of the video (when the
actor starts the symptom). The CV output of the recording is turned into alert
episodes (a group's level rising to 2) and scored:

  * detection   - the first episode of the target group at or after the onset,
                  no later than `max_delay_s` after the onset (or after `end_s`)
  * latency     - detection time minus onset
  * false alarm - any episode (either group) during normal driving: the whole of
                  a "normal" recording and the part of an event recording before
                  its onset (after calibration)
  * wrong group - an episode of the other group after the onset (reported, not
                  counted as a false alarm: e.g. acting a stroke can close the eyes)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

CLASS_TO_GROUP = {"alertness": "alertness", "hypoglycemia": "alertness", "stroke": "stroke", "normal": None}
GROUPS = ("alertness", "stroke")


def alert_starts(series):
    """series: [(t, level, confidence)] -> [(t, confidence)] where the level rises to 2."""
    out, prev = [], 0
    for t, level, conf in series:
        lvl = level or 0
        if lvl >= 2 and prev < 2:
            out.append((t, conf))
        prev = lvl
    return out


@dataclass
class VideoScore:
    name: str
    cls: str
    onset_s: float | None
    eval_start: float | None          # end of calibration (None = calibration never finished)
    duration_s: float
    normal_s: float = 0.0             # time of normal driving that was evaluated
    detected: bool | None = None      # None for normal recordings
    latency_s: float | None = None
    conf_at_alert: float | None = None
    false_alarms: list = field(default_factory=list)   # [(t, group)]
    wrong_group: list = field(default_factory=list)    # [(t, group)]
    note: str = ""


def score_video(name, cls, onset_s, end_s, eval_start, t_end, series_by_group, max_delay_s=30.0) -> VideoScore:
    cls = cls.lower()
    if cls not in CLASS_TO_GROUP:
        raise ValueError(f"{name}: unknown class '{cls}' (use normal, alertness, hypoglycemia, stroke)")
    target = CLASS_TO_GROUP[cls]
    sc = VideoScore(name, cls, onset_s, eval_start, t_end)
    if eval_start is None:
        sc.note = "calibration never finished - not scored"
        return sc
    if target is not None:
        if onset_s is None:
            sc.note = "event recording without onset_s - not scored"
            return sc
        if onset_s < eval_start:
            sc.note = f"onset {onset_s:.1f}s is inside the calibration (ends {eval_start:.1f}s) - not scored"
            return sc
    normal_end = t_end if target is None else onset_s
    sc.normal_s = max(0.0, normal_end - eval_start)

    deadline = None if target is None else (end_s if end_s is not None else onset_s) + max_delay_s
    for grp in GROUPS:
        for t, conf in alert_starts(series_by_group[grp]):
            if t < eval_start:
                continue
            if t < normal_end:
                sc.false_alarms.append((round(t, 2), grp))
            elif grp == target and sc.latency_s is None and t <= deadline:
                sc.latency_s, sc.conf_at_alert = round(t - onset_s, 2), conf
            elif grp != target:
                sc.wrong_group.append((round(t, 2), grp))
    if target is not None:
        sc.detected = sc.latency_s is not None
    return sc


def summarize(scores: list[VideoScore]) -> dict:
    scored = [s for s in scores if not s.note]
    out = {"videos": len(scores), "scored": len(scored), "classes": {}}
    for cls in sorted({s.cls for s in scored if s.detected is not None}):
        ev = [s for s in scored if s.cls == cls]
        lat = [s.latency_s for s in ev if s.detected]
        conf = [s.conf_at_alert for s in ev if s.detected and s.conf_at_alert is not None]
        out["classes"][cls] = {
            "n": len(ev), "detected": len(lat),
            "sensitivity": len(lat) / len(ev) if ev else None,
            "latency_median_s": float(np.median(lat)) if lat else None,
            "latency_p90_s": float(np.percentile(lat, 90)) if lat else None,
            "latency_max_s": max(lat) if lat else None,
            "conf_mean": float(np.mean(conf)) if conf else None,
            "wrong_group_alerts": sum(len(s.wrong_group) for s in ev),
        }
    normal_h = sum(s.normal_s for s in scored) / 3600.0
    n_fa = sum(len(s.false_alarms) for s in scored)
    out["normal_hours"] = normal_h
    out["false_alarms"] = n_fa
    out["false_alarms_per_hour"] = n_fa / normal_h if normal_h > 0 else None
    return out
