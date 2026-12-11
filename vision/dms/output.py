"""Publishes the CV state as JSON.

UDP datagrams (one JSON object each) go to the fusion module, which also
receives the other sensors (CGM, heart rate, ...). Optional JSONL log for
offline evaluation.
"""
from __future__ import annotations

import json
import socket
from pathlib import Path


class Publisher:
    def __init__(self, cfg: dict, log_path: str | None = None):
        c = cfg["output"]
        self.period = 1.0 / c.get("rate_hz", 10)
        self.next_t = -1.0
        self.sock = None
        if c.get("udp_enabled"):
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addr = (c["udp_host"], int(c["udp_port"]))
        log_path = log_path or c.get("jsonl_path")
        self.log = None
        if log_path:
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            self.log = open(log_path, "w", encoding="utf-8")

    def publish(self, state: dict):
        t = state["t"]
        if t < self.next_t:
            return
        self.next_t = t + self.period
        msg = json.dumps(state, separators=(",", ":"))
        if self.sock:
            try:
                self.sock.sendto(msg.encode(), self.addr)
            except OSError:
                pass
        if self.log:
            self.log.write(msg + "\n")

    def close(self):
        if self.log:
            self.log.close()
        if self.sock:
            self.sock.close()
