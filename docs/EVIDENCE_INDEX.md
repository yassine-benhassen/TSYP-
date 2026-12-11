# Evidence index

Every number that the Phase 2 paper, the slides or the video states must appear in this
table with the file it comes from and the script that produced that file. A number that is
not in this table must not be stated. The Phase 1 paper's numbers are **not** carried over
(ASSUMPTIONS.md): they are re-measured on the hardware or recomputed.

Status: **computed** = reproducible now from formulas; **TODO** = needs the hardware
runs listed in REPRODUCE.md; **test** = a behaviour checked by an automated test (a pass,
not a statistic).

## Analytical values

| Statement | Value | Result file | Script | Status |
|---|---|---|---|---|
| Forgery success bound per ignition cycle (8 x 2^-32) | 1.86 x 10^-9 | `results/analytical.json` -> `forgery.p_per_cycle_bound` | `python -m tools.analytical` | computed |
| Worst-case classic-CAN frame (8 bytes, stuffing, IFS) | 135 bits | `analytical.json` -> `bus_load.worst_case_frame_bits` | same | computed |
| Bus load of the safety frames (31 frames/s at 500 kbit/s) | 0.84 % | `analytical.json` -> `bus_load.safety_load_percent` | same | computed |
| Stop of a full-size car from 100 km/h at 2 m/s^2 | 13.9 s, 193 m | `analytical.json` -> `stop` | same | computed |
| Lost frames tolerated by the freshness window | 15 | `analytical.json` -> `freshness` | same | computed |

## Security (real bus, attacker on the Pi)

| Statement | Result file -> field | Script | Input logs | Status |
|---|---|---|---|---|
| Attack frames sent per attack type | `results/security.json` -> `attacks[].frames_sent` | `python -m tools.logs_to_results security` | `logs/attack_*.jsonl` | TODO |
| Frames rejected, by reason (stale counter, MAC fail, phase jump, key confirmation) | `security.json` -> `attacks[].rejections` | same | `+ logs/ecu_*.log` | TODO |
| Attack frames that caused an ECU action (upper bound on acceptance), with exact 95 % CI | `security.json` -> `acceptance_all` | same | same | TODO |
| SECURITY-DEGRADED after the 8th MAC failure | `security.json` -> `attacks[].degraded` | same | same | TODO (logic: test) |
| Flood: time from attack start to "lease expired -> driver control" | `security.json` -> `attacks[flood].seconds_to_lease_expiry` | same | same | TODO |
| Time from the last authenticated command to driver control | `security.json` -> `attacks[flood].last_command_ms_before` | same | same | TODO (logic: 300-320 ms, test) |

## Detection (trials in `logs/trials.csv`)

| Statement | Result file -> field | Script | Status |
|---|---|---|---|
| Stroke (acted) sensitivity to s3 with exact 95 % CI | `results/detection.json` -> `sensitivity.S` | `python -m tools.logs_to_results detection` | TODO |
| Hypoglycemia (replayed) sensitivity to s3 with exact 95 % CI | `detection.json` -> `sensitivity.H` | same | TODO |
| Stroke latency onset -> s3 / s6 (median, p90) | `detection.json` -> `latency["S onset->s3"]`, `["S onset->s6"]` | same | TODO |
| Hypoglycemia latency onset -> s2 / s3 (median, p90) | `detection.json` -> `latency["H onset->s2"]`, `["H onset->s3"]` | same | TODO |
| False advisories per hour of normal driving (exact Poisson CI) | `detection.json` -> `false_advisories_per_hour` | same | TODO |
| False emergencies per hour | `detection.json` -> `false_emergencies_per_hour` | same | TODO |
| Confusion (N, H, S, F) incl. fatigue confuser | `detection.json` -> `confusion` | same | TODO |

## Vehicle reaction (car logs)

| Statement | Result file -> field | Script | Status |
|---|---|---|---|
| Stop outcome counts (shoulder, in lane, interrupted) | `results/vehicle.json` -> `outcomes` | `python -m tools.logs_to_results vehicle` | TODO |
| Time from s6 to standstill | `vehicle.json` -> `runs[].s6_to_standstill_s` | same | TODO |
| Stop completed after SDM loss post-commit | `vehicle.json` -> `runs[].lease_after_commit` | same | TODO |

## Behaviours checked by automated tests

| Behaviour | Test |
|---|---|
| AES-128-CMAC = RFC 4493 vectors and an independent implementation | `tests/test_cmac.py`, `tests/c/test_protocol.c` |
| Every replay of a 599-frame capture rejected | `tests/test_protocol.py::test_every_replay_of_a_capture_is_rejected` |
| Wrong key: 8th MAC failure degrades | `tests/test_protocol.py`, `tests/c/test_ecu_logic.c` |
| Phase rule, s6 gate, lease, commit rule | `tests/test_protocol.py`, `tests/c/test_ecu_logic.c` |
| Acted-stroke chain SDM + ECU to a shoulder stop | `tests/c/test_sdm_logic.c::test_stroke_end_to_end` |
| Shoulder occupied / sensor fault -> stop in lane | `tests/c/test_ecu_logic.c` |
| Emergency message sign / verify / tamper / forgery / expiry / minimality | `tests/test_emergency.py` |
| Store-and-forward over TLS 1.3, duplicate and stale rejection | `tests/test_psap_telematics.py` |
| Replay pipeline on a synthetic drive (test fixture, not a result) | `tests/test_pipeline.py` |
| DBC matches the C frame layouts | `tests/test_dbc.py` |

Test counts and pass/fail are in the CI log of each commit; they are not results.

## Software-in-the-loop results (reproducible now)

| Paper claim | File | Command |
|---|---|---|
| Forged / counter-aware forged / replayed / tampered frames rejected, SECURITY-DEGRADED at the 8th MAC failure, lease 300 ms, link-loss rule per phase | `results/sil_security.json` | `python -m tools.sil_bench` |
| No false escalation on normal drives, stroke and hypoglycemia confirmed with class, latency onset→s3, real-time factor (synthetic inputs) | `results/sil_detection.json` | `python -m tools.sil_bench` |

## Hardware bench trials (measured)

| Paper claim | File | Command |
|---|---|---|
| Squeeze verification detected 9/10, median 0.61 s; ECG lead-off detected 8/8, median 0.92 s; 0 lead-off flags and 13 squeeze-detector triggers in 120 s of normal holding; right FSR and MPU-6050 not functional in this session | `results/sdm_hardware.json` (raw log `logs/trials_20261211_195740.log.gz`) | `python -m tools.sdm_trials logs/trials_20261211_195740.log.gz` |

## Computer vision (measured on the Raspberry Pi 4, `vision/results/`)

| Paper claim | File |
|---|---|
| Head drop alert 3/3 (3.1 s), face droop 3/3 (5.1 s), eyes closed 3/3 (3.6 s), one hand off 3/3 (9.9 s), gaze 2/3, driver not visible 3/3; 0 alerts in 2 min normal driving; 18 false alertness alerts looking down at the hands; 11.8-12 fps, 104-107 ms frame to output; hands-on-wheel 97-100 % of frames | `vision/results/README.md`, `guided_test_2026-12-11.csv`, `alerts_live_test_2026-12-11.csv` |
