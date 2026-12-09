/**
 * @file main.cpp
 * @brief SDM firmware (sensor ESP32-S3): sampling, USB link to the Pi, audio, CAN.
 *
 * All safety decisions are in lib/sdm_logic (tested natively). This file samples the
 * wheel sensors, streams 125 Hz packets to the Pi, plays prompts, opens the microphone
 * only during answer windows, and moves CAN frames. Log lines go to the Pi as LOG frames.
 */
#include <Arduino.h>

#include "audio.h"
#include "cabinguard.h"
#include "cg_board.h"
#include "cg_master_key.h"
#include "sdm_config.h"
#include "sdm_logic.h"
#include "sensors.h"

static SPIClass g_spi(FSPI);
static MCP2515 g_can(PIN_CAN_CS, CAN_SPI_HZ, &g_spi);
static bool g_can_ok;
static sdm_t g_sdm;
static cg_hl_dec_t g_dec;

static bool g_ads_ok, g_imu_ok, g_spk_ok, g_mic_ok;
static GripSample g_grip;
static int16_t g_acc[3], g_gyr[3];
static uint16_t g_ecg_buf[2];
static uint8_t g_ecg_n;
static uint16_t g_seq;
static bool g_prompt_done, g_prompt_delivered;

static bool g_mic_window;      // logic-owned answer window
static uint8_t g_mic_attempt;
static uint32_t g_enrol_until; // enrolment window (attempt 0)
static uint16_t g_audio_seq;

static void hl_send(uint8_t type, const uint8_t *p, size_t n)
{
    uint8_t frame[CG_HL_MAX_PAYLOAD + CG_HL_OVERHEAD];
    size_t len = cg_hl_encode(type, p, n, frame, sizeof frame);
    if (len > 0) {
        Serial.write(frame, len);
    }
}

/** Log callback: send the line to the Pi as a LOG frame "sss.mmm text". */
static void hl_log(void *ctx, const char *line)
{
    (void)ctx;
    char buf[CG_HL_MAX_PAYLOAD];
    uint32_t ms = millis();
    int n = snprintf(buf, sizeof buf, "%lu.%03lu %s", (unsigned long)(ms / 1000), (unsigned long)(ms % 1000), line);
    if (n > 0) {
        hl_send(CG_HL_LOG, (const uint8_t *)buf, (size_t)(n < (int)sizeof buf ? n : (int)sizeof buf - 1));
    }
}

static void host_rx(uint32_t now)
{
    uint8_t buf[64];
    int avail = Serial.available();
    while (avail > 0) {
        int n = Serial.readBytes(buf, avail < (int)sizeof buf ? avail : (int)sizeof buf);
        size_t off = 0;
        while (off < (size_t)n) {
            size_t used = 0;
            if (cg_hl_feed(&g_dec, buf + off, (size_t)n - off, &used)) {
                if (g_dec.type == CG_HL_PROPOSAL) {
                    cg_hl_proposal_t p;
                    if (cg_hl_proposal_unpack(g_dec.buf, g_dec.len, &p)) {
                        sdm_on_proposal(&g_sdm, &p, now);
                    }
                } else if (g_dec.type == CG_HL_SPEECH && g_dec.len == 2) {
                    sdm_on_speech(&g_sdm, g_dec.buf[0], g_dec.buf[1], now);
                } else if (g_dec.type == CG_HL_ENROL) {
                    if (sdm_enrol_allowed(&g_sdm) && g_mic_ok && !g_mic_window) {
                        g_enrol_until = now + ENROL_WINDOW_MS;
                        mic_flush();
                        hl_log(nullptr, "enrolment recording");
                    } else {
                        hl_log(nullptr, "REJECTED enrolment: only in s0");
                    }
                }
            }
            off += used;
        }
        avail = Serial.available();
    }
}

