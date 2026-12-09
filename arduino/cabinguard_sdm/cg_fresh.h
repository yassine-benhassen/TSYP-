/**
 * @file cg_fresh.h
 * @brief Freshness counters: sender side and receiver acceptance window.
 *
 * Each direction has its own 32-bit counter. Only its low 8 bits travel in a frame;
 * the receiver rebuilds the full value from its last accepted counter FVl and
 * accepts only if 0 < FVc - FVl <= CG_FRESH_WINDOW and the MAC over the full counter
 * verifies. CG_SYNC moves the SDM counter upward only. MAC failures are counted over
 * the whole ignition cycle; the CG_MAC_FAIL_LIMIT-th sets SECURITY-DEGRADED.
 */
#ifndef CG_FRESH_H
#define CG_FRESH_H

#include <stdbool.h>
#include <stdint.h>

#include "cg_frames.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Result of checking one received frame. */
typedef enum {
    CG_RX_OK = 0,
    CG_RX_STALE = 1,     /**< counter outside the window (replay or too many lost) */
    CG_RX_MAC_FAIL = 2,  /**< counter in the window but MAC wrong (forgery, tamper, wrong key) */
    CG_RX_REKEY = 3      /**< counter near wrap-around: a new key exchange is needed */
} cg_rx_result_t;

/** Receiver state for one direction. */
typedef struct {
    uint32_t fv_last;        /**< last accepted full counter */
    uint32_t last_ok_ms;     /**< time of the last accepted frame */
    uint8_t consec_rejects;  /**< rejections in a row */
    uint16_t mac_fails;      /**< MAC failures in this ignition cycle */
    bool degraded;           /**< SECURITY-DEGRADED latched until power cycle */
} cg_rx_t;

/** Reset a receiver (new session key: counter restarts at 0). MAC failures are kept. */
void cg_rx_reset(cg_rx_t *rx, uint32_t now_ms);

/** Rebuild the full counter from the low byte; returns the candidate (> fv_last). */
uint32_t cg_rx_rebuild(uint32_t fv_last, uint8_t low);

/** Check an authenticated frame (CMD, DETECT, ECU_STATUS). */
cg_rx_result_t cg_rx_accept(cg_rx_t *rx, const cg_cmac_key_t *key, uint16_t id, const uint8_t data[8],
                            uint32_t now_ms);

/** Check a CG_SYNC frame: MAC, then counter strictly above fv_last (upward only). */
cg_rx_result_t cg_rx_accept_sync(cg_rx_t *rx, const cg_cmac_key_t *key, const uint8_t data[8],
                                 uint32_t now_ms);

/** True if the stream is missing: CG_MISSING_REJECTS in a row or CG_LEASE_MS of silence. */
bool cg_rx_missing(const cg_rx_t *rx, uint32_t now_ms);

/** Sender counter: returns the next value to use (pre-increment, first value is 1). */
uint32_t cg_tx_next(uint32_t *fv);

#ifdef __cplusplus
}
#endif
#endif /* CG_FRESH_H */
