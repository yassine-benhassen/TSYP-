"""MediaPipe wrappers (Tasks API): face landmarks + head rotation, hand landmarks."""
from __future__ import annotations

import os
from dataclasses import dataclass

os.environ.setdefault("GLOG_minloglevel", "2")  # quieter MediaPipe logs

import mediapipe as mp  # noqa: E402
import numpy as np  # noqa: E402
from mediapipe.tasks.python import BaseOptions, vision  # noqa: E402


@dataclass
class FaceObs:
    pts: np.ndarray  # (478, 3): x, y in pixels (image coords, y down); z in pixel scale, negative = closer
    R: np.ndarray    # (3, 3) face->camera rotation, camera axes: x right, y UP, z towards the viewer


class _MonotonicTs:
    """VIDEO mode requires strictly increasing integer timestamps."""

    def __init__(self):
        self.last = -1

    def __call__(self, t: float) -> int:
        ms = int(t * 1000)
        if ms <= self.last:
            ms = self.last + 1
        self.last = ms
        return ms


class FaceTracker:
    def __init__(self, model_path: str):
        opts = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=0.5,
            min_face_presence_confidence=0.5,
            min_tracking_confidence=0.5,
            output_face_blendshapes=False,               # not needed -> saves CPU on the Pi
            output_facial_transformation_matrixes=True,  # gives head rotation for free
        )
        self.lm = vision.FaceLandmarker.create_from_options(opts)
        self.ts = _MonotonicTs()

    def process(self, rgb: np.ndarray, t: float) -> FaceObs | None:
        h, w = rgb.shape[:2]
        res = self.lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), self.ts(t))
        if not res.face_landmarks:
            return None
        pts = np.array([(p.x * w, p.y * h, p.z * w) for p in res.face_landmarks[0]], dtype=np.float32)
        R = np.asarray(res.facial_transformation_matrixes[0], dtype=np.float64)[:3, :3]
        return FaceObs(pts=pts, R=R)

    def close(self):
        self.lm.close()


class HandTracker:
    def __init__(self, model_path: str):
        opts = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.4,
            min_hand_presence_confidence=0.4,
            min_tracking_confidence=0.4,
        )
        self.lm = vision.HandLandmarker.create_from_options(opts)
        self.ts = _MonotonicTs()

    def process(self, rgb: np.ndarray, t: float) -> list[np.ndarray]:
        """Returns a list of (21, 2) pixel arrays, one per detected hand."""
        h, w = rgb.shape[:2]
        res = self.lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), self.ts(t))
        return [np.array([(p.x * w, p.y * h) for p in hand], dtype=np.float32) for hand in res.hand_landmarks]

    def close(self):
        self.lm.close()
