/**
 * @file main.cpp
 * @brief Live sensor monitor for the sensor ESP32 (same drivers and pins as the SDM).
 *
 * Prints one text line every 4 ms (250 Hz, the ECG rate):
 *   ecg:<0-4095>,lo:<0|1>,gsr:<counts>,fsrL:<counts>,fsrR:<counts>,
 *   ax:<g>,ay:<g>,az:<g>,gx:<deg/s>,gy:<deg/s>,gz:<deg/s>,mic:<RMS>
 * Open the Arduino IDE Serial Plotter (115200 baud) or run tools/live_monitor.py.
 * Values that update slower (grips/GSR ~50 Hz, IMU 125 Hz) repeat between updates.
 */
#include <Arduino.h>
#include <math.h>

#include "audio.h"
#include "sdm_config.h"
#include "sensors.h"

static GripSample g_grip;
static int16_t g_acc[3], g_gyr[3];
static bool g_imu_ok, g_ads_ok, g_spk_ok, g_mic_ok;
static float g_mic_rms;

static void mic_update()
{
    static double sum;
    static uint32_t n;
    int16_t s[120];
    size_t k = mic_read(s, 120);
    for (size_t i = 0; i < k; i++) {
        sum += (double)s[i] * s[i];
    }
    n += k;
    if (n >= 400) { // 50 ms at 8 kHz
        g_mic_rms = (float)sqrt(sum / n);
        sum = 0;
        n = 0;
    }
}

void setup()
{
    Serial.begin(115200);
    delay(1500);
    sensors_begin(&g_ads_ok, &g_imu_ok);
    audio_begin(&g_spk_ok, &g_mic_ok);
    Serial.printf("# CabinGuard sensor monitor: ADS1115 %s, MPU-6050 %s, microphone %s\n",
                  g_ads_ok ? "ok" : "MISSING", g_imu_ok ? "ok" : "MISSING", g_mic_ok ? "ok" : "MISSING");
}

void loop()
{
    static uint32_t t_ecg, t_ads, t_imu;
    uint32_t us = micros();
    if (us - t_ads >= ADS_PERIOD_US) {
        t_ads += ADS_PERIOD_US;
        ads_service(&g_grip);
    }
    if (us - t_imu >= IMU_PERIOD_US) {
        t_imu += IMU_PERIOD_US;
        g_imu_ok = imu_read(g_acc, g_gyr);
    }
    mic_update();
    if (us - t_ecg >= ECG_PERIOD_US) {
        t_ecg += ECG_PERIOD_US;
        bool lp, lm;
        bool off = ecg_lead_off(&lp, &lm);
        Serial.printf("ecg:%u,lo:%d,gsr:%d,fsrL:%d,fsrR:%d,ax:%.3f,ay:%.3f,az:%.3f,gx:%.1f,gy:%.1f,gz:%.1f,mic:%.0f\n",
                      ecg_read(), off ? 1 : 0, g_grip.gsr, g_grip.fsr_l, g_grip.fsr_r, g_acc[0] / 16384.0,
                      g_acc[1] / 16384.0, g_acc[2] / 16384.0, g_gyr[0] / 131.0, g_gyr[1] / 131.0, g_gyr[2] / 131.0,
                      g_mic_rms);
    }
}
