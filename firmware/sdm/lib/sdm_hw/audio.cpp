/**
 * @file audio.cpp
 * @brief Non-blocking prompt playback and microphone capture with the legacy I2S driver.
 */
#include "audio.h"

#include <LittleFS.h>
#include <driver/i2s.h>
#include <math.h>

#include "sdm_config.h"

#define SPK_PORT I2S_NUM_0
#define MIC_PORT I2S_NUM_1
#define CHIME_MS 300
#define DRAIN_MS 120

enum PlayState { P_IDLE, P_CHIME, P_FILE, P_DRAIN };

static PlayState g_ps = P_IDLE;
static File g_file;
static int g_gain = 1;
static uint32_t g_chime_n;
static uint32_t g_drain_t;
static bool g_delivered;
static bool g_finished;
static bool g_spk_ok;
static bool g_mic_ok;
static int16_t g_pend[256];
static size_t g_pend_n;
static size_t g_pend_off;

void audio_begin(bool *speaker_ok, bool *mic_ok)
{
    i2s_config_t spk = {};
    spk.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX | I2S_MODE_PDM);
    spk.sample_rate = SPK_RATE_HZ;
    spk.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
    spk.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    spk.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    spk.dma_buf_count = 6;
    spk.dma_buf_len = 256;
    spk.tx_desc_auto_clear = true;
    i2s_pin_config_t sp = {};
    sp.mck_io_num = I2S_PIN_NO_CHANGE;
    sp.bck_io_num = I2S_PIN_NO_CHANGE;
    sp.ws_io_num = I2S_PIN_NO_CHANGE;
    sp.data_out_num = PIN_SPK_PDM;
    sp.data_in_num = I2S_PIN_NO_CHANGE;
    bool fs = LittleFS.begin(false);
    String probe = String("/prompts/") + PROMPT_LANG + "/3.u8";
    g_spk_ok = i2s_driver_install(SPK_PORT, &spk, 0, nullptr) == ESP_OK &&
               i2s_set_pin(SPK_PORT, &sp) == ESP_OK && fs && LittleFS.exists(probe);

    i2s_config_t mic = {};
    mic.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
    mic.sample_rate = MIC_RATE_HZ;
    mic.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
    mic.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
    mic.communication_format = I2S_COMM_FORMAT_STAND_I2S;
    mic.dma_buf_count = 8;
    mic.dma_buf_len = 256;
    i2s_pin_config_t mp = {};
    mp.mck_io_num = I2S_PIN_NO_CHANGE;
    mp.bck_io_num = PIN_MIC_SCK;
    mp.ws_io_num = PIN_MIC_WS;
    mp.data_out_num = I2S_PIN_NO_CHANGE;
    mp.data_in_num = PIN_MIC_SD;
    g_mic_ok = i2s_driver_install(MIC_PORT, &mic, 0, nullptr) == ESP_OK && i2s_set_pin(MIC_PORT, &mp) == ESP_OK;
    if (g_mic_ok) {
        // A connected INMP441 never returns a constant stream; a missing one reads all 0 or all 1.
        int32_t buf[256];
        size_t got = 0;
        delay(50);
        i2s_read(MIC_PORT, buf, sizeof buf, &got, pdMS_TO_TICKS(100));
        size_t n = got / sizeof(int32_t);
        bool varies = false;
        for (size_t i = 1; i < n; i++) {
            varies = varies || buf[i] != buf[0];
        }
        g_mic_ok = varies;
    }
    *speaker_ok = g_spk_ok;
    *mic_ok = g_mic_ok;
}

bool prompt_start(uint8_t id, bool loud)
{
    if (g_ps != P_IDLE) {
        return false;
    }
    String path = String("/prompts/") + PROMPT_LANG + "/" + String(id) + ".u8";
    g_file = LittleFS.open(path, "r");
    g_delivered = g_spk_ok && (bool)g_file;
    g_gain = loud ? PROMPT_GAIN_LOUD : PROMPT_GAIN_NORMAL;
    g_chime_n = 0;
    g_pend_n = g_pend_off = 0;
    g_finished = false;
    if (!g_delivered) {
        if (g_file) {
            g_file.close();
        }
        g_finished = true; // reported as "not delivered"
        return true;
    }
    g_ps = P_CHIME;
    return true;
}

static int16_t clamp16(int32_t v)
{
    return (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
}

/** Fill g_pend with the next block; false when the prompt has no more samples. */
static bool next_block()
{
    g_pend_n = 0;
    g_pend_off = 0;
    if (g_ps == P_CHIME) {
        const uint32_t total = SPK_RATE_HZ * CHIME_MS / 1000;
        while (g_pend_n < 256 && g_chime_n < total) {
            float f = g_chime_n < total / 2 ? 880.0f : 660.0f;
            float s = sinf(2.0f * (float)M_PI * f * (float)g_chime_n / (float)SPK_RATE_HZ);
            g_pend[g_pend_n++] = clamp16((int32_t)(s * 8000.0f * (float)g_gain));
            g_chime_n++;
        }
        if (g_chime_n >= total) {
            g_ps = P_FILE;
        }
        return true;
    }
    uint8_t raw[128];
    int n = g_file.read(raw, sizeof raw);
    if (n <= 0) {
        return false;
    }
    for (int i = 0; i < n; i++) { // 8 kHz u8 -> 16 kHz s16 (sample repeat)
        int16_t v = clamp16(((int32_t)raw[i] - 128) * 256 * g_gain);
        g_pend[g_pend_n++] = v;
        g_pend[g_pend_n++] = v;
    }
    return true;
}

void audio_service()
{
    if (g_ps == P_IDLE) {
        return;
    }
    if (g_ps == P_DRAIN) {
        if (millis() - g_drain_t >= DRAIN_MS) {
            g_ps = P_IDLE;
            g_finished = true;
        }
        return;
    }
    for (int guard = 0; guard < 4; guard++) {
        if (g_pend_off >= g_pend_n && !next_block()) {
            g_file.close();
            g_ps = P_DRAIN;
            g_drain_t = millis();
            return;
        }
        size_t written = 0;
        size_t bytes = (g_pend_n - g_pend_off) * sizeof(int16_t);
        if (i2s_write(SPK_PORT, &g_pend[g_pend_off], bytes, &written, 0) != ESP_OK) {
            g_delivered = false;
        }
        g_pend_off += written / sizeof(int16_t);
        if (written < bytes) {
            return; // DMA full, continue next loop
        }
    }
}

bool prompt_finished(bool *delivered)
{
    if (!g_finished) {
        return false;
    }
    g_finished = false;
    *delivered = g_delivered;
    return true;
}

size_t mic_read(int16_t *out, size_t max)
{
    if (!g_mic_ok) {
        return 0;
    }
    int32_t raw[128];
    size_t want = max * 2 < 128 ? max * 2 : 128;
    size_t got = 0;
    i2s_read(MIC_PORT, raw, want * sizeof(int32_t), &got, 0);
    size_t n = got / sizeof(int32_t);
    size_t k = 0;
    for (size_t i = 0; i + 1 < n; i += 2) { // 16 kHz -> 8 kHz, 24-bit left-aligned -> 16-bit
        int32_t a = raw[i] >> 14;
        int32_t b = raw[i + 1] >> 14;
        out[k++] = clamp16((a + b) / 2);
    }
    return k;
}

void mic_flush()
{
    if (g_mic_ok) {
        int32_t raw[128];
        size_t got = 0;
        do {
            i2s_read(MIC_PORT, raw, sizeof raw, &got, 0);
        } while (got > 0);
    }
}
