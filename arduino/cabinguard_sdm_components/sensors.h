/**
 * @file sensors.h
 * @brief Steering-wheel sensors: AD8232 ECG (ADC), ADS1115 (GSR, grips), MPU-6050.
 */
#pragma once

#include <Arduino.h>

struct GripSample {
    int16_t gsr;
    int16_t fsr_l;
    int16_t fsr_r;
    bool ok;       ///< last I2C transaction with the ADS1115 succeeded
};

/** Start the I2C bus and both I2C devices; returns false if one does not answer. */
bool sensors_begin(bool *ads_ok, bool *imu_ok);

/** One ECG sample (12-bit counts). */
uint16_t ecg_read();

/** True if either electrode is off (AD8232 LO+ / LO-). */
bool ecg_lead_off(bool *lo_plus, bool *lo_minus);

/**
 * Advance the ADS1115 round robin by one conversion (call every ADS_PERIOD_US).
 * Returns true when the right grip (last channel of a round) was just updated.
 */
bool ads_service(GripSample *g);

/** Burst-read accelerometer and gyroscope; false on an I2C error. */
bool imu_read(int16_t acc[3], int16_t gyr[3]);
