# results/

Only files produced by the scripts in `tools/` go here. Nothing is typed by hand.

| File | Produced by | From | Status |
|---|---|---|---|
| `sil_security.json` | `python -m tools.sil_bench` | the native protocol library (same C as the firmware): 2000 trials of legit, forged, counter-aware forged, replayed and tampered CAN frames; lease and link-loss rule | reproducible now; software-in-the-loop measurements |
| `sil_detection.json` | `python -m tools.sil_bench` | the Pi pipeline on 10 seeded synthetic drives per class (normal, acted stroke, hypoglycemia injection): false escalations, class, latency onset→s3, real-time factor | reproducible now; synthetic inputs, not clinical performance |
| `sdm_hardware.json` | `python -m tools.sdm_trials logs/trials_20261211_195740.log.gz` | real bench trials on the sensor board (guided by `tools/guided_trials.py`): 10 squeeze, 5 weak-hand, 8 lead-off, 5 tremor, 2 × 60 s normal holding; sensor health | **measured** (one subject, bench) |
| `imu_bench.json` | `python -m tools.imu_trials logs/steering_wheel_imu_20261211.csv` | steering-wheel IMU recording supplied by the team (50 Hz, 60 s, 8 labelled manoeuvres; recording set-up: see `logs/README.md`) | team recording |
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
