"""SDM <-> Pi USB framing (CRC-16, resynchronisation, payload layouts)."""

from __future__ import annotations

from cgproto import hostlink


def test_sensor_roundtrip_and_resync() -> None:
    s = hostlink.Sensor()
    s.seq, s.flags, s.fsr_l, s.fsr_r = 65535, hostlink.SF_ADS_OK, -12, 20000
    s.ecg[0], s.ecg[1] = 2048, 4095
    s.gyr[2] = -32768
    frame = hostlink.encode(hostlink.SENSOR, hostlink.pack(s))
    assert len(frame) == 31
    dec = hostlink.Decoder()
    out = list(dec.feed(b"\x00\xa5\x13" + frame + frame[:10]))
    assert len(out) == 1 and out[0].type == hostlink.SENSOR
    back = hostlink.unpack(hostlink.Sensor, out[0].payload)
    assert (back.seq, back.fsr_l, back.ecg[1], back.gyr[2]) == (65535, -12, 4095, -32768)
    assert [f.type for f in dec.feed(frame[10:])] == [hostlink.SENSOR]


def test_crc_error_dropped() -> None:
    frame = bytearray(hostlink.encode(hostlink.LOG, b"state s3 event S"))
    frame[8] ^= 0x20
    dec = hostlink.Decoder()
    assert list(dec.feed(bytes(frame))) == []
    assert dec.crc_errors == 1


def test_proposal_validation() -> None:
    p = hostlink.Proposal()
    p.event, p.state, p.confidence = 2, 3, 93
    raw = hostlink.pack(p)
    assert hostlink.unpack(hostlink.Proposal, raw).confidence == 93
    assert hostlink.unpack(hostlink.Proposal, raw[:2] + b"\x65" + raw[3:]) is None  # 101 %
