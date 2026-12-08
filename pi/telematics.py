"""Telematics role on the Pi: emergency message at s6, sent over TLS 1.3, store-and-forward.

Keys come from ``python -m psap.keygen`` (vehicle side: PSAP public key, TLS CA and a
pool of pseudonym certificates; one pseudonym is used per trip and then discarded).
"""

from __future__ import annotations

import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from cgproto import emergency

ETIOLOGY = {"S": "stroke-suspected", "H": "possible-hypoglycemia", "G": "possible-hypoglycemia",
            "U": "unresponsive-cause-unknown"}


def take_pseudonym(directory: Path) -> emergency.Pseudonym:
    """Use the next unused pseudonym of the pool and remove it from the pool."""
    files = sorted(directory.glob("pseudonym_*.json"))
    if not files:
        raise FileNotFoundError(f"no pseudonym left in {directory}: run python -m psap.keygen --pseudonyms N")
    path = files[0]
    data = json.loads(path.read_text(encoding="utf-8"))
    key = serialization.load_pem_private_key(data["key_pem"].encode(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("pseudonym key is not an EC key")
    path.unlink()  # one trip, one pseudonym
    return emergency.Pseudonym(key, data["cert"])


class Telematics:
    """Builds, seals, queues and sends the emergency message."""

    def __init__(self, url: str, tls_ca: Path, psap_pub: Path, pseudonyms: Path, outbox: Path,
                 retry_s: float, location: tuple[float, float], log: Callable[[str], None]) -> None:
        self.url = url
        self.ctx = ssl.create_default_context(cafile=str(tls_ca))
        self.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        # Direct connection: the emergency link must not depend on a system proxy setting.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                  urllib.request.HTTPSHandler(context=self.ctx))
        self.psap_pub = emergency.load_public_key(str(psap_pub))
        self.pseudonym = take_pseudonym(pseudonyms)
        self.outbox = outbox
        self.outbox.mkdir(parents=True, exist_ok=True)
        self.retry_s = retry_s
        self.location = location
        self.log = log
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, name="telematics", daemon=True)
        self._offline_logged = False

    def start(self) -> None:
        """Start the sender (it also delivers messages left in the outbox earlier)."""
        self._thread.start()

    def stop(self) -> None:
        """Stop the sender; queued messages stay in the outbox."""
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=2.0)

    def emergency(self, event: str, confidence: float, vehicle: dict[str, Any], now: datetime,
                  stroke: dict[str, Any] | None = None, hypo: dict[str, Any] | None = None) -> str:
        """Build, sign, encrypt and queue the message; returns its id."""
        msg = emergency.build_message(
            etiology=ETIOLOGY.get(event, "unresponsive-cause-unknown"), pseudonym=self.pseudonym.name,
            confidence=confidence, vehicle=vehicle, location=self.location, now=now, stroke=stroke, hypo=hypo)
        env = emergency.seal(msg, self.pseudonym, self.psap_pub)
        tmp = self.outbox / f"{msg['id']}.tmp"
        tmp.write_text(json.dumps(env), encoding="utf-8")
        os.replace(tmp, self.outbox / f"{msg['id']}.json")
        self.log(f"emergency message queued id={msg['id'][:8]} etiology={msg['etiology']}")
        self._wake.set()
        return str(msg["id"])

    def _post(self, body: bytes) -> dict[str, Any]:
        req = urllib.request.Request(self.url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        with self.opener.open(req, timeout=5) as resp:
            return json.loads(resp.read().decode())

    def flush(self) -> int:
        """Try to deliver every queued message once; returns how many remain."""
        pending = sorted(self.outbox.glob("*.json"))
        for path in pending:
            try:
                ack = self._post(path.read_bytes())
            except (urllib.error.URLError, OSError, ValueError) as exc:
                if not self._offline_logged:
                    self.log(f"PSAP unreachable ({type(exc).__name__}) -> stored, retry every {self.retry_s:g} s")
                    self._offline_logged = True
                return len(pending)
            self._offline_logged = False
            if ack.get("status") in ("verified", "duplicate"):
                path.unlink()
                self.log(f"emergency message delivered id={path.stem[:8]} psap={ack.get('status')}")
            else:
                self.log(f"PSAP refused id={path.stem[:8]}: {ack.get('error', '?')}")
                path.rename(path.with_suffix(".refused"))
        return len(list(self.outbox.glob("*.json")))

    def _run(self) -> None:
        while not self._stop.is_set():
            remaining = self.flush()
            self._wake.wait(self.retry_s if remaining else 3600.0)
            self._wake.clear()


def utc_from_session(clock_now: float, t_session: float) -> datetime:
    """Wall-clock UTC time of a session-clock instant."""
    return datetime.fromtimestamp(time.time() - (clock_now - t_session), tz=timezone.utc)
