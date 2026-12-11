# CabinGuard-ADI

Early multimodal detection of driver **hypoglycemia** and **stroke**, integrated with an **authenticated, fail-safe vehicle response** and a **minimal, pseudonymous emergency communication system**.

Phase 2 prototype for the IEEE TSYP14 CabinGuard-ADI technical challenge.

CabinGuard-ADI combines a sensor-equipped steering wheel, a driver-facing camera, and a Raspberry Pi 5 to monitor physiological and behavioural indicators associated with driver impairment.

The system integrates ECG, grip pressure, skin conductance, and inertial measurements with facial analysis and speech processing. A dedicated Safety Decision Microcontroller (SDM) evaluates detection proposals, performs driver verification, manages safety states, and authorizes authenticated CAN commands.

The vehicle ECU executes the corresponding safety manoeuvres, including hazard activation, audible warnings, controlled deceleration, lane monitoring, shoulder assessment, and stopping.

An encrypted and digitally signed emergency message is transmitted through the telematics subsystem to an emergency-service receiver.

> **Research prototype:** CabinGuard-ADI is not a medical device and does not provide clinical diagnoses. It detects patterns compatible with driver impairment. It is not designed or validated for controlling real vehicles. See [docs/SAFETY_AND_LIMITATIONS.md](docs/SAFETY_AND_LIMITATIONS.md).

## System Architecture

| Component | Implementation |
|---|---|
| Steering-wheel sensors | AD8232 ECG, two FSR402 grip sensors, Grove GSR, MPU-6050 IMU |
| Audio acquisition | INMP441 digital microphone |
| Visual acquisition | Raspberry Pi Camera |
| Sensor acquisition | ESP32-S3 with real-time sensor sampling |
| Safety Decision Module | ESP32-S3 firmware implementing safety states, verification, and CAN security |
| Processing platform | Raspberry Pi 5 running facial landmarks, detection, multimodal fusion, speech processing, and dashboard |
| CAN communication | Three MCP2515 modules, 500 kbit/s, 3 m bus connection |
| Authentication | AES-CMAC, session key exchange, freshness counters, and communication lease |
| Vehicle ECU | ESP32-S3 controlling hazards, horn, deceleration, lane keeping, shoulder assessment, and stopping |
| Emergency communication | TLS 1.3, ECDSA signatures, and ECIES encryption |
| Cybersecurity validation | CAN frame capture, replay, authentication testing, tampering, and flooding |

## Detection and Verification

### Stroke indicators

The system combines:
- Facial asymmetry measurements obtained from camera landmarks.
- Left/right grip pressure measurements.
- Speech response analysis.
- Driver verification through a spoken prompt and double-squeeze interaction.

The detection pipeline evaluates the relationship between facial and motor indicators before escalating a suspected event.

### Hypoglycemia indicators

The system processes:
- ECG-derived heart-rate information.
- Skin conductance.
- Steering-wheel movement and behavioural patterns.
- Grip measurements.
- Additional contextual information from the multimodal detection pipeline.

The fusion engine evaluates these measurements to identify patterns potentially associated with impairment.

### Fatigue indicators

Fatigue-related behavioural and physiological variations are considered during system evaluation to reduce confusion between different impairment patterns.

## Safety Decision Module (SDM)

The Raspberry Pi generates detection proposals containing:
- Event classification.
- Proposed safety state (s0-s4).
- Confidence score.

The SDM remains the authoritative safety controller.

It:
1. Validates incoming detection proposals.
2. Applies confidence thresholds (0.70 for verification and 0.90 for emergency escalation).
3. Executes the driver-verification procedure.
4. Evaluates the double-squeeze response using its own grip sensors.
5. Integrates the speech verdict received from the Pi.
6. Manages the complete safety state machine (s0-s6).
7. Generates authenticated CAN commands.

The vehicle ECU accepts only authenticated commands with valid freshness counters and permitted adjacent-phase transitions.

Deceleration requires a fresh, authenticated s6 command. If the 300 ms communication lease expires before commitment, control returns to the driver. Once the stopping manoeuvre is committed, the ECU completes the stop.

Technical details:

- [Architecture](docs/ARCHITECTURE.md)
- [Protocol](docs/PROTOCOL.md)
- [Wiring](docs/WIRING.md)

## Vehicle Response

The vehicle ECU implements the following response sequence:

1. Hazard lights activation.
2. Audible warning through the horn.
3. Controlled deceleration.
4. Lane monitoring.
5. Shoulder availability assessment.
6. Direction indicator activation.
7. Controlled movement toward the shoulder.
8. Final stopping procedure.

The vehicle platform is a 2WD prototype operating on a controlled track. Its motor-control and stopping behaviour demonstrate the safety architecture at reduced scale.

## Cybersecurity

CabinGuard-ADI implements an authenticated communication protocol between the SDM and vehicle ECU.

Security mechanisms include:

- AES-CMAC message authentication.
- Session-based key exchange.
- Freshness counters.
- Replay protection.
- Phase-transition validation.
- Communication lease monitoring.
- Authentication failure detection.
- Security-degraded operating mode.
- Watchdog-based firmware recovery.

