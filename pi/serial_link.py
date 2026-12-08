"""USB-serial link to the SDM (sensor ESP32-S3): frames decoded by the shared C library."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from cgproto import hostlink

from .events import SensorFrame

SENSOR_DT = 0.008  # 125 Hz


@dataclass
class Handlers:
    """Callbacks for the frame types the SDM sends."""

    sensor: Callable[[SensorFrame], None]
    status: Callable[[hostlink.Status], None]
    log: Callable[[str], None]
    prompt: Callable[[int, int], None]
    audio: Callable[[int, np.ndarray], None]  # (attempt, samples in [-1, 1]); attempt 0 = enrolment


@dataclass
class _AudioBuf:
    attempt: int = -1
    chunks: list[np.ndarray] = field(default_factory=list)


class SdmLink:
    """Reader thread plus writers for proposals, speech verdicts and enrolment requests."""

    def __init__(self, port: str, handlers: Handlers, clock: Callable[[], float]) -> None:
        import serial  # pyserial

        self.ser = serial.Serial(port, 921600, timeout=0.05)
        self.h = handlers
        self.clock = clock
        self.dec = hostlink.Decoder()
        self._seq_last: int | None = None
        self._seq_base = 0
        self._t_first: float | None = None
        self._audio = _AudioBuf()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="sdm-link", daemon=True)
        self.last_rx = 0.0

    def start(self) -> None:
        """Start reading."""
        self._thread.start()

    def stop(self) -> None:
        """Stop reading and close the port."""
        self._stop.set()
        self._thread.join(timeout=1.0)
        self.ser.close()

    def _write(self, ftype: int, payload: bytes) -> None:
        with self._lock:
            self.ser.write(hostlink.encode(ftype, payload))

    def send_proposal(self, payload: bytes) -> None:
        """Send a PROPOSAL payload (see pipeline.to_wire)."""
        self._write(hostlink.PROPOSAL, payload)

    def send_speech(self, attempt: int, verdict: int) -> None:
        """Send the speech verdict of one attempt."""
        self._write(hostlink.SPEECH, bytes([attempt & 0xFF, verdict & 0xFF]))

    def request_enrol(self) -> None:
        """Ask the SDM to record one enrolment sentence (accepted only in s0)."""
        self._write(hostlink.ENROL, b"")

    def _data_time(self, seq: int) -> float:
        """Unwrap the 16-bit sequence into a time base aligned with the session clock."""
        if self._seq_last is not None and seq < self._seq_last and self._seq_last - seq > 32768:
            self._seq_base += 65536
        self._seq_last = seq
        n = self._seq_base + seq
        if self._t_first is None:
            self._t_first = self.clock() - n * SENSOR_DT
        return self._t_first + n * SENSOR_DT

    def _dispatch(self, f: hostlink.Frame) -> None:
        if f.type == hostlink.SENSOR:
            s = hostlink.unpack(hostlink.Sensor, f.payload)
            if s is not None:
                self.h.sensor(SensorFrame(
                    t=self._data_time(s.seq), seq=s.seq, flags=s.flags, ecg=(s.ecg[0], s.ecg[1]),
                    gsr=s.gsr, fsr_l=s.fsr_l, fsr_r=s.fsr_r, acc=tuple(s.acc), gyr=tuple(s.gyr)))
        elif f.type == hostlink.STATUS:
            st = hostlink.unpack(hostlink.Status, f.payload)
            if st is not None:
                self.h.status(st)
        elif f.type == hostlink.LOG:
            self.h.log(f.payload.decode("ascii", "replace"))
        elif f.type == hostlink.PROMPT and len(f.payload) == 2:
            self.h.prompt(f.payload[0], f.payload[1])
        elif f.type == hostlink.AUDIO and len(f.payload) >= 3:
            attempt = f.payload[2]
            if attempt != self._audio.attempt:
                self._audio = _AudioBuf(attempt)
            self._audio.chunks.append(np.frombuffer(f.payload[3:], dtype="<i2").astype(np.float32) / 32768.0)
        elif f.type == hostlink.AUDIO_END and len(f.payload) == 2:
            attempt = f.payload[0]
            chunks = self._audio.chunks if self._audio.attempt == attempt else []
            self._audio = _AudioBuf()
            self.h.audio(attempt, np.concatenate(chunks) if chunks else np.zeros(0, np.float32))

    def _run(self) -> None:
        while not self._stop.is_set():
            data = self.ser.read(4096)
            if not data:
                continue
            self.last_rx = time.monotonic()
            for frame in self.dec.feed(data):
                self._dispatch(frame)
