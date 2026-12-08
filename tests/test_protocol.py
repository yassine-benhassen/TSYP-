"""Freshness, replay, wrong key, CG_SYNC, SECURITY-DEGRADED, phase rule, lease, commit rule,
key derivation and frame layouts, all through the shared C library."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from cgproto import frames
from cgproto.frames import Phase, RxResult

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def key() -> frames.CmacKey:
    return frames.CmacKey(bytes(range(16)))


def cmd(phase: Phase = Phase.VERIFY) -> bytes:
    c = frames.Cmd()
    c.phase, c.event, c.state = int(phase), 2, 3
    return c.pack()


def test_constants_match_c_header() -> None:
    text = (ROOT / "protocol" / "include" / "cg_config.h").read_text()
    def val(name: str) -> int:
        return int(re.search(rf"#define {name}\s+(0x[0-9A-Fa-f]+|\d+)u", text).group(1), 0)
    assert val("CG_LEASE_MS") == frames.LEASE_MS
    assert val("CG_FRESH_WINDOW") == frames.FRESH_WINDOW
    assert val("CG_MAC_FAIL_LIMIT") == frames.MAC_FAIL_LIMIT
    assert val("CG_ID_CMD") == frames.ID_CMD and val("CG_ID_KEYX_ECU") == frames.ID_KEYX_ECU
    assert 1000 // val("CG_PERIOD_CMD_MS") == frames.FRAME_RATES_HZ[frames.ID_CMD]
    assert 1000 // val("CG_PERIOD_SYNC_MS") == frames.FRAME_RATES_HZ[frames.ID_SYNC]


def test_frame_layout_and_payload_tamper(key: frames.CmacKey) -> None:
    data = frames.seal(key, frames.ID_CMD, cmd(), 0x1234)
    assert len(data) == 8 and data[3] == 0x34
    assert frames.mac_ok(key, frames.ID_CMD, data, 0x1234)
    tampered = bytes([data[0] ^ 0x01]) + data[1:]
    assert not frames.mac_ok(key, frames.ID_CMD, tampered, 0x1234)
    assert not frames.mac_ok(key, frames.ID_DETECT, data, 0x1234)  # the ID is authenticated


def test_replay_rejected_and_window(key: frames.CmacKey) -> None:
    rx = frames.Receiver()
    f1 = frames.seal(key, frames.ID_CMD, cmd(), 1)
    assert rx.accept(key, frames.ID_CMD, f1, 10) == RxResult.OK
    assert rx.accept(key, frames.ID_CMD, f1, 20) == RxResult.STALE        # replay
    assert rx.accept(key, frames.ID_CMD, frames.seal(key, frames.ID_CMD, cmd(), 17), 30) == RxResult.OK  # 15 lost
    assert rx.accept(key, frames.ID_CMD, frames.seal(key, frames.ID_CMD, cmd(), 34), 40) == RxResult.STALE  # 16 lost


def test_every_replay_of_a_capture_is_rejected(key: frames.CmacKey) -> None:
    rx = frames.Receiver()
    capture = [frames.seal(key, frames.ID_CMD, cmd(), fv) for fv in range(1, 600)]
    for i, f in enumerate(capture):
        assert rx.accept(key, frames.ID_CMD, f, i) == RxResult.OK
    accepted = sum(rx.accept(key, frames.ID_CMD, f, 1000) == RxResult.OK for f in capture)
    assert accepted == 0


def test_wrong_key_degrades_on_eighth_failure(key: frames.CmacKey) -> None:
    rx = frames.Receiver()
    wrong = frames.CmacKey(bytes(16))
    for i in range(1, frames.MAC_FAIL_LIMIT + 1):
        r = rx.accept(key, frames.ID_CMD, frames.seal(wrong, frames.ID_CMD, cmd(), i), i)
        assert r == RxResult.MAC_FAIL
        assert rx.degraded == (i == frames.MAC_FAIL_LIMIT)
    assert rx.mac_fails == frames.MAC_FAIL_LIMIT


def test_sync_upward_only_and_missing(key: frames.CmacKey) -> None:
    rx = frames.Receiver(now_ms=0)
    assert rx.accept_sync(key, frames.sync_seal(key, 1000), 5) == RxResult.OK
    assert rx.fv_last == 1000
    assert rx.accept_sync(key, frames.sync_seal(key, 900), 6) == RxResult.STALE
    assert rx.accept_sync(key, frames.sync_seal(frames.CmacKey(bytes(16)), 5000), 7) == RxResult.MAC_FAIL
    assert not rx.missing(5 + frames.LEASE_MS)
    assert rx.missing(6 + frames.LEASE_MS)


def test_phase_rule() -> None:
    assert frames.phase_allowed(Phase.VERIFY, Phase.MRM_DECEL)
    assert not frames.phase_allowed(Phase.IDLE, Phase.MRM_DECEL)
    assert not frames.phase_allowed(Phase.ADVISORY, Phase.STANDSTILL)
    assert not frames.phase_allowed(Phase.MRM_DECEL, Phase.IDLE)
    assert frames.phase_allowed(Phase.STANDSTILL, Phase.CANCEL)


def test_lease_timeout() -> None:
    lease = frames.Lease()
    assert lease.expired(0)
    lease.renew(1000)
    assert not lease.expired(1000 + frames.LEASE_MS)
    assert lease.expired(1001 + frames.LEASE_MS)


def test_commit_rule_and_s6_gate() -> None:
    assert frames.on_link_loss(Phase.VERIFY) == frames.LossAction.DRIVER_CONTROL
    assert frames.on_link_loss(Phase.ADVISORY) == frames.LossAction.DRIVER_CONTROL
    for p in (Phase.MRM_DECEL, Phase.POSITIONING, Phase.STANDSTILL):
        assert frames.phase_committed(p)
        assert frames.on_link_loss(p) == frames.LossAction.COMPLETE_STOP
    assert frames.s6_gate(True, 6, 300)
    assert not frames.s6_gate(True, 6, 301)
    assert not frames.s6_gate(True, 3, 10)


def test_kdf_depends_on_both_nonces() -> None:
    km = bytes(16)
    a = frames.kdf(km, bytes(7), bytes(7))
    assert a != frames.kdf(km, bytes(6) + b"\x01", bytes(7))
    assert a != frames.kdf(km, bytes(7), bytes(6) + b"\x01")
    assert a == frames.cmac(km, b"CG-KDF" + bytes(14))


def test_payload_codecs_reject_reserved_bits() -> None:
    assert frames.Cmd.unpack(bytes([0x0B, 0x26, 0x03])).phase == Phase.MRM_DECEL
    assert frames.Cmd.unpack(bytes([0x0B, 0x26, 0x80])) is None
    assert frames.Detect.unpack(bytes([0x26, 0x7F, 0x00])) is None  # confidence > 100
    s = frames.EcuStatus.unpack(bytes([0x35, 0x00, 0x0B]))
    assert s.phase == Phase.STANDSTILL and s.standstill and s.hazards and s.parked and s.stop == 3
