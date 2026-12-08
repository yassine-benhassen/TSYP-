"""AES-128-CMAC of the shared C library against RFC 4493 and an independent implementation."""

from __future__ import annotations

import os
import random

import pytest
from cryptography.hazmat.primitives.cmac import CMAC
from cryptography.hazmat.primitives.ciphers import algorithms

from cgproto import frames

KEY = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
MSG = bytes.fromhex("6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51"
                    "30c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710")


@pytest.mark.parametrize("length,tag", [
    (0, "bb1d6929e95937287fa37d129b756746"),
    (16, "070a16b46b4d4144f79bdd9dd04a287c"),
    (40, "dfa66747de9ae63030ca32611497c827"),
    (64, "51f0bebf7e3b9d92fc49741779363cfe"),
])
def test_rfc4493_vectors(length: int, tag: str) -> None:
    assert frames.cmac(KEY, MSG[:length]).hex() == tag
    assert frames.CmacKey(KEY).mac(MSG[:length]).hex() == tag


def test_matches_independent_cmac() -> None:
    rng = random.Random(4493)
    for _ in range(200):
        key = bytes(rng.getrandbits(8) for _ in range(16))
        msg = bytes(rng.getrandbits(8) for _ in range(rng.randrange(0, 70)))
        ref = CMAC(algorithms.AES(key))
        ref.update(msg)
        assert frames.cmac(key, msg) == ref.finalize()


def test_wrong_key_size_rejected() -> None:
    with pytest.raises(ValueError):
        frames.CmacKey(os.urandom(15))
