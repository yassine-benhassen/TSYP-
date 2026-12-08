/**
 * @file cg_cmac.h
 * @brief AES-128-CMAC (NIST SP 800-38B / RFC 4493) on top of the mbedTLS AES block cipher.
 *
 * The block cipher comes from mbedTLS (built into Arduino-ESP32, libmbedtls on Linux);
 * the CMAC mode itself is implemented here and checked against the RFC 4493 vectors.
 */
#ifndef CG_CMAC_H
#define CG_CMAC_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "mbedtls/aes.h"

#ifdef __cplusplus
extern "C" {
#endif

/** A CMAC key with its expanded AES schedule and the two CMAC subkeys. */
typedef struct {
    mbedtls_aes_context aes;
    uint8_t k1[16];
    uint8_t k2[16];
} cg_cmac_key_t;

/** Expand a 16-byte key. Returns 0 on success. */
int cg_cmac_init(cg_cmac_key_t *ctx, const uint8_t key[16]);

/** Wipe and release a key. */
void cg_cmac_free(cg_cmac_key_t *ctx);

/** Full 16-byte CMAC of msg. */
void cg_cmac_compute(const cg_cmac_key_t *ctx, const uint8_t *msg, size_t len, uint8_t out[16]);

/** One-shot CMAC (expands the key on every call; used by tests and Python). */
int cg_cmac_oneshot(const uint8_t key[16], const uint8_t *msg, size_t len, uint8_t out[16]);

/** Constant-time comparison of n bytes. */
bool cg_ct_equal(const uint8_t *a, const uint8_t *b, size_t n);

#ifdef __cplusplus
}
#endif
#endif /* CG_CMAC_H */
