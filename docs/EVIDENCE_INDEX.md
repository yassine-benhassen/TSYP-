# Evidence index

Every number used in the Phase 2 paper, slides, or video must identify its source and
evidence type here. Do not mix measured bench data, software-in-the-loop (SIL) results,
synthetic-input behavior, and formula-derived values. Phase 1 paper numbers are not
carried over (see `ASSUMPTIONS.md`).

**Analytical** = formula-derived, not measured; **SIL** = software-in-the-loop;
**synthetic** = generated input to the Pi pipeline; **bench** = recorded sensor-board
session; **TODO** = the specified real-hardware trial is not present.

## Analytical values

| Statement | Value | Result file and field | Command | Evidence |
|---|---:|---|---|---|
| Forgery bound per ignition cycle (`8 × 2^-32`) | `1.86 × 10^-9` | `results/analytical.json` -> `forgery.p_per_cycle_bound` | `python -m tools.analytical` | Analytical bound, not observed attack rate |
| Worst-case classic-CAN frame (8 bytes, stuffing and IFS) | 135 bits | `analytical.json` -> `bus_load.worst_case_frame_bits` | same | Analytical |
| Safety-frame load (31 frames/s at 500 kbit/s) | 0.837% | `analytical.json` -> `bus_load.safety_load_percent` | same | Analytical, not a bus capture |
| Idealized full-size car stop from 100 km/h at 2 m/s² | 13.9 s, 193 m | `analytical.json` -> `stop` | same | Analytical; not the 2WD stand-in |
| Lost frames allowed by freshness window | 15 | `analytical.json` -> `freshness` | same | Protocol configuration |

## Security on the real bus — TODO

| Claim/metric | Expected source | Command | Evidence status |
|---|---|---|---|
| Physical-bus attack frames sent/rejected, rejection reasons, and ECU actions | `results/security.json`; `logs/attack_*.jsonl`, `logs/ecu_*.log` | `python -m tools.logs_to_results security` | TODO; SIL results below are not real-bus evidence |
| Flood-to-lease reaction on physical ECU | `security.json` -> `attacks[flood]` | same | TODO |

## Detection on real/acted/replayed trials — TODO

| Claim/metric | Expected source | Command | Evidence status |
|---|---|---|---|
| Sensitivity/latency on acted stroke and replayed hypoglycemia runs; false alerts per hour of recorded normal driving; confusion matrix including fatigue confuser | `results/detection.json`; `logs/trials.csv`, `logs/run_*.log` | `python -m tools.logs_to_results detection` | TODO; seeded synthetic-pipeline outcomes below do not substitute |

## Vehicle reaction on the physical stand-in — TODO

| Claim/metric | Expected source | Command | Evidence status |
|---|---|---|---|
| Physical stop outcomes and time to standstill | `results/vehicle.json`; `logs/ecu_*.log` | `python -m tools.logs_to_results vehicle` | TODO |
| Stop completion after SDM loss post-commit | `vehicle.json` -> `runs[].lease_after_commit` | same | TODO |

## Behaviors covered by automated tests

| Behavior | Test source |
|---|---|
| AES-128-CMAC RFC 4493 vectors and an independent implementation | `tests/test_cmac.py`, `tests/c/test_protocol.c` |
| Rejection of replays of a 599-frame capture | `tests/test_protocol.py::test_every_replay_of_a_capture_is_rejected` |
| Wrong key and degradation on the 8th MAC failure | `tests/test_protocol.py`, `tests/c/test_ecu_logic.c` |
| Phase rule, s6 gate, lease, and commit rule | `tests/test_protocol.py`, `tests/c/test_ecu_logic.c` |
| Acted-stroke SDM + ECU logic chain to a shoulder stop | `tests/c/test_sdm_logic.c::test_stroke_end_to_end` |
| Shoulder occupied / sensor fault -> stop in lane | `tests/c/test_ecu_logic.c` |
| Emergency message sign / verify / tamper / forgery / expiry / minimality | `tests/test_emergency.py` |
| Store-and-forward TLS 1.3, duplicate and stale rejection | `tests/test_psap_telematics.py` |
| Replay pipeline on synthetic test fixture | `tests/test_pipeline.py` |
| DBC correspondence to C frame layouts | `tests/test_dbc.py` |

