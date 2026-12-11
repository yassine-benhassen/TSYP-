/**
 * @file car_hw.h
 * @brief Car hardware drivers (L298N motors, HC-SR04, TCRT5000, LEDs, buzzer).
 *        Used by the car firmware and by firmware/tests/car_components.
 */
#pragma once

#include <Arduino.h>

/** Configure every car pin (motors stopped). */
void car_hw_begin();

/** Drive both motors forward at 0..255, or brake actively. */
void car_motors(int16_t left, int16_t right, bool brake);

/** Non-blocking side ultrasonic; call every loop. Returns cm, US_OUT_OF_RANGE_CM, or -1 on fault. */
int16_t car_side_cm(uint32_t now_ms);

/** IR sensors: true = over the black road. */
void car_ir(bool *left, bool *right);

/** Amber LEDs and buzzer. */
void car_lights(bool left, bool right, bool horn);
