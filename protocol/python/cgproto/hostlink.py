"""SDM <-> Pi USB-serial framing and payloads, through the native library."""

from __future__ import annotations

import ctypes as C
from dataclasses import dataclass
from typing import Iterator

from ._lib import FFI_HL_DEC, FFI_HL_PROPOSAL, FFI_HL_SENSOR, FFI_HL_STATUS, buf, check_size, lib, out

SENSOR = 0x01
STATUS = 0x02
PROMPT = 0x03
AUDIO = 0x04
AUDIO_END = 0x05
LOG = 0x06
PROPOSAL = 0x81
SPEECH = 0x82
ENROL = 0x83

SF_LO_PLUS = 1 << 0
SF_LO_MINUS = 1 << 1
SF_ADS_OK = 1 << 2
SF_IMU_OK = 1 << 3

SIGN_FACE = 1 << 0
SIGN_FACE_RIGHT = 1 << 1
SIGN_GAZE = 1 << 2
SIGN_COLLAPSE = 1 << 3
SIGN_STEER = 1 << 4
SIGN_EYE = 1 << 5
SIGN_AUTONOMIC = 1 << 6

CH_INVALID = 0
CH_PASS = 1
CH_FAIL = 2

MAX_PAYLOAD = 250


class Sensor(C.Structure):
    """Mirror of cg_hl_sensor_t (one 125 Hz packet)."""

    _fields_ = [
        ("seq", C.c_uint16),
        ("flags", C.c_uint8),
        ("ecg", C.c_uint16 * 2),
        ("gsr", C.c_int16),
        ("fsr_l", C.c_int16),
        ("fsr_r", C.c_int16),
        ("acc", C.c_int16 * 3),
        ("gyr", C.c_int16 * 3),
    ]


class Status(C.Structure):
    """Mirror of cg_hl_status_t (SDM safety state, 10 Hz)."""

    _fields_ = [
        ("state", C.c_uint8),
        ("event", C.c_uint8),
        ("phase", C.c_uint8),
        ("attempt", C.c_uint8),
        ("ecu", C.c_uint8 * 3),
        ("flags", C.c_uint8),
        ("mac_fails", C.c_uint8),
        ("deficit_side", C.c_uint8),
        ("squeeze_ai", C.c_uint8),
        ("squeeze", C.c_uint8),
        ("speech", C.c_uint8),
    ]


class Proposal(C.Structure):
    """Mirror of cg_hl_proposal_t (Pi detector proposal, 10 Hz)."""

    _fields_ = [
        ("event", C.c_uint8),
        ("state", C.c_uint8),
        ("confidence", C.c_uint8),
        ("uncertain", C.c_uint8),
        ("avail", C.c_uint8),
        ("signs", C.c_uint8),
        ("seq", C.c_uint8),
    ]


class _Dec(C.Structure):
    _fields_ = [
        ("st", C.c_uint8),
        ("type", C.c_uint8),
        ("len", C.c_uint8),
        ("idx", C.c_uint8),
        ("buf", C.c_uint8 * MAX_PAYLOAD),
        ("crc", C.c_uint16),
        ("crc_errors", C.c_uint32),
    ]


check_size(Sensor, FFI_HL_SENSOR)
check_size(Status, FFI_HL_STATUS)
check_size(Proposal, FFI_HL_PROPOSAL)
check_size(_Dec, FFI_HL_DEC)

_PACK = {Sensor: "sensor", Status: "status", Proposal: "proposal"}


def encode(ftype: int, payload: bytes) -> bytes:
    """Frame a payload (sync, type, len, payload, CRC-16)."""
    o = out(len(payload) + 6)
    n = lib.cg_hl_encode(ftype, buf(payload) if payload else None, len(payload), o, len(o))
    if n == 0:
        raise ValueError("payload too long")
    return bytes(o)[:n]


def pack(obj: Sensor | Status | Proposal) -> bytes:
    """Serialize a payload struct to its wire bytes."""
    o = out(32)
    n = getattr(lib, f"cg_hl_{_PACK[type(obj)]}_pack")(C.byref(obj), o)
    return bytes(o)[:n]


def unpack(cls: type[Sensor] | type[Status] | type[Proposal], payload: bytes) -> object | None:
    """Parse wire bytes into a payload struct; None if the length or values are invalid."""
    obj = cls()
    ok = getattr(lib, f"cg_hl_{_PACK[cls]}_unpack")(buf(payload), len(payload), C.byref(obj))
    return obj if ok else None


@dataclass(frozen=True)
class Frame:
    """One decoded host-link frame."""

    type: int
    payload: bytes


class Decoder:
    """Streaming decoder (wraps cg_hl_dec_t)."""

    def __init__(self) -> None:
        self._d = _Dec()
        lib.cg_hl_dec_init(C.byref(self._d))

    def feed(self, data: bytes) -> Iterator[Frame]:
        """Yield every complete, CRC-valid frame found in data."""
        mv = bytes(data)
        pos = 0
        used = C.c_size_t()
        while pos < len(mv):
            chunk = buf(mv[pos:])
            got = lib.cg_hl_feed(C.byref(self._d), chunk, len(mv) - pos, C.byref(used))
            pos += used.value
            if got:
                yield Frame(self._d.type, bytes(self._d.buf[: self._d.len]))

    @property
    def crc_errors(self) -> int:
        """Frames dropped for a bad CRC."""
        return int(self._d.crc_errors)
