"""Emergency message: minimal content, sign/verify, encryption, tamper and forgery."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from cgproto import emergency as em

NOW = datetime(2026, 12, 10, 10, 30, 12, tzinfo=timezone.utc)


@pytest.fixture()
def keys() -> dict:
    ca = ec.generate_private_key(ec.SECP256R1())
    psap = ec.generate_private_key(ec.SECP256R1())
    return {"ca": ca, "psap": psap, "pseudo": em.issue_pseudonym(ca, NOW + timedelta(days=30))}


def stroke_msg(pseudonym: str) -> dict:
    return em.build_message(
        etiology="stroke-suspected", pseudonym=pseudonym, confidence=0.93,
        vehicle={"phase": "STANDSTILL", "stop_location": "shoulder", "hazards": True},
        location=(36.80651234, 10.18149876), now=NOW,
        stroke={"deficit_side": "left", "signs": ["face", "arm"], "gaze_deviation": False,
                "last_known_well": NOW - timedelta(minutes=2)})


def test_message_is_minimal(keys: dict) -> None:
    m = stroke_msg(keys["pseudo"].name)
    assert set(m) <= em.ALLOWED_KEYS
    assert m["created_utc"] == "2026-12-10T10:30Z"           # minute-rounded
    assert m["confidence_band"] == "high"                    # banded, not the raw output
    assert m["location"] == {"lat": 36.80651, "lon": 10.1815}
    assert m["stroke"]["last_known_well_utc"] == "2026-12-10T10:28Z"
    text = json.dumps(m).lower()
    for word in ("vin", "name", "image", "audio", "ecg"):
        assert f'"{word}"' not in text


def test_forbidden_fields_refused(keys: dict) -> None:
    m = stroke_msg(keys["pseudo"].name)
    m["vehicle"]["vin"] = "VF1XXXXXXXX"
    with pytest.raises(ValueError):
        em.check_minimal(m)
    with pytest.raises(ValueError):
        em.check_minimal({**stroke_msg(keys["pseudo"].name), "driver": "x"})


def test_seal_open_roundtrip(keys: dict) -> None:
    m = stroke_msg(keys["pseudo"].name)
    env = em.seal(m, keys["pseudo"], keys["psap"].public_key())
    assert "stroke" not in json.dumps(env)  # encrypted
    opened = em.open_envelope(env, keys["psap"], keys["ca"].public_key(), NOW)
    assert opened.msg == m and opened.pseudonym == keys["pseudo"].name


def test_tampered_ciphertext_rejected(keys: dict) -> None:
    env = em.seal(stroke_msg(keys["pseudo"].name), keys["pseudo"], keys["psap"].public_key())
    ct = bytearray(em.b64d(env["ct"]))
    ct[5] ^= 0x01
    env["ct"] = em.b64e(bytes(ct))
    with pytest.raises(em.EnvelopeError, match="decryption failed"):
        em.open_envelope(env, keys["psap"], keys["ca"].public_key(), NOW)


def test_wrong_psap_cannot_read(keys: dict) -> None:
    env = em.seal(stroke_msg(keys["pseudo"].name), keys["pseudo"], keys["psap"].public_key())
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(em.EnvelopeError):
        em.open_envelope(env, other, keys["ca"].public_key(), NOW)


def test_uncertified_signer_rejected(keys: dict) -> None:
    rogue_ca = ec.generate_private_key(ec.SECP256R1())
    rogue = em.issue_pseudonym(rogue_ca, NOW + timedelta(days=1))
    env = em.seal(stroke_msg(rogue.name), rogue, keys["psap"].public_key())
    with pytest.raises(em.EnvelopeError, match="certificate"):
        em.open_envelope(env, keys["psap"], keys["ca"].public_key(), NOW)


def test_forged_signature_rejected(keys: dict) -> None:
    """A valid certificate replayed with a body signed by another key."""
    m = stroke_msg(keys["pseudo"].name)
    impostor = em.Pseudonym(ec.generate_private_key(ec.SECP256R1()), keys["pseudo"].cert)
    env = em.seal(m, impostor, keys["psap"].public_key())
    with pytest.raises(em.EnvelopeError, match="signature"):
        em.open_envelope(env, keys["psap"], keys["ca"].public_key(), NOW)


def test_expired_pseudonym_rejected(keys: dict) -> None:
    env = em.seal(stroke_msg(keys["pseudo"].name), keys["pseudo"], keys["psap"].public_key())
    with pytest.raises(em.EnvelopeError, match="expired"):
        em.open_envelope(env, keys["psap"], keys["ca"].public_key(), NOW + timedelta(days=31))


def test_hypo_message(keys: dict) -> None:
    m = em.build_message(etiology="possible-hypoglycemia", pseudonym=keys["pseudo"].name, confidence=0.75,
                         vehicle={}, location=(0, 0), now=NOW,
                         hypo={"last_prompt_answered": False, "impairment_minutes": 4})
    assert m["confidence_band"] == "medium" and m["hypo"]["impairment_minutes"] == 4
    with pytest.raises(ValueError):
        em.build_message(etiology="diabetes", pseudonym="P", confidence=1, vehicle={}, location=(0, 0), now=NOW)
