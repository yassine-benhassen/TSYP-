# Reproduce

Exact commands, in order. Machines: a **laptop** (development, flashing, simulated PSAP),
the **Raspberry Pi 5** (Raspberry Pi OS Bookworm, Python 3.11), the two **ESP32-S3**
boards. Run commands from the repository root unless stated otherwise.

## 1. Laptop: build and test (no hardware needed)

```bash
sudo apt install -y build-essential cmake libmbedtls-dev espeak-ng python3.11-venv
```

```bash
python3.11 -m venv .venv && . .venv/bin/activate
```

```bash
pip install -r requirements-lock.txt && pip install -e .
```

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
```

```bash
ctest --test-dir build --output-on-failure
```

```bash
pytest -q
```

```bash
python -m tools.analytical
```

Software-in-the-loop reports (build the native `cgproto` library first as above):

```bash
python -m tools.sil_bench
```

This writes security results from the native protocol library and detection results from
seeded synthetic drives. Neither is a real CAN-bus, clinical, camera-hardware, or vehicle
measurement. Re-running overwrites the corresponding JSON files.

Re-analyse the committed sensor-board bench log (analysis only; no hardware is accessed):

```bash
python -m tools.sdm_trials logs/trials_20261211_195740.log.gz
```

The squeeze statistic in this report is computed offline using the analysis script's
threshold, not by executing the SDM's firmware verification algorithm. The source log
records a one-subject bench session and identifies nonfunctional sensor channels.

## 2. Keys (once, on the laptop)

```bash
python -m psap.keygen --host <laptop-IP> --pseudonyms 20
```

Copy `keys/vehicle/` to the same path in the Pi's checkout. `keys/psap/` and
`keys/authority/` stay on the laptop. None of these files is committed. The CAN key needs
no step: the repository ships a demo key (`firmware/secrets/README.md`).

## 3. Flash the boards (laptop, PlatformIO)

```bash
pip install platformio==6.2.0
```

Prompts (English; use `--lang fr`, or `--lang ar-tn --wav-dir <recordings>`; set
`PROMPT_LANG` in `firmware/sdm/include/sdm_config.h` to match):

```bash
python tools/make_prompts.py --lang en
```

Sensor ESP32-S3 (SDM), USB connected:

```bash
cd firmware/sdm && pio run -t upload && pio run -t uploadfs && cd ../..
```

Car ESP32-S3 (unplug the buck 5 V while USB is connected):

```bash
cd firmware/car-ecu && pio run -t upload && cd ../..
```

Component tests (flash, open the monitor, follow the instructions, then re-flash the
real firmware):

```bash
cd firmware/tests/sdm_components && pio run -t upload && pio device monitor -b 115200; cd ../../..
```

```bash
cd firmware/tests/car_components && pio run -t upload && pio device monitor -b 115200; cd ../../..
```

### Alternative: Arduino IDE

The PlatformIO projects are the source. To flash with the Arduino IDE instead, export
flat sketch folders (written to `arduino/`, not committed):

```bash
python tools/export_arduino.py
```

In Arduino IDE 2: Boards Manager -> **esp32 by Espressif Systems version 2.0.17**;
Library Manager -> **mcp2515 by autowp 1.2.1**; open `arduino/cabinguard_sdm/cabinguard_sdm.ino`;
Tools -> Board **ESP32S3 Dev Module**, USB CDC On Boot **Enabled**, port of the board;
Upload. Same for `cabinguard_car_ecu`, `cabinguard_sdm_components`, `cabinguard_car_components`.
SDM prompts: install the **arduino-littlefs-upload** plugin, then with the SDM sketch
open press Ctrl+Shift+P -> "Upload LittleFS to Pico/ESP8266/ESP32" (it uploads the
sketch's `data/` folder). Re-export after every change in `firmware/`.

### Live view of every sensor

Flash `arduino/cabinguard_sdm_monitor` (or `firmware/tests/sdm_monitor`) on the sensor
ESP32. It prints every sensor as `ecg:..,lo:..,gsr:..,fsrL:..,...` lines at 250 Hz:
open the Arduino IDE **Serial Plotter** (115200 baud) for quick graphs, or close it and
run the dashboard (ECG, grips, GSR, accelerometer, gyroscope, microphone level,
electrode status):

```bash
pip install pyserial matplotlib
```

```bash
python tools/live_monitor.py --port COM5
```

(`python tools/live_monitor.py` alone lists the serial ports.)

## 4. Raspberry Pi 5

```bash
echo "dtoverlay=mcp2515-can0,oscillator=8000000,interrupt=25" | sudo tee -a /boot/firmware/config.txt && sudo reboot
```

```bash
sudo apt install -y can-utils python3-picamera2 cmake libmbedtls-dev
```

```bash
python3 -m venv --system-site-packages .venv && . .venv/bin/activate
```

```bash
pip install -r requirements-lock.txt && pip install -e .
```

```bash
cmake -S . -B build && cmake --build build -j --target cgproto
```

```bash
attacker/can_mode.sh listen
```

```bash
candump can0
```

(`--system-site-packages` makes the apt `picamera2` visible; MediaPipe and OpenCV come
from the lock file on aarch64.) Edit `pi/config.yaml`: `serial.port`,
`telematics.psap_url` (`https://<laptop-IP>:8443/emergency`), `steering` axes,
`telematics.location`.

