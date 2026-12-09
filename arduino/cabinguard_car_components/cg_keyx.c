/**
 * @file cg_keyx.c
 * @brief Nonce exchange, key derivation and key confirmation.
 */
#include "cg_keyx.h"

#include <string.h>

#include "cg_cmac.h"

void cg_kdf(const uint8_t km[16], const uint8_t n_sdm[7], const uint8_t n_ecu[7], uint8_t ks[16])
{
    uint8_t m[6 + 2 * CG_NONCE_LEN];
    memcpy(m, "CG-KDF", 6);
    memcpy(&m[6], n_sdm, CG_NONCE_LEN);
    memcpy(&m[6 + CG_NONCE_LEN], n_ecu, CG_NONCE_LEN);
    cg_cmac_oneshot(km, m, sizeof m, ks);
}

void cg_kc_tag(const uint8_t ks[16], const char *role, const uint8_t n_sdm[7], const uint8_t n_ecu[7],
               uint8_t tag[4])
{
    uint8_t m[9 + 2 * CG_NONCE_LEN];
    uint8_t full[16];
    memcpy(m, "CG-KC-", 6);
    memcpy(&m[6], role, 3);
    memcpy(&m[9], n_sdm, CG_NONCE_LEN);
    memcpy(&m[9 + CG_NONCE_LEN], n_ecu, CG_NONCE_LEN);
    cg_cmac_oneshot(ks, m, sizeof m, full);
    memcpy(tag, full, 4);
}

static void frame_nonce(uint8_t type, const uint8_t nonce[7], uint8_t out[8])
{
    out[0] = type;
    memcpy(&out[1], nonce, CG_NONCE_LEN);
}

static void frame_confirm(uint8_t type, const uint8_t tag[4], uint8_t out[8])
{
    memset(out, 0, 8);
    out[0] = type;
    memcpy(&out[1], tag, 4);
}

void cg_kx_sdm_begin(cg_kx_sdm_t *kx, const uint8_t km[16], const uint8_t nonce[7], uint32_t now_ms,
                     uint8_t out[8])
{
    memcpy(kx->km, km, CG_KEY_LEN);
    memcpy(kx->n_sdm, nonce, CG_NONCE_LEN);
    memset(kx->n_ecu, 0, CG_NONCE_LEN);
    memset(kx->ks, 0, CG_KEY_LEN);
    kx->st = CG_KXS_WAIT_NONCE;
    kx->t_start = now_ms;
    kx->t_sent = now_ms;
    frame_nonce(CG_KX_T_SDM_NONCE, kx->n_sdm, out);
}

static void sdm_confirm_frame(const cg_kx_sdm_t *kx, uint8_t out[8])
{
    uint8_t tag[4];
    cg_kc_tag(kx->ks, "SDM", kx->n_sdm, kx->n_ecu, tag);
    frame_confirm(CG_KX_T_SDM_CONFIRM, tag, out);
}

cg_kx_rc_t cg_kx_sdm_poll(cg_kx_sdm_t *kx, uint32_t now_ms, uint8_t out[8])
{
    if (kx->st != CG_KXS_WAIT_NONCE && kx->st != CG_KXS_WAIT_CONFIRM) {
        return CG_KX_NONE;
    }
    if ((uint32_t)(now_ms - kx->t_start) > CG_KX_TIMEOUT_MS) {
        return CG_KX_RESTART;
    }
    if ((uint32_t)(now_ms - kx->t_sent) < CG_KX_RETRY_MS) {
        return CG_KX_NONE;
    }
    kx->t_sent = now_ms;
    if (kx->st == CG_KXS_WAIT_NONCE) {
        frame_nonce(CG_KX_T_SDM_NONCE, kx->n_sdm, out);
    } else {
        sdm_confirm_frame(kx, out);
    }
    return CG_KX_SEND;
}

