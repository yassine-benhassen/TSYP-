"""End to end over TLS 1.3: telematics -> simulated PSAP; store-and-forward, duplicates, tamper."""

from __future__ import annotations

import json
import socket
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pi.telematics import Telematics
from psap import keygen
from psap.receiver import Psap, make_server


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "keys"
    monkeypatch.setattr("sys.argv", ["keygen", "--out", str(out), "--pseudonyms", "2"])
    keygen.main()
    return out


def make_tel(keys: Path, tmp: Path, port: int, logs: list[str]) -> Telematics:
    v = keys / "vehicle"
    return Telematics(f"https://127.0.0.1:{port}/emergency", v / "tls_ca.pem", v / "psap_pub.pem",
                      v / "pseudonyms", tmp / "outbox", 0.1, (36.8, 10.18), logs.append)


def test_store_and_forward_then_delivery(keys: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")  # must be ignored: direct link
    port = free_port()
    logs: list[str] = []
    tel = make_tel(keys, tmp_path, port, logs)
    assert len(list((keys / "vehicle" / "pseudonyms").glob("*.json"))) == 1  # one used per trip
    now = datetime.now(timezone.utc)
    mid = tel.emergency("S", 0.95, {"phase": "STANDSTILL", "stop_location": "shoulder", "hazards": True}, now,
                        stroke={"deficit_side": "left", "signs": ["face", "arm"], "gaze_deviation": False,
                                "last_known_well": now})
    assert tel.flush() == 1                          # PSAP offline: kept
    assert any("stored" in s for s in logs)
    psap = Psap(keys, tmp_path / "inbox", timedelta(hours=24))
    srv = make_server(psap, keys, "127.0.0.1", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert tel.flush() == 0                      # delivered when the PSAP is back
        assert psap.messages[0]["msg"]["id"] == mid
        assert psap.messages[0]["msg"]["stroke"]["deficit_side"] == "left"
    finally:
        srv.shutdown()
        srv.server_close()


def test_duplicate_tamper_and_stale(keys: Path, tmp_path: Path) -> None:
    logs: list[str] = []
    tel = make_tel(keys, tmp_path, free_port(), logs)
    now = datetime.now(timezone.utc)
    mid = tel.emergency("H", 0.92, {}, now, hypo={"last_prompt_answered": False, "impairment_minutes": 3})
    env = (tmp_path / "outbox" / f"{mid}.json").read_bytes()
    psap = Psap(keys, tmp_path / "inbox", timedelta(hours=24))
    assert psap.receive(env) == (200, {"status": "verified", "id": mid})
    assert psap.receive(env)[1]["status"] == "duplicate"
    bad = json.loads(env)
    bad["nonce"] = bad["nonce"][::-1]
    assert psap.receive(json.dumps(bad).encode())[0] == 400
    old = tel.emergency("H", 0.92, {}, now - timedelta(hours=30), hypo={"last_prompt_answered": False,
                                                                       "impairment_minutes": 3})
    code, ans = psap.receive((tmp_path / "outbox" / f"{old}.json").read_bytes())
    assert code == 400 and ans["error"] == "stale message"
