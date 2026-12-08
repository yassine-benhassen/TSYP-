# results/

Only files produced by the scripts in `tools/` go here. Nothing is typed by hand.

| File | Produced by | From | Status |
|---|---|---|---|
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
