/**
 * @file main.cpp
 * @brief SDM component test: ADS1115 (GSR, grips), MPU-6050, AD8232, MCP2515, speaker, mic.
 *
 * Same drivers and pins as the SDM firmware (lib/sdm_hw, include/sdm_config.h). Each
 * check prints "PASS", "FAIL" or "CHECK" (confirm by eye or ear).
 */
#include <Arduino.h>
#include <math.h>

#include "audio.h"
#include "cg_board.h"
#include "sdm_config.h"
#include "sensors.h"

static int g_fail;

static void result(const char *part, bool ok, const char *detail)
{
    Serial.printf("%s %-14s %s\n", ok ? "PASS" : "FAIL", part, detail);
    g_fail += ok ? 0 : 1;
}

static void test_i2c(bool ads_ok, bool imu_ok)
{
    result("ADS1115 0x48", ads_ok, "I2C GPIO7/8, ADDR to GND");
    result("MPU-6050 0x68", imu_ok, "WHO_AM_I = 0x68");
    if (imu_ok) {
        int16_t a[3], g[3];
        imu_read(a, g);
        float mag = sqrtf((float)a[0] * a[0] + (float)a[1] * a[1] + (float)a[2] * a[2]) / 16384.0f;
        char d[48];
        snprintf(d, sizeof d, "|a| = %.2f g at rest", (double)mag);
        result("MPU-6050 accel", mag > 0.8f && mag < 1.2f, d);
    }
}

static void test_grips()
{
    GripSample g = {};
    int32_t base_l = 0, base_r = 0, peak_l = 0, peak_r = 0;
    for (int i = 0; i < 60; i++) { // 3 rounds x 20 at rest
        ads_service(&g);
        delayMicroseconds(ADS_PERIOD_US);
    }
    base_l = g.fsr_l;
    base_r = g.fsr_r;
    Serial.printf("INFO rest: GSR %d  FSR-L %d  FSR-R %d\n", g.gsr, g.fsr_l, g.fsr_r);
    Serial.println("INFO squeeze LEFT grip, then RIGHT grip, then touch the GSR fingers (6 s)");
    int32_t gsr_min = 32767, gsr_max = -32768;
    uint32_t t0 = millis();
    while (millis() - t0 < 6000) {
        ads_service(&g);
        peak_l = g.fsr_l > peak_l ? g.fsr_l : peak_l;
        peak_r = g.fsr_r > peak_r ? g.fsr_r : peak_r;
        gsr_min = g.gsr < gsr_min ? g.gsr : gsr_min;
        gsr_max = g.gsr > gsr_max ? g.gsr : gsr_max;
        delayMicroseconds(ADS_PERIOD_US);
    }
    char d[64];
    snprintf(d, sizeof d, "rise %ld counts (need > %d)", (long)(peak_l - base_l), SQZ_MIN_DELTA);
    result("FSR left A1", peak_l - base_l > SQZ_MIN_DELTA, d);
    snprintf(d, sizeof d, "rise %ld counts (need > %d)", (long)(peak_r - base_r), SQZ_MIN_DELTA);
    result("FSR right A2", peak_r - base_r > SQZ_MIN_DELTA, d);
    snprintf(d, sizeof d, "range %ld..%ld counts", (long)gsr_min, (long)gsr_max);
    result("GSR A0", gsr_max - gsr_min > 50, d);
}

static void test_ecg()
{
    Serial.println("INFO ECG: hold the wheel electrodes with both hands (5 s)");
    delay(1000);
    bool lp, lm;
    int on = 0;
    uint16_t lo = 4095, hi = 0;
    for (int i = 0; i < 1000; i++) { // 4 s at 250 Hz
        if (!ecg_lead_off(&lp, &lm)) {
            on++;
            uint16_t v = ecg_read();
            lo = v < lo ? v : lo;
            hi = v > hi ? v : hi;
        }
        delayMicroseconds(ECG_PERIOD_US);
    }
    char d[64];
    snprintf(d, sizeof d, "leads on %d %% of samples", on / 10);
    result("AD8232 LO+/LO-", on > 800, d);
    snprintf(d, sizeof d, "signal %u..%u counts (needs a visible swing)", lo, hi);
    result("AD8232 OUTPUT", on > 0 && hi - lo > 100 && hi < 4095, d);
}

static void test_can()
{
    static SPIClass spi(FSPI);
    static MCP2515 mcp(PIN_CAN_CS, CAN_SPI_HZ, &spi);
    bool ok = cgb_can_begin(mcp, spi, PIN_CAN_SCK, PIN_CAN_MISO, PIN_CAN_MOSI, PIN_CAN_CS, CAN_CRYSTAL_MHZ,
                            CAN_BITRATE_KBPS);
    result("MCP2515 SPI", ok, "controller answers");
    if (!ok) {
        return;
    }
    mcp.setLoopbackMode();
    uint8_t tx[8] = {0x5D, 1, 2, 3, 4, 5, 6, 7}, rx[8];
    uint16_t id = 0;
    cgb_can_send(mcp, 0x0A7, tx);
    delay(10);
    result("MCP2515 loop", cgb_can_recv(mcp, &id, rx) && id == 0x0A7 && memcmp(rx, tx, 8) == 0,
           "internal loopback frame");
    mcp.setNormalMode();
}

static void test_audio()
{
    bool spk, mic;
    audio_begin(&spk, &mic);
    result("prompt files", spk, "LittleFS prompts uploaded (pio run -t uploadfs in firmware/sdm)");
    result("INMP441", mic, "microphone stream varies");
    if (spk) {
        prompt_start(3, false);
        bool delivered = false;
        uint32_t t0 = millis();
        while (!prompt_finished(&delivered) && millis() - t0 < 10000) {
            audio_service();
        }
        result("speaker", delivered, "prompt 3 played to the end");
        Serial.println("CHECK speaker       you heard the chime and \"Squeeze the wheel twice...\"");
    }
    if (mic) {
        Serial.println("INFO speak for 3 s");
        mic_flush();
        int16_t s[120];
        double quiet = 0, loud = 0;
        size_t nq = 0, nl = 0;
        uint32_t t0 = millis();
        while (millis() - t0 < 3000) {
            size_t n = mic_read(s, 120);
            for (size_t i = 0; i < n; i++) {
                double v = (double)s[i] * s[i];
                if (millis() - t0 < 300) {
                    quiet += v;
                    nq++;
                } else {
                    loud += v;
                    nl++;
                }
            }
        }
        double rq = nq ? sqrt(quiet / nq) : 0, rl = nl ? sqrt(loud / nl) : 0;
        char d[64];
        snprintf(d, sizeof d, "RMS %.0f -> %.0f", rq, rl);
        result("mic level", nl > 1000 && rl > 1.5 * rq, d);
    }
}

void setup()
{
    Serial.begin(115200);
    delay(2000);
    Serial.println("== CabinGuard SDM component test ==");
    bool ads_ok, imu_ok;
    sensors_begin(&ads_ok, &imu_ok);
    test_i2c(ads_ok, imu_ok);
    if (ads_ok) {
        test_grips();
    }
    test_ecg();
    test_can();
    test_audio();
    Serial.printf("== done: %d automatic check(s) failed ==\n", g_fail);
}

void loop() {}
