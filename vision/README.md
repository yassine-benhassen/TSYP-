# Driver Monitoring – Computer Vision module (TSYP VTS)

One camera (Raspberry Pi Camera v1.3) on a Raspberry Pi 4 watches the driver and
reports **signs** of two medical emergencies. It does not make a diagnosis: the
output goes to the fusion module, which combines it with the other sensors.

| Group | Sign | Rule (defaults, all in `config.yaml`) |
|---|---|---|
| **Alertness** (hypoglycemia) | PERCLOS | eyes ≥ 80 % closed for > 15 % of the last 60 s |
| | Long eye closure | eyes closed ≥ 1.5 s = microsleep sign; ≥ 3 s = sleep (immediate alert) |
| | Head nods | head drops ≥ 15° and recovers within 3 s, ≥ 3 per minute |
| | Head drop | ≥ 25° down held ≥ 3 s (immediate alert); a 15–20° glance at the radio does not count |
| **Stroke** (FAST) | **Face droop (priority sign)** | one mouth corner drops ≥ 0.020 × eye distance vs. baseline (personal value learned per driver, 0.020–0.035) (eyelid droop on the same side supports it): held 3 s = stroke sign, held 5 s = ALERT on its own |
| | Gaze deviation | head + eye ≥ 20° **or** head ≥ 20°, held 5 s, no turn signal (+3 s grace after it) |
| | Arm | one hand off the wheel ≥ 10 s |
| | Both hands off | both hands off the wheel ≥ 10 s (immediate alert) |

Levels: **0 normal, 1 warning** (one sign), **2 alert**.
- Alertness: 2 signs, or one immediate sign.
- Stroke: at least 2 signs at the same time (FAST logic: one sign alone is too common in normal driving), **or face droop alone ≥ 10 s** (most important stroke symptom), or both hands off the wheel ≥ 10 s.

> On camera, hypoglycemia and drowsiness look the same. The CGM and physiological
> sensors in the fusion module are what tell them apart.

## Results (Raspberry Pi 4, live)

Head drop alert 3.1 s, face droop alert 5.1 s, both hands off alert 10.1 s after the symptom starts,
all with confidence 0.90; hand-on-wheel 97–100 % of frames correct; 11.8 fps, 107 ms from camera
frame to output. Details and limits: [results/README.md](results/README.md). Report text:
[docs/report_cv.md](docs/report_cv.md).

## How it works

```
camera ─► face landmarks (MediaPipe, 478 pts, once per frame) ─► head pose, eye opening,
          │                                                       iris position, mouth asymmetry
          │                                                        ├─► PERCLOS / blinks / nods
          │                                                        └─► droop / gaze (+ turn signal)
          └► hand landmarks (every 4th frame) ─► hands in wheel area ─► arm
                                                    ▼
                    JSON state ─► UDP :5005 (fusion module)  +  preview window / log
```

There is **one pipeline**: the face model runs once per frame and feeds every face
indicator, which is what makes it fast enough for the Pi. Each indicator is a separate
module in `dms/features/`.

**Start-up (every drive, nothing asked of the driver):** the module learns the driver from
normal driving (see below). Every rule is measured **relative to this driver's baseline**. This
cancels the camera angle and each person's natural facial asymmetry. Press `c` to restart it.

## Project layout

```
main.py                 run the system
config.yaml             all thresholds and settings (laptop / default)
config_pi.yaml          Raspberry Pi 4 settings (camera, hand zones of our mounting), used by run_pi.sh
requirements.txt
dms/                    the CV module (Python package)
  camera.py             webcam / Pi camera (Picamera2 or rpicam-vid) / video file, rotation
  landmarks.py          MediaPipe face + hand models
  geometry.py           head angles, EAR, iris position, mouth / eye asymmetry
  calibration.py        start-up baseline (passive: no instruction to the driver)
  adaptation.py         3 min per-driver learning -> personal thresholds
  handzones.py          hands-on-wheel by appearance (learned passively)
  features/             eyes.py  nod.py  gaze.py  droop.py  arm.py  (one file per sign)
  assess.py             confidence, data quality, detection latency
  pipeline.py           runs everything, builds the output state
  turn_signal.py        keyboard / GPIO turn signal
  output.py             UDP JSON (to the fusion module) + JSONL log
  stream.py, ui.py      browser stream (Pi without screen) and preview window
  evaluation.py         scoring used by the benchmark
models/                 MediaPipe face_landmarker.task, hand_landmarker.task (Apache-2.0, Google)
tools/                  record.py (labelled test videos), benchmark.py, udp_listen.py (example receiver)
tests/                  59 rule / scenario tests (pytest)
scripts/                install_pi.sh, run_pi.sh
results/                live-test results on the Pi (alerts, latency, confidence, speed)
docs/                   report section and presentation points for the CV module
```

