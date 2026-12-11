# Wiring

Source of truth: `CabinGuard_Wiring_Diagrams.pdf` (3 pages). This file transcribes it;
the pins are also the constants of `firmware/sdm/include/sdm_config.h` and
`firmware/car-ecu/include/car_config.h`. Two additions that are **not in the PDF** (the
speaker amplifier and the INMP441 microphone, both parts the team already has) are
listed separately at the end and must be added to the PDF.

## Page 1 - steering wheel -> sensor ESP32-S3 (SDM)

Board: ESP32-S3 DevKit. ECG straight to the ESP32 ADC (250 Hz); GSR and both grips
through one ADS1115 on I2C; USB to the Raspberry Pi (power and data).

| From | To | Note |
|---|---|---|
| AD8232 OUTPUT | ESP32 GPIO1 | ECG on the ESP32 ADC, sampled at 250 Hz |
| AD8232 LO+ / LO- | ESP32 GPIO9 / GPIO10 | lead-off flags (digital) |
| AD8232 VCC, SDN | 3V3 | electrodes on the wheel: RA, LA, RL |
| Grove GSR SIG | ADS1115 A0 | skin conductance (finger electrodes, left hand), VCC 3V3 |
| FSR402 left divider node | ADS1115 A1 | 3V3 -> FSR -> node -> 10 kOhm -> GND |
| FSR402 right divider node | ADS1115 A2 | same divider |
| ADS1115 (0x48) SDA / SCL | ESP32 GPIO7 / GPIO8 | ADDR -> GND, VDD 3V3; one shared I2C bus, `Wire.begin(7, 8)` |
| MPU-6050 (0x68) SDA / SCL | ESP32 GPIO7 / GPIO8 | on the wheel rim, VCC 3V3 |
| ESP32 GPIO12 / 11 / 13 / 14 / 21 | MCP2515 #1 SCK / SI / SO / CS / INT | SO and INT through a 1 kOhm / 2 kOhm divider (5 V outputs) |
| MCP2515 #1 VCC / GND | 5 V / GND | J1 ON (bench terminator), 8 MHz crystal |
| ESP32 USB | Raspberry Pi USB | power + sensor packets at 125 Hz |
| 3V3, GND | all sensors | |

## Page 2 - 2WD car -> car ESP32-S3 (vehicle ECU)

| Function | GPIO | Connects to |
|---|---|---|
| Left motor speed / direction | 15 / 4, 5 | L298N ENA / IN1, IN2 (OUT1/OUT2 -> left motor) |
| Right motor speed / direction | 16 / 6, 7 | L298N ENB / IN3, IN4 (OUT3/OUT4 -> right motor) |
| Ultrasonic TRIG / ECHO | 8 / 9 | HC-SR04 side-right; ECHO through 1 kOhm series, 2 kOhm to GND (3.3 V max) |
| IR line left / right | 11 / 12 | TCRT5000 D0 outputs (front corners, 3-8 mm above the floor, VCC 3V3, tune each pot so the black road and the light floor read differently) |
| MCP2515 SCK / SI / SO / CS / INT | 17 / 18 / 13 / 10 / 39 | SO and INT through 1k/2k dividers; VCC 5 V; J1 ON (car terminator) |
| Amber LED left / right | 14 / 21 | GPIO -> 330 Ohm -> LED -> GND; hazards; right alone = indicator |
| Horn / chimes | 41 | 5 V active buzzer + direct to the GPIO, - to GND (run at 3.3 V, no transistor) |
| Spare | 40, 42, 47 | free |
| Do not use | 0, 3, 45, 46, 19, 20, 26-37, 43, 44 | boot, USB, flash/PSRAM, serial |

L298N: ENA/ENB jumpers OFF (PWM from the ESP32), 12 V terminal <- 7.4 V battery.
Power: 2S 18650 pack (7.4 V) + BMS -> main switch -> L298N 12 V and buck converter;
buck 5 V -> ESP32 5V pin (unplug it while USB is connected); all grounds tied together.
HC-SR04: right side, behind the middle, angled 15-20 deg backwards, 5-7 cm high.

## Page 3 - CAN bus

Classic CAN, 500 kbit/s, three MCP2515 modules (TJA1050 inside, needs 5 V), one 3 m
tether (one Ethernet twisted pair for CAN-H / CAN-L plus one GND wire).

| Node | Module | J1 (120 Ohm) |
|---|---|---|
| SDM (sensor ESP32) | MCP2515 #1 | ON |
| Raspberry Pi 5 (monitor + attacker node) | MCP2515 #3 | OFF |
| Car ESP32 | MCP2515 #2 | ON |

Raspberry Pi 5 header <-> MCP2515 #3:

| MCP2515 | Pi 5 header |
|---|---|
| VCC | pin 2 (5 V) |
| GND | pin 6 |
| SCK | pin 23 (GPIO11 SCLK) |
| SI | pin 19 (GPIO10 MOSI) |
| SO | pin 21 (GPIO9 MISO) through 1 kOhm, 2 kOhm to GND |
| CS | pin 24 (GPIO8 CE0) |
| INT | pin 22 (GPIO25) through 1 kOhm, 2 kOhm to GND |

Pi set-up (from the PDF; `listen-only on` added for normal operation, see ASSUMPTIONS A4):

```bash
echo "dtoverlay=mcp2515-can0,oscillator=8000000,interrupt=25" | sudo tee -a /boot/firmware/config.txt
sudo reboot
sudo apt install can-utils
sudo ip link set can0 up type can bitrate 500000 listen-only on
candump can0
```

Rules: exactly two 120 Ohm terminators (SDM and car, not the Pi); same 500 kbit/s on
every node; GND shared by SDM, Pi and car (third tether wire); CAN-H to CAN-H and CAN-L
to CAN-L everywhere; strain relief for the tether on the car, hang it from above.

## Additions not in the PDF (audio, existing parts)

| From | To | Note |
|---|---|---|
| SDM ESP32 GPIO4 | amplifier module audio input (L) | I2S0 PDM output; the module's input filter smooths the 1-bit stream. A 1 kOhm + 10 nF RC low-pass in series improves the sound but is optional |
| amplifier module GND / VCC | ESP32 GND / 5V pin | speaker on the module output |
| INMP441 SCK / WS / SD | SDM ESP32 GPIO5 / GPIO6 / GPIO15 | I2S1 receive, 16 kHz |
| INMP441 L/R | GND | left channel |
| INMP441 VDD / GND | 3V3 / GND | |

GPIO4, 5, 6 and 15 are free on the SDM and are not strapping pins.

## Hardware notes (wiring unchanged)

- The MCP2515 runs at 5 V on these modules, and its SCK/SI/CS inputs need about
  0.7 x VDD = 3.5 V for a logic high, while the ESP32 and the Pi drive 3.3 V. This is
  outside the datasheet but usually works; the firmware uses a 4 MHz SPI clock, and the
  component test sketches check the controller with an internal loopback frame.
- The 5 V active buzzer is driven at 3.3 V straight from GPIO41 (drive strength set to
  maximum); it is quieter than at 5 V.
- The ECHO and SO/INT dividers are mandatory: those outputs are 5 V.
