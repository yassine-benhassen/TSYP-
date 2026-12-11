"""Hand zones: learn where the hands rest from 'hands on' vs 'hands off' images."""
import numpy as np
import pytest

from dms.config import load_config
from dms.features import ArmMonitor
from dms.handzones import HandZoneCalibrator, HandZones, find_zones

SKIN = (120, 150, 200)   # BGR
RIM = (30, 30, 30)


def scene(right=True, left=True, noise=0, seed=0):
    """640x480: grey cabin, dark rim along the bottom, skin blobs where the hands hold it."""
    img = np.full((480, 640, 3), 170, np.uint8)
    img[400:, :] = RIM
    if right:   # driver's RIGHT hand = image LEFT
        img[390:480, 40:140] = SKIN
    if left:
        img[390:480, 500:600] = SKIN
    if noise:
        rng = np.random.default_rng(seed)
        img = np.clip(img.astype(int) + rng.integers(-noise, noise, img.shape), 0, 255).astype(np.uint8)
    return img


@pytest.fixture
def cfg():
    c = load_config("config.yaml")
    c["arm"]["hand_zones"] = None   # these tests learn the zones; independent of the machine's config
    return c


def test_find_zones_left_and_right():
    z = find_zones(scene(True, True)[::4, ::4], scene(False, False)[::4, ::4])
    assert z["right"] is not None and z["left"] is not None
    assert z["right"][2] < 0.5 < z["left"][0]          # right hand zone on the image left
    assert z["right"][1] > 0.7                          # at the bottom


def calibrate(cfg):
    cal = HandZoneCalibrator(cfg)
    t, i = 0.0, 0
    while not cal.done and t < 30:
        hands = cal.phase == "hands_on"
        cal.update(t, scene(hands, hands, noise=8, seed=i))
        t += 0.1
        i += 1
    return cal


def test_calibrate_then_classify(cfg):
    cal = calibrate(cfg)
    assert cal.done
    hz = HandZones.from_dict(cal.result.to_dict())     # survives saving to calibration.json
    both = hz.classify(scene(True, True, noise=8, seed=99))
    assert both["right"]["on"] and both["left"]["on"]
    only_right = hz.classify(scene(True, False, noise=8, seed=98))
    assert only_right["right"]["on"] and only_right["left"]["on"] is False


def test_blocked_zone_is_unknown_not_off(cfg):
    hz = calibrate(cfg).result
    img = scene(True, True)
    img[380:, :] = (255, 255, 255)                     # something white covers the bottom
    assert hz.classify(img)["right"]["on"] is None


def test_calibration_retries_without_hands(cfg):
    cal = HandZoneCalibrator(cfg)
    for k in range(120):                               # never puts the hands on the wheel
        cal.update(k * 0.1, scene(False, False))
    assert not cal.done and cal.failed_reason


def test_arm_monitor_with_zone_flags(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 11, 0.1):
        st = mon.update_flags(t, False, True)          # driver's left hand off
    assert st["alert"] and st["off_side"] == "left"
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 3, 0.1):
        st = mon.update_flags(t, None, None)           # unknown -> never counted
    assert not st["valid"] and st["off_s"] == 0.0


def test_only_one_hand_visible(cfg):
    """Camera sees only the driver's right hand: left stays unknown, right off = one hand off."""
    cfg["arm"]["hand_zones"] = {"right": [0.0, 0.75, 0.3, 1.0], "left": None}
    cal = HandZoneCalibrator(cfg)
    t, i = 0.0, 0
    while not cal.done and t < 30:
        on = cal.phase == "hands_on"
        cal.update(t, scene(on, False, noise=8, seed=i))
        t += 0.1
        i += 1
    hz = cal.result
    assert set(hz.zones) == {"right"}
    mon = ArmMonitor(cfg)
    for k in range(110):                                   # 11 s with the right hand off
        z = hz.classify(scene(False, False, noise=8, seed=500 + k))
        st = mon.update_flags(k * 0.1, z.get("left", {}).get("on"), z["right"]["on"])
    assert st["alert"] and st["off_side"] == "right" and not st["both_off_alert"]
    mon = ArmMonitor(cfg)
    for k in range(110):                                   # right hand on the wheel: nothing
        z = hz.classify(scene(True, False, noise=8, seed=700 + k))
        st = mon.update_flags(k * 0.1, None, z["right"]["on"])
    assert not st["alert"]


