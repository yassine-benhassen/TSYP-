# results/

Only files produced by the scripts in `tools/` go here. Nothing is typed by hand.

| File | Produced by | From | Status |
|---|---|---|---|
| `sil_security.json` | `python -m tools.sil_bench` | Native protocol C library in software-in-the-loop; seeded legitimate, forged, counter-aware forged, replayed and tampered frames; lease and link-loss logic | software measurements only; no physical CAN bus or ESP32 timing |
| `sil_detection.json` | `python -m tools.sil_bench` | Pi pipeline on 10 seeded synthetic drives per scenario (normal, acted-stroke fixture, injected hypoglycemia): escalation, class and onset-to-s3 latency | synthetic-input pipeline behavior, not clinical performance or live-camera validation |
| `sdm_hardware.json` | `python -m tools.sdm_trials logs/trials_20261211_195740.log.gz` | Sensor-board monitor log: 10 squeeze cues, 5 weak-hand cues, 8 lead-off cues, 5 tremor cues, and 2 × 60 s normal holding; one subject; includes channel health | measured bench signals, one subject. Right FSR, IMU and microphone were not evaluable; squeeze result is offline proxy scoring, not production SDM-algorithm validation |
| `analytical.json` | `python -m tools.analytical` | formulas only (forgery bound, bus load, stopping distance) | reproducible now; analytical values, not measurements |
| `security.json` | `python -m tools.logs_to_results security` | `logs/attack_*.jsonl` + `logs/ecu_*.log` | **TODO: run the attack campaign on the hardware** |
| `detection.json` | `python -m tools.logs_to_results detection` | `logs/trials.csv` + `logs/run_*.log` | **TODO: record the trials** |
| `vehicle.json` | `python -m tools.logs_to_results vehicle` | `logs/ecu_*.log` | **TODO: record the car runs** |
| `SUMMARY.md` | `python -m tools.logs_to_results all` | the three files above | **TODO** |
| `figures/*.png` | `python -m tools.figures` | the JSON files | **TODO** |

When a section has no input yet, the scripts write `"status": "TODO: no data recorded yet"`
instead of a number. Exact 95 % intervals (Clopper-Pearson for trial counts, Garwood for
rates) come from `tools/ci_binomial.py`. See `docs/EVIDENCE_INDEX.md` for which number of
the paper comes from which file.
