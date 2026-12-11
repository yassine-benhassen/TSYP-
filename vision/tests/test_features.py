"""Rule tests with synthetic signals (no camera, no MediaPipe needed)."""
import math

import numpy as np
import pytest

from dms.config import load_config
from dms.features import ArmMonitor, DroopMonitor, EyeMonitor, GazeMonitor, NodMonitor
from dms.geometry import head_angles
from dms.timers import SustainTimer, TimeFraction

FPS = 15.0
DT = 1.0 / FPS
EAR_OPEN, EAR_CLOSED = 0.30, 0.08


@pytest.fixture
def cfg():
    return load_config("config.yaml")


def times(t0, t1):
    return np.arange(t0, t1, DT)


# ------------------------------------------------------------------ helpers
def test_sustain_timer_tolerates_short_gap():
    st = SustainTimer(gap_s=0.3)
    for t in times(0, 2):
        st.update(True, t)
    st.update(False, 2.0)       # one bad frame
    assert st.update(True, 2.1) == pytest.approx(2.1, abs=0.1)
    st.update(False, 2.2)
    assert st.update(False, 3.0) == 0.0


def test_time_fraction():
    tf = TimeFraction(60)
    for t in times(0, 60):
        tf.add(t, (t % 10) < 2)  # closed 2 s out of every 10 s
    assert tf.fraction == pytest.approx(0.2, abs=0.02)


# --------------------------------------------------------------- head pose
def rot_y(deg):
    a = math.radians(deg)
    return np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])


def rot_x(deg):
    a = math.radians(deg)
    return np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])


def test_head_angles_signs():
    # face normal rotated towards camera +x (image right) = driver's left -> positive yaw
    yaw, pitch, _ = head_angles(rot_y(25))
    assert yaw == pytest.approx(25, abs=0.1) and abs(pitch) < 0.1
    # rot_x(+20) turns the face normal (0,0,1) to (0,-sin20,cos20): pointing down -> pitch -20
    yaw, pitch, _ = head_angles(rot_x(20))
    assert pitch == pytest.approx(-20, abs=0.1) and abs(yaw) < 0.1


# -------------------------------------------------------------------- eyes
def run_eyes(mon, t0, t1, ear):
    for t in times(t0, t1):
        st = mon.update(t, ear(t), EAR_OPEN, EAR_CLOSED)
    return st


def test_normal_blinks_no_alert(cfg):
    mon = EyeMonitor(cfg)
    # 150 ms blink every 4 s
    st = run_eyes(mon, 0, 70, lambda t: EAR_CLOSED if (t % 4) < 0.15 else EAR_OPEN)
    assert st["blinks_per_min"] > 10
    assert "slow_blinks_per_min" not in st   # slow blinks are not a sign any more
    assert not st["perclos_alert"]


def test_long_blinks_raise_perclos(cfg):
    mon = EyeMonitor(cfg)
    # 800 ms blink every 4 s -> PERCLOS ~ 20 %
    st = run_eyes(mon, 0, 70, lambda t: EAR_CLOSED if (t % 4) < 0.8 else EAR_OPEN)
    assert 500 <= st["mean_blink_ms"] <= 1000
    assert st["perclos"] == pytest.approx(0.2, abs=0.04)
    assert st["perclos_alert"]


def test_long_closure(cfg):
    mon = EyeMonitor(cfg)
    run_eyes(mon, 0, 5, lambda t: EAR_OPEN)
    st = run_eyes(mon, 5, 7, lambda t: EAR_CLOSED)
    assert st["eyes_closed_alert"] and not st["sleep_alert"]   # 2 s: microsleep sign only
    st = run_eyes(mon, 7, 8.5, lambda t: EAR_CLOSED)
    assert st["sleep_alert"]                                   # >= 3 s: sleep, immediate alert


def test_perclos_not_trusted_at_start(cfg):
    mon = EyeMonitor(cfg)
    st = run_eyes(mon, 0, 10, lambda t: EAR_CLOSED if (t % 2) < 1 else EAR_OPEN)
    assert not st["perclos_valid"] and not st["perclos_alert"]


