"""Emergency message: minimal content, pseudonymous signature, encryption to the PSAP.

Layers, inside out:

1. ``build_message`` makes the minimal JSON body (no name, VIN, image, audio, raw signal).
2. ``seal`` signs the canonical body with the vehicle's *per-trip pseudonym key*
   (ECDSA P-256 / SHA-256). The pseudonym key carries a certificate from a pseudonym
   CA, so the PSAP can check that a genuine CabinGuard unit sent it without learning
   which vehicle it is; a new pseudonym is used for every trip.
3. The signed inner document is encrypted to the PSAP public key with ECIES:
   ephemeral P-256 ECDH -> HKDF-SHA256 -> AES-256-GCM (AAD binds the ephemeral key).
4. Transport is HTTPS with TLS 1.3 (``pi/telematics.py``).

``open_envelope`` reverses 3 and 2 and raises ``EnvelopeError`` on any failure.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VERSION = 1
HKDF_INFO = b"CabinGuard-ADI emergency v1"
AAD_TAG = b"CG-EM-v1"
ETIOLOGIES = ("stroke-suspected", "possible-hypoglycemia", "unresponsive-cause-unknown")
ALLOWED_KEYS = {
    "v", "id", "pseudonym", "created_utc", "etiology", "confidence_band", "state",
    "vehicle", "location", "stroke", "hypo",
}
FORBIDDEN_KEYS = {"name", "vin", "image", "audio", "ecg", "raw", "face", "plate", "phone"}


class EnvelopeError(Exception):
    """The envelope could not be decrypted, verified or parsed."""


def b64e(data: bytes) -> str:
    """Base64 (standard alphabet) to str."""
    return base64.b64encode(data).decode()


def b64d(text: str) -> bytes:
    """Strict base64 decode."""
    return base64.b64decode(text.encode(), validate=True)


def canonical(obj: Any) -> bytes:
    """Canonical JSON bytes (sorted keys, no spaces) used for signing."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def minute_utc(t: datetime) -> str:
    """ISO-8601 UTC time rounded down to the minute."""
    return t.astimezone(timezone.utc).replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%MZ")


def pub_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    """Uncompressed X9.62 point."""
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def pub_from_bytes(data: bytes) -> ec.EllipticCurvePublicKey:
    """Load an uncompressed P-256 point."""
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data)


def confidence_band(p: float) -> str:
    """Band a probability so the exact model output does not leave the vehicle."""
    return "high" if p >= 0.9 else "medium" if p >= 0.7 else "low"


