# logs/

Raw logs may contain health-related inferences about team members. Keep them on the
team's machines and share only appropriately reviewed aggregate results. The
consented sensor-board bench log `trials_20261211_195740.log.gz` is an explicit,
tracked exception used to reproduce `results/sdm_hardware.json`; other run logs are
normally ignored and should not be committed without consent and review.

| File | Written by | Content |
|---|---|---|
| `run_<stamp>.log` | `python -m pi run` / `replay` | Pi run log: `<unix time> <seconds> <source> <text>`; sources `SDM` (lines forwarded by the SDM), `PI`, `TEL`. Proposals, SDM states, latencies, speech verdicts, emergency messages. No raw signals. |
| `session_<stamp>.jsonl.gz` | `python -m pi run --record` | Sensor packets and face *features* (never images or audio) of a consented drive, for the hypoglycemia replay. |
| `can_<stamp>.log` | `python -m pi run` | Every CAN frame seen by the listen-only monitor (candump `-L` format). |
| `ecu_<stamp>.log` | `python -m tools.serial_capture --port ...` | Car ECU USB log with wall time: `<unix time> <board time> <text>`. |
| `attack_<stamp>_<attack>.jsonl` | `attacker/` | One line per frame the attacker sent. |
| `capture_<stamp>.log` | `python -m attacker.capture` | Frames captured for replay attacks. |
| `trials.csv` | the team, by hand | One row per trial, read by `tools/logs_to_results.py`: `trial,scenario,truth,run_log,minutes,notes` with scenario `live-stroke`, `replay-hypo`, `normal-drive` or `fatigue-confuser` and truth `S`, `H`, `N` or `F`. |
| `trials_<stamp>.log[.gz]` | `python -m tools.guided_trials` | Guided sensor-board trials: timestamped sensor monitor lines and `# MARK` cue labels. The dated file named above is the committed one-subject bench session; derived squeeze scoring is offline analysis, not a validation of the SDM's firmware squeeze algorithm. |

Keep the Pi and the laptop clocks NTP-synchronised: the tools line up the Pi run log and
the car log by wall time.

## Committed recordings

| File | What | Recorded with |
|---|---|---|
| `trials_20261211_195740.log.gz` | guided SDM bench trials (squeeze, weak hand, lead-off, tremor, normal), 250 Hz | sensor board, `sdm_monitor` sketch, `tools/guided_trials.py` |
| `steering_wheel_imu_20261211.csv` | steering-wheel IMU, 50 Hz, 60 s, 8 labelled manoeuvres (straight, turns, correction, swerve, counter-steer, bump) | supplied by the team on 2026-12-11; recording device and set-up: TODO (fill in) |
