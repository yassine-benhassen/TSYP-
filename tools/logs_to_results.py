"""Turn real logs into results/*.json and results/SUMMARY.md. Never invents numbers:
a section without logs is written as "TODO: no data".

    python -m tools.logs_to_results all
    python -m tools.logs_to_results security   # logs/attack_*.jsonl + logs/ecu_*.log
    python -m tools.logs_to_results detection  # logs/trials.csv -> run logs
    python -m tools.logs_to_results vehicle    # logs/ecu_*.log

Inputs
  logs/ecu_*.log     car ECU USB log from tools.serial_capture ("<unix> <sss.mmm> <text>")
  logs/run_*.log     Pi run log ("<unix> <rel> <source> <text>")
  logs/attack_*.jsonl  one line per attack frame (attacker/)
  logs/trials.csv    one row per trial: trial,scenario,truth,run_log,minutes,notes
                     scenario: live-stroke | replay-hypo | normal-drive | fatigue-confuser
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ci_binomial import clopper_pearson, poisson_rate

REPO = Path(__file__).resolve().parents[1]
LOGS = REPO / "logs"
RESULTS = REPO / "results"
TODO = "TODO: no data recorded yet"

REJECT_LINES = ("REJECTED stale counter", "REJECTED MAC fail", "REJECTED phase jump", "REJECTED key confirmation",
                "REJECTED no session", "REJECTED bad payload", "REJECTED MRM: no fresh s6 detect",
                "REJECTED MRM: security degraded", "REJECTED counter exhausted -> rekey")
ACTION_LINES = ("s6 -> MRM: hazards on, decelerating", "CANCEL -> driver control, hazards on")
ECU_LINE = re.compile(r"^(\d+\.\d+) \d+\.\d{3} (.*)$")
RUN_LINE = re.compile(r"^(\d+\.\d+) (\d+\.\d+) (\w+) (.*)$")


@dataclass
class Line:
    """One time-stamped log line."""

    t: float
    text: str
    source: str = ""


def read_ecu(paths: list[Path]) -> list[Line]:
    """Car ECU lines from tools.serial_capture files."""
    out = []
    for p in paths:
        for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
            m = ECU_LINE.match(raw)
            if m:
                out.append(Line(float(m.group(1)), m.group(2), "ECU"))
    return sorted(out, key=lambda x: x.t)


def read_run(path: Path) -> list[Line]:
    """Pi run-log lines."""
    out = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = RUN_LINE.match(raw)
        if m:
            out.append(Line(float(m.group(1)), m.group(4), m.group(3)))
    return out


def ci(k: int, n: int) -> dict[str, Any]:
    """Proportion with its exact 95 % interval."""
    lo, hi = clopper_pearson(k, n)
    return {"k": k, "n": n, "p": k / n, "ci95": [lo, hi]}


# ------------------------------------------------------------------ security

def security() -> dict[str, Any]:
    """Per attack log: frames sent, ECU rejections and actions in the attack window."""
    attacks = sorted(LOGS.glob("attack_*.jsonl"))
    ecu = read_ecu(sorted(LOGS.glob("ecu_*.log")))
    if not attacks:
        return {"status": TODO}
    rows = []
    for path in attacks:
        recs = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        if not recs:
            continue
        name = recs[0]["attack"]
        t0, t1 = recs[0]["t"], recs[-1]["t"] + 1.0
        window = [ln for ln in ecu if t0 <= ln.t <= t1]
        rejected = Counter(r for ln in window for r in REJECT_LINES if ln.text.startswith(r))
        actions = [ln.text for ln in window if ln.text in ACTION_LINES or ln.text.startswith("phase ")]
        row: dict[str, Any] = {"attack": name, "log": path.name, "frames_sent": len(recs),
                               "ecu_log_lines": len(window), "rejections": dict(rejected),
                               "rejected_total": sum(rejected.values()), "ecu_actions": actions,
                               "degraded": any(ln.text.startswith("SECURITY-DEGRADED") for ln in window)}
        if not window:
            row["status"] = "no ECU log covers this attack: capture the car with tools.serial_capture"
        elif name == "flood":
            exp = [ln for ln in window if ln.text.startswith("lease expired")]
            row["lease_expired"] = [ln.text for ln in exp]
            row["seconds_to_lease_expiry"] = round(exp[0].t - t0, 3) if exp else None
            ago = [ln.text for ln in window if ln.text.startswith("last command")]
            row["last_command_ms_before"] = ago
        else:
            # An attack frame "accepted" would show as an ECU action during the attack.
            row["accepted_upper_bound"] = len(actions)
            row["acceptance"] = ci(len(actions), len(recs))
        rows.append(row)
    sent = sum(r["frames_sent"] for r in rows if r["attack"] != "flood")
    acc = sum(r.get("accepted_upper_bound", 0) for r in rows)
    return {"attacks": rows, "total_injected_frames": sent, "total_actions_during_attacks": acc,
            "acceptance_all": ci(acc, sent) if sent else TODO}


# ------------------------------------------------------------------ detection

def _trial(run: list[Line]) -> dict[str, Any]:
    states = [int(m.group(1)) for ln in run if (m := re.match(r"sdm state s(\d)", ln.text))]
    props = [(int(m.group(1)), m.group(2)) for ln in run
             if (m := re.match(r"proposal s(\d) (\w)", ln.text))]
    lat: dict[str, float] = {}
    for ln in run:
        m = re.match(r"latency onset->(?:proposal )?s(\d) ([\d.]+) s", ln.text)
        if m and f"s{m.group(1)}" not in lat:
            lat[f"s{m.group(1)}"] = float(m.group(2))
    top_prop = max(props, default=(0, "N"))
    max_state = max(states, default=top_prop[0])
    event = top_prop[1] if top_prop[0] >= 2 else "N"
    return {"max_state": max_state, "event": event, "latency_s": lat,
            "hours": (run[-1].t - run[0].t) / 3600.0 if len(run) > 1 else 0.0}


def detection() -> dict[str, Any]:
    """Sensitivity per class, confusion matrix, latencies and false-alarm rates."""
    path = LOGS / "trials.csv"
    if not path.exists():
        return {"status": TODO, "how": "fill logs/trials.csv (see tools/logs_to_results.py)"}
    trials = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            run = read_run(REPO / row["run_log"])
            res = _trial(run)
            res.update({"trial": row["trial"], "scenario": row["scenario"], "truth": row["truth"]})
            trials.append(res)
    out: dict[str, Any] = {"trials": trials, "confusion": {}, "sensitivity": {}, "latency": {}}
    conf = Counter((t["truth"], t["event"]) for t in trials)
    out["confusion"] = {f"{a}->{b}": n for (a, b), n in sorted(conf.items())}
    for cls in ("S", "H"):
        sub = [t for t in trials if t["truth"] == cls]
        if sub:
            hit = sum(1 for t in sub if t["event"] in ({cls, "G"} if cls == "H" else {cls}) and t["max_state"] >= 3)
            out["sensitivity"][cls] = ci(hit, len(sub))
            for st in ("s2", "s3", "s6"):
                vals = sorted(t["latency_s"][st] for t in sub if st in t["latency_s"])
                if vals:
                    p90 = vals[min(len(vals) - 1, int(round(0.9 * (len(vals) - 1))))]
                    out["latency"][f"{cls} onset->{st}"] = {"n": len(vals), "median_s": statistics.median(vals),
                                                            "p90_s": p90}
    neg = [t for t in trials if t["truth"] in ("N", "F")]
    if neg:
        hours = sum(t["hours"] for t in neg)
        adv = sum(1 for t in neg if t["max_state"] >= 2 and t["event"] in ("H", "S", "G"))
        emg = sum(1 for t in neg if t["max_state"] >= 6)
        if hours > 0:
            r, lo, hi = poisson_rate(adv, hours)
            out["false_advisories_per_hour"] = {"events": adv, "hours": hours, "rate": r, "ci95": [lo, hi]}
            r, lo, hi = poisson_rate(emg, hours)
            out["false_emergencies_per_hour"] = {"events": emg, "hours": hours, "rate": r, "ci95": [lo, hi]}
    return out


# ------------------------------------------------------------------ vehicle

def vehicle() -> dict[str, Any]:
    """Outcome of every manoeuvre in the car logs."""
    ecu = read_ecu(sorted(LOGS.glob("ecu_*.log")))
    starts = [i for i, ln in enumerate(ecu) if ln.text == "s6 -> MRM: hazards on, decelerating"]
    if not starts:
        return {"status": TODO}
    runs = []
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(ecu)
        seg = ecu[i:end]
        stop = next((ln for ln in seg if "-> stop" in ln.text), None)
        still = next((ln for ln in seg if ln.text == "phase STANDSTILL"), None)
        runs.append({"start_unix": seg[0].t, "outcome": stop.text if stop else "no stop logged",
                     "s6_to_standstill_s": round(still.t - seg[0].t, 2) if still else None,
                     "lease_after_commit": any(ln.text.startswith("lease expired after commit") for ln in seg)})
    return {"runs": runs, "outcomes": dict(Counter(r["outcome"] for r in runs))}


# ------------------------------------------------------------------ output

def summary(res: dict[str, Any]) -> str:
    """Markdown summary of what the JSON files contain."""
    lines = ["# Results summary", "", "Generated by `python -m tools.logs_to_results all` from the files in logs/.", ""]
    for name in ("security", "detection", "vehicle"):
        part = res.get(name, {})
        lines.append(f"## {name}")
        if "status" in part:
            lines.append(f"{part['status']}.")
        elif name == "security":
            lines.append("| attack | frames | rejected (ECU log) | ECU actions | degraded |")
            lines.append("|---|---|---|---|---|")
            for r in part["attacks"]:
                lines.append(f"| {r['attack']} | {r['frames_sent']} | {r['rejected_total']} | "
                             f"{len(r['ecu_actions'])} | {r['degraded']} |")
            a = part["acceptance_all"]
            if isinstance(a, dict):
                lines.append(f"\nAccepted (upper bound): {a['k']}/{a['n']}, 95 % CI [{a['ci95'][0]:.2e}, {a['ci95'][1]:.2e}].")
        elif name == "detection":
            for cls, s in part["sensitivity"].items():
                lines.append(f"- sensitivity {cls}: {s['k']}/{s['n']} (95 % CI {s['ci95'][0]:.2f}-{s['ci95'][1]:.2f})")
            for k, v in part["latency"].items():
                lines.append(f"- latency {k}: median {v['median_s']:.1f} s, p90 {v['p90_s']:.1f} s (n={v['n']})")
            for k in ("false_advisories_per_hour", "false_emergencies_per_hour"):
                if k in part:
                    v = part[k]
                    lines.append(f"- {k}: {v['events']} in {v['hours']:.2f} h (95 % CI {v['ci95'][0]:.2f}-{v['ci95'][1]:.2f})")
        else:
            for k, v in part["outcomes"].items():
                lines.append(f"- {k}: {v}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    """Write the requested result files."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["all", "security", "detection", "vehicle"])
    args = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    funcs = {"security": security, "detection": detection, "vehicle": vehicle}
    chosen = list(funcs) if args.what == "all" else [args.what]
    res = {}
    for name in chosen:
        res[name] = funcs[name]()
        (RESULTS / f"{name}.json").write_text(json.dumps(res[name], indent=2) + "\n", encoding="utf-8")
        print(f"wrote results/{name}.json" + (" (TODO: no data)" if "status" in res[name] else ""))
    if args.what == "all":
        (RESULTS / "SUMMARY.md").write_text(summary(res), encoding="utf-8")
        print("wrote results/SUMMARY.md")


if __name__ == "__main__":
    main()
