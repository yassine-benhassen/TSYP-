/**
 * @file car_config.h
 * @brief Car ECU (car ESP32-S3): every pin and tuning value in one place.
 *
 * Pins follow docs/WIRING.md, page 2 of the wiring diagrams (source of truth).
 * Do not use GPIO 0, 3, 45, 46, 19, 20, 26-37, 43, 44 (boot, USB, flash/PSRAM, serial).
 */
#pragma once

// ---- L298N motor driver (ENA/ENB jumpers OFF, PWM from the ESP32)
#define PIN_ENA 15  // left motor speed
#define PIN_IN1 4   // left motor direction
#define PIN_IN2 5
#define PIN_ENB 16  // right motor speed
#define PIN_IN3 6   // right motor direction
#define PIN_IN4 7
#define MOTOR_L_INVERT 0  // set to 1 if the left wheel turns backwards
#define MOTOR_R_INVERT 0
#define MOTOR_PWM_FREQ_HZ 5000
#define MOTOR_PWM_BITS 8

// ---- HC-SR04, side-right (ECHO through the 1k/2k divider)
#define PIN_TRIG 8
#define PIN_ECHO 9
#define US_PERIOD_MS 60          // one ping every 60 ms
#define US_NO_ECHO_MS 30         // no rising edge within this -> missed ping
#define US_FAULT_MISSES 3        // this many missed pings in a row -> sensor fault
#define US_OUT_OF_RANGE_CM 400   // long pulse (nothing in range) reported as this

// ---- 2 x TCRT5000 IR line sensors (D0 outputs)
#define PIN_IR_L 11
#define PIN_IR_R 12
#define IR_ON_ROAD_LEVEL HIGH    // D0 level over the black road; flip if your modules differ
// Track: black road (both sensors read black -> straight), light floor beside it = shoulder.

// ---- MCP2515 #2 (SO and INT through 1k/2k dividers)
#define PIN_CAN_SCK 17
#define PIN_CAN_MOSI 18  // SI
#define PIN_CAN_MISO 13  // SO
#define PIN_CAN_CS 10
#define PIN_CAN_INT 39
#define CAN_SPI_HZ 4000000         // conservative: 5 V MCP2515 driven by 3.3 V logic
#define CAN_CRYSTAL_MHZ 8          // 8 MHz crystal on the module (check yours)
#define CAN_BITRATE_KBPS 500

// ---- lights and horn
#define PIN_LED_L 14   // amber left (hazards)
#define PIN_LED_R 21   // amber right (hazards; alone = right indicator)
#define PIN_BUZZ 41    // 5 V active buzzer, + direct to the GPIO, - to GND

// ---- USB serial
#define SERIAL_BAUD 115200
#define CONTROL_PERIOD_MS 20

// ---- minimum-risk manoeuvre tuning (scaled to the 2WD car; PWM is 0..255)
#define MRM_CRUISE_PWM 200         // speed the car stands in for when s6 arrives
#define MRM_SPINUP_MS 400          // reach that speed from rest
#define MRM_DECEL_PWM_PER_S 40     // gentle ramp, about 2 s from cruise to creep
#define MRM_CREEP_PWM 120          // positioning speed (just above stall)
#define MRM_STEER_PWM 25           // lane-keeping correction (gentle: FWD car, rear caster)
#define MRM_MIN_WHEEL_PWM 90       // no wheel below this while moving: the inner wheel keeps spinning
#define MRM_SHIFT_PWM 25           // gentle right turn onto the shoulder
#define SHOULDER_CLEAR_CM 30       // side distance above this = shoulder clear
#define SHOULDER_CLEAR_N 3         // consecutive clear pings required
#define SHOULDER_WAIT_MS 5000      // occupied longer than this -> stop in lane
#define SHIFT_TIMEOUT_MS 6000      // road edge not found -> stop
#define OFFROAD_CONFIRM_MS 100     // both sensors off the black road this long = on the shoulder
#define HORN_BURST_MS 500          // two 0.5 s bursts ...
#define HORN_GAP_MS 500
#define HORN_PERIOD_MS 5000        // ... every 5 s
#define HORN_STANDSTILL_MS 30000   // horn time after the stop
#define BLINK_HALF_MS 400          // hazard/indicator flash
#define HELLO_MS 500               // ask the SDM for a key exchange while unpaired

// ---- watchdog: loop() must run at least once per WATCHDOG_S or the chip resets
#define WATCHDOG_S 1