# --------------------------------------------------------------------- nod
def test_nods(cfg):
    mon = NodMonitor(cfg)
    for t in times(0, 60):
        # every 10 s the head drops to -25 deg for 1 s
        st = mon.update(t, -25.0 if (t % 10) < 1 else 0.0)
    assert st["nods_per_min"] >= 5 and st["nod_alert"]
    assert not st["head_down_alert"]


def test_head_down(cfg):
    mon = NodMonitor(cfg)
    for t in times(0, 2.9):
        st = mon.update(t, -30.0)
    assert not st["head_down_alert"]
    for t in times(2.9, 3.5):
        st = mon.update(t, -30.0)
    assert st["head_down_alert"]


def test_looking_down_at_radio_is_not_a_head_drop(cfg):
    mon = NodMonitor(cfg)
    for t in times(0, 6):
        st = mon.update(t, -18.0)   # long glance down at the radio / phone
    assert not st["head_down_alert"]


def test_looking_at_mirror_is_not_a_nod(cfg):
    mon = NodMonitor(cfg)
    for t in times(0, 60):
        st = mon.update(t, -8.0 if (t % 10) < 2 else 0.0)
    assert st["nods_per_min"] == 0


# -------------------------------------------------------------------- gaze
def run_gaze(mon, t0, t1, head, eye=0.0, signal=None, last_sig=None):
    for t in times(t0, t1):
        st = mon.update(t, head, eye, signal, last_sig)
    return st


def test_gaze_head_only(cfg):
    mon = GazeMonitor(cfg)
    st = run_gaze(mon, 0, 10, 17)       # head 17 deg: below the 20 deg head-only limit
    assert not st["alert"]
    mon = GazeMonitor(cfg)
    st = run_gaze(mon, 0, 4.9, 22)
    assert not st["alert"]
    st = run_gaze(mon, 4.9, 5.5, 22)
    assert st["alert"] and st["side"] == "left"


def test_gaze_head_plus_eye(cfg):
    mon = GazeMonitor(cfg)
    st = run_gaze(mon, 0, 6, -12, eye=-10)  # head 12 (<15) but combined 22 (>=20)
    assert st["alert"] and st["side"] == "right"


def test_gaze_below_threshold(cfg):
    mon = GazeMonitor(cfg)
    st = run_gaze(mon, 0, 10, 12, eye=5)
    assert not st["alert"]


def test_gaze_short_glance(cfg):
    mon = GazeMonitor(cfg)
    st = None
    for t in times(0, 20):
        st = mon.update(t, 30 if (t % 5) < 3 else 0, 0, None, None)  # 3 s mirror checks
        assert not st["alert"]


def test_gaze_suppressed_by_turn_signal(cfg):
    mon = GazeMonitor(cfg)
    for t in times(0, 8):
        st = mon.update(t, 30, 0, "left", t)
    assert not st["alert"] and st["suppressed_by_signal"]
    # signal off at t=8: grace 3 s, then 5 s more needed
    for t in times(8, 15.5):
        st = mon.update(t, 30, 0, None, 8.0)
    assert not st["alert"]
    for t in times(15.5, 16.5):
        st = mon.update(t, 30, 0, None, 8.0)
    assert st["alert"]


# ------------------------------------------------------------------- droop
def run_droop(mon, t0, t1, mouth, eye=0.0, yaw=0.0):
    for t in times(t0, t1):
        st = mon.update(t, mouth, eye, 0.01, 0.02, yaw, 0.0, True)
    return st


def test_droop_left(cfg):
    mon = DroopMonitor(cfg)
    assert not run_droop(mon, 0, 5, 0.01)["alert"]          # baseline value -> nothing
    st = run_droop(mon, 5, 9.5, 0.01 - 0.08)                # left corner lower by 0.08 IOD
    assert st["alert"] and st["side"] == "left"