Not in git (`.gitignore`): `calibration.json` (the driver's face measurements: biometric data),
logs, recordings, saved frames, `.venv`.

## Start-up: passive, then 3 min learning the driver

`calibration.mode: passive` (default). **The driver is never asked to do anything**: they just
start driving. Each run starts fresh, because every drive may be a different driver.

1. **Rough baseline** (`calibration.passive.baseline_s`, 5 s with the face visible): head pose,
   eye opening, and mouth and eye asymmetry of normal driving. The closed-eye level is a standard
   ratio of the open level (no "close your eyes" step).
2. **Learning the driver** (`adaptation.learn_s`, 3 min): drive normally. Every person blinks,
   moves the head and holds the face differently, so each threshold becomes
   `clip(driver's normal level + 3 robust SD, standard value, ceiling)` (see [dms/adaptation.py](dms/adaptation.py)).
   - The standard value is the floor: a calm driver never gets a more sensitive rule.
   - The ceiling (`adaptation.ceilings`) means a driver who is already impaired at start-up
     cannot become "the new normal".
   - The baseline (head posture, mouth and eye asymmetry, open-eye level) is re-centred on the
     real driving posture.
   - **The collapse rules stay active while learning**: eyes closed 3 s, head drop, both hands
     off, and driver not visible. The other signs start after learning.
   - The result is saved in `calibration.json` (`extra.adapted`) and reused on the next start.
     It is learned again after `--recalibrate` (new driver) or `--relearn`. `--no-adapt` skips
     learning (standard thresholds). If the face is hardly visible, learning simply continues.
   - With `arm.method: zones` and fixed `arm.hand_zones`, it also learns what each hand zone
     **normally** looks like (the hand is on the wheel most of the time). After learning, a zone is
     "off" when it differs from that look by more than median + `zone_k` (4) robust SD, with a floor
     of `zone_min_thr`. On the Pi data: normal driving 0 % off, steering short moments only, arm
     dropped 91 % off. Hands are not judged during learning (status stays `learning`).
   - In passive mode the profile is saved in `calibration.json` but **not** reused on the next
     start, unless you pass `--reuse-profile` (same driver restarting).

`calibration.mode: guided` keeps the old prompted steps for lab tests: relaxed face looking ahead
(6 s), eyes closed (3 s), and with zones, hands on (4 s) and hands off (4 s). Then comes the same
learning.

## Hands: two methods (`arm.method`)

- `landmarks`: MediaPipe hand model plus a wheel area (`r` key). Use it when the hands are fully visible.
- `zones`: use it when the camera sees only the bottom edge of the wheel rim, where the hand model
  cannot find hands. Passive mode learns each zone's normal look while driving (one reference,
  see above). Guided mode learns it from a hands-on and a hands-off step (two references). At run time each zone is classified as on, off, or
  unknown when it looks like neither (blocked or lighting changed). Unknown is never counted as
  "off". The preview shows each zone as a box: green on, red off, grey unknown.
  `--calibrate-hands` redoes only the guided hand step.

