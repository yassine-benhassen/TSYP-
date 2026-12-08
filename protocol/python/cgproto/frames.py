"""CAN frame layouts, CMAC, freshness and phase rules, through the native library."""

from __future__ import annotations

import ctypes as C
from enum import IntEnum

from ._lib import FFI_CMAC_KEY, FFI_CMD, FFI_DETECT, FFI_RX, FFI_STATUS, buf, check_size, lib, out

ID_CMD = 0x0A1
ID_DETECT = 0x0A2
ID_SYNC = 0x0A3
ID_ECU_STATUS = 0x0A4
ID_KEYX_SDM = 0x0A5
ID_KEYX_ECU = 0x0A6
CG_IDS = (ID_CMD, ID_DETECT, ID_SYNC, ID_ECU_STATUS, ID_KEYX_SDM, ID_KEYX_ECU)
NAMES = {
    ID_CMD: "CG_CMD",
    ID_DETECT: "CG_DETECT",
    ID_SYNC: "CG_SYNC",
    ID_ECU_STATUS: "CG_ECU_STATUS",
    ID_KEYX_SDM: "CG_KEYX_SDM",
    ID_KEYX_ECU: "CG_KEYX_ECU",
}
# Mirrors of protocol/include/cg_config.h (tests/test_protocol.py checks they match).
LEASE_MS = 300
FRESH_WINDOW = 16
MAC_FAIL_LIMIT = 8
FRAME_RATES_HZ = {ID_CMD: 10, ID_DETECT: 10, ID_SYNC: 1, ID_ECU_STATUS: 10}


class Phase(IntEnum):
    """Vehicle phase (3 bits)."""

    IDLE = 0
    ADVISORY = 1
    VERIFY = 2
    MRM_DECEL = 3
    POSITIONING = 4
    STANDSTILL = 5
    CANCEL = 6


class Event(IntEnum):
    """Detected class (4 bits)."""

    NORMAL = 0
    HYPO = 1
    STROKE = 2
    FATIGUE = 3
    UNRESPONSIVE = 4
    GRADUAL = 5
    INDETERMINATE = 6


class RxResult(IntEnum):
    """Result of checking one received frame."""

    OK = 0
    STALE = 1
    MAC_FAIL = 2
    REKEY = 3


class Cmd(C.Structure):
    """Mirror of cg_cmd_t."""

    _fields_ = [
        ("phase", C.c_int),
        ("hazards", C.c_bool),
        ("event", C.c_int),
        ("state", C.c_uint8),
        ("acoustic", C.c_bool),
        ("pullover", C.c_bool),
    ]

    def pack(self) -> bytes:
        """Return the 3-byte payload."""
        p = out(3)
        lib.cg_cmd_pack(C.byref(self), p)
        return bytes(p)

    @classmethod
    def unpack(cls, payload: bytes) -> "Cmd | None":
        """Decode a payload; None if reserved bits are set or values are out of range."""
        c = cls()
        return c if lib.cg_cmd_unpack(buf(payload[:3]), C.byref(c)) else None


class Detect(C.Structure):
    """Mirror of cg_detect_t."""

    _fields_ = [
        ("event", C.c_int),
        ("state", C.c_uint8),
        ("confidence", C.c_uint8),
        ("uncertain", C.c_bool),
        ("avail", C.c_uint8),
    ]

    def pack(self) -> bytes:
        """Return the 3-byte payload."""
        p = out(3)
        lib.cg_detect_pack(C.byref(self), p)
        return bytes(p)

    @classmethod
    def unpack(cls, payload: bytes) -> "Detect | None":
        """Decode a payload; None if invalid."""
        d = cls()
        return d if lib.cg_detect_unpack(buf(payload[:3]), C.byref(d)) else None


class EcuStatus(C.Structure):
    """Mirror of cg_ecu_status_t."""

    _fields_ = [
        ("phase", C.c_int),
        ("override_", C.c_bool),
        ("standstill", C.c_bool),
        ("hazards", C.c_bool),
        ("resync_req", C.c_bool),
        ("faults", C.c_uint8),
        ("stop", C.c_int),
        ("horn", C.c_bool),
        ("parked", C.c_bool),
        ("doors_unlocked", C.c_bool),
        ("cmd_rejected", C.c_bool),
    ]

    def pack(self) -> bytes:
        """Return the 3-byte payload."""
        p = out(3)
        lib.cg_status_pack(C.byref(self), p)
        return bytes(p)

    @classmethod
    def unpack(cls, payload: bytes) -> "EcuStatus | None":
        """Decode a payload; None if invalid."""
        s = cls()
        return s if lib.cg_status_unpack(buf(payload[:3]), C.byref(s)) else None


class _RxState(C.Structure):
    _fields_ = [
        ("fv_last", C.c_uint32),
        ("last_ok_ms", C.c_uint32),
        ("consec_rejects", C.c_uint8),
        ("mac_fails", C.c_uint16),
        ("degraded", C.c_bool),
    ]


check_size(Cmd, FFI_CMD)
check_size(Detect, FFI_DETECT)
check_size(EcuStatus, FFI_STATUS)
check_size(_RxState, FFI_RX)


