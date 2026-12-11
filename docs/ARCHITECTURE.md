# Architecture

One system, five parts, each with one job. Trust grows from left to right; only the
SDM issues vehicle commands, and the vehicle decides where to stop.

```
 steering wheel                Raspberry Pi 5 (proposes only)          laptop
 ECG, GSR, 2 grips, IMU        camera -> face features               simulated PSAP
 INMP441 mic, speaker amp      detector -> fusion -> proposer         (psap/)
        |                      speech check, dashboard, telematics ----TLS 1.3----^
        | USB (31-byte packets,        ^ USB: proposals, speech verdicts
        v  125 Hz, CRC-16)             |
 sensor ESP32-S3 = SDM  ---------------+
 policy gate, s0-s6, prompts,
 squeeze scoring, verification,
 AES-CMAC, freshness, key exchange
        |  MCP2515 #1
        |  classic CAN 500 kbit/s: CG_CMD, CG_DETECT, CG_SYNC ->   <- CG_ECU_STATUS
        +-------------------+--------------------------- 3 m tether ---------------+
                            | MCP2515 #3 (Pi, listen-only;                          | MCP2515 #2
                            |   attacker node in the security demo)               v
                                                                car ESP32-S3 = vehicle ECU
                                                                lease, phases, s6 gate, commit,
                                                                MRM: hazards, horn, ramp,
                                                                IR lane keeping, HC-SR04 shoulder
```

## Trust zones

| Zone | Part | Trust | What it may do |
|---|---|---|---|
| Z0 | wheel sensors | low | measure |
| Z1 | Raspberry Pi 5 | medium | propose an event and a state s0..s4 with a confidence; give a speech verdict; send the emergency message (telematics role) |
| Z2 | SDM (sensor ESP32-S3) | high | decide the safety state, run verification, sign CAN commands |
| Z3 | car ESP32-S3 (vehicle ECU) | highest | accept or reject commands, choose and execute the stop |
| Z4 | PSAP (laptop) | external | receive the emergency message |

## Data path

1. **Acquisition (SDM).** ECG on the ESP32 ADC at 250 Hz; ADS1115 round robin (GSR, left
   grip, right grip) at about 50 Hz each; MPU-6050 at 125 Hz; lead-off flags. One 31-byte
   packet every 8 ms to the Pi (`cg_hostlink`). The committed one-subject `sdm_monitor`
   bench log recorded all-zero IMU and microphone channels and a weak right FSR; it is
   not a validation run of the production SDM firmware.
2. **Features (Pi, `pi/detector.py`).** Heart rate from R-peaks; GSR tonic level; tremor
   band-power ratio log(P4-14 Hz / P15-50 Hz); steering angle from the rim IMU (gyro about
   the column, corrected by gravity) and its reversal rate; grips; from the camera
   (`pi/vision.py`, MediaPipe): mouth-corner gap normalised by the inter-ocular distance
   with the head roll removed, eye aspect ratio (PERCLOS over 3 min), head pitch and yaw.
   Each feature has a personal baseline learned at the start of the drive and then frozen,
   and a robust z = (x - median) / max(1.4826 MAD, sigma_min).
3. **Signs (Table I starting thresholds, `pi/config.yaml`).** Face droop (gap +0.05 IOD
   and z > 3, held 3 s, with side), one-sided grip drop >= 50 % held 2 s (with side),
   gaze >= 20 deg held 5 s, collapse (eyes closed >= 2 s or head drop >= 25 deg for 2 s),
   steering reversal z > 3 over 60 s, PERCLOS >= 0.08, heart rate z > 2 and +5 bpm for
   120 s, GSR z > 3 for 120 s, tremor z > 3 for 60 s. Continuous holds are evaluated on
   every camera frame or sensor packet.
4. **Fusion (`pi/fusion.py`).** Logistic scores per class (N, H, S, F) with
   literature-set weights, softmax with temperature; output flagged *uncertain* if the
   top two differ by < 0.2, most sources are missing, or stroke-like and
   hypoglycemia-like signs coexist. Not trained (see ASSUMPTIONS A12). The probability
   can only block an escalation.
