"""SIMULATED emergency service (PSAP): receives, verifies, decrypts and shows messages.

    python -m psap.receiver [--keys keys] [--port 8443]      then open https://<laptop>:8443/

This is a demo stand-in, not a real emergency service. It accepts only messages that
decrypt with its key, carry a valid pseudonym certificate and signature, contain only
the minimal fields, are not older than --max-age-h, and were not received before.
"""

from __future__ import annotations

import argparse
import html
import json
import ssl
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from cgproto import emergency

REPO = Path(__file__).resolve().parents[1]
MAX_BODY = 64 * 1024
BANNER = "SIMULATED EMERGENCY SERVICE (PSAP) - demo stand-in, not a real emergency service"


class Psap:
    """Verification state shared by the request handlers."""

    def __init__(self, keys: Path, inbox: Path, max_age: timedelta) -> None:
        self.key = emergency.load_private_key(str(keys / "psap" / "psap_priv.pem"))
        self.ca_pub = emergency.load_public_key(str(keys / "psap" / "pseudonym_ca_pub.pem"))
        self.inbox = inbox
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.max_age = max_age
        self.lock = threading.Lock()
        self.messages: list[dict[str, Any]] = [json.loads(p.read_text()) for p in sorted(inbox.glob("*.json"))]
        self.seen = {m["msg"]["id"] for m in self.messages}

    def receive(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """Verify one envelope; returns (HTTP status, JSON answer)."""
        now = datetime.now(timezone.utc)
        try:
            env = json.loads(body)
            opened = emergency.open_envelope(env, self.key, self.ca_pub, now)
            age = emergency.message_age(opened.msg, now)
        except (emergency.EnvelopeError, ValueError, KeyError, TypeError) as exc:
            print(f"PSAP REJECTED: {exc}", flush=True)
            return 400, {"status": "rejected", "error": str(exc)}
        msg = opened.msg
        if age > self.max_age:
            print(f"PSAP REJECTED: stale message ({age})", flush=True)
            return 400, {"status": "rejected", "error": "stale message"}
        with self.lock:
            if msg["id"] in self.seen:
                print(f"PSAP duplicate id={msg['id'][:8]} (already received, ignored)", flush=True)
                return 200, {"status": "duplicate", "id": msg["id"]}
            self.seen.add(msg["id"])
            record = {"received_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "delay_min": round(age.total_seconds() / 60.0), "msg": msg}
            self.messages.append(record)
            (self.inbox / f"{msg['id']}.json").write_text(json.dumps(record, indent=1))
        print(f"PSAP verified id={msg['id'][:8]} etiology={msg['etiology']} pseudonym={opened.pseudonym}", flush=True)
        for line in describe(msg):
            print("     " + line, flush=True)
        return 200, {"status": "verified", "id": msg["id"]}


def describe(msg: dict[str, Any]) -> list[str]:
    """Human-readable lines of a verified message."""
    v, loc = msg["vehicle"], msg["location"]
    lines = [f"etiology: {msg['etiology']} (confidence {msg['confidence_band']})",
             f"created: {msg['created_utc']}   pseudonym: {msg['pseudonym']}",
             f"vehicle: {v['phase']}, stop {v['stop_location']}, hazards {'on' if v['hazards'] else 'off'}",
             f"location: {loc['lat']:.5f}, {loc['lon']:.5f}"]
    if "stroke" in msg:
        s = msg["stroke"]
        lines.append(f"stroke: deficit side {s['deficit_side']}, signs {', '.join(s['signs']) or '-'}, "
                     f"gaze deviation {'yes' if s['gaze_deviation'] else 'no'}, "
                     f"last known well {s['last_known_well_utc']}")
    if "hypo" in msg:
        h = msg["hypo"]
        lines.append(f"possible hypoglycemia: last prompt answered {'yes' if h['last_prompt_answered'] else 'no'}, "
                     f"impaired for {h['impairment_minutes']} min - check glucose")
    return lines


def page(psap: Psap) -> bytes:
    """The HTML view (auto-refresh, no external resources)."""
    rows = []
    for rec in reversed(psap.messages):
        m = rec["msg"]
        details = "<br>".join(html.escape(x) for x in describe(m))
        delay = f" (stored and forwarded, {rec['delay_min']} min late)" if rec["delay_min"] > 1 else ""
        rows.append(f"<div class='msg'><b>{html.escape(rec['received_utc'])}</b>{html.escape(delay)}"
                    f"<br>{details}</div>")
    body = "".join(rows) or "<p>No message received.</p>"
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><meta http-equiv='refresh' content='2'>"
            f"<title>Simulated PSAP</title><style>body{{font-family:sans-serif;margin:24px;background:#111;color:#eee}}"
            f".banner{{background:#b00;color:#fff;padding:14px;font-size:22px;font-weight:bold}}"
            f".msg{{border:1px solid #555;margin:12px 0;padding:12px;font-size:18px}}</style></head>"
            f"<body><div class='banner'>{html.escape(BANNER)}</div>{body}</body></html>").encode()


def make_server(psap: Psap, keys: Path, host: str, port: int) -> ThreadingHTTPServer:
    """HTTPS server, TLS 1.3 only."""

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, data: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802 - http.server API
            self._send(200, page(psap), "text/html; charset=utf-8")

        def do_POST(self) -> None:  # noqa: N802 - http.server API
            n = int(self.headers.get("Content-Length", "0"))
            if self.path != "/emergency" or n <= 0 or n > MAX_BODY:
                self._send(400, b'{"status":"rejected","error":"bad request"}', "application/json")
                return
            code, answer = psap.receive(self.rfile.read(n))
            self._send(code, json.dumps(answer).encode(), "application/json")

        def log_message(self, fmt: str, *args: Any) -> None:
            return  # the verdict lines above are the log

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(str(keys / "psap" / "tls_server.pem"), str(keys / "psap" / "tls_server_key.pem"))
    server = ThreadingHTTPServer((host, port), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    return server


def main() -> None:
    """Run the receiver until Ctrl-C."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys", type=Path, default=REPO / "keys")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--inbox", type=Path, default=REPO / "psap" / "inbox")
    ap.add_argument("--max-age-h", type=float, default=24.0)
    args = ap.parse_args()
    psap = Psap(args.keys, args.inbox, timedelta(hours=args.max_age_h))
    server = make_server(psap, args.keys, args.host, args.port)
    print(BANNER, flush=True)
    print(f"listening on https://{args.host}:{args.port}/ (TLS 1.3)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
