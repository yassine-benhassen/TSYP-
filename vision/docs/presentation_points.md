# Computer-Vision Module – points for the presentation

Format (challenge book): 4 min presentation, 2 min demo, 2 min Q&A, in English.
The CV part should take about 1 min of the presentation, plus the demo.

## 1. What to say (about 1 min)

1. **One camera, two emergencies, plus normal driving.** A Pi Camera on a Raspberry Pi 4 watches the
   driver and reports signs of **hypoglycemia** (eyes closing, PERCLOS, head nods, head drop) and
   **stroke** (FAST: face droop, gaze deviation, arm off the wheel). → *Multi-etiology differentiation.*
2. **Grounded in clinical scales.** The stroke signs follow the FAST / Cincinnati Prehospital Stroke
   Scale; the alertness signs follow PERCLOS and the Euro NCAP microsleep and sleep definitions.
   → *Clinical grounding.*
3. **Signs, not diagnosis.** On camera, hypoglycemia looks like drowsiness. The CV module sends signs
   with a confidence, and the fusion module confirms them with the other sensors (CGM).
   → *Multimodal, fewer false positives.*
4. **Adapts to every driver, with no calibration.** Nothing is asked of the driver. Each drive
   learns that person's normal driving for 3 minutes. Thresholds = median + 3 robust SD, never below
   the clinical value and capped by a ceiling, so an impaired driver cannot become "normal".
   Emergency rules stay active during learning. → *Innovation.*
5. **Confidence and honesty about missing data.** Every alert carries a confidence (0–1) and the
   detection latency. Missing data is "unknown", never "normal". If the camera fails, a camera-fault
   message is sent and the camera restarts automatically. A driver out of view is
   reported after 5 s. → *Fail-safe and fault handling.*
6. **Measured on the real hardware (one slide with the table).**
   - 23 of 24 live tests detected (2 sessions, 3 repetitions per test in the guided one).
   - Latency: eyes closed 3.6 s, head drop 3.1 s, face droop 5.1 s, gaze 5.1 s, one hand off 9.9 s,
     both hands off 10.1 s, driver not visible 5.0 s. Each matches its rule time.
   - Confidence: 0.88–0.90 for alerts with a visible face; 0.5–0.6 for single warning signs.
   - Hands on wheel: 97–100 % of frames correct. No false alarm in 2 min of normal driving.
   - Speed: 12 fps on a Raspberry Pi 4; 0.1 s from camera to output.
   → *Detection reliability, benchmarking.*
7. **Privacy by design.** Video never leaves the device and no frame is stored. Only signs and
   numbers are sent (JSON). The driver profile is replaced at the next
   drive (it is not reused unless asked) and is excluded from git.
   → *Privacy design.*

## 2. Demo script (2 min, live from the Pi, browser view on the laptop)

Start the module **before** going on stage: the 3 min learning must be over.

| Time | Action | What the audience sees |
|---|---|---|
| 0:00 | Drive normally, hands on the wheel | status OK, both hand boxes green, everything "normal" |
| 0:15 | Drop the head forward for 3 s | ALERTNESS **ALERT**, confidence 0.90 |
| 0:35 | One-sided mouth droop for 5 s | STROKE sign at 3 s, **ALERT** at 5 s |
| 1:00 | Both hands off the wheel for 10 s | boxes turn red, STROKE **ALERT** at 10 s |
| 1:25 | Cover the camera for 5 s | "driver not visible", signs "unknown", no false stroke |
| 1:45 | Point at the JSON in the UDP listener | level, signs, confidence, latency sent to the fusion module |

Backup: if live fails, play a recorded video of the same sequence (`tools/record.py`).

## 3. Likely questions and short answers

- **"How do you tell hypoglycemia from fatigue?"** The camera alone cannot. It reports the signs, and
  the fusion with the CGM and physiological sensors decides. We say this openly.
- **"What about false alarms?"** We use rules that must be held for seconds (droop 5 s, hands 10 s),
  personal thresholds, a FAST two-sign rule, and side consistency for stroke. A false-alarm rate per
  hour still needs long normal drives; the benchmark tool for it is ready.
- **"Why not a deep-learning classifier?"** There is no public dataset of real drivers having strokes
  or hypoglycemia. Rules based on clinical scales are explainable, run on a Pi in real time, and each
  threshold is justified and adjustable.
- **"Night, sunglasses, other camera positions?"** These are known limitations: an IR camera is the
  next step, and the hand zones depend on the mounting. With sunglasses or no face, the system says
  "unknown", never "normal".
- **"Is the driver's data safe?"** Processing stays on the device. Only signs are sent, and the
  security layer (team's part) authenticates and encrypts them.

## 4. Assumptions and limitations to state honestly (the book rewards it)

- **Assumptions:** daylight, and a driver driving correctly with both hands on the wheel at 10:10
  (the hand zones are placed on that grip).
- Tested with one actor in a static seat over short sessions; no real patients.
- No false-alarm rate per hour yet. Looking down at the hands gave false "eyes closed" alerts
  (18 in the guided session): the camera sits low.
- A hand zone that changes a lot during learning becomes "unknown" (left hand in session 2).
- No IR lighting, so not validated at night.
- Hand zones are fixed to our camera mounting; head pose limited to ±20°.
