# CabinGuard-ADI

Early multimodal detection of driver **hypoglycemia** and **stroke**, linked to an
**authenticated, fail-safe vehicle response** and a **minimal, pseudonymous emergency
message**. Phase 2 prototype for the IEEE TSYP14 CabinGuard-ADI technical challenge.

The prototype implements a steering-wheel sensor path, driver-camera processing, and
Raspberry Pi detection proposals. A safety microcontroller (the SDM) is implemented to
verify the driver with a spoken prompt and a double squeeze, and alone send authenticated
CAN commands. A 2WD car (the vehicle ECU) implements warning, deceleration, shoulder
checking, and stopping behavior. A simulated emergency service receives an encrypted,
signed message. See the table below and [docs/EVIDENCE_INDEX.md](docs/EVIDENCE_INDEX.md)
for what the committed evidence does and does not demonstrate.

> Research prototype, not a medical device. It detects patterns compatible with
> impairment, not diseases; see [docs/SAFETY_AND_LIMITATIONS.md](docs/SAFETY_AND_LIMITATIONS.md).

## What is real, acted, replayed, simulated

| Part | Status |
|---|---|
| Sensors on the steering wheel (AD8232 ECG, 2 x FSR402 grips, Grove GSR, MPU-6050), INMP441 microphone, Pi Camera | Hardware is present; the committed one-subject bench log records ECG/GSR/left-grip data, a weak right FSR, and all-zero IMU/microphone channels. Pi Camera operation is not evidenced by the committed results. |
| Sensor ESP32-S3 / SDM: sampling, safety states, verification, CAN security | Firmware is implemented; the committed sensor bench log came from the `sdm_monitor` sketch, not an end-to-end production-SDM verification run. |
| Raspberry Pi 5: face landmarks, detectors, fusion, proposals, speech check, dashboard, telematics | Software is present; committed detector results use seeded synthetic drives, not a live-camera or real-driver evaluation. |
| CAN bus (3 x MCP2515, 500 kbit/s, 3 m tether), key exchange, AES-CMAC, freshness, lease | **real** |
| Car ESP32-S3 / vehicle ECU: hazards, horn, deceleration ramp, IR lane keeping, ultrasonic shoulder check, stop | **real** firmware on a **stand-in** 2WD car (scaled speeds; no real brakes or doors) |
| Stroke | **acted** live by a team member (one-sided mouth droop, one hand off the wheel, one-sided squeeze) |
| Hypoglycemia | **replayed**: a real recorded normal drive with literature-derived effects injected, played at 10x through the same pipeline |
| Fatigue | **acted** confuser only |
| Vehicle speed at s6 | **simulated**: the car spins up to a set speed when the manoeuvre starts (it does not drive in normal operation) |
| Driver override (accelerator / steering) | **simulated** by typing `OVERRIDE` on the car's serial console |
| Emergency service (PSAP) | **simulated** receiver on a laptop, labelled as such; real ECDSA, ECIES and TLS 1.3 |
| Location in the emergency message | **simulated**: a fixed configurable coordinate |
| Attacks on the bus | **real** frames sent by the Pi's MCP2515 switched out of listen-only mode |

## System

```
wheel sensors -> sensor ESP32-S3 (SDM) -> USB -> Raspberry Pi 5 -> proposals -> SDM
                                         SDM -> CAN (authenticated) -> car ESP32-S3 (ECU)
                 Pi (telematics) -> TLS 1.3 -> simulated PSAP (laptop)
```

The Pi only **proposes** (event, state s0-s4, confidence). The SDM applies the gates
(0.70 to verify, 0.90 for an emergency), runs the verification itself (prompt, double
squeeze scored from its own grips, speech verdict from the Pi), owns the safety state
s0-s6, and signs every command. The ECU accepts only fresh, authenticated,
adjacent-phase commands, decelerates only on a fresh authenticated s6, returns control to
the driver if the 300 ms lease expires before deceleration, and completes the stop after
it. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/PROTOCOL.md](docs/PROTOCOL.md), [docs/WIRING.md](docs/WIRING.md).

