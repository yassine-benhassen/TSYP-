"""The bridge from the vision/ CV module state to the pipeline's FaceFrame."""

from __future__ import annotations

import json
import socket
import time

from pi.dms_bridge import OPEN_EAR, DmsReceiver, to_face


def _state(**kw):
    s = {"t": 1.0, "face": True, "status": "ok", "head": {"yaw": 3.0, "pitch": -12.0, "roll": 0.0},
         "eyes": {"closure": 0.0}, "droop": {"mouth_delta": 0.0, "side": None}}
    s.update(kw)
    return s


def test_open_face() -> None:
    f = to_face(_state(), 5.0)
    assert f.ok and f.t == 5.0 and f.pitch == -12.0 and f.yaw == 3.0 and f.gap == 0.0 and f.ear == OPEN_EAR


def test_droop_side_sign_and_closed_eyes() -> None:
    left = to_face(_state(droop={"mouth_delta": 0.04, "side": "left"}, eyes={"closure": 1.0}), 0)
    right = to_face(_state(droop={"mouth_delta": 0.04, "side": "right"}), 0)
    assert left.gap > 0 > right.gap and left.ear == 0.0


def test_no_face_or_fault() -> None:
    assert not to_face(_state(face=False), 0).ok
    assert not to_face({"t": 0, "status": "camera_fault", "face": False}, 0).ok


def test_udp_receiver() -> None:
    got = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    rx = DmsReceiver(port, got.append, lambda: 7.0, host="127.0.0.1")
    rx.start()
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx.sendto(json.dumps(_state()).encode(), ("127.0.0.1", port))
    for _ in range(50):
        if got:
            break
        time.sleep(0.02)
    rx.stop()
    assert got and got[0].ok and rx.last_state["head"]["pitch"] == -12.0
