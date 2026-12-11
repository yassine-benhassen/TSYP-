"""Confidence, latency tracking and benchmark scoring (no camera needed)."""
import pytest

from dms.assess import EpisodeTracker, QualityTracker, combine, evidence, stroke_sides_consistent
from dms.evaluation import alert_starts, score_video, summarize


def test_evidence_ramp():
    assert evidence(0.0, 2.0) == 0.0
    assert evidence(1.0, 2.0) == 0.0          # half the threshold: no evidence yet
    assert evidence(1.5, 2.0) == pytest.approx(0.5)
    assert evidence(2.0, 2.0) == 1.0
    assert evidence(9.0, 2.0) == 1.0


def test_combine_more_signs_more_confident():
    one = combine([(0.6, 1.0)])
    two = combine([(0.6, 1.0), (0.5, 1.0)])
    assert one == pytest.approx(0.6)
    assert two == pytest.approx(0.8)
    assert combine([(0.9, 0.0), (0.5, 0.0)]) == 0.0


def test_stroke_sides_one_hemisphere():
    # left face droop + left arm drop + gaze to the right = one (right) hemisphere
    assert stroke_sides_consistent("left", "left", "right")
    assert stroke_sides_consistent("left", None, None)
    assert not stroke_sides_consistent("left", "right", None)
    assert not stroke_sides_consistent("left", None, "left")


def test_quality_tracker():
    q = QualityTracker(window_s=3.0)
    q.add(0.0, True)
    assert q.fps() is None                    # not enough data yet
    q = QualityTracker(window_s=3.0)
    for i in range(31):                       # 10 fps, face in half the frames
        q.add(i * 0.1, i % 2 == 0)
    assert q.fps() == pytest.approx(10.0)
    assert q.face_ratio() == pytest.approx(0.5, abs=0.05)


def test_episode_latency_uses_raw_onset():
    ep = EpisodeTracker()
    assert not ep.update(10.0, False, [], {})
    # eyes closed at 10.2 s, the 1.5 s rule fires at 11.7 s
    assert ep.update(11.7, True, ["eyes_closed"], {"eyes_closed": 10.2})
    assert ep.last["latency_s"] == pytest.approx(1.5)
    assert not ep.update(11.8, True, ["eyes_closed"], {"eyes_closed": 10.2})  # same episode


def test_episode_latency_rate_sign_uses_activation_time():
    ep = EpisodeTracker()
    ep.update(5.0, False, ["perclos"], {})     # sign active at 5 s, level 1 only
    assert ep.update(8.0, True, ["perclos", "head_nods"], {})
    assert ep.last["onset_t"] == pytest.approx(5.0)
    assert ep.last["latency_s"] == pytest.approx(3.0)


def series(levels, t0=0.0, dt=1.0):
    return [(t0 + i * dt, lv, 0.8) for i, lv in enumerate(levels)]


def test_alert_starts_rising_edges():
    assert [t for t, _ in alert_starts(series([0, 2, 2, 0, 1, 2]))] == [1.0, 5.0]


def test_score_event_detected_with_latency():
    s = {"stroke": series([0] * 30 + [1] * 5 + [2] * 5), "alertness": series([0] * 40)}
    sc = score_video("v", "stroke", onset_s=28.0, end_s=None, eval_start=10.0, t_end=39.0, series_by_group=s)
    assert sc.detected and sc.latency_s == pytest.approx(7.0)
    assert sc.normal_s == pytest.approx(18.0) and not sc.false_alarms


def test_score_alert_before_onset_is_false_alarm_and_late_is_missed():
    s = {"alertness": series([0] * 15 + [2] + [0] * 60), "stroke": series([0] * 76)}
    sc = score_video("v", "hypoglycemia", 20.0, None, 10.0, 75.0, s, max_delay_s=5.0)
    assert sc.false_alarms == [(15.0, "alertness")]
    assert sc.detected is False


def test_score_normal_and_summary():
    normal = score_video("n", "normal", None, None, 10.0, 370.0,
                         {"alertness": series([0] * 371), "stroke": series([0] * 200 + [2] + [0] * 170)})
    ev = score_video("e", "stroke", 20.0, None, 10.0, 40.0,
                     {"stroke": series([0] * 25 + [2] * 16), "alertness": series([0] * 41)})
    summ = summarize([normal, ev])
    assert summ["false_alarms"] == 1
    assert summ["normal_hours"] == pytest.approx((360 + 10) / 3600)
    assert summ["classes"]["stroke"]["sensitivity"] == 1.0
    assert summ["classes"]["stroke"]["latency_median_s"] == pytest.approx(5.0)


def test_onset_inside_calibration_not_scored():
    sc = score_video("v", "stroke", 5.0, None, 10.0, 40.0,
                     {"stroke": series([0] * 41), "alertness": series([0] * 41)})
    assert sc.note and sc.detected is None