cg_kx_rc_t cg_kx_sdm_rx(cg_kx_sdm_t *kx, const uint8_t data[8], uint32_t now_ms, uint8_t out[8])
{
    if (data[0] == CG_KX_T_ECU_NONCE &&
        (kx->st == CG_KXS_WAIT_NONCE || kx->st == CG_KXS_WAIT_CONFIRM)) {
        memcpy(kx->n_ecu, &data[1], CG_NONCE_LEN);
        cg_kdf(kx->km, kx->n_sdm, kx->n_ecu, kx->ks);
        kx->st = CG_KXS_WAIT_CONFIRM;
        kx->t_sent = now_ms;
        sdm_confirm_frame(kx, out);
        return CG_KX_SEND;
    }
    if (data[0] == CG_KX_T_ECU_CONFIRM && kx->st == CG_KXS_WAIT_CONFIRM) {
        uint8_t tag[4];
        cg_kc_tag(kx->ks, "ECU", kx->n_sdm, kx->n_ecu, tag);
        if (!cg_ct_equal(tag, &data[1], 4)) {
            return CG_KX_BAD;
        }
        kx->st = CG_KXS_DONE;
        return CG_KX_DONE;
    }
    if (data[0] == CG_KX_T_ECU_HELLO) {
        return kx->st == CG_KXS_DONE || kx->st == CG_KXS_IDLE ? CG_KX_RESTART : CG_KX_NONE;
    }
    return CG_KX_NONE;
}

bool cg_kx_sdm_busy(const cg_kx_sdm_t *kx)
{
    return kx->st == CG_KXS_WAIT_NONCE || kx->st == CG_KXS_WAIT_CONFIRM;
}

void cg_kx_ecu_init(cg_kx_ecu_t *kx, const uint8_t km[16])
{
    memset(kx, 0, sizeof *kx);
    memcpy(kx->km, km, CG_KEY_LEN);
}

cg_kx_rc_t cg_kx_ecu_rx(cg_kx_ecu_t *kx, const uint8_t data[8], const uint8_t fresh_nonce[7],
                        uint8_t out[8], uint8_t ks_out[16])
{
    uint8_t tag[4];
    if (data[0] == CG_KX_T_SDM_NONCE) {
        memcpy(kx->n_sdm, &data[1], CG_NONCE_LEN);
        memcpy(kx->n_ecu, fresh_nonce, CG_NONCE_LEN);
        cg_kdf(kx->km, kx->n_sdm, kx->n_ecu, kx->ks_pending);
        kx->pending = true;
        frame_nonce(CG_KX_T_ECU_NONCE, kx->n_ecu, out);
        return CG_KX_SEND;
    }
    if (data[0] != CG_KX_T_SDM_CONFIRM) {
        return CG_KX_NONE;
    }
    if (kx->pending) {
        cg_kc_tag(kx->ks_pending, "SDM", kx->n_sdm, kx->n_ecu, tag);
        if (cg_ct_equal(tag, &data[1], 4)) {
            memcpy(kx->ks_done, kx->ks_pending, CG_KEY_LEN);
            memcpy(kx->n_sdm_done, kx->n_sdm, CG_NONCE_LEN);
            memcpy(kx->n_ecu_done, kx->n_ecu, CG_NONCE_LEN);
            kx->have_done = true;
            kx->pending = false;
            memset(kx->ks_pending, 0, CG_KEY_LEN);
            memcpy(ks_out, kx->ks_done, CG_KEY_LEN);
            cg_kc_tag(kx->ks_done, "ECU", kx->n_sdm_done, kx->n_ecu_done, tag);
            frame_confirm(CG_KX_T_ECU_CONFIRM, tag, out);
            return CG_KX_DONE;
        }
    }
    if (kx->have_done) {
        /* Retransmitted SDM confirmation for the session already in use: answer again. */
        cg_kc_tag(kx->ks_done, "SDM", kx->n_sdm_done, kx->n_ecu_done, tag);
        if (cg_ct_equal(tag, &data[1], 4)) {
            cg_kc_tag(kx->ks_done, "ECU", kx->n_sdm_done, kx->n_ecu_done, tag);
            frame_confirm(CG_KX_T_ECU_CONFIRM, tag, out);
            return CG_KX_SEND;
        }
    }
    return CG_KX_BAD;
}

void cg_kx_ecu_hello(uint8_t out[8])
{
    memset(out, 0, 8);
    out[0] = CG_KX_T_ECU_HELLO;
}
