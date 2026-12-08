"""cabinguard.dbc decodes the frames exactly as the shared C library builds them."""

from __future__ import annotations

from pathlib import Path

import cantools

from cgproto import frames

DBC = cantools.database.load_file(str(Path(__file__).resolve().parents[1] / "cabinguard.dbc"))
KEY = frames.CmacKey(bytes(range(16)))


def test_cmd() -> None:
    c = frames.Cmd()
    c.phase, c.hazards, c.event, c.state, c.acoustic, c.pullover = 3, True, 2, 6, True, False
    data = frames.seal(KEY, frames.ID_CMD, c.pack(), 0x01020304)
    d = DBC.decode_message(frames.ID_CMD, data, decode_choices=False)
    assert (d["Phase"], d["Hazards"], d["Event"], d["State"]) == (3, 1, 2, 6)
    assert (d["AcousticWarning"], d["PulloverPermitted"], d["FreshnessLow"]) == (1, 0, 0x04)
    assert d["MAC"] == int.from_bytes(data[4:8], "big")


def test_detect_and_status() -> None:
    det = frames.Detect()
    det.event, det.state, det.confidence, det.uncertain, det.avail = 1, 3, 87, True, 0b1010_0101
    d = DBC.decode_message(frames.ID_DETECT, frames.seal(KEY, frames.ID_DETECT, det.pack(), 9), decode_choices=False)
    assert (d["Event"], d["State"], d["Confidence"], d["Uncertain"]) == (1, 3, 87, 1)
    assert (d["AvailCamera"], d["AvailFsrLeft"], d["AvailGSR"], d["AvailAudio"]) == (1, 1, 1, 1)
    s = frames.EcuStatus()
    s.phase, s.standstill, s.hazards, s.stop, s.parked, s.faults = 5, True, True, 3, True, 0x04
    d = DBC.decode_message(frames.ID_ECU_STATUS, frames.seal(KEY, frames.ID_ECU_STATUS, s.pack(), 2),
                           decode_choices=False)
    assert (d["Phase"], d["Standstill"], d["StopLocation"], d["Parked"], d["FaultPerception"]) == (5, 1, 3, 1, 1)


def test_sync() -> None:
    d = DBC.decode_message(frames.ID_SYNC, frames.sync_seal(KEY, 0xDEADBEEF))
    assert d["Counter"] == 0xDEADBEEF


def test_all_ids_present() -> None:
    assert sorted(m.frame_id for m in DBC.messages) == sorted(frames.CG_IDS)