5. **Proposal (`pi/proposer.py`).** Rules propose a state: collapse -> s4 (U); face sign,
   or camera + non-camera stroke signs -> s3 (S) at once; steering + eye sign 60 s ->
   s2, then 120 s more + a corroborator -> s3 (H, or G if H and fatigue cannot be
   separated; F stays at s2). Uncertain output doubles the persistence; a silent watch
   (two autonomic signs for 120 s) halves it.
6. **Decision (SDM, `firmware/sdm/lib/sdm_logic`).** Gate: verification needs a fused
   probability >= 0.70, an emergency >= 0.90 and no uncertainty (the collapse rule has no
   gate); no escalation if the Pi link is missing (> 500 ms). The SDM plays the prompts,
   opens the 4 s answer window, scores the double squeeze from its own grip sensors
   (two peaks, asymmetry index AI = weaker / stronger amplitude), and takes only the
   speech verdict from the Pi. Each channel is PASS, FAIL (working, no valid answer) or
   INVALID (sensor fault, prompt not delivered), never read as FAIL. An attempt passes if
   either channel passes and fails only if both are valid and fail. Stroke is confirmed
   when, on both attempts, a face sign is followed by a squeeze weakness (AI < 0.5) on
   the same side or a failed valid speech check. Outcome: two failed attempts -> s6;
   any pass -> s5 (responsive, advisories continue); otherwise "unavailable", never
   failed, and no actuation, except the collapse rule (collapse sign held 10 s after the
   prompts -> s6).
7. **Vehicle (car ECU, `firmware/car-ecu/lib/ecu_logic`).** See PROTOCOL.md for the rules.
   On s6: hazards at once, two 0.5 s horn bursts every 5 s (paused while a prompt plays),
   spin-up to the stand-in speed then a gentle PWM ramp, keeping the car on the black road
   with the two IR sensors; at creep speed the shoulder check: clear on 3 pings in a row ->
   right indicator, gentle right turn until both IR sensors see the light floor beside the
   road continuously for 100 ms, stop, hazards. This is the stand-in track edge condition,
   not a rear-right ultrasonic measurement;
   occupied for 5 s, sensor fault or pull-over not permitted -> stop centred in the
   lane; a fault during the move stops the car where it is. Standstill: motors braked,
   hazards, horn bursts for 30 s, parked / doors-unlocked status bits (simulated).
8. **Emergency (Pi telematics -> laptop PSAP).** See PROTOCOL.md.

## Software map

| Path | Language | Role |
|---|---|---|
| `protocol/` | C99 + Python binding | every wire format and the CAN security rules, one implementation |
| `firmware/common/cg_board` | C++ (Arduino) | MCP2515 set-up, RNG, log lines; shared by both boards |
| `firmware/sdm/` | C (logic) + C++ (I/O) | SDM firmware; `lib/sdm_logic` is portable and unit-tested |
| `firmware/car-ecu/` | C (logic) + C++ (I/O) | car ECU firmware; `lib/ecu_logic` is portable and unit-tested |
| `firmware/tests/` | C++ | component test sketch per board |
| `pi/` | Python 3.11 | detection pipeline, proposals, speech, dashboard, telematics, replay |
| `psap/` | Python | key generation and the simulated emergency service |
| `attacker/` | Python + shell | capture, replay, forge, flood on can0 |
| `tools/` | Python | results from logs, intervals, figures, analytical values, keys, prompts |
| `tests/` | pytest + C | all automated tests |

## Timing budget

| Path | Value | Where |
|---|---|---|
| Sensor packets | 125 Hz | SDM |
| Proposals | 10 Hz (signs updated each second) | Pi |
| CG_CMD / CG_DETECT / CG_ECU_STATUS | 10 Hz | SDM / ECU |
| CG_SYNC | 1 Hz | SDM |
| Lease | 300 ms (checked every 20 ms control step: expiry seen at 300-320 ms) | ECU |
| Pi link timeout | 500 ms | SDM |
| Task watchdog | 1 s (`WATCHDOG_S`), resets a board whose loop stops | SDM, ECU |
| Verification | 2 x (prompt about 3.5 s + 4 s window + up to 1.5 s for the speech verdict) | SDM |
| Stroke: onset -> s3 proposal | face sign held 3 s, evaluated each second | Pi |
