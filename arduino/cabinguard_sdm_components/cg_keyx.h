/**
 * @file cg_keyx.h
 * @brief Start-up session-key exchange between the SDM and the car ECU.
 *
 *   SDM -> ECU  0x0A5 [0x01 | nSDM (7 B)]
 *   ECU -> SDM  0x0A6 [0x02 | nECU (7 B)]
 *   both derive Ks = CMAC(Km, "CG-KDF" | nSDM | nECU)
 *   SDM -> ECU  0x0A5 [0x03 | CMAC(Ks, "CG-KC-SDM" | nSDM | nECU)[0..3] | 0 0 0]
 *   ECU -> SDM  0x0A6 [0x04 | CMAC(Ks, "CG-KC-ECU" | nSDM | nECU)[0..3] | 0 0 0]
 *   ECU without a session sends 0x0A6 [0x05 HELLO] to ask the SDM for a handshake.
 *
 * The ECU switches to Ks only after a valid SDM confirmation, and keeps its previous
 * session until then, so forged handshake frames cannot tear a session down.
 * The SDM pauses authenticated traffic while a handshake runs.
 */
#ifndef CG_KEYX_H
#define CG_KEYX_H

#include <stdbool.h>
#include <stdint.h>

#include "cg_config.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CG_KX_T_SDM_NONCE   0x01u
#define CG_KX_T_ECU_NONCE   0x02u
#define CG_KX_T_SDM_CONFIRM 0x03u
#define CG_KX_T_ECU_CONFIRM 0x04u
#define CG_KX_T_ECU_HELLO   0x05u

/** Return codes of the handshake step functions. */
typedef enum {
    CG_KX_NONE = 0,    /**< nothing to do */
    CG_KX_SEND = 1,    /**< send the frame written to out */
    CG_KX_DONE = 2,    /**< session established (ECU: also send out) */
    CG_KX_RESTART = 3, /**< SDM: timeout, call cg_kx_sdm_begin with a fresh nonce */
    CG_KX_BAD = 4      /**< malformed frame or wrong confirmation tag */
} cg_kx_rc_t;

typedef enum { CG_KXS_IDLE = 0, CG_KXS_WAIT_NONCE, CG_KXS_WAIT_CONFIRM, CG_KXS_DONE } cg_kx_state_t;

/** SDM (initiator) handshake state. */
typedef struct {
    uint8_t km[CG_KEY_LEN];
    uint8_t n_sdm[CG_NONCE_LEN];
    uint8_t n_ecu[CG_NONCE_LEN];
    uint8_t ks[CG_KEY_LEN];
    cg_kx_state_t st;
    uint32_t t_start;
    uint32_t t_sent;
} cg_kx_sdm_t;

/** ECU (responder) handshake state. */
typedef struct {
    uint8_t km[CG_KEY_LEN];
    uint8_t n_sdm[CG_NONCE_LEN];
    uint8_t n_ecu[CG_NONCE_LEN];
    uint8_t ks_pending[CG_KEY_LEN];
    bool pending;
    uint8_t ks_done[CG_KEY_LEN];
    uint8_t n_sdm_done[CG_NONCE_LEN];
    uint8_t n_ecu_done[CG_NONCE_LEN];
    bool have_done;
} cg_kx_ecu_t;

/** Ks = CMAC(Km, "CG-KDF" | nSDM | nECU). */
void cg_kdf(const uint8_t km[16], const uint8_t n_sdm[7], const uint8_t n_ecu[7], uint8_t ks[16]);

/** Key-confirmation tag; role is "SDM" or "ECU". */
void cg_kc_tag(const uint8_t ks[16], const char *role, const uint8_t n_sdm[7], const uint8_t n_ecu[7],
               uint8_t tag[4]);

/** SDM: start (or restart) a handshake with a fresh random nonce; writes the nonce frame. */
void cg_kx_sdm_begin(cg_kx_sdm_t *kx, const uint8_t km[16], const uint8_t nonce[7], uint32_t now_ms,
                     uint8_t out[8]);

/** SDM: periodic step (retransmission and timeout). */
cg_kx_rc_t cg_kx_sdm_poll(cg_kx_sdm_t *kx, uint32_t now_ms, uint8_t out[8]);

/** SDM: handle a 0x0A6 frame. CG_KX_DONE means kx->ks is the confirmed session key. */
cg_kx_rc_t cg_kx_sdm_rx(cg_kx_sdm_t *kx, const uint8_t data[8], uint32_t now_ms, uint8_t out[8]);

/** True while the SDM is in the middle of a handshake. */
bool cg_kx_sdm_busy(const cg_kx_sdm_t *kx);

/** ECU: initialise with the master key. */
void cg_kx_ecu_init(cg_kx_ecu_t *kx, const uint8_t km[16]);

/**
 * ECU: handle a 0x0A5 frame. fresh_nonce must be a new random value on every call
 * (used only when the frame is an SDM nonce). On CG_KX_DONE ks_out holds the new key
 * and out holds the ECU confirmation to send.
 */
cg_kx_rc_t cg_kx_ecu_rx(cg_kx_ecu_t *kx, const uint8_t data[8], const uint8_t fresh_nonce[7],
                        uint8_t out[8], uint8_t ks_out[16]);

/** ECU: build a HELLO frame (sent while the ECU has no session). */
void cg_kx_ecu_hello(uint8_t out[8]);

#ifdef __cplusplus
}
#endif
#endif /* CG_KEYX_H */