def build_message(
    *,
    etiology: str,
    pseudonym: str,
    confidence: float,
    vehicle: dict[str, Any],
    location: tuple[float, float],
    now: datetime,
    stroke: dict[str, Any] | None = None,
    hypo: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the minimal emergency body.

    stroke: {"deficit_side": "left"|"right"|"unknown", "signs": [...], "gaze_deviation": bool,
             "last_known_well": datetime}
    hypo:   {"last_prompt_answered": bool, "impairment_minutes": int}
    """
    if etiology not in ETIOLOGIES:
        raise ValueError(f"unknown etiology {etiology!r}")
    msg: dict[str, Any] = {
        "v": VERSION,
        "id": os.urandom(16).hex(),
        "pseudonym": pseudonym,
        "created_utc": minute_utc(now),
        "etiology": etiology,
        "confidence_band": confidence_band(confidence),
        "state": "s6-minimum-risk-manoeuvre",
        "vehicle": {
            "phase": str(vehicle.get("phase", "unknown")),
            "stop_location": str(vehicle.get("stop_location", "none")),
            "hazards": bool(vehicle.get("hazards", False)),
        },
        "location": {"lat": round(float(location[0]), 5), "lon": round(float(location[1]), 5)},
    }
    if stroke is not None:
        lkw = stroke["last_known_well"]
        msg["stroke"] = {
            "deficit_side": stroke.get("deficit_side", "unknown"),
            "signs": sorted(stroke.get("signs", [])),
            "gaze_deviation": bool(stroke.get("gaze_deviation", False)),
            "last_known_well_utc": minute_utc(lkw),
        }
    if hypo is not None:
        msg["hypo"] = {
            "last_prompt_answered": bool(hypo["last_prompt_answered"]),
            "impairment_minutes": int(hypo["impairment_minutes"]),
        }
    check_minimal(msg)
    return msg


def _keys(obj: Any) -> set[str]:
    """Every field name at any depth."""
    if isinstance(obj, dict):
        return set(obj) | set().union(*(_keys(v) for v in obj.values()))
    if isinstance(obj, list):
        return set().union(*(_keys(v) for v in obj)) if obj else set()
    return set()


def check_minimal(msg: dict[str, Any]) -> None:
    """Raise ValueError if the body carries any field outside the minimal set."""
    extra = set(msg) - ALLOWED_KEYS
    if extra:
        raise ValueError(f"fields not allowed in an emergency message: {sorted(extra)}")
    bad = {k.lower() for k in _keys(msg)} & FORBIDDEN_KEYS
    if bad:
        raise ValueError(f"forbidden field(s): {sorted(bad)}")


# --- pseudonym certificates -------------------------------------------------------------


@dataclass(frozen=True)
class Pseudonym:
    """A per-trip signing key and its certificate from the pseudonym CA."""

    key: ec.EllipticCurvePrivateKey
    cert: dict[str, str]

    @property
    def name(self) -> str:
        """The pseudonym string carried in the message (hash of the public key)."""
        return "P-" + hashlib.sha256(b64d(self.cert["pub"])).hexdigest()[:16]


def issue_pseudonym(ca_key: ec.EllipticCurvePrivateKey, not_after: datetime) -> Pseudonym:
    """CA side: create one pseudonym key pair and certify its public key."""
    key = ec.generate_private_key(ec.SECP256R1())
    pub = b64e(pub_bytes(key.public_key()))
    na = not_after.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    sig = ca_key.sign(canonical({"pub": pub, "not_after": na}), ec.ECDSA(hashes.SHA256()))
    return Pseudonym(key, {"pub": pub, "not_after": na, "sig": b64e(sig)})


def verify_cert(cert: dict[str, str], ca_pub: ec.EllipticCurvePublicKey, now: datetime) -> ec.EllipticCurvePublicKey:
    """PSAP side: check a pseudonym certificate; return the certified public key."""
    try:
        ca_pub.verify(
            b64d(cert["sig"]),
            canonical({"pub": cert["pub"], "not_after": cert["not_after"]}),
            ec.ECDSA(hashes.SHA256()),
        )
    except (InvalidSignature, KeyError, ValueError) as exc:
        raise EnvelopeError("pseudonym certificate invalid") from exc
    not_after = datetime.strptime(cert["not_after"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    if now > not_after:
        raise EnvelopeError("pseudonym certificate expired")
    return pub_from_bytes(b64d(cert["pub"]))


# --- seal / open ------------------------------------------------------------------------


def _hkdf(shared: bytes, eph: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=eph, info=HKDF_INFO).derive(shared)


def seal(msg: dict[str, Any], pseudonym: Pseudonym, psap_pub: ec.EllipticCurvePublicKey) -> dict[str, str | int]:
    """Sign the body with the pseudonym key, then encrypt to the PSAP public key."""
    check_minimal(msg)
    body = canonical(msg)
    sig = pseudonym.key.sign(body, ec.ECDSA(hashes.SHA256()))
    inner = canonical({"msg": msg, "sig": b64e(sig), "cert": pseudonym.cert})
    eph_key = ec.generate_private_key(ec.SECP256R1())
    eph = pub_bytes(eph_key.public_key())
    key = _hkdf(eph_key.exchange(ec.ECDH(), psap_pub), eph)
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, inner, eph + AAD_TAG)
    return {"v": VERSION, "eph": b64e(eph), "nonce": b64e(nonce), "ct": b64e(ct)}


@dataclass(frozen=True)
class Opened:
    """A verified emergency message."""

    msg: dict[str, Any]
    pseudonym: str


def open_envelope(
    env: dict[str, Any], psap_key: ec.EllipticCurvePrivateKey, ca_pub: ec.EllipticCurvePublicKey, now: datetime
) -> Opened:
    """Decrypt, check the pseudonym certificate and the signature; raise EnvelopeError otherwise."""
    try:
        if env.get("v") != VERSION:
            raise EnvelopeError("unknown envelope version")
        eph = b64d(env["eph"])
        key = _hkdf(psap_key.exchange(ec.ECDH(), pub_from_bytes(eph)), eph)
        inner = json.loads(AESGCM(key).decrypt(b64d(env["nonce"]), b64d(env["ct"]), eph + AAD_TAG))
    except InvalidTag as exc:
        raise EnvelopeError("decryption failed (tampered or not for this PSAP)") from exc
    except (KeyError, ValueError, TypeError) as exc:
        raise EnvelopeError(f"malformed envelope: {exc}") from exc
    pub = verify_cert(inner.get("cert", {}), ca_pub, now)
    msg = inner.get("msg")
    if not isinstance(msg, dict):
        raise EnvelopeError("no message body")
    try:
        pub.verify(b64d(inner["sig"]), canonical(msg), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, KeyError, ValueError) as exc:
        raise EnvelopeError("signature invalid") from exc
    name = "P-" + hashlib.sha256(b64d(inner["cert"]["pub"])).hexdigest()[:16]
    if msg.get("pseudonym") != name:
        raise EnvelopeError("pseudonym does not match the certificate")
    try:
        check_minimal(msg)
    except ValueError as exc:
        raise EnvelopeError(str(exc)) from exc
    return Opened(msg, name)


def message_age(msg: dict[str, Any], now: datetime) -> timedelta:
    """Age of a message from its minute-rounded creation time."""
    created = datetime.strptime(msg["created_utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    return now - created


def save_private_key(key: ec.EllipticCurvePrivateKey, path: str) -> None:
    """Write a PEM private key readable only by the owner."""
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)


def load_private_key(path: str) -> ec.EllipticCurvePrivateKey:
    """Read a PEM P-256 private key."""
    with open(path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("not an EC key")
    return key


def save_public_key(key: ec.EllipticCurvePublicKey, path: str) -> None:
    """Write a PEM public key."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))


def load_public_key(path: str) -> ec.EllipticCurvePublicKey:
    """Read a PEM P-256 public key."""
    with open(path, "rb") as f:
        key = serialization.load_pem_public_key(f.read())
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise ValueError("not an EC key")
    return key
