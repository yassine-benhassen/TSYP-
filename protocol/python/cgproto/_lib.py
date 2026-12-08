"""Load the native CabinGuard protocol library (libcgproto) and declare its C signatures.

The library is the same C code that runs on both ESP32 boards. Build it with
``cmake -S . -B build && cmake --build build`` from the repository root, or point the
``CGPROTO_LIB`` environment variable at the shared object.
"""

from __future__ import annotations

import ctypes as C
import os
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_CANDIDATES = [
    os.environ.get("CGPROTO_LIB", ""),
    str(_REPO / "build" / "libcgproto.so"),
    str(_REPO / "build" / "libcgproto.dylib"),
]


def _load() -> C.CDLL:
    """Return the first loadable libcgproto from the candidate paths."""
    for path in _CANDIDATES:
        if path and Path(path).exists():
            return C.CDLL(path)
    raise OSError(
        "libcgproto not found: build it with 'cmake -S . -B build && cmake --build build' "
        "or set CGPROTO_LIB"
    )


lib = _load()

u8p = C.POINTER(C.c_uint8)

# Indices of cg_ffi_sizeof() (enum in protocol/include/cg_ffi.h).
(FFI_CMAC_KEY, FFI_RX, FFI_CMD, FFI_DETECT, FFI_STATUS, FFI_HL_SENSOR, FFI_HL_STATUS, FFI_HL_PROPOSAL,
 FFI_HL_DEC) = range(9)


def _sig(name: str, res: object, *args: object) -> None:
    fn = getattr(lib, name)
    fn.restype = res
    fn.argtypes = list(args)


# cg_cmac
_sig("cg_cmac_init", C.c_int, C.c_void_p, u8p)
_sig("cg_cmac_free", None, C.c_void_p)
_sig("cg_cmac_compute", None, C.c_void_p, u8p, C.c_size_t, u8p)
_sig("cg_cmac_oneshot", C.c_int, u8p, u8p, C.c_size_t, u8p)
# cg_frames
_sig("cg_cmd_pack", None, C.c_void_p, u8p)
_sig("cg_cmd_unpack", C.c_bool, u8p, C.c_void_p)
_sig("cg_detect_pack", None, C.c_void_p, u8p)
_sig("cg_detect_unpack", C.c_bool, u8p, C.c_void_p)
_sig("cg_status_pack", None, C.c_void_p, u8p)
_sig("cg_status_unpack", C.c_bool, u8p, C.c_void_p)
_sig("cg_frame_seal", None, C.c_void_p, C.c_uint16, u8p, C.c_uint32, u8p)
_sig("cg_frame_mac_ok", C.c_bool, C.c_void_p, C.c_uint16, u8p, C.c_uint32)
_sig("cg_sync_seal", None, C.c_void_p, C.c_uint32, u8p)
_sig("cg_sync_open", C.c_bool, C.c_void_p, u8p, C.POINTER(C.c_uint32))
# cg_fresh
_sig("cg_rx_reset", None, C.c_void_p, C.c_uint32)
_sig("cg_rx_rebuild", C.c_uint32, C.c_uint32, C.c_uint8)
_sig("cg_rx_accept", C.c_int, C.c_void_p, C.c_void_p, C.c_uint16, u8p, C.c_uint32)
_sig("cg_rx_accept_sync", C.c_int, C.c_void_p, C.c_void_p, u8p, C.c_uint32)
_sig("cg_rx_missing", C.c_bool, C.c_void_p, C.c_uint32)
# cg_keyx
_sig("cg_kdf", None, u8p, u8p, u8p, u8p)
_sig("cg_kc_tag", None, u8p, C.c_char_p, u8p, u8p, u8p)
# cg_phase
_sig("cg_phase_allowed", C.c_bool, C.c_int, C.c_int)
_sig("cg_phase_committed", C.c_bool, C.c_int)
_sig("cg_phase_name", C.c_char_p, C.c_int)
_sig("cg_s6_gate", C.c_bool, C.c_bool, C.c_uint8, C.c_uint32)
_sig("cg_on_link_loss", C.c_int, C.c_int)
_sig("cg_lease_renew", None, C.c_void_p, C.c_uint32)
_sig("cg_lease_drop", None, C.c_void_p)
_sig("cg_lease_expired", C.c_bool, C.c_void_p, C.c_uint32)
# cg_hostlink
_sig("cg_crc16", C.c_uint16, u8p, C.c_size_t)
_sig("cg_hl_encode", C.c_size_t, C.c_uint8, u8p, C.c_size_t, u8p, C.c_size_t)
_sig("cg_hl_dec_init", None, C.c_void_p)
_sig("cg_hl_feed", C.c_int, C.c_void_p, u8p, C.c_size_t, C.POINTER(C.c_size_t))
for _kind in ("sensor", "status", "proposal"):
    _sig(f"cg_hl_{_kind}_pack", C.c_size_t, C.c_void_p, u8p)
    _sig(f"cg_hl_{_kind}_unpack", C.c_bool, u8p, C.c_size_t, C.c_void_p)
# cg_ffi
_sig("cg_ffi_sizeof", C.c_size_t, C.c_int)


def buf(data: bytes | bytearray) -> C.Array:
    """Copy bytes into a fresh ctypes uint8 array."""
    return (C.c_uint8 * len(data)).from_buffer_copy(bytes(data))


def out(n: int) -> C.Array:
    """Allocate a zeroed ctypes uint8 array of n bytes."""
    return (C.c_uint8 * n)()


def check_size(struct: type[C.Structure], which: int) -> None:
    """Fail loudly if a ctypes mirror does not match the C layout."""
    expected = lib.cg_ffi_sizeof(which)
    if C.sizeof(struct) != expected:
        raise RuntimeError(f"{struct.__name__}: ctypes size {C.sizeof(struct)} != C size {expected}")
