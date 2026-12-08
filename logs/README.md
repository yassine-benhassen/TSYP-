# logs/

Raw logs of real runs. Nothing here is committed except this file (see `.gitignore`):
logs can hold health-related inferences about team members, so keep them on the team's
machines and share only the derived `results/`.

| File | Written by | Content |
|---|---|---|
| `run_<stamp>.log` | `python -m pi run` / `replay` | Pi run log: `<unix time> <seconds> <source> <text>`; sources `SDM` (lines forwarded by the SDM), `PI`, `TEL`. Proposals, SDM states, latencies, speech verdicts, emergency messages. No raw signals. |
| `session_<stamp>.jsonl.gz` | `python -m pi run --record` | Sensor packets and face *features* (never images or audio) of a consented drive, for the hypoglycemia replay. |
| `can_<stamp>.log` | `python -m pi run` | Every CAN frame seen by the listen-only monitor (candump `-L` format). |
| `ecu_<stamp>.log` | `python -m tools.serial_capture --port ...` | Car ECU USB log with wall time: `<unix time> <board time> <text>`. |
| `attack_<stamp>_<attack>.jsonl` | `attacker/` | One line per frame the attacker sent. |
| `capture_<stamp>.log` | `python -m attacker.capture` | Frames captured for replay attacks. |
| `trials.csv` | the team, by hand | One row per trial, read by `tools/logs_to_results.py`: `trial,scenario,truth,run_log,minutes,notes` with scenario `live-stroke`, `replay-hypo`, `normal-drive` or `fatigue-confuser` and truth `S`, `H`, `N` or `F`. |

Keep the Pi and the laptop clocks NTP-synchronised: the tools line up the Pi run log and
the car log by wall time.