The table identifies behaviors covered by tests, not a claim that the current checkout's
full pytest or CTest suite passed. No test counts are presented here.

## Software-in-the-loop security results

| Metric | Stored result | Source/command | Interpretation |
|---|---:|---|---|
| Legitimate protocol frames accepted | 40,000/40,000 | `results/sil_security.json`; `python -m tools.sil_bench` | Native protocol C library in software; not physical CAN |
| Replay and tamper rejection | 2,000/2,000 each | same | Seeded software trials |
| Random and counter-aware forgery rejection | 32,000/32,000 each | same | Software trials; rejection may be freshness or MAC validation |
| Degraded state at 8th MAC failure | 2,000/2,000 cycles | same | Protocol logic in software |
| Lease | 300 ms configured; expiry predicate is age > 300 ms | same; `tools/sil_bench.py` | First expired age is 301 ms in the model; not measured ECU timing |

These are SIL results, not a physical attacker campaign or ESP32 timing measurements.
The host throughput field is omitted as a paper result: the benchmark's throughput
numerator omits counter-aware checks although elapsed timing includes them.

## Pi pipeline on seeded synthetic drives

| Metric | Stored result | Source/command | Interpretation |
|---|---:|---|---|
| Normal generated drives with any s2+ escalation | 0/10; 600 s simulated per drive | `results/sil_detection.json`; `python -m tools.sil_bench` | Per-drive count, not a measured false-alarm rate/hour |
| Synthetic stroke fixtures reaching s3/class S | 10/10 | same | Pipeline behavior on generated input, not stroke sensitivity |
| Stroke onset-to-s3 latency | 4.0 s in all 10 seeds | same | Synthetic fixture timing |
| Injected hypoglycemia fixtures reaching s3/class H or G | 10/10 | same | Generated/injected input, not clinical sensitivity |
| Hypoglycemia onset-to-s3 latency | 283–294 s; stored median 283 s | same | Synthetic fixture timing; even-sized median selects upper middle |
| Host real-time factor | 101.3× | same | Host-dependent software speed, not embedded-device timing |

The stored environment is Python 3.13.18, x86_64, 4 CPUs. These runs validate only
the configured generated scenarios, not camera hardware, a clinical population, or
generalization to real drivers. The synthetic normal metric counts drives containing any
escalation, not individual alert frequency.

## Sensor-board bench session

| Metric | Stored result | Source/command | Interpretation |
|---|---:|---|---|
| Session | 165,197 samples; 660.8 s; reported 250 Hz | `results/sdm_hardware.json`; `python -m tools.sdm_trials logs/trials_20261211_195740.log.gz` | One-subject sensor-board bench monitor session |
| Offline squeeze-cue detection | 9/10; median 0.61 s (range 0.52–0.93 s) | same | Analysis script combines `max(FSR-L, FSR-R)` and uses its own threshold; not production SDM squeeze-verification performance |
| ECG lead-off cues | 8/8; median 0.92 s (range 0.77–2.1 s) | same | Cue-to-flag includes participant reaction time |
| Normal holding | 120 s; 13 offline squeeze-detector triggers; 0 lead-off flags | same | Single-subject bench observation |
| Right/left FSR peak ratio | 0.032 | same | Right sensor weak; right-hand weakness trials not evaluable |
| IMU and microphone | All reported samples zero | same | Tremor and microphone/speech behavior not evaluable in this session |

The raw, consented bench log is tracked at `logs/trials_20261211_195740.log.gz`.
These data do not validate the firmware's two-channel squeeze/asymmetry logic, IMU
tremor detection, speech scoring, or clinical performance.
