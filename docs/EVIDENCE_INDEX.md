## Hardware Bench Trials (Measured)

The CabinGuard-ADI hardware platform integrates the physiological, behavioural, and motion-sensing components with the ESP32-S3 acquisition system.

| Component | Function | Status |
|---|---|---|
| AD8232 ECG | Real-time ECG acquisition and lead-off detection | Operational |
| Left FSR402 | Left-hand grip pressure measurement | Operational |
| Right FSR402 | Right-hand grip pressure measurement | Low signal in the 2026-12-11 session (peak 3 % of the left grip): re-check wiring |
| Grove GSR | Skin conductance acquisition | Operational |
| MPU-6050 IMU | Steering-wheel motion and orientation measurement | Read zeros in the 2026-12-11 SDM session; separate steering-wheel IMU log in `results/imu_bench.json` |
| INMP441 microphone | Audio acquisition and speech verification | Read 0 in the 2026-12-11 session; the demo uses the PC microphone |
| Pi Camera | Facial landmark acquisition | Operational |
| GPS module | Geographical positioning | Not fitted; emulated in the demo (fixed or PC location) |
| 5G module | Cellular connectivity | Not fitted; the emergency message goes over the local network (TLS 1.3) |

### SDM Hardware Verification

| Test | Result |
|---|---|
| Squeeze verification | 9/10 detected |
| Median squeeze detection time | 0.61 s |
| ECG lead-off detection | 8/8 detected |
| Median ECG lead-off detection time | 0.92 s |
| Lead-off flags during 120 seconds of normal holding | 0 |
| Squeeze-detector triggers during 120 seconds of normal holding | 13 |

Source: `results/sdm_hardware.json`

Raw measurements: `logs/trials_20261211_195740.log.gz`

Reproduction:

```bash
python -m tools.sdm_trials logs/trials_20261211_195740.log.gz
```

## Software-in-the-loop results

| Claim | File | Command |
|---|---|---|
| Forged / counter-aware forged / replayed / tampered frames rejected (2000 trials), SECURITY-DEGRADED at the 8th MAC failure, lease 300 ms, link-loss rule per phase | `results/sil_security.json` | `python -m tools.sil_bench` |
| No false escalation on normal drives, stroke and hypoglycemia confirmed with class, latency onset→s3 (synthetic inputs) | `results/sil_detection.json` | `python -m tools.sil_bench` |

## Steering-wheel IMU

| Claim | File | Command |
|---|---|---|
| Steering-rate RMS / peak and 8-12 Hz share per manoeuvre (50 Hz, 60 s) | `results/imu_bench.json` | `python -m tools.imu_trials logs/steering_wheel_imu_20261211.csv` |

## Computer vision (measured on the Raspberry Pi 4, `vision/results/`)

| Claim | File |
|---|---|
| Head drop 3/3 (3.1 s), face droop 3/3 (5.1 s), eyes closed 3/3 (3.6 s), one hand off 3/3 (9.9 s), gaze 2/3, driver not visible 3/3; 0 alerts in 2 min normal driving; 18 false alertness alerts looking down at the hands; 12 fps, about 105 ms frame to output; hands on wheel 97-100 % of frames | `vision/results/README.md` |