## Repository

```
protocol/           CAN security + USB link in portable C99 (one implementation),
                    Python binding cgproto and the emergency-message format
firmware/sdm/       sensor ESP32-S3 / SDM (PlatformIO, Arduino); lib/sdm_logic is portable C
firmware/car-ecu/   car ESP32-S3 / vehicle ECU; lib/ecu_logic is portable C
firmware/common/    board glue shared by both firmwares (MCP2515, RNG, log lines)
firmware/tests/     component test sketch per board
firmware/secrets/   CAN master key: a public demo key for quick access (see docs/KEYS.md)
pi/                 Raspberry Pi software (python -m pi run | enrol | replay)
psap/               key generation and the simulated emergency service
attacker/           capture, replay, forge and flood on can0
tools/              logs -> results, exact intervals, figures, analytical values, keys, prompts
tests/              pytest suite + tests/c (native C tests of protocol and both logic libraries)
docs/               architecture, wiring, protocol, reproduction, evidence, safety, assumptions, demo
results/  logs/     outputs of real runs (see their README files)
cabinguard.dbc      CAN database of the six CabinGuard frames
```

## Quick start (no hardware)

```bash
sudo apt install -y build-essential cmake libmbedtls-dev
```

```bash
python3.11 -m venv .venv && . .venv/bin/activate && pip install -r requirements-lock.txt && pip install -e .
```

```bash
cmake -S . -B build && cmake --build build -j && ctest --test-dir build --output-on-failure
```

```bash
pytest -q
```

Hardware set-up, flashing and every run: [docs/REPRODUCE.md](docs/REPRODUCE.md).

## Log lines shown in the demo

Car ECU (USB serial): `session key confirmed`, `REJECTED stale counter`,
`REJECTED MAC fail`, `REJECTED phase jump IDLE->MRM_DECEL`,
`REJECTED MRM: no fresh s6 detect`, `SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on`,
`s6 -> MRM: hazards on, decelerating`, `shoulder clear -> right indicator, moving to shoulder`,
`left the road -> stop on shoulder`, `shoulder occupied -> stop in lane`,
`shoulder sensor fault -> stop in lane`, `lease expired -> driver control`,
`lease expired after commit -> stop completes`, `driver override -> driver control, hazards on`,
`restarted by watchdog` (both boards, after a firmware hang).
SDM (forwarded to the Pi run log): `state s3 event S`, `attempt 1: squeeze PASS speech PASS AI 4 weak left`,
`stroke confirmed: one-sided weakness on both attempts`, `s6 EMERGENCY -> MRM requested`,
`Pi link missing -> no escalation`, `emergency gate blocked (p=..)`.

## Results

The repository now includes one sensor-board bench session from one subject, software-in-
the-loop security results, and detection results on seeded synthetic drives. These are
different evidence types: the bench session found the right FSR and MPU-6050 nonfunctional,
the software-in-the-loop tests are not real-bus measurements, and synthetic detection
results are not clinical performance. Formula-based analytical values are also included;
the full-size-car stopping calculation is not a measurement of the 2WD stand-in.
Real-bus attack outcomes, Pi/camera detection trials, and physical vehicle-stop trials
remain unreported. See [docs/EVIDENCE_INDEX.md](docs/EVIDENCE_INDEX.md) for values,
provenance, and limitations.

## Documentation

[Architecture](docs/ARCHITECTURE.md) | [Wiring](docs/WIRING.md) |
[Protocol](docs/PROTOCOL.md) | [Reproduce](docs/REPRODUCE.md) |
[Evidence index](docs/EVIDENCE_INDEX.md) | [Safety and limitations](docs/SAFETY_AND_LIMITATIONS.md) |
[Assumptions](docs/ASSUMPTIONS.md) | [Demo video](docs/DEMO_VIDEO.md)

## Licence

MIT, see [LICENSE](LICENSE).