## 5. Run the system

Laptop, simulated PSAP (open `https://<laptop-IP>:8443/` and accept the demo CA):

```bash
python -m psap.receiver --port 8443
```

Laptop, car log (car USB connected or through a USB extension; type `OVERRIDE` to
simulate a driver override):

```bash
python -m tools.serial_capture --port /dev/ttyACM0 --name ecu
```

Pi, speech enrolment (once per driver, in s0):

```bash
python -m pi enrol --n 3
```

Pi, live operation (dashboard window; `q` to quit):

```bash
python -m pi run
```

## 6. Record a normal drive and replay hypoglycemia

A team member drives the bench wheel normally for at least 10 minutes (consented):

```bash
python -m pi run --record
```

False-alarm check on the unchanged recording, then the hypoglycemia replay at 10x with
the live SDM (prompts and squeeze in real time):

```bash
python -m pi replay --session logs/session_<stamp>.jsonl.gz --no-inject --speed 10
```

```bash
python -m pi replay --session logs/session_<stamp>.jsonl.gz --speed 10 --to-sdm
```

## 7. Security campaign (real bus)

SDM and car running, car log captured (step 5), then on the Pi:

```bash
N=200 attacker/run_campaign.sh
```

Single attacks for the video:

```bash
attacker/can_mode.sh attack
```

```bash
python -m attacker.forge --attack wrong-key --n 10
```

```bash
python -m attacker.forge --attack flood --seconds 3
```

```bash
attacker/can_mode.sh listen
```

## 8. Results

Fill `logs/trials.csv` (one row per trial, see `logs/README.md`), copy the Pi's
`logs/run_*.log` to the laptop's `logs/`, then:

```bash
python -m tools.logs_to_results all
```

```bash
python -m tools.figures
```

```bash
python -m tools.ci_binomial 9 10
```

## Computer-vision module (vision/)

The driver camera runs in its own process and publishes its state over UDP to the Pi
pipeline (`camera.source: dms_udp` in `pi/config.yaml`, port 5005):

```bash
cd vision && pip install -r requirements.txt     # on the Pi: scripts/install_pi.sh
python main.py --config config_pi.yaml          # Pi 4 / Pi 5 with the Pi camera
```

Then start the Pi pipeline as usual; `pi/dms_bridge.py` turns each CV state into the
FaceFrame the detectors use. Set `camera.source: picamera` to use the built-in
`pi/vision.py` instead. The module's own tests: `cd vision && pytest -q` (needs mediapipe).
Its live results on the Raspberry Pi 4 are in `vision/results/README.md`.
