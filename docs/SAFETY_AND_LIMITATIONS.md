# Safety and Limitations

CabinGuard-ADI is a student research prototype developed for the TSYP14 challenge. It is not a medical device, does not provide medical diagnoses, has not undergone clinical validation, and must never control a real vehicle.

The system identifies patterns potentially associated with driver impairment using multiple sensing channels. It is designed to demonstrate a real-time sensing, detection, decision-making, communication, and vehicle-response architecture.

It does not identify or restrict individuals based on their medical history.

## What the Evidence Can and Cannot Show

- **Stroke-related indicators:** Facial asymmetry is acquired through the camera, while arm weakness is assessed through physical grip measurements. Controlled demonstrations are performed by healthy team members reproducing predefined one-sided facial and motor patterns. These experiments demonstrate real sensor acquisition and processing, but do not establish sensitivity or specificity for actual strokes. Public facial-palsy datasets are not equivalent to stroke datasets.
- **Hypoglycemia-related indicators:** Heart rate, steering behaviour, and grip measurements are acquired through the actual sensing hardware. Real-time measurements are processed by the detection pipeline. Controlled signal injection may additionally be used to evaluate specific edge cases and algorithm robustness. These tests do not establish clinical sensitivity to hypoglycemia. Physiological responses vary considerably, and heart-rate changes may be small or affected by medications such as beta-blockers.
- **Fatigue:** Fatigue-related indicators are considered potential confounding factors. The system does not claim validated fatigue detection.
- **Trial size:** Experimental trials are limited in number. All reported proportions should include exact 95% confidence intervals, which may be wide.
- **Vehicle demonstration:** The vehicle is a physical 2WD prototype operating on a controlled taped track. Motor commands, deceleration behaviour, and stopping distances are physically demonstrated at a reduced scale. It does not reproduce real vehicle braking, steering, doors, or parking-brake systems. The simulated shoulder is represented by a designated track area.

## Fail-Safe Behaviour

The following behaviours are implemented in the software and firmware and covered by automated tests or controlled hardware experiments, as indicated.

| Fault or attack | Expected system behaviour | Verification |
|---|---|---|
| Replayed, tampered, forged, or wrong-key CAN frame | Frame rejected and logged. Eight MAC failures trigger SECURITY-DEGRADED: no new actuation, hazards activated, driver warned, emergency communication retained. | `tests/c`, `tests/test_protocol.py` |
| Command skipping a phase | Command rejected with `REJECTED phase jump`. | `tests/c` |
| S6 command without fresh authenticated S6 detection | Command rejected. | `tests/c` |
| SDM silence, crash, or CAN flooding before commit | 300 ms lease expires and control returns to the driver. | `tests/c` |
| SDM failure after commit | ECU completes the stopping manoeuvre. | `tests/c` (SDM + ECU end-to-end) |
| Pi silence exceeding 500 ms | No escalation based on stale sensor data. | `tests/c` |
| Grip sensor or speaker/prompt failure | Channel marked INVALID rather than FAIL; invalid measurements cannot independently trigger actuation. | `tests/c` |
| Speech processing unavailable | Speech channel marked INVALID. Hypoglycemia confirmation requiring two valid failing channels cannot proceed; stroke confirmation may still use an independent same-side grip weakness indicator. | `tests/c` |
| Shoulder sensor fault or shoulder occupied for more than 5 seconds | Vehicle stops centred in the lane. | `tests/c` |
| Sensor fault during movement toward the shoulder | Vehicle stops at its current position. | `tests/c` |
| PSAP unreachable | Emergency message retained and retried through store-and-forward communication. | `tests/test_psap_telematics.py` |
| SDM firmware hangs | Task watchdog resets the firmware after 1 second. During the reset, lease expiration provides driver control before commit and permits completion after commit. A new session key is negotiated on reboot. | Firmware; hardware verification required |
| Car ECU firmware hangs | Task watchdog resets the ECU after 1 second. Motors remain off during boot, the ECU returns to DRIVE without an active session, and a new handshake is required. | Firmware; hardware verification required |
| Camera covered or face unavailable | Camera channel reports unavailable; stroke escalation cannot rely on an unavailable camera measurement. | `pi/detector.py` |

## Known Limitations

### 1. Sensor and acquisition limitations

- **Camera:** The camera operates under daylight conditions. Glasses, nighttime conditions, strong backlighting, and non-frontal facial positions can reduce landmark accuracy.
- **Facial measurements:** Mouth-gap measurements assume a sufficiently frontal face. Facial asymmetry alone is not sufficient to establish a stroke.
- **Heart-rate measurements:** Heart-rate variations are not specific to hypoglycemia. Physical activity, stress, temperature, and medications can influence the measurements.
- **Grip measurements:** Grip strength varies between individuals and can be affected by hand position, fatigue, and sensor calibration.
- **Steering measurements:** Steering behaviour is affected by road geometry, driver habits, and driving conditions. Without actual vehicle signals, the system cannot reliably distinguish every impairment-related behaviour from normal driving manoeuvres.
- **Baseline acquisition:** Baselines are learned during the first 120 seconds of each drive. An already impaired driver at startup could therefore establish an abnormal baseline as normal.
- **Confidence scores:** Fusion weights are not trained on a sufficiently large clinical dataset. Confidence values are not statistically calibrated and are used only as decision-blocking gates.

