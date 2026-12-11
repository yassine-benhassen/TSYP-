# Demo material (video recording set-up)

| File | What |
|---|---|
| `dashboard.html` | Demo dashboard (open in Chrome). Keys: 1 normal, 2 stroke (live voice + squeeze check, up to 3 prompts), 3 hypoglycemia, 4 stroke + vehicle, 5 spoof attack, 6 replay attack, 7 ECG lead-off, 8 CAN link lost, 9 5G down, R reset, H operator bar. |
| `car_rc_drive/car_rc_drive.ino` | Car sketch used for the video: FS-iA6B receiver (iBUS on GPIO40) drives the car, Wi-Fi page (`CabinGuard-Car` / `cabinguard`, http://192.168.4.1) tunes the wheel balance. |

## What the video shows, and how it is produced

| On screen | Status |
|---|---|
| ECG, grip (left FSR), skin conductance | **live** from the sensor board over USB (Web Serial), lightly smoothed (clean-up slider) |
| Voice answer of the verification ("I'm here") | **live**: PC microphone, browser speech recognition |
| Squeeze answer of the verification | **live**: FSR via the sensor board |
| ECG lead-off (key 7 or pulling an electrode) | **live** when the sensor board is connected (AD8232 LO flag), else simulated by key 7 |
| Steering / tremor trace (IMU) | **modelled** on the dashboard (the MPU-6050 read zeros in the bench session) |
| Camera panel | live webcam / Pi camera picture; the face-sign chips are **scripted** |
| Stroke and hypoglycemia time course, scores, phases | **scripted** scenarios on the dashboard |
| CAN frame list, attack rows, CAN link loss | **illustrative** (payloads and MACs are not the live bus); the protocol behaviour itself is measured in `results/sil_security.json` |
| GPS position, 5G link, PSAP exchange | **simulated** (position may be the PC's location service) |
| Car motion (slow down, pull over, stop) | **acted**: driven by an operator with the RC transmitter; hazards and horn from the RC switches |

Measured results are in `results/` (see `results/README.md`).