# ---------------------------------------------------------------- passive (one reference)
def test_learn_normal_look_without_asking_the_driver():
    zones = {"right": (40 / 640, 390 / 480, 140 / 640, 1.0)}
    # 3 min of driving: hand on the wheel most of the time, off now and then (steering, gear)
    thumbs = []
    from dms.handzones import _crop_thumb
    for i in range(300):
        on = i % 10 != 0
        thumbs.append(_crop_thumb(scene(on, True, noise=8, seed=i), zones["right"]))
    hz = HandZones.learn_normal(zones, {"right": thumbs}, k=4.0, min_thr=5.0)
    hz = HandZones.from_dict(hz.to_dict())                 # survives calibration.json
    assert hz.classify(scene(True, True, noise=8, seed=1001))["right"]["on"] is True
    assert hz.classify(scene(False, True, noise=8, seed=1002))["right"]["on"] is False


def test_passive_zone_learning_in_pipeline(cfg):
    from dms.calibration import Baseline
    from dms.pipeline import DriverMonitor
    cfg["calibration"]["mode"] = "passive"
    cfg["arm"]["method"] = "zones"
    cfg["arm"]["hand_zones"] = {"right": [40 / 640, 390 / 480, 140 / 640, 1.0], "left": None}
    b = Baseline(yaw=0, pitch=0, roll=0, ear_open=0.3, ear_closed=0.08, iris_h=0.5, mouth_asym=0, eye_asym=0)
    mon = DriverMonitor(cfg, b)
    try:
        assert mon.hand_cal is None and mon.learner is not None     # no prompts: learning straight away
        assert list(mon.zone_samples) == ["right"] and mon.zones is None
        from dms.handzones import _crop_thumb
        z = mon._passive_zone_sides()["right"]
        mon.zone_samples["right"] = [_crop_thumb(scene(True, True, noise=8, seed=i), z) for i in range(60)]
        mon._finish_zone_learning()
        assert mon.zones is not None and "right" in b.extra["hand_zones"]["thr"]
        assert mon.zones.classify(scene(False, True, noise=8, seed=7))["right"]["on"] is False
    finally:
        mon.close()


def test_unstable_zone_while_learning_stays_unknown(cfg):
    """Camera moved during learning -> huge learned limit -> that hand is unknown, never silently 'on'."""
    from dms.calibration import Baseline
    from dms.handzones import _crop_thumb
    from dms.pipeline import DriverMonitor
    cfg["calibration"]["mode"] = "passive"
    cfg["arm"]["method"] = "zones"
    cfg["arm"]["hand_zones"] = {"right": [40 / 640, 390 / 480, 140 / 640, 1.0], "left": None}
    b = Baseline(yaw=0, pitch=0, roll=0, ear_open=0.3, ear_closed=0.08, iris_h=0.5, mouth_asym=0, eye_asym=0)
    mon = DriverMonitor(cfg, b)
    try:
        rng = np.random.default_rng(0)
        z = mon._passive_zone_sides()["right"]
        mon.zone_samples["right"] = [_crop_thumb(np.full((480, 640, 3), rng.integers(0, 255, 3), np.uint8), z)
                                     for i in range(60)]     # every frame different: no stable look
        mon._finish_zone_learning()
        assert mon.zones is None and "hand_zones" not in b.extra
    finally:
        mon.close()


def test_learning_with_hands_off_part_of_the_time():
    """Hands off 35 % of the learning (steering, phone): the 'on' look and a good limit are still found."""
    from dms.handzones import _crop_thumb
    z = {"right": (40 / 640, 390 / 480, 140 / 640, 1.0)}
    thumbs = [_crop_thumb(scene(i % 20 >= 7, True, noise=8, seed=i), z["right"]) for i in range(400)]
    hz = HandZones.learn_normal(z, {"right": thumbs}, k=4.0, min_thr=5.0)
    on = [hz.classify(scene(True, True, noise=8, seed=900 + i))["right"]["on"] for i in range(20)]
    off = [hz.classify(scene(False, True, noise=8, seed=950 + i))["right"]["on"] for i in range(20)]
    assert all(on) and not any(off)


def test_hand_timer_does_not_run_while_face_missing(cfg):
    """Hands off while the face is hidden must not produce an instant alert when the face returns."""
    from dms.calibration import Baseline
    from dms.pipeline import DriverMonitor
    cfg["arm"]["method"] = "zones"
    b = Baseline(yaw=0, pitch=0, roll=0, ear_open=0.3, ear_closed=0.08, iris_h=0.5, mouth_asym=0, eye_asym=0)
    b.extra["adapted"] = {"thresholds": {}}
    mon = DriverMonitor(cfg, b)
    try:
        z = (40 / 640, 390 / 480, 140 / 640, 1.0)
        from dms.handzones import _crop_thumb
        mon.zones = HandZones.learn_normal({"right": z}, {"right": [_crop_thumb(scene(True, True, 8, i), z)
                                                                    for i in range(40)]}, 4.0, 5.0)
        off = scene(False, False)                 # no face in this synthetic image -> face missing
        for i in range(150):                      # 15 s hands off, face missing
            mon.process(off, i * 0.1)
        assert mon.arm.timer.elapsed(15.0) == 0.0
    finally:
        mon.close()