### 2. Detection and decision-making limitations

- **Speech processing:** Speech verdicts are generated by the Raspberry Pi (Z1). Under the current decision rule, two failed speech attempts combined with a facial indicator can confirm a stroke event.
- **Compromised Pi:** A compromised Pi could fabricate both facial indicators and speech failures, potentially confirming a stroke without independent arm weakness. Potential product mitigations include moving speech scoring to the SDM, using a signed detector, or requiring agreement from the grip channel.
- **Clinical thresholds:** Thresholds presented in Table I are initial engineering values requiring further calibration. They are not clinical diagnostic thresholds.
- **Fatigue:** Fatigue is considered a confounding condition rather than a clinically validated detection target.

### 3. Hardware and actuation limitations

- **Prompt delivery:** Successful delivery means that audio samples reach the I2S output. Speaker current is not measured, so a broken speaker connection may remain undetected.
- **Vehicle platform:** The 2WD prototype demonstrates the control logic and physical response on a controlled track. It is not suitable for installation in or control of a real vehicle.
- **Shoulder detection:** The demonstration uses a simplified track layout. Complex intersections, tunnels, level crossings, and other road configurations are not handled.
- **Vehicle signals:** Real vehicle speed, accelerator position, brake position, steering torque, and turn-signal information are not integrated. Consequently, the system lacks sufficient context to distinguish all normal manoeuvres from abnormal behaviour.
- **MCP2515 logic levels:** The prototype uses 5 V MCP2515 modules interfaced with 3.3 V logic. Electrical compatibility and signal integrity remain hardware integration considerations.

### 4. Cybersecurity limitations

- **Key provisioning:** The repository includes a demonstration CAN master key to simplify initial board pairing. This key is not secret, and anyone possessing it could generate authenticated frames. The attack scripts operate without access to the master key.
- **Deployment key generation:** A deployment-specific key can be generated using `tools/make_master_key.py --force`.
- **Key storage:** Km is compiled into both firmware images and stored in ordinary flash memory. The current development boards do not implement secure boot or flash encryption. A production implementation would require a secure element or eFuse-protected encrypted flash.
- **Session counters:** The SDM counter restarts at zero with every new session key. A new key exchange is performed at boot, while `CG_RX_REKEY` protects against the 2^32 counter limit.
- **CAN availability:** High-priority CAN frames (0x000) can occupy the bus and prevent normal communication. The lease mechanism returns control to the driver before commit, but the architecture cannot prevent a denial-of-service attack.
- **ECU reset during a manoeuvre:** A watchdog reset of the car ECU stops the motors at their current position. However, hazards are turned off and the manoeuvre state is lost. A production ECU would require non-volatile manoeuvre-state storage and warning recovery after reset.

## Privacy

CabinGuard-ADI follows a data-minimization approach.

- **Raw sensor data:** Raw signals remain in RAM on the Raspberry Pi and SDM during normal operation. They are written to disk only when recording is explicitly enabled using `python -m pi run --record`, for consented team-member test drives.
- **Recorded information:** Recorded data consists of sensor measurements and facial features. Camera images and microphone recordings are not stored.
- **Microphone access:** The microphone is activated only during the 4-second response windows opened by the SDM and during an explicitly requested S0 enrolment process. Audio is processed and discarded after scoring.
- **Speech profile:** The speech profile stores extracted features rather than raw recordings and is encrypted using AES-GCM.
- **Camera preview:** The camera preview is displayed on the local dashboard and is not stored.
- **Emergency communication:** Emergency messages contain only the minimum information defined in `PROTOCOL.md`. Messages are encrypted for the PSAP and signed using a one-trip pseudonym.
- **Log management:** The `logs/` directory is excluded from version control. Only approved experimental results and non-sensitive reports should be shared through the `results/` directory.

## Experimental Validation Approach

The prototype is evaluated through three complementary methods:

1. **Real-time hardware validation:** Actual sensor acquisition, signal processing, CAN communication, cryptographic authentication, firmware execution, and motor-control operations.
2. **Controlled experiments:** Healthy participants performing predefined movements, controlled sensor disconnections, communication failures, and cybersecurity attack scenarios on the test network.
3. **Controlled signal injection:** Selected physiological signal patterns are injected to evaluate algorithm behaviour under specific conditions that cannot safely or reliably be reproduced experimentally.

These methods establish engineering functionality and demonstrate the system architecture. They do not establish clinical effectiveness, diagnostic accuracy, or suitability for real-world vehicle deployment.
