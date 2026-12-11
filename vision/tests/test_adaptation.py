"""Per-driver adaptation: personal thresholds between the standard value and a ceiling."""
import copy
from types import SimpleNamespace

import numpy as np
import pytest

from dms.adaptation import DriverAdaptation, personal, robust
from dms.calibration import Baseline
from dms.config import load_config

FPS = 10.0


@pytest.fixture
def cfg():
    c = load_config("config.yaml")
    c["adaptation"]["learn_s"] = 60.0
    return c


def baseline():
    return Baseline(yaw=0.0, pitch=0.0, roll=0.0, ear_open=0.30, ear_closed=0.08,
                    iris_h=0.5, mouth_asym=0.0, eye_asym=0.0)


def eye_mon(blinks):
    return SimpleNamespace(c={"perclos_min_coverage": 0.5},
                           perclos=SimpleNamespace(coverage=1.0, fraction=0.03),
                           blinks=SimpleNamespace(events=blinks))


def learn(cfg, yaw_fn, pitch_fn, mouth_fn, blink_ms=150.0, seed=0):
    rng = np.random.default_rng(seed)
    std = copy.deepcopy(cfg)
    ad = DriverAdaptation(cfg, std)
    blinks = []
    t = 0.0
    while not ad.ready(t):
        if int(t * FPS) % 40 == 0:   # a blink every 4 s
            blinks.append((t, blink_ms / 1000 * (1 + 0.1 * rng.standard_normal())))
        m = SimpleNamespace(mouth_asym=mouth_fn(t) + 0.003 * rng.standard_normal(),
                            eye_asym=0.02 * rng.standard_normal(), ear=0.30)
        yaw, pitch = yaw_fn(t), pitch_fn(t)
        ad.update(t, m, yaw, pitch, yaw, True, eye_mon(blinks[-15:]))
        t += 1 / FPS
    b = baseline()
    res = ad.finish(cfg, b)
    return res, b


def test_robust_and_personal():
    med, sd = robust([1, 2, 3, 4, 100])
    assert med == 3 and sd == pytest.approx(1.4826)
    assert personal(10, 1, 3, floor=15, ceiling=30) == 15     # calm: standard value
    assert personal(20, 2, 3, floor=15, ceiling=30) == 26
    assert personal(40, 5, 3, floor=15, ceiling=30) == 30     # capped


def test_fast_mouth_movement_is_smoothed_like_the_rule(cfg):
    # talking: fast mouth asymmetry changes are removed by the same 1 s median the droop rule uses
    learn(cfg, lambda t: 0.0, lambda t: 0.0, lambda t: 0.03 * np.sin(t * 4))
    assert cfg["droop"]["mouth_threshold"] == pytest.approx(0.020, abs=0.003)


def test_calm_driver_keeps_standard_thresholds(cfg):
    res, _ = learn(cfg, lambda t: 0.0, lambda t: 0.0, lambda t: 0.0)
    assert cfg["gaze"]["head_deg"] == 20 and cfg["nod"]["down_deg"] == 15
    assert cfg["droop"]["mouth_threshold"] == pytest.approx(0.020)


def test_expressive_driver_gets_wider_thresholds(cfg):
    # looks around a lot (slow 15 deg swings), dips the head, talks with an asymmetric mouth
    res, _ = learn(cfg, lambda t: 15 * np.sin(t / 8), lambda t: -18 * max(0, np.sin(t / 3)),
                   lambda t: 0.07 * np.sin(t / 4), blink_ms=380)
    assert 20 < cfg["gaze"]["head_deg"] <= 30
    assert 15 < cfg["nod"]["down_deg"] <= 22
    assert 0.020 < cfg["droop"]["mouth_threshold"] <= 0.035
    assert "gaze.head_deg" in res["changed"]


def test_impaired_at_start_is_capped(cfg):
    # head turned and slumped the whole time, big asymmetry: cannot become the new normal
    learn(cfg, lambda t: 60 * np.sin(t), lambda t: -40 * abs(np.sin(t)), lambda t: 0.3 * np.sin(t))
    assert cfg["gaze"]["head_deg"] == 30
    assert cfg["nod"]["head_drop_deg"] == 35
    assert cfg["droop"]["mouth_threshold"] == pytest.approx(0.035)


def test_pitch_slope_learned(cfg):
    # this driver's mouth value shifts 0.002 per degree of head pitch: learned, and removed
    learn(cfg, lambda t: 0.0, lambda t: -8 * np.sin(t / 2), lambda t: 0.002 * -8 * np.sin(t / 2))
    assert cfg["droop"]["pitch_slope"] == pytest.approx(0.002, abs=0.0005)
    assert cfg["droop"]["mouth_threshold"] == pytest.approx(0.020)   # pitch part did not widen it


def test_baseline_recentred_on_driving_posture(cfg):
    _, b = learn(cfg, lambda t: 4.0, lambda t: -8.0, lambda t: 0.02)
    assert b.pitch == pytest.approx(-8.0, abs=0.5) and b.yaw == pytest.approx(4.0, abs=0.5)
    assert b.mouth_asym == pytest.approx(0.02, abs=0.005)


def test_learning_extends_without_face(cfg):
    ad = DriverAdaptation(cfg)
    for k in range(int(70 * FPS)):          # 70 s, face never visible
        ad.update(k / FPS, None, 0, 0, 0, False, eye_mon([]))
    assert not ad.ready(70.0)               # extended (up to 2 x learn_s)
    assert ad.ready(120.0)


def test_passive_calibrator_asks_nothing(cfg):
    from dms.calibration import Calibrator
    cfg["calibration"]["mode"] = "passive"
    cal = Calibrator(cfg)
    assert "drive normally" in cal.message.lower()
    rng = np.random.default_rng(1)
    t = 0.0
    while not cal.done and t < 20:
        m = SimpleNamespace(yaw=6 * rng.standard_normal(), pitch=2.0, roll=0.0, ear=0.3, iris_h=0.5,
                            mouth_asym=0.0, eye_asym=0.0)    # normal driving: head moves
        cal.update(t, m)
        t += 0.1
    assert cal.done and cal.phase == "neutral"            # no "close your eyes" step
    assert t < 6.5
    assert cal.result.ear_closed == pytest.approx(cfg["eyes"]["default_closed_ear_ratio"] * 0.3)
