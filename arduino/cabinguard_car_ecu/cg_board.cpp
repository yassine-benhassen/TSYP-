/**
 * @file cg_board.cpp
 * @brief MCP2515 set-up, frame I/O, RNG and timestamped log lines.
 */
#include "cg_board.h"

#include <bootloader_random.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_random.h>

#include "cg_cmac.h"

static uint8_t g_seed[16];
static uint32_t g_ctr;

static CAN_CLOCK clock_of(uint8_t mhz)
{
    switch (mhz) {
    case 16: return MCP_16MHZ;
    case 20: return MCP_20MHZ;
    default: return MCP_8MHZ;
    }
}

static CAN_SPEED speed_of(uint16_t kbps)
{
    switch (kbps) {
    case 125: return CAN_125KBPS;
    case 250: return CAN_250KBPS;
    case 1000: return CAN_1000KBPS;
    default: return CAN_500KBPS;
    }
}

bool cgb_can_begin(MCP2515 &mcp, SPIClass &spi, int sck, int miso, int mosi, int cs, uint8_t crystal_mhz,
                   uint16_t kbps)
{
    spi.begin(sck, miso, mosi, cs);
    if (mcp.reset() != MCP2515::ERROR_OK) {
        return false;
    }
    if (mcp.setBitrate(speed_of(kbps), clock_of(crystal_mhz)) != MCP2515::ERROR_OK) {
        return false;
    }
    return true;
}

void cgb_can_filter_cabinguard(MCP2515 &mcp)
{
    mcp.setConfigMode();
    mcp.setFilterMask(MCP2515::MASK0, false, 0x7F8);
    mcp.setFilterMask(MCP2515::MASK1, false, 0x7F8);
    const MCP2515::RXF rxf[] = {MCP2515::RXF0, MCP2515::RXF1, MCP2515::RXF2,
                                MCP2515::RXF3, MCP2515::RXF4, MCP2515::RXF5};
    for (MCP2515::RXF f : rxf) {
        mcp.setFilter(f, false, 0x0A0);
    }
    mcp.setNormalMode();
}

bool cgb_can_send(MCP2515 &mcp, uint16_t id, const uint8_t data[8])
{
    struct can_frame f;
    f.can_id = id;
    f.can_dlc = 8;
    memcpy(f.data, data, 8);
    return mcp.sendMessage(&f) == MCP2515::ERROR_OK;
}

bool cgb_can_recv(MCP2515 &mcp, uint16_t *id, uint8_t data[8])
{
    struct can_frame f;
    while (mcp.readMessage(&f) == MCP2515::ERROR_OK) {
        if ((f.can_id & (CAN_EFF_FLAG | CAN_RTR_FLAG)) || f.can_dlc != 8) {
            continue; /* CabinGuard frames are standard 8-byte data frames */
        }
        *id = (uint16_t)(f.can_id & CAN_SFF_MASK);
        memcpy(data, f.data, 8);
        return true;
    }
    return false;
}

void cgb_random_begin()
{
    /* Wi-Fi/BT are off: the true-random source needs the SAR ADC, which the SDM also uses
       for the ECG. Draw a seed once with the source enabled, then release the ADC. */
    bootloader_random_enable();
    esp_fill_random(g_seed, sizeof g_seed);
    bootloader_random_disable();
    g_ctr = 0;
}

void cgb_random(uint8_t *out, size_t n)
{
    /* Counter-mode CMAC generator keyed by the boot seed: block_i = CMAC(seed, i). */
    while (n > 0) {
        uint8_t ctr[4] = {(uint8_t)(g_ctr >> 24), (uint8_t)(g_ctr >> 16), (uint8_t)(g_ctr >> 8), (uint8_t)g_ctr};
        uint8_t block[16];
        g_ctr++;
        cg_cmac_oneshot(g_seed, ctr, sizeof ctr, block);
        size_t k = n < sizeof block ? n : sizeof block;
        memcpy(out, block, k);
        out += k;
        n -= k;
    }
}

bool cgb_watchdog_begin(uint32_t timeout_s)
{
    /* The SDK starts the task watchdog for the idle task; reconfigure it to timeout_s
       with a reset (panic) on expiry and add the loop task to the watched tasks. */
    esp_task_wdt_init(timeout_s, true);
    esp_task_wdt_add(nullptr);
    esp_reset_reason_t r = esp_reset_reason();
    return r == ESP_RST_TASK_WDT || r == ESP_RST_INT_WDT || r == ESP_RST_WDT;
}

void cgb_watchdog_feed()
{
    esp_task_wdt_reset();
}

void cgb_log(void *ctx, const char *line)
{
    (void)ctx;
    uint32_t ms = millis();
    Serial.printf("%lu.%03lu %s\n", (unsigned long)(ms / 1000), (unsigned long)(ms % 1000), line);
}
