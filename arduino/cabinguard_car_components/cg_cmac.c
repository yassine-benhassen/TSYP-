/**
 * @file cg_cmac.c
 * @brief CMAC mode (RFC 4493) over the mbedTLS AES-128 block encryption.
 */
#include "cg_cmac.h"

#include <string.h>

/** Left-shift a 16-byte block by one bit and conditionally xor Rb (0x87). */
static void dbl(const uint8_t in[16], uint8_t out[16])
{
    uint8_t carry = (uint8_t)(in[0] >> 7);
    for (int i = 0; i < 15; i++) {
        out[i] = (uint8_t)((in[i] << 1) | (in[i + 1] >> 7));
    }
    out[15] = (uint8_t)(in[15] << 1);
    out[15] ^= (uint8_t)(0x87 & (uint8_t)(0 - carry));
}

int cg_cmac_init(cg_cmac_key_t *ctx, const uint8_t key[16])
{
    uint8_t zero[16] = {0};
    uint8_t l[16];
    mbedtls_aes_init(&ctx->aes);
    if (mbedtls_aes_setkey_enc(&ctx->aes, key, 128) != 0) {
        return -1;
    }
    if (mbedtls_aes_crypt_ecb(&ctx->aes, MBEDTLS_AES_ENCRYPT, zero, l) != 0) {
        return -1;
    }
    dbl(l, ctx->k1);
    dbl(ctx->k1, ctx->k2);
    memset(l, 0, sizeof l);
    return 0;
}

void cg_cmac_free(cg_cmac_key_t *ctx)
{
    mbedtls_aes_free(&ctx->aes);
    memset(ctx, 0, sizeof *ctx);
}

void cg_cmac_compute(const cg_cmac_key_t *ctx, const uint8_t *msg, size_t len, uint8_t out[16])
{
    uint8_t x[16] = {0};
    uint8_t last[16];
    size_t nblocks = (len + 15u) / 16u;
    bool complete;

    if (nblocks == 0) {
        nblocks = 1;
        complete = false;
    } else {
        complete = (len % 16u) == 0;
    }

    /* All blocks except the last: X = E(K, X ^ M_i). */
    for (size_t b = 0; b + 1 < nblocks; b++) {
        for (int i = 0; i < 16; i++) {
            x[i] ^= msg[b * 16u + (size_t)i];
        }
        mbedtls_aes_crypt_ecb((mbedtls_aes_context *)&ctx->aes, MBEDTLS_AES_ENCRYPT, x, x);
    }

    /* Last block: complete -> xor K1, else pad 10* and xor K2. */
    size_t off = (nblocks - 1u) * 16u;
    size_t rem = len - off;
    if (complete) {
        for (int i = 0; i < 16; i++) {
            last[i] = (uint8_t)(msg[off + (size_t)i] ^ ctx->k1[i]);
        }
    } else {
        memset(last, 0, sizeof last);
        if (rem > 0) {
            memcpy(last, msg + off, rem);
        }
        last[rem] = 0x80;
        for (int i = 0; i < 16; i++) {
            last[i] ^= ctx->k2[i];
        }
    }
    for (int i = 0; i < 16; i++) {
        x[i] ^= last[i];
    }
    mbedtls_aes_crypt_ecb((mbedtls_aes_context *)&ctx->aes, MBEDTLS_AES_ENCRYPT, x, out);
}

int cg_cmac_oneshot(const uint8_t key[16], const uint8_t *msg, size_t len, uint8_t out[16])
{
    cg_cmac_key_t ctx;
    if (cg_cmac_init(&ctx, key) != 0) {
        cg_cmac_free(&ctx);
        return -1;
    }
    cg_cmac_compute(&ctx, msg, len, out);
    cg_cmac_free(&ctx);
    return 0;
}

bool cg_ct_equal(const uint8_t *a, const uint8_t *b, size_t n)
{
    uint8_t d = 0;
    for (size_t i = 0; i < n; i++) {
        d |= (uint8_t)(a[i] ^ b[i]);
    }
    return d == 0;
}