class CmacKey:
    """An expanded AES-128-CMAC key held by the native library."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 16:
            raise ValueError("key must be 16 bytes")
        self._ctx = (C.c_uint8 * lib.cg_ffi_sizeof(FFI_CMAC_KEY))()
        if lib.cg_cmac_init(self._ctx, buf(key)) != 0:
            raise RuntimeError("cg_cmac_init failed")

    def __del__(self) -> None:
        if getattr(self, "_ctx", None) is not None:
            lib.cg_cmac_free(self._ctx)

    @property
    def ctx(self) -> C.Array:
        """The opaque native context."""
        return self._ctx

    def mac(self, msg: bytes) -> bytes:
        """Full 16-byte CMAC."""
        o = out(16)
        lib.cg_cmac_compute(self._ctx, buf(msg) if msg else None, len(msg), o)
        return bytes(o)


def cmac(key: bytes, msg: bytes) -> bytes:
    """One-shot AES-128-CMAC (RFC 4493)."""
    o = out(16)
    if lib.cg_cmac_oneshot(buf(key), buf(msg) if msg else None, len(msg), o) != 0:
        raise RuntimeError("cmac failed")
    return bytes(o)


def seal(key: CmacKey, can_id: int, payload: bytes, fv: int) -> bytes:
    """Build an authenticated 8-byte frame (payload, FV low byte, 32-bit MAC)."""
    o = out(8)
    lib.cg_frame_seal(key.ctx, can_id, buf(payload[:3]), fv & 0xFFFFFFFF, o)
    return bytes(o)


def mac_ok(key: CmacKey, can_id: int, data: bytes, fv: int) -> bool:
    """True if the frame's MAC matches the full counter fv."""
    return bool(lib.cg_frame_mac_ok(key.ctx, can_id, buf(data), fv & 0xFFFFFFFF))


def sync_seal(key: CmacKey, fv: int) -> bytes:
    """Build a CG_SYNC frame."""
    o = out(8)
    lib.cg_sync_seal(key.ctx, fv & 0xFFFFFFFF, o)
    return bytes(o)


def sync_open(key: CmacKey, data: bytes) -> int | None:
    """Return the counter of a valid CG_SYNC frame, else None."""
    v = C.c_uint32()
    return v.value if lib.cg_sync_open(key.ctx, buf(data), C.byref(v)) else None


class Receiver:
    """Freshness receiver for one direction (wraps cg_rx_t)."""

    def __init__(self, now_ms: int = 0) -> None:
        self._s = _RxState()
        lib.cg_rx_reset(C.byref(self._s), now_ms)

    def accept(self, key: CmacKey, can_id: int, data: bytes, now_ms: int) -> RxResult:
        """Check an authenticated frame."""
        return RxResult(lib.cg_rx_accept(C.byref(self._s), key.ctx, can_id, buf(data), now_ms))

    def accept_sync(self, key: CmacKey, data: bytes, now_ms: int) -> RxResult:
        """Check a CG_SYNC frame (upward only)."""
        return RxResult(lib.cg_rx_accept_sync(C.byref(self._s), key.ctx, buf(data), now_ms))

    def missing(self, now_ms: int) -> bool:
        """True after 3 rejections in a row or 300 ms of silence."""
        return bool(lib.cg_rx_missing(C.byref(self._s), now_ms))

    @property
    def fv_last(self) -> int:
        """Last accepted counter."""
        return int(self._s.fv_last)

    @property
    def mac_fails(self) -> int:
        """MAC failures in this ignition cycle."""
        return int(self._s.mac_fails)

    @property
    def degraded(self) -> bool:
        """SECURITY-DEGRADED latch."""
        return bool(self._s.degraded)


def rebuild(fv_last: int, low: int) -> int:
    """Rebuild a full counter from its low byte."""
    return int(lib.cg_rx_rebuild(fv_last, low))


def kdf(km: bytes, n_sdm: bytes, n_ecu: bytes) -> bytes:
    """Session key Ks = CMAC(Km, 'CG-KDF' | nSDM | nECU)."""
    o = out(16)
    lib.cg_kdf(buf(km), buf(n_sdm), buf(n_ecu), o)
    return bytes(o)


def phase_allowed(cur: Phase, cmd: Phase) -> bool:
    """Adjacent-phase rule."""
    return bool(lib.cg_phase_allowed(int(cur), int(cmd)))


def phase_name(p: int) -> str:
    """Phase name as used in logs."""
    return lib.cg_phase_name(int(p)).decode()


def phase_committed(p: Phase) -> bool:
    """Deceleration has started (MRM_DECEL, POSITIONING, STANDSTILL)."""
    return bool(lib.cg_phase_committed(int(p)))


def s6_gate(have_detect: bool, state: int, age_ms: int) -> bool:
    """Deceleration only on an authenticated CG_DETECT(s6) at most 300 ms old."""
    return bool(lib.cg_s6_gate(have_detect, state, age_ms))


class LossAction(IntEnum):
    """What the ECU does when the lease expires or the SDM stream is lost."""

    NONE = 0
    DRIVER_CONTROL = 1
    COMPLETE_STOP = 2


def on_link_loss(current: Phase) -> LossAction:
    """Commit rule: before deceleration -> driver control; after -> complete the stop."""
    return LossAction(lib.cg_on_link_loss(int(current)))


class _LeaseState(C.Structure):
    _fields_ = [("t_renew", C.c_uint32), ("valid", C.c_bool)]


class Lease:
    """The 300 ms command lease (wraps cg_lease_t)."""

    def __init__(self) -> None:
        self._s = _LeaseState()

    def renew(self, now_ms: int) -> None:
        """An accepted command renews the lease."""
        lib.cg_lease_renew(C.byref(self._s), now_ms)

    def drop(self) -> None:
        """Invalidate the lease."""
        lib.cg_lease_drop(C.byref(self._s))

    def expired(self, now_ms: int) -> bool:
        """True when no command renewed the lease for more than 300 ms."""
        return bool(lib.cg_lease_expired(C.byref(self._s), now_ms))
