# Demo Video

Scene list for the 2-minute project demonstration and an extended technical presentation for the IEEE TSYP14 CabinGuard-ADI challenge.

The demonstration presents the complete CabinGuard-ADI architecture, from physiological and behavioural sensing to intelligent detection, driver verification, authenticated vehicle control, and emergency communication.

All scenes should show the actual system interfaces, hardware operation, and corresponding runtime logs.

## Demonstration Scene List

| # | Scene | What is on screen |
|---|---|---|
| 1 | System Overview | Complete prototype: sensor-equipped steering wheel, ECG, grip sensors, GSR, IMU, Raspberry Pi 5, camera, microphone, GPS module, 5G module, CAN network, and 2WD vehicle. Show the complete hardware architecture. |
| 2 | System Initialization | SDM and vehicle ECU establish a secure session through nonce exchange. Car log: `session key confirmed`. Dashboard: `CAN security: session ok`. |
| 3 | Normal Driving | Driver interacts with the steering wheel. Dashboard displays s0 IDLE and live ECG, grip, GSR, heart-rate, and steering measurements. |
| 4 | Stroke Detection | Camera tracks facial landmarks while grip sensors monitor left/right hand pressure. The detection pipeline identifies facial asymmetry and unilateral motor weakness. Dashboard displays `Pi proposes s3: face droop + one hand off`, followed by the s3 VERIFY state. |
| 5 | Driver Verification | System activates the spoken verification prompt: "Squeeze the wheel twice and repeat your sentence." The SDM evaluates grip measurements and receives the speech verdict. Show verification attempts, decision logs, and the resulting safety state. |
| 6 | Emergency Vehicle Response | Vehicle ECU receives the authenticated s6 command. Hazards activate, horn warnings are generated, and the vehicle executes controlled deceleration. Show lane monitoring, shoulder assessment, directional indication, shoulder manoeuvre, and final stopping. |
| 7 | GPS and 5G Emergency Communication | Display the GPS module acquiring geographical coordinates. The Raspberry Pi prepares an encrypted and digitally signed emergency message and transmits it through the 5G communication module. Show the receiving emergency-service interface and message verification. |
| 8 | Shoulder Obstruction | Place an obstacle in the shoulder detection area. Show ultrasonic measurements and the ECU response: `shoulder occupied -> stop in lane`. |
| 9 | Hypoglycemia Detection | Display live physiological and behavioural measurements, including ECG-derived heart rate, GSR, grip, and steering patterns. Show the multimodal fusion output, advisory notification, and driver verification workflow. |
| 10 | Replay Attack Detection | Execute `python -m attacker.replay ...` through the CAN interface. Vehicle ECU log: `REJECTED stale counter`. |
| 11 | Authentication Failure | Execute `python -m attacker.forge --attack wrong-key --n 10`. Show rejected authentication attempts, the transition to SECURITY-DEGRADED, hazard activation, and driver warning. |
| 12 | Unauthorized Phase Transition | Execute `--attack phase-jump`. Display the authentication rejection and demonstrate that unauthorized commands cannot trigger vehicle actuation. |
| 13 | CAN Flooding and Lease Protection | Generate high-priority CAN traffic during the verification phase. Show lease expiration and the corresponding safety response: `lease expired -> driver control`. |
| 14 | SDM Communication Loss | Disconnect the SDM communication link after manoeuvre commitment. Show the ECU maintaining the committed stopping sequence and completing the stop. |
| 15 | Emergency Communication Recovery | Interrupt the emergency receiver connection. Show message retention and retry. Restore connectivity and display successful delivery. |
| 16 | Driver Override | Demonstrate the driver-override input and show the ECU transition to driver control, with hazards activated. |

## Key Runtime Logs

### Vehicle ECU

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

```text
state s3 event S
attempt 1: squeeze PASS speech PASS AI 4 weak left

stroke confirmed: one-sided weakness on both attempts

s6 EMERGENCY -> MRM requested
Pi link missing -> no escalation
emergency gate blocked (p=..)
```

## Recording Checklist

### Hardware and System Integration

- Show the complete steering-wheel sensor assembly.
- Show the ECG, grip, GSR, and IMU connections.
- Show the Raspberry Pi 5 and camera.
- Show the INMP441 microphone.
- Show the dedicated GPS and 5G modules.
- Show both ESP32-S3 boards and the MCP2515 CAN interfaces.
- Show the vehicle ECU and 2WD vehicle operating on the test track.

### Software and Dashboard

- Keep the live dashboard visible during sensor acquisition.
- Display real-time physiological and behavioural measurements.
- Show the current safety state and detection proposals.
- Display the verification prompts and SDM decisions.
- Keep the vehicle ECU serial terminal visible during manoeuvres.
- Show GPS coordinates and the emergency communication status.

### Cybersecurity

- Show the CAN authentication session.
- Demonstrate stale-frame rejection.
- Demonstrate MAC authentication failures.
- Demonstrate unauthorized phase-transition rejection.
- Demonstrate lease expiration and recovery.
- Show the SECURITY-DEGRADED state.

### Emergency Communication

- Display the GPS positioning information.
- Show the encrypted emergency message preparation.
- Demonstrate transmission through the 5G module.
- Display message reception and cryptographic verification.
- Show the store-and-forward recovery mechanism.

### Final Presentation

End the video with the complete CabinGuard-ADI system operating together:

**Physiological Sensing → Behavioural Analysis → Multimodal Fusion → Driver Verification → Safety Decision → Authenticated CAN Communication → Vehicle Response → GPS and 5G Emergency Communication**

The final shot should show the vehicle stopped safely, the emergency message delivered, and the complete system architecture displayed on screen.
