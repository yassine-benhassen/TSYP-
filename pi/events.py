"""Time-stamped inputs of the detection pipeline (live or replayed)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

SF_LO_PLUS = 1 << 0
SF_LO_MINUS = 1 << 1
SF_ADS_OK = 1 << 2
SF_IMU_OK = 1 << 3


@dataclass(frozen=True)
class SensorFrame:
    """One 125 Hz packet from the SDM. t is data time in seconds."""

    t: float
    seq: int
    flags: int
    ecg: tuple[int, int]
    gsr: int
    fsr_l: int
    fsr_r: int
    acc: tuple[int, int, int]
    gyr: tuple[int, int, int]

    @property
    def lead_off(self) -> bool:
        """Either ECG electrode is off."""
        return bool(self.flags & (SF_LO_PLUS | SF_LO_MINUS))

    @property
    def ads_ok(self) -> bool:
        """ADS1115 (GSR, grips) answered."""
        return bool(self.flags & SF_ADS_OK)

    @property
    def imu_ok(self) -> bool:
        """MPU-6050 answered."""
        return bool(self.flags & SF_IMU_OK)

    def to_dict(self) -> dict[str, Any]:
        """Serialisable form for session logs."""
        d = asdict(self)
        d["k"] = "s"
        return d


@dataclass(frozen=True)
class FaceFrame:
    """Face features of one camera frame, in the driver's left/right.

    gap: (y of the driver's left mouth corner - y of the right one) / inter-ocular
    distance, image y pointing down, so a positive value means the left corner is lower.
    """

    t: float
    ok: bool
    gap: float = 0.0
    ear: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialisable form for session logs."""
        d = asdict(self)
        d["k"] = "f"
        return d


def from_dict(d: dict[str, Any]) -> SensorFrame | FaceFrame:
    """Rebuild an event from a session-log line."""
    kind = d.get("k")
    body = {k: v for k, v in d.items() if k != "k"}
    if kind == "s":
        body["ecg"] = tuple(body["ecg"])
        body["acc"] = tuple(body["acc"])
        body["gyr"] = tuple(body["gyr"])
        return SensorFrame(**body)
    if kind == "f":
        return FaceFrame(**body)
    raise ValueError(f"unknown event kind {kind!r}")


@dataclass
class Signs:
    """Active signs at one instant, with sides, onsets, availability and live values."""

    t: float
    face: bool = False
    face_side: str | None = None
    arm: bool = False
    arm_side: str | None = None
    gaze: bool = False
    collapse: bool = False
    steer: bool = False
    steer_rising: bool = False
    eye: bool = False
    hr_up: bool = False
    hr_down: bool = False
    gsr: bool = False
    tremor: bool = False
    onset: dict[str, float] = field(default_factory=dict)
    avail: dict[str, bool] = field(default_factory=dict)
    values: dict[str, float] = field(default_factory=dict)

    def active(self) -> list[str]:
        """Names of the active signs."""
        names = ["face", "arm", "gaze", "collapse", "steer", "eye", "hr_up", "hr_down", "gsr", "tremor"]
        return [n for n in names if getattr(self, n)]