static void stream_audio(uint8_t attempt)
{
    int16_t s[120];
    size_t n = mic_read(s, 120);
    if (n == 0) {
        return;
    }
    uint8_t p[2 + 1 + 240];
    p[0] = (uint8_t)g_audio_seq;
    p[1] = (uint8_t)(g_audio_seq >> 8);
    p[2] = attempt;
    memcpy(&p[3], s, n * sizeof(int16_t)); // little-endian int16 on the ESP32-S3
    hl_send(CG_HL_AUDIO, p, 3 + n * sizeof(int16_t));
    g_audio_seq++;
}

static void send_sensor_packet()
{
    cg_hl_sensor_t s = {};
    bool lo_p, lo_m;
    ecg_lead_off(&lo_p, &lo_m);
    s.seq = g_seq++;
    s.flags = (uint8_t)((lo_p ? CG_SF_LO_PLUS : 0) | (lo_m ? CG_SF_LO_MINUS : 0) |
                        (g_grip.ok ? CG_SF_ADS_OK : 0) | (g_imu_ok ? CG_SF_IMU_OK : 0));
    s.ecg[0] = g_ecg_buf[0];
    s.ecg[1] = g_ecg_buf[1];
    s.gsr = g_grip.gsr;
    s.fsr_l = g_grip.fsr_l;
    s.fsr_r = g_grip.fsr_r;
    memcpy(s.acc, g_acc, sizeof s.acc);
    memcpy(s.gyr, g_gyr, sizeof s.gyr);
    uint8_t p[32];
    size_t n = cg_hl_sensor_pack(&s, p);
    hl_send(CG_HL_SENSOR, p, n);
    g_ecg_n = 0;
}

void setup()
{
    Serial.begin(921600); // USB CDC: the baud rate is ignored
    bool wdt_reset = cgb_watchdog_begin(WATCHDOG_S);
    cgb_random_begin();   // before any ADC use
    cg_hl_dec_init(&g_dec);
    sensors_begin(&g_ads_ok, &g_imu_ok);
    g_grip.ok = g_ads_ok;
    audio_begin(&g_spk_ok, &g_mic_ok);
    g_can_ok = cgb_can_begin(g_can, g_spi, PIN_CAN_SCK, PIN_CAN_MISO, PIN_CAN_MOSI, PIN_CAN_CS, CAN_CRYSTAL_MHZ,
                             CAN_BITRATE_KBPS);
    if (g_can_ok) {
        cgb_can_filter_cabinguard(g_can);
    }
    pinMode(PIN_CAN_INT, INPUT);

    static const sdm_cfg_t cfg = {
        GATE_VERIFY_PCT,  GATE_EMERGENCY_PCT, PI_TIMEOUT_MS,   PROMPT_TIMEOUT_MS, ANSWER_WINDOW_MS,
        SPEECH_WAIT_MS,   COLLAPSE_HOLD_MS,   ADVISORY_REPEAT_MS, VERIFY_COOLDOWN_MS, CLEAR_MS,
        MRM_REPROMPT_MS,  SQZ_MIN_DELTA,      SQZ_REL_DELTA_PCT, AI_THRESHOLD_PCT,  PULLOVER_PERMITTED,
    };
    static const uint8_t km[16] = CG_MASTER_KEY_BYTES;
    sdm_init(&g_sdm, &cfg, km, hl_log, nullptr, millis());
    if (!g_can_ok) hl_log(nullptr, "CAN controller not responding");
    if (!g_ads_ok) hl_log(nullptr, "ADS1115 not responding");
    if (!g_imu_ok) hl_log(nullptr, "MPU-6050 not responding");
    if (!g_spk_ok) hl_log(nullptr, "speaker or prompt files missing");
    if (!g_mic_ok) hl_log(nullptr, "microphone not responding");
    if (wdt_reset) hl_log(nullptr, "restarted by watchdog");
}

