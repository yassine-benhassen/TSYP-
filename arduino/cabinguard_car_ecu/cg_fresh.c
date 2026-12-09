/**
 * @file cg_fresh.c
 * @brief Freshness window, CG_SYNC resynchronisation and MAC-failure accounting.
 */
#include "cg_fresh.h"

#define CG_REKEY_LIMIT 0xFFFFFF00u

void cg_rx_reset(cg_rx_t *rx, uint32_t now_ms)
{
    rx->fv_last = 0;
    rx->last_ok_ms = now_ms;
    rx->consec_rejects = 0;
}

uint32_t cg_rx_rebuild(uint32_t fv_last, uint8_t low)
{
    uint32_t c = (fv_last & 0xFFFFFF00u) | low;
    if (c <= fv_last) {
        c += 0x100u;
    }
    return c;
}

static void reject(cg_rx_t *rx)
{
    if (rx->consec_rejects < 255u) {
        rx->consec_rejects++;
    }
}

static void mac_fail(cg_rx_t *rx)
{
    reject(rx);
    if (rx->mac_fails < 0xFFFFu) {
        rx->mac_fails++;
    }
    if (rx->mac_fails >= CG_MAC_FAIL_LIMIT) {
        rx->degraded = true;
    }
}

cg_rx_result_t cg_rx_accept(cg_rx_t *rx, const cg_cmac_key_t *key, uint16_t id, const uint8_t data[8],
                            uint32_t now_ms)
{
    if (rx->fv_last >= CG_REKEY_LIMIT) {
        reject(rx);
        return CG_RX_REKEY;
    }
    uint32_t fv = cg_rx_rebuild(rx->fv_last, data[3]);
    uint32_t delta = fv - rx->fv_last;
    if (delta == 0u || delta > CG_FRESH_WINDOW) {
        reject(rx);
        return CG_RX_STALE;
    }
    if (!cg_frame_mac_ok(key, id, data, fv)) {
        mac_fail(rx);
        return CG_RX_MAC_FAIL;
    }
    rx->fv_last = fv;
    rx->last_ok_ms = now_ms;
    rx->consec_rejects = 0;
    return CG_RX_OK;
}

cg_rx_result_t cg_rx_accept_sync(cg_rx_t *rx, const cg_cmac_key_t *key, const uint8_t data[8],
                                 uint32_t now_ms)
{
    uint32_t fv = 0;
    if (!cg_sync_open(key, data, &fv)) {
        mac_fail(rx);
        return CG_RX_MAC_FAIL;
    }
    if (fv <= rx->fv_last) {
        reject(rx);
        return CG_RX_STALE;
    }
    rx->fv_last = fv;
    rx->last_ok_ms = now_ms;
    rx->consec_rejects = 0;
    return CG_RX_OK;
}

bool cg_rx_missing(const cg_rx_t *rx, uint32_t now_ms)
{
    return rx->consec_rejects >= CG_MISSING_REJECTS || (uint32_t)(now_ms - rx->last_ok_ms) > CG_LEASE_MS;
}

uint32_t cg_tx_next(uint32_t *fv)
{
    *fv += 1u;
    return *fv;
}
