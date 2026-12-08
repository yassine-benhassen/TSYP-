/**
 * @file sensors.cpp
 * @brief Register-level drivers (no third-party libraries) for the wheel sensors.
 */
#include "sensors.h"

#include <Wire.h>

#include "sdm_config.h"

static const uint8_t k_channels[3] = {ADS_CH_GSR, ADS_CH_FSR_L, ADS_CH_FSR_R};
static uint8_t g_ads_idx;
static bool g_ads_started;

static bool write_reg8(uint8_t addr, uint8_t reg, uint8_t v)
{
    Wire.beginTransmission(addr);
    Wire.write(reg);
    Wire.write(v);
    return Wire.endTransmission() == 0;
}

static bool read_regs(uint8_t addr, uint8_t reg, uint8_t *buf, size_t n)
{
    Wire.beginTransmission(addr);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0) {
        return false;
    }
    if (Wire.requestFrom((int)addr, (int)n) != (int)n) {
        return false;
    }
    for (size_t i = 0; i < n; i++) {
        buf[i] = (uint8_t)Wire.read();
    }
    return true;
}

/** Start a single-shot conversion: AINx vs GND, +-4.096 V, 860 SPS, comparator off. */
static bool ads_start(uint8_t ch)
{
    uint16_t cfg = (uint16_t)(0x8000u | ((4u + ch) << 12) | (1u << 9) | (1u << 8) | (7u << 5) | 0x03u);
    Wire.beginTransmission(ADS_ADDR);
    Wire.write(0x01);
    Wire.write((uint8_t)(cfg >> 8));
    Wire.write((uint8_t)cfg);
    return Wire.endTransmission() == 0;
}

bool sensors_begin(bool *ads_ok, bool *imu_ok)
{
    pinMode(PIN_LO_PLUS, INPUT);
    pinMode(PIN_LO_MINUS, INPUT);
    analogReadResolution(12);
    analogSetPinAttenuation(PIN_ECG, ADC_11db);
    Wire.begin(PIN_SDA, PIN_SCL, I2C_HZ);

    *ads_ok = ads_start(k_channels[0]);
    g_ads_started = *ads_ok;
    g_ads_idx = 0;

    uint8_t who = 0;
    *imu_ok = read_regs(MPU_ADDR, 0x75, &who, 1) && who == 0x68 &&
              write_reg8(MPU_ADDR, 0x6B, 0x00) &&  // wake up, internal clock
              write_reg8(MPU_ADDR, 0x1A, 0x01) &&  // DLPF ~184 Hz: keeps the 15-50 Hz band
              write_reg8(MPU_ADDR, 0x19, 0x07) &&  // 1 kHz / 8 = 125 Hz
              write_reg8(MPU_ADDR, 0x1B, 0x00) &&  // gyro +-250 deg/s
              write_reg8(MPU_ADDR, 0x1C, 0x00);    // accel +-2 g
    return *ads_ok && *imu_ok;
}

uint16_t ecg_read()
{
    return (uint16_t)analogRead(PIN_ECG);
}

bool ecg_lead_off(bool *lo_plus, bool *lo_minus)
{
    *lo_plus = digitalRead(PIN_LO_PLUS) == HIGH;
    *lo_minus = digitalRead(PIN_LO_MINUS) == HIGH;
    return *lo_plus || *lo_minus;
}

bool ads_service(GripSample *g)
{
    uint8_t buf[2] = {0, 0};
    bool ok = g_ads_started && read_regs(ADS_ADDR, 0x00, buf, 2);
    int16_t v = (int16_t)((buf[0] << 8) | buf[1]);
    uint8_t ch = k_channels[g_ads_idx];
    bool round_done = false;
    if (ok) {
        if (ch == ADS_CH_GSR) {
            g->gsr = v;
        } else if (ch == ADS_CH_FSR_L) {
            g->fsr_l = v;
        } else {
            g->fsr_r = v;
            round_done = true;
        }
    }
    g->ok = ok;
    g_ads_idx = (uint8_t)((g_ads_idx + 1u) % 3u);
    g_ads_started = ads_start(k_channels[g_ads_idx]);
    if (!ok && g_ads_idx == 0) {
        round_done = true; // report the failure at the grip rate
    }
    return round_done;
}

bool imu_read(int16_t acc[3], int16_t gyr[3])
{
    uint8_t b[14];
    if (!read_regs(MPU_ADDR, 0x3B, b, sizeof b)) {
        return false;
    }
    for (int i = 0; i < 3; i++) {
        acc[i] = (int16_t)((b[2 * i] << 8) | b[2 * i + 1]);
        gyr[i] = (int16_t)((b[8 + 2 * i] << 8) | b[9 + 2 * i]);
    }
    return true;
}
