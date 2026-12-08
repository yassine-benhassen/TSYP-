"""Speech check: PASS for the enrolled sentence, FAIL for silence or slow speech, INVALID audio."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pi import speech

SR = 8000


def utter(rng: np.random.Generator, rate: float = 4.0, dur: float = 2.5) -> np.ndarray:
    """Syllable-like bursts (a stand-in for a recorded sentence)."""
    t = np.arange(SR * 4) / SR
    x = 0.003 * rng.normal(size=len(t))
    for k in range(int(dur * rate)):
        w = np.exp(-0.5 * ((t - (0.5 + k / rate)) / 0.05) ** 2)
        x += 0.3 * w * np.sin(2 * np.pi * (180 + 40 * np.sin(k)) * t)
    return x.astype(np.float32)


@pytest.fixture()
def profile() -> speech.Profile:
    rng = np.random.default_rng(0)
    return speech.enrol([utter(rng) for _ in range(3)], SR)


def test_verdicts(profile: speech.Profile) -> None:
    rng = np.random.default_rng(1)
    assert speech.score(utter(rng), SR, profile, 0.7, 3.0)[0] == speech.PASS
    assert speech.score(utter(rng, rate=2.0), SR, profile, 0.7, 3.0)[0] == speech.FAIL
    assert speech.score(0.003 * rng.normal(size=SR * 4), SR, profile, 0.7, 3.0)[0] == speech.FAIL
    assert speech.score(np.zeros(SR * 4), SR, profile, 0.7, 3.0)[0] == speech.INVALID
    assert speech.score(None, SR, profile, 0.7, 3.0)[0] == speech.INVALID
    assert speech.score(utter(rng), SR, None, 0.7, 3.0)[0] == speech.INVALID


def test_profile_encrypted_roundtrip(profile: speech.Profile, tmp_path: Path) -> None:
    path, key = tmp_path / "p.bin", tmp_path / "k.key"
    speech.save_profile(profile, path, key)
    assert b"rate" not in path.read_bytes()
    back = speech.load_profile(path, key)
    assert back is not None and back.rate == profile.rate and len(back.templates) == 3


def test_enrolment_needs_three_usable() -> None:
    rng = np.random.default_rng(3)
    with pytest.raises(ValueError):
        speech.enrol([utter(rng), utter(rng)], SR)
    with pytest.raises(ValueError):
        speech.enrol([utter(rng), utter(rng), np.zeros(SR * 4)], SR)
