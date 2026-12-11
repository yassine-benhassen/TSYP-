"""Result tools: exact intervals, analytical values, and log parsing on fixture logs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import analytical, logs_to_results
from tools.ci_binomial import clopper_pearson, poisson_rate


def test_clopper_pearson_known_values() -> None:
    lo, hi = clopper_pearson(0, 10)
    assert lo == 0.0 and abs(hi - 0.3085) < 1e-4
    lo, hi = clopper_pearson(9, 10)
    assert abs(lo - 0.5550) < 1e-4 and abs(hi - 0.9975) < 1e-4
    with pytest.raises(ValueError):
        clopper_pearson(3, 2)


def test_poisson_rate() -> None:
    r, lo, hi = poisson_rate(0, 1.0)
    assert r == 0 and lo == 0 and abs(hi - 3.689) < 1e-3


def test_analytical_values() -> None:
    res = analytical.compute()
    assert analytical.worst_case_frame_bits() == 135
    assert abs(res["forgery"]["p_per_cycle_bound"] - 8 * 2 ** -32) < 1e-20
    assert res["bus_load"]["safety_frames_per_s"] == 31
    assert abs(res["bus_load"]["safety_load_percent"] - 0.837) < 0.001
    assert abs(res["stop"]["time_s"] - 13.89) < 0.01


@pytest.fixture()
def logdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(logs_to_results, "LOGS", logs)
    monkeypatch.setattr(logs_to_results, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(logs_to_results, "REPO", tmp_path)
    return logs


def test_security_from_fixture_logs(logdir: Path) -> None:
    t0 = 1_800_000_000.0
    with open(logdir / "attack_x_wrong-key.jsonl", "w") as f:
        for i in range(10):
            f.write(json.dumps({"t": t0 + i * 0.02, "attack": "wrong-key", "id": 161, "data": "00" * 8}) + "\n")
    lines = [f"{t0 + i * 0.02 + 0.001:.3f} 12.{i:03d} REJECTED MAC fail" for i in range(10)]
    lines.insert(8, f"{t0 + 0.16:.3f} 12.160 SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on")
    (logdir / "ecu_x.log").write_text("\n".join(lines) + "\n")
    res = logs_to_results.security()
    row = res["attacks"][0]
    assert row["frames_sent"] == 10 and row["rejected_total"] == 10 and row["degraded"]
    assert row["accepted_upper_bound"] == 0 and res["acceptance_all"]["k"] == 0


def test_detection_from_fixture_logs(logdir: Path) -> None:
    run = logdir / "run_a.log"
    run.write_text("\n".join([
        "1800000000.000 0.000 PI start mode=LIVE",
        "1800000010.000 10.000 PI proposal s3 S conf=0.93 reason=face droop onset=6.0 t=10.0",
        "1800000010.000 10.000 PI latency onset->proposal s3 4.00 s",
        "1800000010.200 10.200 PI sdm state s3 event S",
        "1800000030.000 30.000 PI sdm state s6 event S",
        "1800000030.000 30.000 PI latency onset->s6 24.00 s",
    ]) + "\n")
    (logdir / "trials.csv").write_text("trial,scenario,truth,run_log,minutes,notes\n1,live-stroke,S,logs/run_a.log,1,\n")
    res = logs_to_results.detection()
    assert res["sensitivity"]["S"]["k"] == 1
    assert res["latency"]["S onset->s3"]["median_s"] == 4.0
    assert res["confusion"] == {"S->S": 1}


def test_todo_without_logs(logdir: Path) -> None:
    assert "TODO" in logs_to_results.security()["status"]
    assert "TODO" in logs_to_results.detection()["status"]
    assert "TODO" in logs_to_results.vehicle()["status"]


def test_live_monitor_parser() -> None:
    from tools.live_monitor import parse_line

    row = parse_line("ecg:2048,lo:0,gsr:12000,fsrL:8000,fsrR:7990,ax:0.010,ay:0.998,az:0.020,"
                     "gx:0.1,gy:-0.2,gz:5.0,mic:40")
    assert row is not None and row["ecg"] == 2048 and row["fsrR"] == 7990 and row["gz"] == 5.0
    assert parse_line("# CabinGuard sensor monitor: ADS1115 ok") is None
    assert parse_line("ecg:20") is None          # incomplete line
    assert parse_line("ecg:x,lo:0") is None      # garbage


def test_sil_security_smoke() -> None:
    from tools.sil_bench import security
    r = security(5, seed=1)
    assert r["legit_frames_accepted"]["rate"] == 1.0
    for k in ("replayed_frames_rejected", "tampered_frames_rejected", "forged_frames_rejected",
              "forged_counter_aware_rejected", "security_degraded_latched_exactly_at_8th_mac_fail"):
        assert r[k]["rate"] == 1.0, k
    assert r["lease_expires_after_ms"] == r["lease_configured_ms"]
