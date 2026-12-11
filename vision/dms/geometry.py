"""Per-frame measurements computed from the face landmarks.

Landmark indices (MediaPipe 478-point mesh). "R_" / "L_" are the DRIVER's
right / left. In a non-mirrored camera image the driver's right side appears on
the image LEFT. Verified on a test portrait: 33 / 61 are image-left (driver's
right), 263 / 291 are image-right (driver's left).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .landmarks import FaceObs

# EAR order: p1 (corner), p2, p3 (upper lid), p4 (other corner), p5, p6 (lower lid)
R_EYE = (33, 160, 158, 133, 153, 144)   # 33 outer corner, 133 inner corner
L_EYE = (362, 385, 387, 263, 373, 380)  # 362 inner corner, 263 outer corner
R_IRIS, L_IRIS = 468, 473
MOUTH_R, MOUTH_L = 61, 291
EYE_OUTER_R, EYE_OUTER_L = 33, 263
DRAW_POINTS = R_EYE + L_EYE + (R_IRIS, L_IRIS, MOUTH_R, MOUTH_L, 1, 152, 10, 13, 14)


@dataclass
class Measurements:
    yaw: float          # deg, + = driver's left
    pitch: float        # deg, + = up
    roll: float         # deg
    ear_r: float
    ear_l: float
    iris_h: float       # horizontal iris position in the eye, 0..1, grows towards driver's left
    mouth_asym: float   # (left corner height - right corner height) / eye-corner distance
    face_cx: float      # face centre x in pixels
    face_size: float    # eye-corner distance in pixels

    @property
    def ear(self) -> float:
        return 0.5 * (self.ear_r + self.ear_l)

    @property
    def eye_asym(self) -> float:
        m = self.ear
        return (self.ear_l - self.ear_r) / m if m > 1e-6 else 0.0


def head_angles(R: np.ndarray) -> tuple[float, float, float]:
    """Yaw / pitch / roll (deg) from the face->camera rotation (camera y up, z towards viewer).

    The face's forward axis is R[:, 2]. If it points to the image right, the
    driver turned to their LEFT (camera is not mirrored) -> positive yaw.
    """
    n = R[:, 2]
    yaw = math.degrees(math.atan2(n[0], n[2]))
    pitch = math.degrees(math.atan2(n[1], math.hypot(n[0], n[2])))
    xa = R[:, 0]
    roll = math.degrees(math.atan2(xa[1], xa[0]))
    return yaw, pitch, roll


def ear(pts: np.ndarray, idx) -> float:
    p = pts[list(idx), :2]
    v = np.linalg.norm(p[1] - p[5]) + np.linalg.norm(p[2] - p[4])
    hz = np.linalg.norm(p[0] - p[3])
    return float(v / (2.0 * hz)) if hz > 1e-6 else 0.0


def _ratio_along(p, a, b) -> float:
    ab = b - a
    d = float(ab @ ab)
    return float((p - a) @ ab / d) if d > 1e-9 else 0.5


def iris_h(pts: np.ndarray) -> float:
    """Iris position along each eye, measured from the driver's-right corner to the
    driver's-left corner (0..1) and averaged over both eyes."""
    p = pts[:, :2]
    r = _ratio_along(p[R_IRIS], p[33], p[133])
    l = _ratio_along(p[L_IRIS], p[362], p[263])
    return 0.5 * (r + l)


def mouth_asymmetry(pts: np.ndarray, R: np.ndarray) -> float:
    """Mouth-corner height difference in the head's own frame (pose-compensated).

    Landmarks are converted to y-up / z-towards-viewer coordinates and rotated
    back by R^T, which removes head yaw / pitch / roll. Negative = the driver's
    LEFT mouth corner is lower than the right one.
    """
    P = pts[[EYE_OUTER_R, EYE_OUTER_L, MOUTH_R, MOUTH_L]].astype(np.float64)
    P = P * np.array([1.0, -1.0, -1.0])  # image coords -> y up, z towards viewer
    Q = P @ R                             # row-vector form of R^T p
    iod = np.linalg.norm(Q[1, :2] - Q[0, :2])
    if iod < 1e-6:
        return 0.0
    return float((Q[3, 1] - Q[2, 1]) / iod)


def measure(face: FaceObs) -> Measurements:
    pts = face.pts
    yaw, pitch, roll = head_angles(face.R)
    return Measurements(
        yaw=yaw, pitch=pitch, roll=roll,
        ear_r=ear(pts, R_EYE), ear_l=ear(pts, L_EYE),
        iris_h=iris_h(pts),
        mouth_asym=mouth_asymmetry(pts, face.R),
        face_cx=float(pts[:, 0].mean()),
        face_size=float(np.linalg.norm(pts[EYE_OUTER_L, :2] - pts[EYE_OUTER_R, :2])),
    )
