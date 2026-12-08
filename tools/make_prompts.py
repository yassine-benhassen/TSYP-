"""Make the spoken-prompt files for the SDM flash (8 kHz, unsigned 8-bit, mono).

English and French are synthesised with espeak-ng. Tunisian Arabic has no usable
synthetic voice: record the prompts yourselves as WAV files named 1.wav, 2.wav, 3.wav,
5.wav and pass --wav-dir DIR --lang ar-tn; the same conversion is applied.

Output: firmware/sdm/data/prompts/<lang>/<id>.u8 (git-ignored), then
``cd firmware/sdm && pio run -t uploadfs``. Prompt 4 (loud) replays file 3 with more gain.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
import wave
from math import gcd
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

OUT = Path(__file__).resolve().parents[1] / "firmware" / "sdm" / "data" / "prompts"
RATE = 8000
TEXTS = {
    "en": {
        1: "You seem impaired. Please stop safely.",
        2: "You seem impaired. Please stop safely. Check your glucose.",
        3: "Squeeze the wheel twice, and repeat your sentence.",
        5: "Safety system fault. Please stop safely.",
    },
    "fr": {
        1: "Vous semblez en difficulté. Arrêtez-vous en sécurité.",
        2: "Vous semblez en difficulté. Arrêtez-vous en sécurité. Vérifiez votre glycémie.",
        3: "Serrez le volant deux fois, et répétez votre phrase.",
        5: "Défaut du système de sécurité. Arrêtez-vous en sécurité.",
    },
}


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """Read a PCM WAV file as mono float in [-1, 1]."""
    with wave.open(str(path), "rb") as w:
        n, ch, width, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    if width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float64) - 128.0) / 128.0
    elif width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float64) / 32768.0
    else:
        raise ValueError(f"{path}: unsupported sample width {width}")
    return x.reshape(-1, ch).mean(axis=1), rate


def to_u8(x: np.ndarray, rate: int) -> bytes:
    """Resample to 8 kHz, normalise to 90 % full scale, quantise to unsigned 8-bit."""
    g = gcd(rate, RATE)
    y = resample_poly(x, RATE // g, rate // g)
    peak = float(np.max(np.abs(y))) or 1.0
    y = np.clip(y / peak * 0.9, -1.0, 1.0)
    return np.round(y * 127.0 + 128.0).astype(np.uint8).tobytes()


def synth(text: str, lang: str, path: Path) -> None:
    """Synthesise one prompt with espeak-ng."""
    voice = {"en": "en", "fr": "fr"}[lang]
    subprocess.run(["espeak-ng", "-v", voice, "-s", "150", "-w", str(path), text], check=True)


def main() -> None:
    """Write the prompt files for one language."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", default="en", choices=["en", "fr", "ar-tn"])
    ap.add_argument("--wav-dir", type=Path, help="recorded WAV files 1.wav 2.wav 3.wav 5.wav")
    args = ap.parse_args()
    out = OUT / args.lang
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for pid in (1, 2, 3, 5):
            if args.wav_dir is not None:
                src = args.wav_dir / f"{pid}.wav"
            elif args.lang in TEXTS:
                src = Path(tmp) / f"{pid}.wav"
                synth(TEXTS[args.lang][pid], args.lang, src)
            else:
                raise SystemExit("ar-tn needs --wav-dir with your own recordings")
            x, rate = read_wav(src)
            data = to_u8(x, rate)
            (out / f"{pid}.u8").write_bytes(data)
            print(f"{out / f'{pid}.u8'}: {len(data) / RATE:.1f} s")


if __name__ == "__main__":
    main()
