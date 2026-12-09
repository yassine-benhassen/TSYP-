/**
 * @file cg_board.h
 * @brief Board glue shared by both ESP32-S3 firmwares: MCP2515 CAN, random bytes, log lines.
 */
#pragma once

#include <Arduino.h>
#include <SPI.h>
#include <mcp2515.h>

/** Start the MCP2515 on its own SPI bus. Returns false if the controller does not answer. */
bool cgb_can_begin(MCP2515 &mcp, SPIClass &spi, int sck, int miso, int mosi, int cs, uint8_t crystal_mhz,
                   uint16_t kbps);

/** Hardware filter: accept only the CabinGuard IDs 0x0A0..0x0A7. */
void cgb_can_filter_cabinguard(MCP2515 &mcp);

/** Send one standard 8-byte frame; false if all TX buffers are busy. */
bool cgb_can_send(MCP2515 &mcp, uint16_t id, const uint8_t data[8]);

/** Read one standard 8-byte frame if pending; frames of another length are skipped. */
bool cgb_can_recv(MCP2515 &mcp, uint16_t *id, uint8_t data[8]);

/** Random bytes: CMAC counter-mode generator seeded from the hardware RNG at boot. */
void cgb_random(uint8_t *out, size_t n);

/** Seed the generator from the hardware RNG; call once in setup() before any ADC use. */
void cgb_random_begin();

/**
 * Subscribe the Arduino loop task to the ESP32 task watchdog: if loop() does not call
 * cgb_watchdog_feed() for timeout_s seconds, the chip resets. Returns true if the
 * previous reset was caused by the watchdog.
 */
bool cgb_watchdog_begin(uint32_t timeout_s);

/** Tell the watchdog the loop is alive (call once per loop()). */
void cgb_watchdog_feed();

/** Print one log line as "sss.mmm text" on USB serial (signature fits the logic callbacks). */
void cgb_log(void *ctx, const char *line);