def test_droop_priority_alone_alert(cfg):
    mon = DroopMonitor(cfg)
    st = run_droop(mon, 0, 4, 0.01 - 0.08)
    assert st["alert"] and not st["alone_alert"]   # 3 s: stroke sign (warning)
    st = run_droop(mon, 4, 4.5, 0.01 - 0.08)
    assert not st["alone_alert"]                   # ~4 s: still only a sign
    st = run_droop(mon, 4.5, 6.5, 0.01 - 0.08)
    assert st["alone_alert"]                       # 5 s: ALERT on its own


def test_droop_transient_smile_ignored(cfg):
    mon = DroopMonitor(cfg)
    for t in times(0, 20):
        st = mon.update(t, 0.01 + (0.1 if (t % 5) < 1.5 else 0), 0.02, 0.01, 0.02, 0, 0, True)
        assert not st["alert"]


def test_droop_mouth_plus_eye_same_side(cfg):
    mon = DroopMonitor(cfg)
    # mouth only 0.03 (below 0.05) but the left eye is also smaller -> droop
    st = run_droop(mon, 0, 5, 0.01 - 0.03, eye=0.02 - 0.3)
    assert st["alert"] and st["side"] == "left"


def test_droop_not_measured_when_turned(cfg):
    mon = DroopMonitor(cfg)
    st = run_droop(mon, 0, 6, -0.2, yaw=35)
    assert not st["alert"] and not st["measurable"]


# --------------------------------------------------------------------- arm
ROI = (0, 300, 640, 480)
FACE_X = 320


def hand_at(x, y):
    return np.tile(np.array([[x, y]], np.float32), (21, 1))


def test_one_hand_off(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 11, 0.25):  # hand model runs ~4 Hz
        # driver's right hand (image left) on the wheel, left hand up at face height
        st = mon.update(t, [hand_at(150, 400), hand_at(500, 150)], FACE_X, ROI)
    assert st["alert"] and st["off_side"] == "left"


def test_left_hand_missing(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 6, 0.25):
        st = mon.update(t, [hand_at(150, 400)], FACE_X, ROI)
    assert not st["alert"]                     # 6 s one-handed: normal driving
    for t in np.arange(6, 11, 0.25):
        st = mon.update(t, [hand_at(150, 400)], FACE_X, ROI)
    assert st["alert"] and st["off_side"] == "left"


def test_both_hands_on(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 10, 0.25):
        st = mon.update(t, [hand_at(150, 400), hand_at(500, 420)], FACE_X, ROI)
    assert not st["alert"] and st["left_on_wheel"] and st["right_on_wheel"]


def test_both_hands_off(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 9.75, 0.25):
        st = mon.update(t, [], FACE_X, ROI)  # no hand on the wheel
    assert not st["both_off_alert"] and not st["alert"]
    for t in np.arange(9.75, 10.5, 0.25):
        st = mon.update(t, [hand_at(150, 100), hand_at(500, 100)], FACE_X, ROI)  # hands up, off the wheel
    assert st["both_off_alert"] and not st["alert"]  # "one hand off" stays off: it is the both-hands case


def test_one_hand_off_does_not_trigger_both(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 12, 0.25):
        st = mon.update(t, [hand_at(150, 400)], FACE_X, ROI)
    assert st["alert"] and not st["both_off_alert"]


def test_short_release_ok(cfg):
    mon = ArmMonitor(cfg)
    for t in np.arange(0, 20, 0.25):
        hands = [hand_at(150, 400)] + ([] if (t % 8) < 3 else [hand_at(500, 420)])  # 3 s to change gear
        st = mon.update(t, hands, FACE_X, ROI)
        assert not st["alert"]


def test_droop_pitch_correction(cfg):
    """Lowering the head shifts the mouth value by pitch_slope/deg: that alone must not be a droop."""
    slope = cfg["droop"]["pitch_slope"]
    mon = DroopMonitor(cfg)
    for t in times(0, 6):   # head 15 deg down, mouth shifted only by the perspective effect
        st = mon.update(t, 0.01 + slope * -15, 0.02, 0.01, 0.02, 0.0, -15.0, True)
    assert not st["alert"] and abs(st["mouth_delta"]) < 0.005
