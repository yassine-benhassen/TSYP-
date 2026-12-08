"""Speech check against the driver's own enrolment (no transcript, no audio stored).

The driver enrols by repeating a chosen sentence a few times; only MFCC templates and
the articulation rate are kept, in an AES-GCM encrypted profile. A verification answer
is FAIL if no speech is found, the articulation rate drops below 70 % of the enrolled
rate, or the MFCC-DTW distance is more than 3 robust SDs above the enrolment spread.
It is INVALID when the audio itself is unusable (missing, clipped, constant).
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from scipy.fft import dct
from scipy.signal import find_peaks

PASS, FAIL, INVALID = 1, 2, 0
NAMES = {PASS: "PASS", FAIL: "FAIL", INVALID: "INVALID"}


def _mel_filters(n_fft: int, sr: int, n_mels: int = 26) -> np.ndarray:
    def hz2mel(f: float) -> float:
        return 2595.0 * np.log10(1.0 + f / 700.0)

    mels = np.linspace(hz2mel(0.0), hz2mel(sr / 2), n_mels + 2)
    hz = 700.0 * (10 ** (mels / 2595.0) - 1.0)
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1))
    for m in range(1, n_mels + 1):
        a, b, c = bins[m - 1], bins[m], bins[m + 1]
        for k in range(a, b):
            fb[m - 1, k] = (k - a) / max(b - a, 1)
        for k in range(b, c):
            fb[m - 1, k] = (c - k) / max(c - b, 1)
    return fb


def mfcc(x: np.ndarray, sr: int, n_ceps: int = 13) -> np.ndarray:
    """MFCCs (25 ms frames, 20 ms hop, enough for DTW) with cepstral mean normalisation."""
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    flen, hop, n_fft = int(0.025 * sr), int(0.020 * sr), 256
    if len(x) < flen:
        return np.zeros((0, n_ceps))
    n = 1 + (len(x) - flen) // hop
    frames = np.stack([x[i * hop:i * hop + flen] for i in range(n)]) * np.hamming(flen)
    power = np.abs(np.fft.rfft(frames, n_fft)) ** 2 / n_fft
    mel = np.log(power @ _mel_filters(n_fft, sr).T + 1e-10)
    c = dct(mel, type=2, axis=1, norm="ortho")[:, :n_ceps]
    return c - c.mean(axis=0)


def dtw(a: np.ndarray, b: np.ndarray) -> float:
    """Length-normalised DTW distance between two MFCC sequences."""
    n, m = len(a), len(b)
    if n == 0 or m == 0:
        return float("inf")
    cost = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(axis=2))
    acc = np.full((n + 1, m + 1), np.inf)
    acc[0, 0] = 0.0
    for i in range(1, n + 1):
        row = acc[i]
        prev = acc[i - 1]
        ci = cost[i - 1]
        for j in range(1, m + 1):
            row[j] = ci[j - 1] + min(prev[j], row[j - 1], prev[j - 1])
    return float(acc[n, m] / (n + m))


def speech_segment(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """Voiced part of a recording (energy above the noise floor) and the 10 ms energy envelope."""
    hop = int(0.010 * sr)
    n = len(x) // hop
    if n == 0:
        return x[:0], np.zeros(0)
    env = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    floor = float(np.percentile(env, 10))
    active = env > max(4.0 * floor, 1e-3)
    if not active.any():
        return x[:0], env
    i0 = int(np.argmax(active))
    i1 = n - int(np.argmax(active[::-1]))
    return x[i0 * hop:i1 * hop], env[i0:i1]


def articulation_rate(env: np.ndarray) -> float:
    """Syllable nuclei per second: peaks of the smoothed energy envelope (10 ms frames)."""
    if len(env) < 10:
        return 0.0
    sm = np.convolve(env, np.ones(5) / 5, mode="same")
    peaks, _ = find_peaks(sm, height=0.3 * sm.max(), distance=10, prominence=0.15 * sm.max())
    return len(peaks) / (len(env) * 0.010)


def usable(x: np.ndarray) -> bool:
    """Audio is usable: long enough, not constant, not clipped."""
    if len(x) < 4000:  # 0.5 s at 8 kHz
        return False
    if float(np.std(x)) < 1e-4:
        return False
    return float(np.mean(np.abs(x) > 0.98)) < 0.05


@dataclass
class Profile:
    """Enrolled speech features of one driver (no audio)."""

    templates: list[np.ndarray]
    rate: float
    d_med: float
    d_scale: float

    def to_bytes(self) -> bytes:
        """Serialise with numpy (no pickle)."""
        buf = io.BytesIO()
        arrays = {f"t{i}": t for i, t in enumerate(self.templates)}
        np.savez(buf, rate=self.rate, d_med=self.d_med, d_scale=self.d_scale, **arrays)
        return buf.getvalue()

    @classmethod
    def from_bytes(cls, data: bytes) -> "Profile":
        """Inverse of to_bytes."""
        z = np.load(io.BytesIO(data), allow_pickle=False)
        temps = [z[k] for k in sorted((k for k in z.files if k.startswith("t")), key=lambda k: int(k[1:]))]
        return cls(temps, float(z["rate"]), float(z["d_med"]), float(z["d_scale"]))


def enrol(recordings: list[np.ndarray], sr: int) -> Profile:
    """Build a profile from at least three recordings of the same sentence."""
    if len(recordings) < 3:
        raise ValueError("at least 3 enrolment recordings are needed")
    feats, rates = [], []
    for x in recordings:
        if not usable(x):
            raise ValueError("an enrolment recording is unusable (silent or clipped)")
        seg, env = speech_segment(x, sr)
        feats.append(mfcc(seg, sr))
        rates.append(articulation_rate(env))
    dists = [dtw(feats[i], feats[j]) for i in range(len(feats)) for j in range(i + 1, len(feats))]
    med = float(np.median(dists))
    scale = max(1.4826 * float(np.median(np.abs(np.asarray(dists) - med))), 0.1 * med, 1e-3)
    return Profile(feats, float(np.median(rates)), med, scale)


def score(x: np.ndarray | None, sr: int, profile: Profile | None, ratio: float, z_max: float) -> tuple[int, str]:
    """Verdict for one answer window: (PASS | FAIL | INVALID, explanation)."""
    if profile is None:
        return INVALID, "no enrolment"
    if x is None or not usable(x):
        return INVALID, "audio unusable"
    seg, env = speech_segment(x, sr)
    if len(seg) < int(0.3 * sr):
        return FAIL, "no speech"
    rate = articulation_rate(env)
    if rate < ratio * profile.rate:
        return FAIL, f"articulation {rate:.1f}/s < {ratio:.0%} of {profile.rate:.1f}/s"
    d = min(dtw(mfcc(seg, sr), t) for t in profile.templates)
    z = (d - profile.d_med) / profile.d_scale
    if z > z_max:
        return FAIL, f"MFCC-DTW z = {z:.1f}"
    return PASS, f"rate {rate:.1f}/s, DTW z = {z:.1f}"


def _key(path: Path) -> bytes:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(AESGCM.generate_key(bit_length=128))
    return path.read_bytes()


def save_profile(profile: Profile, path: Path, key_path: Path) -> None:
    """Encrypt the profile with AES-GCM (key file created on first use)."""
    nonce = os.urandom(12)
    ct = AESGCM(_key(key_path)).encrypt(nonce, profile.to_bytes(), b"CG-speech-profile")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(nonce + ct)


def load_profile(path: Path, key_path: Path) -> Profile | None:
    """Decrypt the profile; None if there is none yet."""
    if not path.exists() or not key_path.exists():
        return None
    data = path.read_bytes()
    return Profile.from_bytes(AESGCM(key_path.read_bytes()).decrypt(data[:12], data[12:], b"CG-speech-profile"))
