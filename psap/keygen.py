"""Create every key of the emergency path (run on the laptop, copy keys/vehicle to the Pi).

    python -m psap.keygen --host 192.168.1.50 [--pseudonyms 20]
    python -m psap.keygen --more-pseudonyms 20      # refill the vehicle pool later

keys/authority/  TLS CA key and pseudonym CA key (a stand-in for the manufacturer's
                 authorities: in a deployment they live on neither device)
keys/psap/       PSAP decryption key, TLS server certificate, CA public keys
keys/vehicle/    PSAP public key, TLS CA certificate, pseudonym pool (one per trip)
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from cgproto import emergency

REPO = Path(__file__).resolve().parents[1]


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "CabinGuard-ADI demo (simulated)")])


def _write(path: Path, data: bytes, secret: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if secret else 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _pem_key(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def make_tls(out: Path, hosts: list[str], days: int) -> None:
    """TLS CA (P-256) and a server certificate for the given hosts / IPs."""
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = (x509.CertificateBuilder().subject_name(_name("CabinGuard demo TLS CA")).issuer_name(_name("CabinGuard demo TLS CA"))
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=days))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                       data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                       crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    sans: list[x509.GeneralName] = []
    for h in hosts:
        try:
            sans.append(x509.IPAddress(ipaddress.ip_address(h)))
        except ValueError:
            sans.append(x509.DNSName(h))
    cert = (x509.CertificateBuilder().subject_name(_name("psap")).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    _write(out / "authority" / "tls_ca_key.pem", _pem_key(ca_key), secret=True)
    _write(out / "psap" / "tls_server_key.pem", _pem_key(key), secret=True)
    _write(out / "psap" / "tls_server.pem", cert.public_bytes(serialization.Encoding.PEM))
    _write(out / "vehicle" / "tls_ca.pem", ca.public_bytes(serialization.Encoding.PEM))


def issue_pseudonyms(out: Path, n: int, days: int) -> None:
    """Add n pseudonym certificates to the vehicle pool."""
    ca_key = emergency.load_private_key(str(out / "authority" / "pseudonym_ca_key.pem"))
    pool = out / "vehicle" / "pseudonyms"
    pool.mkdir(parents=True, exist_ok=True)
    start = len(list(pool.glob("pseudonym_*.json")))
    not_after = datetime.now(timezone.utc) + timedelta(days=days)
    for i in range(n):
        p = emergency.issue_pseudonym(ca_key, not_after)
        body = json.dumps({"cert": p.cert, "key_pem": _pem_key(p.key).decode()}).encode()
        _write(pool / f"pseudonym_{os.urandom(6).hex()}_{start + i:04d}.json", body, secret=True)


def main() -> None:
    """Generate the key set."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=REPO / "keys")
    ap.add_argument("--host", action="append", default=[], help="laptop IP or name (repeatable)")
    ap.add_argument("--pseudonyms", type=int, default=20)
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--more-pseudonyms", type=int, help="only add pseudonyms to an existing key set")
    args = ap.parse_args()
    out: Path = args.out
    if args.more_pseudonyms:
        issue_pseudonyms(out, args.more_pseudonyms, args.days)
        print(f"added {args.more_pseudonyms} pseudonyms to {out / 'vehicle' / 'pseudonyms'}")
        return
    if (out / "psap" / "psap_priv.pem").exists():
        raise SystemExit(f"{out} already holds keys; delete it first to start over")
    psap_key = ec.generate_private_key(ec.SECP256R1())
    _write(out / "psap" / "psap_priv.pem", _pem_key(psap_key), secret=True)
    emergency.save_public_key(psap_key.public_key(), str(out / "vehicle" / "psap_pub.pem"))
    pca = ec.generate_private_key(ec.SECP256R1())
    _write(out / "authority" / "pseudonym_ca_key.pem", _pem_key(pca), secret=True)
    emergency.save_public_key(pca.public_key(), str(out / "psap" / "pseudonym_ca_pub.pem"))
    make_tls(out, args.host or ["127.0.0.1", "localhost"], args.days)
    issue_pseudonyms(out, args.pseudonyms, args.days)
    print(f"keys written to {out}; copy {out / 'vehicle'} to the Pi (same path in the repo)")


if __name__ == "__main__":
    main()
