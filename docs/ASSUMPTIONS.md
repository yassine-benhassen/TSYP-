# Assumptions, conflicts and decisions

Sources, in order of authority: the wiring diagrams PDF (pins and connections), the
team's instructions for Phase 2, the Phase 1 paper (architecture, safety states, medical
rules, CAN frame layouts), and the Phase 2 spec book. The team asked that the **Phase 1
paper not be used as a reference for numbers or results** (it contains errors): its rules
are followed where they define the design, but none of its measured or simulated numbers
(for example "1.49 million attack frames" or "307 ms") is reused or cited as evidence.
Phase 2 numbers must come from `results/` (see EVIDENCE_INDEX.md).

## Conflicts between the sources

| # | Paper says | Phase 2 build | Decision |
|---|---|---|---|
| A1 | 2 x ADS1115; FSR and IMU at 125 Hz, GSR at 25 Hz | PDF: one ADS1115 (A0 GSR, A1/A2 grips) | One ADS1115, three channels round robin at about 50 Hz each; the IMU stays at 125 Hz because the tremor band reaches 50 Hz |
| A2 | 33-byte USB packet | no layout given | 31-byte frame (6 bytes framing + 25 bytes payload), defined in `cg_hostlink.h`, CRC-16 kept |
| A3 | The Pi reads the bus in listen-only mode and "cannot transmit" | The Pi's MCP2515 is also the attacker node | Listen-only in normal operation; `attacker/can_mode.sh attack` switches it to normal mode for the security demo only, standing in for a compromised node or an OBD dongle (threat T5) |
| A4 | Vehicle signals 0x100-0x103 (steering, pedals, speed) from a simulator | The car has no such sensors | Not implemented. The steering angle comes from the MPU-6050 on the rim; speed and pedal signs are unavailable, so hypoglycemia relies on steering + eyes + autonomic signs |
| A5 | Four safety frames | A nonce exchange needs frames | Two start-up frames added: 0x0A5 CG_KEYX_SDM and 0x0A6 CG_KEYX_ECU (PROTOCOL.md) |
| A6 | Shift to the lane's right edge, or the shoulder if capable | Shoulder move only | The ECU reports SHOULDER or CENTERED; RIGHT_EDGE is used only when a move is interrupted (sensor fault, occupied, road edge not found) |
| A7 | "Idle" phase | "DRIVE" state | Same value (0) |
| A8 | Separate SDM MCU with an FSR copy over UART | One ESP32-S3 is both the sensor board and the SDM | The squeeze is scored locally from the SDM's own grips; the Pi never sees a channel it could fake except speech |
| A9 | Speaker-current sensing confirms that a prompt was played | No such circuit | "Delivered" = the prompt file exists and every sample reached the I2S DMA. Weaker; listed in SAFETY_AND_LIMITATIONS |
| A10 | Emergency message fields | The team's list is shorter | The paper's minimal set is used (it includes the team's fields); still no name, VIN, image, audio, raw signal |
| A11 | Spoken prompts on the Pi (team's list) | The Pi 5 has no analog audio output to feed the amplifier module | The SDM stores and plays the prompts (as in the paper's Fig. 1, "speaker SDM-gated"); the Pi only logs them |

## Hardware decisions (team answers)

- **Car in DRIVE.** The car does not drive during normal operation; it only shows the
  reaction to a stroke. When s6 arrives it spins up to `MRM_CRUISE_PWM` (standing in for
  the vehicle's speed) and then runs the manoeuvre. Deceleration is a PWM ramp scaled to
  the 2WD car (`car_config.h`), not 1-2 m/s^2.
- **No new components.** No override button: the paper's driver override (accelerator
  >= 30 % or steering >= 10 deg for 1 s) is simulated by typing `OVERRIDE` on the car's USB
  serial (`tools/serial_capture.py`). The demo labels it as simulated.
- **Audio additions.** The amplifier module and the INMP441 microphone are existing
  parts but are not in the wiring PDF; their pins (SDM GPIO4, 5, 6, 15) are in WIRING.md
  and must be added to the PDF.
- **Camera.** Pi Camera Module through picamera2; MediaPipe Face Mesh landmarks.
- **Track.** A black road on a light floor. On the road both IR sensors read black and the
  car goes straight; a sensor that reads the light floor means the car is leaving the road on
  that side, and it steers back. To reach the shoulder the car turns right until both sensors
  read the light floor for 100 ms (`OFFROAD_CONFIRM_MS`), then stops. `IR_ON_ROAD_LEVEL` sets
  the module polarity.
- **Steering.** The car is 2WD front-wheel drive with a rear caster: turns are gentle wheel
  speed differences and no wheel drops below `MRM_MIN_WHEEL_PWM`, so the inner wheel keeps
  spinning (no pivot turns).
- **Steering wheel.** Turns physically; the rim IMU's gyro axis along the column and the
  two accelerometer axes in the wheel plane are set in `pi/config.yaml` (`steering:`).

## Design decisions

- **A12 Fusion is not trained.** No dataset combines these signals during hypoglycemia or
  stroke. Weights and biases in `pi/config.yaml` are set from the direction of each sign
  in the literature. Fusion can only block (SDM gates 0.70 / 0.90), never trigger.
- **A13 Baselines.** One context (no speed band or curvature: no vehicle signals). Each
  baseline is learned during the first 120 s of a drive and then frozen, so a later
  impairment cannot become the new normal. The paper's check against a stored profile
  (an impaired start) is not implemented.
- **A14 Arm sign** uses the grips only (drop >= 50 % of the personal baseline on one
  side for 2 s); camera hand landmarks are not used. **Gaze** is the head yaw only.
- **A15 Speech.** Scored against the driver's own enrolment (MFCC-DTW and articulation
  rate), no transcript; profile encrypted with AES-GCM; no audio stored. Silence is FAIL
  (channel working, answer absent); unusable audio is INVALID.
