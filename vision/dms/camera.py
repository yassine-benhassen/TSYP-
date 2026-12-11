"""Camera / video sources.

Every source returns (frame_bgr, t_seconds). Live sources run a background
thread that always keeps only the newest frame, so a slow Raspberry Pi never
processes stale frames (latency stays low, frames are dropped instead).

Sources:
  webcam   - OpenCV VideoCapture (laptop development)
  picamera - Raspberry Pi camera through Picamera2 (Pi OS Bookworm+)
  rpicam   - Raspberry Pi camera through the `rpicam-vid` command (fallback,
             no Python camera library needed)
  video    - a recorded file; timestamps come from a `<video>.csv` sidecar
             written by tools/record.py, otherwise from the file's FPS.
"""
from __future__ import annotations

import csv
import shutil
import subprocess
import threading
import time
from pathlib import Path

import cv2
import numpy as np


class _LatestFrameSource:
    """Base class: a grabber thread keeps the most recent frame."""

    live = True

    def __init__(self):
        self._cond = threading.Condition()
        self._frame = None
        self._t = 0.0
        self._seq = 0
        self._read_seq = 0
        self._running = True
        self._error: Exception | None = None
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _start(self):
        self._thread.start()

    def _grab(self):  # -> np.ndarray | None
        raise NotImplementedError

    def _loop(self):
        try:
            while self._running:
                frame = self._grab()
                if frame is None:
                    continue
                t = time.monotonic()
                with self._cond:
                    self._frame, self._t = frame, t
                    self._seq += 1
                    self._cond.notify_all()
        except Exception as e:  # surface camera errors to the main thread
            self._error = e
            with self._cond:
                self._cond.notify_all()

    def read(self, timeout: float = 2.0):
        with self._cond:
            ok = self._cond.wait_for(lambda: self._seq != self._read_seq or self._error or not self._running, timeout)
            if self._error:
                raise RuntimeError(f"camera error: {self._error}") from self._error
            if not ok or self._frame is None:
                return None, None
            self._read_seq = self._seq
            return self._frame, self._t

    def close(self):
        self._running = False


class WebcamSource(_LatestFrameSource):
    name = "webcam"

    def __init__(self, index=0, width=640, height=480, fps=30):
        super().__init__()
        self.cap = cv2.VideoCapture(index)
        if not self.cap.isOpened():
            raise RuntimeError(f"cannot open webcam {index}")
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FPS, fps)
        self._start()

    def _grab(self):
        ok, frame = self.cap.read()
        if not ok:
            time.sleep(0.01)
            return None
        return frame

    def close(self):
        super().close()
        self._thread.join(timeout=1)
        self.cap.release()


class PiCameraSource(_LatestFrameSource):
    name = "picamera"

    def __init__(self, width=640, height=480, fps=30):
        super().__init__()
        from picamera2 import Picamera2  # only available on the Pi

        self.cam = Picamera2()
        # "RGB888" in Picamera2 is stored B,G,R in memory -> directly usable by OpenCV.
        conf = self.cam.create_video_configuration(
            main={"size": (width, height), "format": "RGB888"},
            controls={"FrameRate": float(fps)},
            buffer_count=4,
        )
        self.cam.configure(conf)
        self.cam.start()
        self._start()

    def _grab(self):
        return self.cam.capture_array("main")

    def close(self):
        super().close()
        self._thread.join(timeout=1)
        self.cam.stop()
        self.cam.close()


class RpicamSource(_LatestFrameSource):
    """Reads raw YUV420 frames from `rpicam-vid` (or the older `libcamera-vid`)."""

    name = "rpicam"

    def __init__(self, width=640, height=480, fps=30):
        super().__init__()
        exe = shutil.which("rpicam-vid") or shutil.which("libcamera-vid")
        if not exe:
            raise RuntimeError("rpicam-vid / libcamera-vid not found")
        self.w, self.h = width, height
        self.frame_bytes = width * height * 3 // 2
        cmd = [exe, "-t", "0", "-n", "--width", str(width), "--height", str(height),
               "--framerate", str(fps), "--codec", "yuv420", "-o", "-"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     bufsize=self.frame_bytes)
        self._start()

    def _grab(self):
        buf = self.proc.stdout.read(self.frame_bytes)
        if len(buf) < self.frame_bytes:
            raise RuntimeError("rpicam-vid stopped")
        yuv = np.frombuffer(buf, np.uint8).reshape(self.h * 3 // 2, self.w)
        return cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR_I420)

    def close(self):
        super().close()
        self.proc.terminate()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:  # hung camera process: force it
            self.proc.kill()
            self.proc.wait(timeout=2)


class VideoSource:
    """Replays a recorded video with its real timestamps (deterministic)."""

    live = False
    name = "video"

    def __init__(self, path, realtime=False):
        self.cap = cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            raise RuntimeError(f"cannot open video {path}")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.realtime = realtime
        self.idx = 0
        self.stamps = None
        sidecar = Path(path).with_suffix(".csv")
        if sidecar.exists():
            with open(sidecar, newline="") as f:
                self.stamps = [float(r["t"]) for r in csv.DictReader(f)]
        self._wall0 = None

    def read(self, timeout=None):
        ok, frame = self.cap.read()
        if not ok:
            return None, None
        if self.stamps and self.idx < len(self.stamps):
            t = self.stamps[self.idx] - self.stamps[0]
        else:
            t = self.idx / self.fps
        self.idx += 1
        if self.realtime:
            if self._wall0 is None:
                self._wall0 = time.monotonic() - t
            delay = self._wall0 + t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        return frame, t

    def close(self):
        self.cap.release()


_ROTATE = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


class RotatedSource:
    """Rotates every frame (camera mounted sideways / upside down)."""

    def __init__(self, src, degrees: int):
        self.src, self.code = src, _ROTATE[degrees]
        self.live, self.name = src.live, f"{src.name} (rotated {degrees})"

    def read(self, timeout=2.0):
        frame, t = self.src.read(timeout)
        return (None, None) if frame is None else (cv2.rotate(frame, self.code), t)

    def close(self):
        self.src.close()


def open_source(cfg: dict, override: str | None = None):
    src = _open_source(cfg, override)
    rot = int(cfg["camera"].get("rotate", 0)) % 360
    if rot and src.live:  # recorded videos are saved already rotated
        if rot not in _ROTATE:
            raise ValueError("camera.rotate must be 0, 90, 180 or 270")
        src = RotatedSource(src, rot)
    return src


def _open_source(cfg: dict, override: str | None = None):
    c = cfg["camera"]
    src = override or str(c.get("source", "auto"))
    w, h, fps = c["width"], c["height"], c["fps"]

    if src not in ("auto", "webcam", "picamera", "rpicam"):
        return VideoSource(src, realtime=c.get("realtime_video", False))
    if src == "webcam":
        return WebcamSource(c.get("index", 0), w, h, fps)
    if src == "picamera":
        return PiCameraSource(w, h, fps)
    if src == "rpicam":
        return RpicamSource(w, h, fps)

    # auto: Pi camera first, then webcam
    errors = []
    for factory in (lambda: PiCameraSource(w, h, fps),
                    lambda: RpicamSource(w, h, fps),
                    lambda: WebcamSource(c.get("index", 0), w, h, fps)):
        try:
            return factory()
        except Exception as e:  # noqa: BLE001 - try the next source
            errors.append(str(e))
    raise RuntimeError("no camera available: " + " | ".join(errors))
