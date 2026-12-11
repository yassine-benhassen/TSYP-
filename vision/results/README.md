# Results – live tests on the Raspberry Pi 4 (2026-12-11)

## Session 2 – guided test, 3 repetitions (`guided_test_2026-12-11.csv`)

A voice guide announced each test; latency is measured from the moment the action really starts in the
data (the actor often started before the cue).

| Test | Detected | Latency (mean, min–max) | Confidence |
|---|---|---|---|
| Eyes closed | 3/3 | 3.6 s (2.9–4.7) | 0.88 |
| Head drop | 3/3 | 3.1 s (3.0–3.2) | 1.00 face visible; 0.28 / 0.00 face lost |
| Face droop | 3/3 | 5.1 s (5.0–5.1) | 0.90 |
| One hand off (right) | 3/3 | 9.9 s (9.4–10.1) | 0.50 (warning sign) |
| Gaze to one side | 2/3 | 5.1 s | 0.60 (warning sign) |
| Driver not visible | 3/3 | 5.0 s (4.9–5.1) | – |
| Left hand / both hands off | not measurable | – | left zone unstable during learning → unknown |

- Normal driving (2 min): 0 alerts.
- 18 false alertness alerts while looking down at the hands: from the low camera, eyes looking down
  look closed. This is the main weakness found.
- Speed: 12.0 fps, 76 ms per frame, 104 ms from camera frame to output.

## Session 1 – free test

Set-up: Raspberry Pi 4 (2 GB) + Pi Camera v1.3 (OV5647, 640x480), `config_pi.yaml`, MediaPipe 0.10.18,
one team member acting the scenarios in a driving seat. Every alert was checked against the saved
camera frames (frames are not published: they show the person's face).

## Alerts (`alerts_live_test_2026-12-11.csv`)

| Sign | Alerts | Latency from symptom onset | Confidence | Rule |
|---|---|---|---|---|
| Head drop (alertness) | 3 / 3 | 3.1 s | 0.90 | ≥ personal head-drop angle held 3 s |
| Face droop (stroke) | 1 / 1 | 5.1 s | 0.90 | droop held 5 s = ALERT on its own |
| Both hands off (stroke) | 2 / 2 | 10.1 s | 0.90 | both hands off 10 s |

No unintended alert during the seated part of the session (170 s with the face visible); this is far
too short to give a false-alarm rate, which must be measured on long normal drives
(`tools/benchmark.py`).

## Hand-on-wheel detection (labelled frames, 2 sessions, ~300 s each)

Hand zones learned passively (no driver instruction), then every frame compared with the label:
97–100 % of frames correct for each hand, hand on and hand off.

## Face droop measurement (11 labelled segments)

Mouth-corner asymmetry (fraction of eye-corner distance, head-pitch corrected): normal driving and
talking p99 = 0.014; acted droop 0.030–0.048 on the correct side; no false droop in the normal segments.

## Speed on the Raspberry Pi 4 (face visible)

| Measure | Value |
|---|---|
| Frame rate | 11.8 fps (median) |
| CV processing time per frame | 78 ms mean, 80 ms p95 |
| Camera frame → published JSON | 107 ms median, 131 ms p95 |

## Reproduce

```bash
python -m pytest -q                                    # 59 unit / scenario tests
python tools/record.py recordings/droop_01.mp4 --label stroke   # record a labelled scenario
python tools/benchmark.py recordings --adapt --out results/benchmark
```