- **A16 Uncertain output** doubles the hypoglycemia persistence and blocks s6 (escalation
  stops at s3).
- **A17 Re-verification.** After a verification the SDM waits 60 s before the next one
  (`VERIFY_COOLDOWN_MS`) so the driver is not prompted continuously. During a manoeuvre
  that is not a stroke, it re-checks the driver every 10 s; a PASS sends an authenticated
  CANCEL. A symmetric squeeze never cancels a stroke manoeuvre.
- **A18 Collapse path** (U) is implemented because it is part of the s0-s6 machine, but
  seizure and syncope are not target classes and are not evaluated.
- **A19 Fatigue** (F) is detected only to separate it from hypoglycemia: it can reach an
  advisory (s2), never verification.
- **A20 Crypto building blocks.** AES block cipher from mbedTLS (ESP32 and Linux); CMAC
  mode written in `protocol/` and tested against RFC 4493 and an independent library.
  ECDSA, ECDH, HKDF and AES-GCM for the emergency message come from `cryptography`.
- **A21 Pseudonym certificates.** To sign the emergency message without a long-term
  vehicle identifier, a pseudonym CA (simulated by `psap/keygen.py`) certifies a pool of
  one-trip keys; the PSAP trusts the CA, not a vehicle key.
- **A22 Horn at standstill** is the same burst pattern for 30 s, not a continuous tone.
- **A23 PSAP** accepts messages up to 24 h old (store-and-forward) and answers
  "duplicate" for a known id.
- **A24 Hypoglycemia replay.** Effects are injected into the raw streams of a recorded
  normal drive (ECG time-warp for +10 bpm, GSR tonic +40 %, 8 Hz tremor 0.03 g, steering
  corrections 6 deg, eye closures to PERCLOS 0.15) with a 300 s ramp starting 180 s
  into the drive (`pi/hypo_profile.yaml`). Played at 10x through the same pipeline. When
  `--to-sdm` is used the SDM runs the verification live, in real time.
- **A25 Clocks.** The tools line up the Pi run log and the car log by wall time: keep
  the Pi and the laptop NTP-synchronised.
- **A26 Prompts.** English and French are synthesised with espeak-ng; Tunisian Arabic
  must be recorded by the team (`tools/make_prompts.py --lang ar-tn --wav-dir ...`).
- **A27 Location** in the emergency message is a fixed configurable coordinate
  (`telematics.location`, default central Tunis); there is no GNSS receiver.