The attacker module supports:
- Wrong-key authentication attempts.
- Invalid MAC frames.
- Frame tampering.
- Phase-jump attempts.
- Stale frame replay.
- Key-exchange attacks.
- CAN bus flooding.

Attack frames are transmitted through the CAN interface and evaluated by the receiving ECU.

## Emergency Communication

The telematics subsystem prepares a minimal emergency message containing the information specified in `PROTOCOL.md`.

Security mechanisms include:
- TLS 1.3 communication.
- ECIES message encryption.
- ECDSA digital signatures.
- One-trip pseudonymous identification.
- Store-and-forward message handling.

The emergency-service receiver processes and verifies incoming messages.

## Repository Structure

```text
protocol/           CAN security and USB link in portable C99,
                    Python binding cgproto and emergency-message format

firmware/sdm/       Sensor ESP32-S3 / SDM firmware
firmware/car-ecu/   Vehicle ESP32-S3 / ECU firmware
firmware/common/    Shared board support, MCP2515, RNG and logging
firmware/tests/     Component test sketches

firmware/secrets/   CAN master key and provisioning configuration

pi/                 Raspberry Pi software:
                    detection, fusion, speech, dashboard, telematics

psap/               Emergency-service receiver and key generation

vision/             Computer-vision module (face droop, gaze, eyes, head, hands on wheel),
                    feeds the Pi pipeline over UDP (pi/dms_bridge.py)

demo/               Demo dashboard, RC car sketch and the demo set-up (demo/README.md)

attacker/           CAN capture, replay, forge and flood utilities

tools/              Data processing, results, confidence intervals,
                    figures, analytical calculations, keys and prompts

tests/              Pytest suite and native C tests

docs/               Architecture, wiring, protocol, reproduction,
                    evidence, safety, assumptions and demonstration

results/            Experimental results and generated reports
logs/               Runtime logs

cabinguard.dbc      CAN database containing the six CabinGuard frames
```

## Quick Start

### 1. Install dependencies

```bash
sudo apt install -y build-essential cmake libmbedtls-dev
```

### 2. Create the Python environment

```bash
python3.11 -m venv .venv
source .venv/bin/activate

pip install -r requirements-lock.txt
pip install -e .
```

### 3. Build the C components

```bash
cmake -S . -B build
cmake --build build -j
ctest --test-dir build --output-on-failure
```

### 4. Run Python tests

```bash
pytest -q
```

For hardware configuration, firmware flashing, sensor connections, and system execution, consult [docs/REPRODUCE.md](docs/REPRODUCE.md).

## System Logs

### Vehicle ECU

The vehicle ECU reports important security and safety events through USB serial:

```text
session key confirmed
REJECTED stale counter
REJECTED MAC fail
REJECTED phase jump IDLE->MRM_DECEL
REJECTED MRM: no fresh s6 detect

SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on

s6 -> MRM: hazards on, decelerating
shoulder clear -> right indicator, moving to shoulder
left the road -> stop on shoulder
shoulder occupied -> stop in lane
shoulder sensor fault -> stop in lane

lease expired -> driver control
lease expired after commit -> stop completes
driver override -> driver control, hazards on
restarted by watchdog
```

### Safety Decision Module

The SDM reports detection and verification events:

```text
state s3 event S
attempt 1: squeeze PASS speech PASS AI 4 weak left
stroke confirmed: one-sided weakness on both attempts
s6 EMERGENCY -> MRM requested
Pi link missing -> no escalation
emergency gate blocked (p=..)
```

## Experimental Results

Experimental results are generated through the processing utilities in `tools/`.

The repository includes:
- Experimental logs.
- Detection performance measurements.
- Exact confidence intervals.
- Cybersecurity test results.
- Analytical calculations.
- Figures and evaluation reports.

All reported measurements should be traceable to their corresponding experimental records and documented in [docs/EVIDENCE_INDEX.md](docs/EVIDENCE_INDEX.md).

Analytical calculations, including forgery probability bounds, bus utilization, and stopping-distance estimates, can be reproduced using:

```bash
python -m tools.analytical
```

## Documentation

| Document | Description |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | System architecture and component interactions |
| [Wiring](docs/WIRING.md) | Hardware connections and sensor configuration |
| [Protocol](docs/PROTOCOL.md) | CAN protocol, authentication, and message definitions |
| [Reproduction](docs/REPRODUCE.md) | Installation, flashing, and execution |
| [Evidence Index](docs/EVIDENCE_INDEX.md) | Experimental evidence and measurement traceability |
| [Safety and Limitations](docs/SAFETY_AND_LIMITATIONS.md) | Safety mechanisms and technical limitations |
| [Assumptions](docs/ASSUMPTIONS.md) | System assumptions and design decisions |
| [Demo Video](docs/DEMO_VIDEO.md) | Project demonstration |
| [Demo set-up](demo/README.md) | What is live, scripted or emulated in the demo video |

## Licence

MIT License. See [LICENSE](LICENSE).
