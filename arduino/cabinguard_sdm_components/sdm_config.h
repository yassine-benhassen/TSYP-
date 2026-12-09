/**
 * @file sdm_config.h
 * @brief SDM (sensor ESP32-S3 on the steering wheel): every pin and tuning value.
 *
 * Pins follow docs/WIRING.md, page 1 of the wiring diagrams (source of truth).
 * The speaker amplifier and the INMP441 microphone are NOT in the wiring PDF: they use
 * free pins chosen here and are listed as additions in docs/WIRING.md and ASSUMPTIONS.md.
 */
#pragma once

// ---- AD8232 ECG
#define PIN_ECG 1          // ADC1 channel, sampled at 250 Hz
#define PIN_LO_PLUS 9      // lead-off flags (HIGH = electrode off)
#define PIN_LO_MINUS 10
#define ECG_PERIOD_US 4000 // 250 Hz

// ---- I2C bus shared by ADS1115 (0x48) and MPU-6050 (0x68)
#define PIN_SDA 7
#define PIN_SCL 8
#define I2C_HZ 400000
#define ADS_ADDR 0x48
#define ADS_CH_GSR 0       // A0 Grove GSR
#define ADS_CH_FSR_L 1     // A1 FSR left grip
#define ADS_CH_FSR_R 2     // A2 FSR right grip
#define ADS_PERIOD_US 6667 // one conversion every 6.7 ms -> each of 3 channels at ~50 Hz
#define MPU_ADDR 0x68
#define IMU_PERIOD_US 8000 // 125 Hz (tremor band up to 50 Hz)

// ---- MCP2515 #1 (SO and INT through 1k/2k dividers)
#define PIN_CAN_SCK 12
#define PIN_CAN_MOSI 11  // SI
#define PIN_CAN_MISO 13  // SO
#define PIN_CAN_CS 14
#define PIN_CAN_INT 21
#define CAN_SPI_HZ 4000000
#define CAN_CRYSTAL_MHZ 8
#define CAN_BITRATE_KBPS 500

// ---- additions (not in the wiring PDF): audio
#define PIN_SPK_PDM 4      // I2S0 PDM output -> amplifier module input (GND to GND)
#define PIN_MIC_SCK 5      // INMP441 SCK
#define PIN_MIC_WS 6       // INMP441 WS
#define PIN_MIC_SD 15      // INMP441 SD (L/R tied to GND = left channel)
#define SPK_RATE_HZ 16000
#define MIC_RATE_HZ 16000  // decimated to 8 kHz before it is sent to the Pi
#define PROMPT_LANG "en"   // folder on the SDM flash: en, fr or ar-tn
#define PROMPT_GAIN_NORMAL 1
#define PROMPT_GAIN_LOUD 2

// ---- USB link to the Raspberry Pi
#define SENSOR_PERIOD_US 8000 // 125 Hz sensor packets
#define STATUS_PERIOD_MS 100
#define CONTROL_PERIOD_MS 20
#define ENROL_WINDOW_MS 4000

// ---- safety decision tuning
#define GATE_VERIFY_PCT 70      // fused probability needed to start a verification
#define GATE_EMERGENCY_PCT 90   // ... and to enter s6 (not for the collapse rule)
#define PI_TIMEOUT_MS 500       // proposal older than this -> Pi missing
#define PROMPT_TIMEOUT_MS 8000  // prompt not finished -> not delivered
#define ANSWER_WINDOW_MS 4000   // squeeze twice and repeat the sentence within 4 s
#define SPEECH_WAIT_MS 1500     // wait for the Pi's speech verdict
#define COLLAPSE_HOLD_MS 10000  // collapse sign held after the prompts -> s6
#define ADVISORY_REPEAT_MS 60000
#define VERIFY_COOLDOWN_MS 60000
#define CLEAR_MS 30000          // Pi proposes s0 this long -> leave s5
#define MRM_REPROMPT_MS 10000   // re-check the driver during the manoeuvre
#define SQZ_MIN_DELTA 1500      // ADS counts above the resting grip
#define SQZ_REL_DELTA_PCT 25
#define AI_THRESHOLD_PCT 50     // asymmetry index < 0.5 = one-sided weakness
#define PULLOVER_PERMITTED true

// ---- watchdog: loop() must run at least once per WATCHDOG_S or the chip resets
#define WATCHDOG_S 1