## Run on a laptop (development)

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows   (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
# models/ already contains face_landmarker.task and hand_landmarker.task
python main.py --source webcam
```

## Run on the Raspberry Pi 4

```bash
# copy the project folder to the Pi, then:
bash scripts/install_pi.sh
rpicam-hello --list-cameras             # must list "ov5647"
bash scripts/run_pi.sh                  # uses config_pi.yaml; just drive: 3 min learning, then detection
# view it from a laptop / phone on the same network: http://<pi-ip>:8080
pkill -f "python.*main.py"              # stop
```

Notes:
- **MediaPipe 0.10.18 + Python 3.12 on the Pi.** MediaPipe ≥ 1.0 crashes on the Pi 4
  with "Illegal instruction": its CPU has no AES extension. The install script handles
  this with `uv`.
- **Image upside down?** Set `camera.rotate: 180` in `config.yaml`. On our Pi this is set to 180.
- **Speed:** measured on the Pi 4 at 640×480 with the hand model every 5th frame: about 8 fps.

**Speed on the Pi:** if it is too slow, try these in order:
1. Set `hand_every_n_frames: 6`.
2. Run without a preview window (`--headless`).
3. Lower the resolution to 480×360.
4. Use `--no-hands`.

## Keys (preview window)

| key | action |
|---|---|
| `c` | recalibrate |
| `r` | draw the steering-wheel area (saved with the calibration) |
| `a` / `d` / `s` | turn signal left / right / off (demo; use `turn_signal.mode: gpio` for real switches) |
| `q` | quit |

## Mounting the camera

- Put it in front of the driver, slightly below eye level (dashboard or steering column).
- The v1.3 lens sees about 54°. It must see the face **and** the hands on the wheel.
- Press `r` to mark the area where the hands rest on the wheel.
- Light the face evenly: avoid a strong window or sun behind the driver.
- The normal camera (not NoIR) needs visible light, so it will not work in the dark.

## Output (UDP JSON, 10 Hz, port 5005)

```json
{"t": 15.73, "fps": 11.2, "status": "ok", "proc_ms": 62.4, "latency_ms": 71.0,
 "face": true, "turn_signal": null,
 "driver_not_visible": {"missing_s": 0.0, "alert": false},
 "head": {"yaw": 1.1, "pitch": -3.7, "roll": 0.7},
 "eyes": {"perclos": 0.04, "perclos_alert": false, "eyes_closed_s": 0.0, ...},
 "nod": {"nods_per_min": 0.0, "head_down_s": 0.0, ...},
 "gaze": {"head_yaw": -1, "eye_yaw": -2, "deviated_s": 0.0, "side": null, "alert": false, ...},
 "droop": {"mouth_delta": -0.087, "score": 1.75, "side": "left", "held_s": 3.2, "alert": true, ...},
 "arm": {"left_on_wheel": true, "right_on_wheel": false, "off_s": 6.1, "off_side": "right", "alert": true, ...},
 "alertness": {"level": 0, "signs": [], "confidence": 0.0, "quality": 0.97, "valid": true,
               "uncertain": false, "last_alert": null},
 "stroke": {"level": 2, "signs": ["face_droop", "arm"], "sides": ["left"], "sides_consistent": true,
            "confidence": 0.85, "quality": 0.97, "valid": true, "uncertain": false,
            "last_alert": {"t": 15.1, "onset_t": 11.9, "latency_s": 3.2, "signs": ["face_droop", "arm"]}}}
```

Sides are always the **driver's** left and right. Positive yaw means the driver looks to their left.

| Field | Meaning |
|---|---|
| `status` | `ok`, `calibrating`, `face_missing`, `low_fps`, `hands_unknown`, or `camera_fault` |
| `proc_ms` | CV processing time of this frame |
| `latency_ms` | time from frame capture to this message (live camera) |
| `driver_not_visible` | no face for `face_missing_alert_s` (5 s): slumped driver or blocked camera, cause unknown |
| `confidence` | 0–1, how sure the module is that the group's event is present (see [dms/assess.py](dms/assess.py)) |
| `quality` | 0–1, share of recent frames with a face × frame-rate factor |
| `valid` | `false` when the face is lost: the signs are **unknown**, not normal |
| `uncertain` | low quality, face lost, or stroke signs on inconsistent sides |
| `last_alert` | last alert of the group: time, onset of its first sign, and `latency_s` between them |

**Missing data is never "normal".** When the camera delivers no frame for `camera_fault_s` (1 s),
a heartbeat with `"status": "camera_fault"` and `"level": null` keeps being sent at 10 Hz,
and the camera is reopened every 2 s. Hand signs count only while the face is tracked,
so a blocked or dark camera cannot raise a "both hands off" stroke alert.

**Confidence rule.** Each sign gives evidence 0 below half its threshold, rising to 1 at the
threshold. The signs are combined as `1 - Π(1 - w·e)` and multiplied by the quality.
The weights are 0.9 for signs that alert on their own (eyes closed 3 s, head drop, droop held 5 s,
both hands off) and 0.5–0.7 for the others. For stroke, face droop and a dropped arm must be on
the same side, and the gaze must turn to the opposite side (toward the lesion). If not, the
confidence is multiplied by 0.6 and `uncertain` is set. All of these are design values in `config.yaml`.

## Testing and evaluation

```bash
python -m pytest -q                                          # rule tests
python tools/record.py recordings/gaze_left_01.mp4           # record an acted scenario
python main.py --source recordings/gaze_left_01.mp4 --log logs/gaze_left_01.jsonl
```

Suggested recordings for each team member, 30–60 s each:
- normal driving
- drowsy eyes (long closures, nods)
- face droop to the left, and to the right
- looking to one side for 7 s, without and with the turn signal
- one hand in the lap

Replaying these recordings is how to tune `config.yaml` and measure detection delay and
false alarms for the report.

### Benchmark (detection, latency, false alarms)

1. Record each scenario with its class. The preview guides the calibration (look straight
   about 6 s, close the eyes about 3 s). Then drive normally, and press **m** at the moment you
   start acting the symptom:
   ```bash
   python tools/record.py recordings/stroke_droop_left_01.mp4 --label stroke
   python tools/record.py recordings/hypo_eyes_01.mp4 --label alertness
   python tools/record.py recordings/normal_01.mp4 --label normal
   ```
   This writes `<name>.label.json` (class and onset). You can also use a `recordings/labels.csv`
   with columns `file,class,onset_s,end_s`.
2. Run the benchmark:
   ```bash
   python tools/benchmark.py recordings --out results
   ```
   It prints and saves `results/benchmark.md`, a table for the paper with sensitivity per class,
   latency (median / p90 / max, from the labelled onset to the alert), false alarms per hour of
   normal driving, and processing time per frame. It also saves `benchmark_videos.csv` and
   `benchmark.json`. Replays use the recorded timestamps, so every run gives the same result.

Each recording calibrates on its own first seconds, as at a real start-up. Alerts before
the onset count as false alarms, and the normal part of event recordings counts toward the
false-alarm hours.
