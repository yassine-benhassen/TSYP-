"""The detection pipeline on a seeded synthetic drive (test fixture, not a result):
no false escalation on normal driving, the replayed hypoglycemia escalates, the acted
stroke starts verification within seconds, and the replay command runs end to end."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from pi.config import DEFAULT, load
from pi.hypo_replay import inject, load_profile, read_session, write_session
from pi.pipeline import Pipeline, to_wire
from synthetic_drive import normal_drive

ROOT = Path(__file__).resolve().parents[1]


def timeline(events: list) -> list[tuple[float, int, str]]:
    pipe = Pipeline(load())
    out: list[tuple[float, int, str]] = []
    for e in events:
        p = pipe.feed(e)
        if p is not None and (not out or (p.state, p.event) != out[-1][1:]):
            out.append((p.t, p.state, p.event))
    return out


@pytest.fixture(scope="module")
def drive() -> list:
    return normal_drive(840, seed=11)


def test_normal_drive_stays_idle(drive: list) -> None:
    assert max(s for _, s, _ in timeline(drive)) == 0


def test_replayed_hypoglycemia_escalates(drive: list) -> None:
    prof = load_profile()
    tl = timeline(inject(drive, prof))
    reached = {s: (t, e) for t, s, e in reversed(tl)}
    assert 2 in reached and 3 in reached
    assert reached[3][1] in ("H", "G")
    assert reached[2][0] > prof["onset_s"]          # nothing before the injected onset
    assert reached[3][0] - reached[2][0] >= 50      # verification only after the advisory held


def test_acted_stroke_verifies_fast() -> None:
    tl = timeline(normal_drive(300, seed=5, stroke_at=220, stroke_side="right"))
    first3 = next((t, e) for t, s, e in tl if s == 3)
    assert first3[1] == "S" and 220 <= first3[0] <= 225


def test_wire_format_carries_side() -> None:
    pipe = Pipeline(load())
    last = None
    for e in normal_drive(260, seed=6, stroke_at=200, stroke_side="right"):
        last = pipe.feed(e) or last
    raw = to_wire(last, 1, can_ok=True)
    assert raw[1] == 3 and raw[0] == 2              # s3, event S
    assert raw[5] & 0x03 == 0x03                    # face sign, right side


def test_injection_keeps_timebase(drive: list) -> None:
    out = inject(drive, load_profile())
    ts = [e.t for e in out]
    assert ts == sorted(ts) and ts[-1] <= drive[-1].t


def test_replay_cli(tmp_path: Path) -> None:
    session = tmp_path / "session.jsonl.gz"
    write_session(session, normal_drive(240, seed=9))
    assert len(read_session(session)) > 0
    cfg = yaml.safe_load(DEFAULT.read_text())
    cfg["logs"]["dir"] = str(tmp_path / "logs")
    cfg["telematics"]["pseudonyms"] = str(tmp_path / "none")
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "protocol" / "python")])}
    subprocess.run([sys.executable, "-m", "pi", "--config", str(cfg_path), "replay", "--session", str(session),
                    "--speed", "0", "--no-dashboard", "--no-inject"], check=True, env=env, cwd=ROOT, timeout=300)
    log = next((tmp_path / "logs").glob("run_*.log")).read_text()
    assert "start replay: normal drive, no injection" in log and "end replay" in log
    assert "proposal s2" not in log and "proposal s3" not in log
