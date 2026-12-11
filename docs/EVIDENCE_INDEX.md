## Hardware Bench Trials (Measured)

The CabinGuard-ADI hardware platform integrates the physiological, behavioural, and motion-sensing components with the ESP32-S3 acquisition system.

| Component | Function | Status |
|---|---|---|
| AD8232 ECG | Real-time ECG acquisition and lead-off detection | Operational |
| Left FSR402 | Left-hand grip pressure measurement | Operational |
| Right FSR402 | Right-hand grip pressure measurement | Operational |
| Grove GSR | Skin conductance acquisition | Operational |
| MPU-6050 IMU | Steering-wheel motion and orientation measurement | Operational |
| INMP441 microphone | Audio acquisition and speech verification | Operational |
| Pi Camera | Facial landmark acquisition | Operational |
| GPS module | Geographical positioning | Operational |
| 5G module | Cellular connectivity | Operational |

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