void loop()
{
    static uint32_t t_ecg, t_ads, t_imu, t_ctrl, t_status;
    uint32_t us = micros();
    uint32_t now = millis();
    cgb_watchdog_feed();

    if (us - t_ecg >= ECG_PERIOD_US) {
        t_ecg += ECG_PERIOD_US;
        if (g_ecg_n < 2) {
            g_ecg_buf[g_ecg_n++] = ecg_read();
        }
    }
    if (us - t_ads >= ADS_PERIOD_US) {
        t_ads += ADS_PERIOD_US;
        if (ads_service(&g_grip)) {
            sdm_on_grip(&g_sdm, g_grip.fsr_l, g_grip.fsr_r, g_grip.ok);
        }
    }
    if (us - t_imu >= IMU_PERIOD_US) {
        t_imu += IMU_PERIOD_US;
        g_imu_ok = imu_read(g_acc, g_gyr);
        send_sensor_packet();
    }

    host_rx(now);
    audio_service();
    bool delivered;
    if (prompt_finished(&delivered)) {
        g_prompt_done = true;
        g_prompt_delivered = delivered;
    }
    if (g_mic_window) {
        stream_audio(g_mic_attempt);
    } else if (g_enrol_until != 0) {
        stream_audio(0);
        if ((int32_t)(now - g_enrol_until) >= 0) {
            uint8_t end[2] = {0, 1};
            hl_send(CG_HL_AUDIO_END, end, sizeof end);
            g_enrol_until = 0;
        }
    }

    uint16_t id;
    uint8_t data[8];
    while (g_can_ok && cgb_can_recv(g_can, &id, data)) {
        sdm_on_frame(&g_sdm, id, data, millis());
    }

    if (now - t_ctrl >= CONTROL_PERIOD_MS) {
        t_ctrl = now;
        if (sdm_needs_nonce(&g_sdm)) {
            uint8_t nonce[CG_NONCE_LEN];
            cgb_random(nonce, sizeof nonce);
            sdm_begin_keyx(&g_sdm, nonce, now);
        }
        bool lo_p, lo_m;
        bool lead_off = ecg_lead_off(&lo_p, &lo_m);
        sdm_in_t in = {};
        in.now_ms = now;
        in.avail_local = (uint8_t)((lead_off ? 0 : CG_AV_ECG) | (g_imu_ok ? CG_AV_IMU : 0) |
                                   (g_grip.ok ? (CG_AV_GSR | CG_AV_FSR_L | CG_AV_FSR_R) : 0));
        in.speaker_ok = g_spk_ok;
        in.mic_ok = g_mic_ok;
        in.prompt_done = g_prompt_done;
        in.prompt_delivered = g_prompt_delivered;
        g_prompt_done = false;
        sdm_out_t out;
        sdm_step(&g_sdm, &in, &out);

        if (out.prompt != SDM_PROMPT_NONE) {
            bool loud = out.prompt == SDM_PROMPT_VERIFY_LOUD;
            uint8_t file = out.prompt == SDM_PROMPT_VERIFY_LOUD ? (uint8_t)SDM_PROMPT_VERIFY : (uint8_t)out.prompt;
            prompt_start(file, loud);
            uint8_t p[2] = {(uint8_t)out.prompt, g_sdm.attempt};
            hl_send(CG_HL_PROMPT, p, sizeof p);
        }
        if (out.mic_on && !g_mic_window) {
            mic_flush();
            g_enrol_until = 0;
        }
        g_mic_window = out.mic_on;
        g_mic_attempt = out.mic_attempt;
        if (out.mic_closed) {
            uint8_t end[2] = {out.mic_attempt, 1};
            hl_send(CG_HL_AUDIO_END, end, sizeof end);
        }

        sdm_frame_t f;
        while (sdm_pop_frame(&g_sdm, &f)) {
            if (!g_can_ok || !cgb_can_send(g_can, f.id, f.data)) {
                break;
            }
        }
    }
    if (now - t_status >= STATUS_PERIOD_MS) {
        t_status = now;
        cg_hl_status_t st;
        uint8_t p[16];
        sdm_status(&g_sdm, &st);
        hl_send(CG_HL_STATUS, p, cg_hl_status_pack(&st, p));
    }
}
