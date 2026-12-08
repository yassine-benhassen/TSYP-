"""Driver camera (Pi Camera Module via picamera2) and MediaPipe face landmarks.

Only derived numbers leave this module (mouth-corner gap, eye aspect ratio, head
pitch/yaw); images are never stored or transmitted. The preview frame is handed to the
local dashboard only.
"""

from __future__ import annotations

import math
import threading
from typing import Callable

import numpy as np

from .events import FaceFrame

# MediaPipe Face Mesh landmark indices (subject's own left/right).
MOUTH_L, MOUTH_R = 291, 61
EYE_L_OUT, EYE_R_OUT = 263, 33
EYE_L = (362, 385, 387, 263, 373, 380)   # p1..p6 for the eye aspect ratio
EYE_R = (33, 160, 158, 133, 153, 144)
CHIN, FOREHEAD = 152, 10


def _ear(pts: np.ndarray, idx: tuple[int, ...]) -> float:
    p1, p2, p3, p4, p5, p6 = (pts[i] for i in idx)
    horiz = float(np.linalg.norm(p1 - p4)) or 1e-6
    return (float(np.linalg.norm(p2 - p6)) + float(np.linalg.norm(p3 - p5))) / (2.0 * horiz)


def features(pts: np.ndarray, t: float) -> FaceFrame:
    """Face features from 468 (x, y, z) landmarks in pixels.

    The roll of the head is removed by rotating into the frame of the eye line, so
    a head tilt is not read as a mouth droop.
    """
    le, re_ = pts[EYE_L_OUT, :2], pts[EYE_R_OUT, :2]
    iod = float(np.linalg.norm(le - re_)) or 1e-6
    ang = math.atan2(float(le[1] - re_[1]), float(le[0] - re_[0]))
    c, s = math.cos(-ang), math.sin(-ang)
    rot = np.array([[c, -s], [s, c]])
    ml = rot @ pts[MOUTH_L, :2]
    mr = rot @ pts[MOUTH_R, :2]
    gap = float(ml[1] - mr[1]) / iod  # y down: > 0 means the subject's left corner is lower
    ear = (_ear(pts, EYE_L) + _ear(pts, EYE_R)) / 2.0
    # Head angles from the landmark depths (MediaPipe z, same scale as x):
    # pitch = tilt of the forehead->chin axis towards the camera (head drop is positive),
    # yaw = rotation of the eye line about the vertical axis.
    chin, top = pts[CHIN], pts[FOREHEAD]
    pitch = math.degrees(math.atan2(float(top[2] - chin[2]), float(chin[1] - top[1]) or 1e-6))
    yaw = math.degrees(math.atan2(float(pts[EYE_L_OUT, 2] - pts[EYE_R_OUT, 2]), iod))
    return FaceFrame(t=t, ok=True, gap=gap, ear=ear, pitch=pitch, yaw=yaw)


class Camera:
    """Capture thread: picamera2 frames -> MediaPipe -> FaceFrame callback."""

    def __init__(self, width: int, height: int, fps: int, mirror: bool,
                 on_face: Callable[[FaceFrame], None], clock: Callable[[], float]) -> None:
        self.size = (width, height)
        self.fps = fps
        self.mirror = mirror
        self.on_face = on_face
        self.clock = clock
        self.preview: np.ndarray | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)

    def start(self) -> None:
        """Start capturing."""
        self._thread.start()

    def stop(self) -> None:
        """Stop capturing."""
        self._stop.set()

    def _run(self) -> None:
        import mediapipe as mp  # heavy imports only on the Pi
        from picamera2 import Picamera2

        cam = Picamera2()
        cam.configure(cam.create_video_configuration(main={"size": self.size, "format": "RGB888"},
                                                     controls={"FrameRate": self.fps}))
        cam.start()
        mesh = mp.solutions.face_mesh.FaceMesh(max_num_faces=1, refine_landmarks=False,
                                               min_detection_confidence=0.5, min_tracking_confidence=0.5)
        try:
            while not self._stop.is_set():
                rgb = cam.capture_array()
                t = self.clock()
                # The front camera sees the driver's left on the image right; mirror only if
                # the camera itself already mirrors.
                if self.mirror:
                    rgb = np.ascontiguousarray(rgb[:, ::-1])
                res = mesh.process(rgb)
                h, w = rgb.shape[:2]
                if res.multi_face_landmarks:
                    lm = res.multi_face_landmarks[0].landmark
                    pts = np.array([(p.x * w, p.y * h, p.z * w) for p in lm])
                    self.on_face(features(pts, t))
                    for i in (MOUTH_L, MOUTH_R, EYE_L_OUT, EYE_R_OUT):
                        rgb[int(pts[i, 1]) - 2:int(pts[i, 1]) + 2, int(pts[i, 0]) - 2:int(pts[i, 0]) + 2] = (0, 255, 0)
                else:
                    self.on_face(FaceFrame(t=t, ok=False))
                self.preview = rgb
        finally:
            cam.stop()
            mesh.close()
