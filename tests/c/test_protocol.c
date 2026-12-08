/**
 * @file test_protocol.c
 * @brief Native tests of protocol/: CMAC (RFC 4493), frames, freshness, key exchange,
 *        phase rule, lease, commit rule and host link.
 */
#include "cabinguard.h"
#include "cg_test.h"

static const char *K_RFC = "2b7e151628aed2a6abf7158809cf4f3c";
static const char *M_RFC = "6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51"
                           "30c81c46a35ce411e5fbc1191a0a52eff69f2445df4f9b17ad2b417be66c3710";

void test_cmac(void)
{
    unsigned char k[16], m[64], exp[16], out[16];
    cg_hex(K_RFC, k);
    cg_hex(M_RFC, m);

    cg_cmac_key_t ctx;
    CHECK_EQ(cg_cmac_init(&ctx, k), 0);
    cg_hex("fbeed618357133667c85e08f7236a8de", exp);
    CHECK_MEM(ctx.k1, exp, 16);
    cg_hex("f7ddac306ae266ccf90bc11ee46d513b", exp);
    CHECK_MEM(ctx.k2, exp, 16);

    static const struct {
        size_t len;
        const char *tag;
    } vec[] = {{0, "bb1d6929e95937287fa37d129b756746"},
               {16, "070a16b46b4d4144f79bdd9dd04a287c"},
               {40, "dfa66747de9ae63030ca32611497c827"},
               {64, "51f0bebf7e3b9d92fc49741779363cfe"}};
    for (size_t i = 0; i < sizeof vec / sizeof vec[0]; i++) {
        cg_hex(vec[i].tag, exp);
        cg_cmac_compute(&ctx, m, vec[i].len, out);
        CHECK_MEM(out, exp, 16);
        CHECK_EQ(cg_cmac_oneshot(k, m, vec[i].len, out), 0);
        CHECK_MEM(out, exp, 16);
    }
    cg_cmac_free(&ctx);
    CHECK(cg_ct_equal(exp, exp, 16));
    out[0] ^= 1;
    CHECK(!cg_ct_equal(exp, out, 16));
}

static void key_of(unsigned char fill, cg_cmac_key_t *ctx)
{
    unsigned char k[16];
    memset(k, fill, sizeof k);
    cg_cmac_init(ctx, k);
}

void test_frames(void)
{
    uint8_t p[3], f[8];
    cg_cmd_t c = {CG_PHASE_MRM_DECEL, true, CG_EVT_STROKE, 6, true, true}, c2;
    cg_cmd_pack(&c, p);
    CHECK_EQ(p[0], 0x0B);
    CHECK_EQ(p[1], 0x26);
    CHECK_EQ(p[2], 0x03);
    CHECK(cg_cmd_unpack(p, &c2));
    CHECK_EQ(c2.phase, CG_PHASE_MRM_DECEL);
    CHECK(c2.hazards && c2.acoustic && c2.pullover);
    CHECK_EQ(c2.state, 6);
    p[2] = 0x80; /* reserved bit */
    CHECK(!cg_cmd_unpack(p, &c2));

    cg_detect_t d = {CG_EVT_HYPO, 3, 87, true, CG_AV_ECG | CG_AV_IMU}, d2;
    cg_detect_pack(&d, p);
    CHECK(cg_detect_unpack(p, &d2));
    CHECK_EQ(d2.confidence, 87);
    CHECK(d2.uncertain);
    CHECK_EQ(d2.avail, CG_AV_ECG | CG_AV_IMU);

    cg_ecu_status_t s = {0}, s2;
    s.phase = CG_PHASE_STANDSTILL;
    s.standstill = s.hazards = s.parked = s.horn = true;
    s.stop = CG_STOP_SHOULDER;
    s.faults = CG_FAULT_PERCEPTION;
    cg_status_pack(&s, p);
    CHECK(cg_status_unpack(p, &s2));
    CHECK_EQ(s2.stop, CG_STOP_SHOULDER);
    CHECK(s2.parked && s2.horn && s2.standstill && !s2.override_);
    CHECK_EQ(s2.faults, CG_FAULT_PERCEPTION);

    cg_cmac_key_t k, wrong;
    key_of(0x11, &k);
    key_of(0x22, &wrong);
    cg_cmd_pack(&c, p);
    cg_frame_seal(&k, CG_ID_CMD, p, 0x1234, f);
    CHECK_EQ(f[3], 0x34);
    CHECK(cg_frame_mac_ok(&k, CG_ID_CMD, f, 0x1234));
    CHECK(!cg_frame_mac_ok(&k, CG_ID_CMD, f, 0x1334));   /* other high bytes */
    CHECK(!cg_frame_mac_ok(&k, CG_ID_DETECT, f, 0x1234)); /* ID is authenticated */
    CHECK(!cg_frame_mac_ok(&wrong, CG_ID_CMD, f, 0x1234));
    f[0] ^= 0x01;
    CHECK(!cg_frame_mac_ok(&k, CG_ID_CMD, f, 0x1234));

    uint32_t fv = 0;
    cg_sync_seal(&k, 0xDEADBEEF, f);
    CHECK(cg_sync_open(&k, f, &fv));
    CHECK_EQ(fv, 0xDEADBEEFu);
    CHECK(!cg_sync_open(&wrong, f, &fv));
    cg_cmac_free(&k);
    cg_cmac_free(&wrong);
}

static void seal_cmd(const cg_cmac_key_t *k, uint32_t fv, uint8_t f[8])
{
    uint8_t p[3] = {0, 0, 0};
    cg_frame_seal(k, CG_ID_CMD, p, fv, f);
}

void test_fresh(void)
{
    cg_cmac_key_t k, wrong;
    key_of(0x33, &k);
    key_of(0x44, &wrong);
    cg_rx_t rx = {0};
    cg_rx_reset(&rx, 0);
    uint8_t f[8], old[8];

    CHECK_EQ(cg_rx_rebuild(0x000000FF, 0x00), 0x100u);
    CHECK_EQ(cg_rx_rebuild(0x00000110, 0x15), 0x115u);
    CHECK_EQ(cg_rx_rebuild(0x00000110, 0x10), 0x210u);

    seal_cmd(&k, 1, f);
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, f, 10), CG_RX_OK);
    memcpy(old, f, 8);
    /* replay of the same frame: stale */
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, old, 20), CG_RX_STALE);
    /* 15 lost frames tolerated: delta 16 accepted */
    seal_cmd(&k, 17, f);
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, f, 30), CG_RX_OK);
    /* delta 17 rejected */
    seal_cmd(&k, 34, f);
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, f, 40), CG_RX_STALE);
    /* old frame whose low byte falls inside the window: rebuilt counter differs, MAC fails */
    uint8_t ancient[8];
    seal_cmd(&k, 0x12, ancient);     /* counter 18 under the same key ... */
    rx.fv_last = 0x110;              /* ... but receiver is now at 0x110: rebuilds 0x112 */
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, ancient, 50), CG_RX_MAC_FAIL);
    CHECK_EQ(rx.mac_fails, 1);

    /* three rejections in a row -> missing */
    CHECK_EQ(rx.consec_rejects, 2);
    CHECK(!cg_rx_missing(&rx, 50));
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, old, 55), CG_RX_STALE);
    CHECK(cg_rx_missing(&rx, 55));
    seal_cmd(&k, 0x111, f);
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, f, 60), CG_RX_OK);
    CHECK(!cg_rx_missing(&rx, 60));
    CHECK(!cg_rx_missing(&rx, 60 + CG_LEASE_MS));
    CHECK(cg_rx_missing(&rx, 61 + CG_LEASE_MS));

    /* wrong key: MAC failures accumulate over the cycle; the 8th degrades */
    for (int i = 1; i < (int)CG_MAC_FAIL_LIMIT - 1; i++) {
        seal_cmd(&wrong, rx.fv_last + 1, f);
        CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, f, 70), CG_RX_MAC_FAIL);
        CHECK(!rx.degraded);
    }
    seal_cmd(&wrong, rx.fv_last + 1, f);
    CHECK_EQ(cg_rx_accept(&rx, &k, CG_ID_CMD, f, 80), CG_RX_MAC_FAIL);
    CHECK_EQ(rx.mac_fails, CG_MAC_FAIL_LIMIT);
    CHECK(rx.degraded);
    /* a reset (new key) does not clear the cycle count */
    cg_rx_reset(&rx, 90);
    CHECK(rx.degraded);

    /* CG_SYNC: upward only */
    cg_rx_t r2 = {0};
    cg_rx_reset(&r2, 0);
    r2.fv_last = 100;
    cg_sync_seal(&k, 500, f);
    CHECK_EQ(cg_rx_accept_sync(&r2, &k, f, 5), CG_RX_OK);
    CHECK_EQ(r2.fv_last, 500u);
    CHECK_EQ(cg_rx_accept_sync(&r2, &k, f, 6), CG_RX_STALE); /* replayed sync */
    cg_sync_seal(&k, 400, f);
    CHECK_EQ(cg_rx_accept_sync(&r2, &k, f, 7), CG_RX_STALE); /* downward */
    cg_sync_seal(&wrong, 900, f);
    CHECK_EQ(cg_rx_accept_sync(&r2, &k, f, 8), CG_RX_MAC_FAIL);
    seal_cmd(&k, 501, f);
    CHECK_EQ(cg_rx_accept(&r2, &k, CG_ID_CMD, f, 9), CG_RX_OK);

    uint32_t tx = 0;
    CHECK_EQ(cg_tx_next(&tx), 1u);
    CHECK_EQ(cg_tx_next(&tx), 2u);
    cg_cmac_free(&k);
    cg_cmac_free(&wrong);
}

void test_keyx(void)
{
    uint8_t km[16], ns[7], ne[7], ne2[7], out_s[8], out_e[8], ks_e[16];
    memset(km, 0x5A, sizeof km);
    memset(ns, 0x01, sizeof ns);
    memset(ne, 0x02, sizeof ne);
    memset(ne2, 0x03, sizeof ne2);

    cg_kx_sdm_t s;
    cg_kx_ecu_t e;
    cg_kx_ecu_init(&e, km);
    cg_kx_sdm_begin(&s, km, ns, 0, out_s);
    CHECK(cg_kx_sdm_busy(&s));
    CHECK_EQ(out_s[0], CG_KX_T_SDM_NONCE);

    CHECK_EQ(cg_kx_ecu_rx(&e, out_s, ne, out_e, ks_e), CG_KX_SEND);
    CHECK_EQ(out_e[0], CG_KX_T_ECU_NONCE);
    CHECK_EQ(cg_kx_sdm_rx(&s, out_e, 5, out_s), CG_KX_SEND);
    CHECK_EQ(out_s[0], CG_KX_T_SDM_CONFIRM);

    /* a forged confirmation is refused */
    uint8_t forged[8];
    memcpy(forged, out_s, 8);
    forged[1] ^= 0xFF;
    CHECK_EQ(cg_kx_ecu_rx(&e, forged, ne2, out_e, ks_e), CG_KX_BAD);

    CHECK_EQ(cg_kx_ecu_rx(&e, out_s, ne2, out_e, ks_e), CG_KX_DONE);
    CHECK_EQ(out_e[0], CG_KX_T_ECU_CONFIRM);
    /* retransmitted SDM confirmation is answered again */
    uint8_t again[8];
    CHECK_EQ(cg_kx_ecu_rx(&e, out_s, ne2, again, ks_e), CG_KX_SEND);
    CHECK_MEM(again, out_e, 8);

    CHECK_EQ(cg_kx_sdm_rx(&s, out_e, 10, out_s), CG_KX_DONE);
    CHECK(!cg_kx_sdm_busy(&s));
    CHECK_MEM(s.ks, ks_e, 16);

    uint8_t expect[16];
    cg_kdf(km, ns, ne, expect);
    CHECK_MEM(expect, ks_e, 16);

    /* a wrong master key on one side never confirms */
    uint8_t km2[16];
    memset(km2, 0x77, sizeof km2);
    cg_kx_ecu_init(&e, km2);
    cg_kx_sdm_begin(&s, km, ns, 100, out_s);
    CHECK_EQ(cg_kx_ecu_rx(&e, out_s, ne, out_e, ks_e), CG_KX_SEND);
    CHECK_EQ(cg_kx_sdm_rx(&s, out_e, 105, out_s), CG_KX_SEND);
    CHECK_EQ(cg_kx_ecu_rx(&e, out_s, ne2, out_e, ks_e), CG_KX_BAD);

    /* retransmission and timeout */
    CHECK_EQ(cg_kx_sdm_poll(&s, 150, out_s), CG_KX_NONE);
    CHECK_EQ(cg_kx_sdm_poll(&s, 105 + CG_KX_RETRY_MS, out_s), CG_KX_SEND);
    CHECK_EQ(cg_kx_sdm_poll(&s, 101 + CG_KX_TIMEOUT_MS, out_s), CG_KX_RESTART);

    /* HELLO from a rebooted ECU restarts an established SDM */
    cg_kx_ecu_hello(out_e);
    s.st = CG_KXS_DONE;
    CHECK_EQ(cg_kx_sdm_rx(&s, out_e, 200, out_s), CG_KX_RESTART);
}

void test_phase(void)
{
    CHECK(cg_phase_allowed(CG_PHASE_IDLE, CG_PHASE_VERIFY));
    CHECK(cg_phase_allowed(CG_PHASE_VERIFY, CG_PHASE_MRM_DECEL));
    CHECK(!cg_phase_allowed(CG_PHASE_IDLE, CG_PHASE_MRM_DECEL));
    CHECK(!cg_phase_allowed(CG_PHASE_ADVISORY, CG_PHASE_MRM_DECEL));
    CHECK(!cg_phase_allowed(CG_PHASE_IDLE, CG_PHASE_STANDSTILL));
    CHECK(!cg_phase_allowed(CG_PHASE_MRM_DECEL, CG_PHASE_IDLE));
    CHECK(cg_phase_allowed(CG_PHASE_MRM_DECEL, CG_PHASE_CANCEL));
    CHECK(cg_phase_allowed(CG_PHASE_POSITIONING, CG_PHASE_MRM_DECEL));
    CHECK(!cg_phase_allowed(CG_PHASE_CANCEL, CG_PHASE_MRM_DECEL));
    CHECK(!cg_phase_allowed((cg_phase_t)7, CG_PHASE_IDLE));

    CHECK(!cg_phase_committed(CG_PHASE_VERIFY));
    CHECK(cg_phase_committed(CG_PHASE_MRM_DECEL));
    CHECK(cg_phase_committed(CG_PHASE_STANDSTILL));

    cg_lease_t l = {0};
    CHECK(cg_lease_expired(&l, 0));
    cg_lease_renew(&l, 1000);
    CHECK(!cg_lease_expired(&l, 1000 + CG_LEASE_MS));
    CHECK(cg_lease_expired(&l, 1001 + CG_LEASE_MS));
    cg_lease_drop(&l);
    CHECK(cg_lease_expired(&l, 1000));

    CHECK(cg_s6_gate(true, 6, CG_LEASE_MS));
    CHECK(!cg_s6_gate(true, 6, CG_LEASE_MS + 1));
    CHECK(!cg_s6_gate(true, 3, 10));
    CHECK(!cg_s6_gate(false, 6, 10));

    CHECK_EQ(cg_on_link_loss(CG_PHASE_VERIFY), CG_LOSS_DRIVER_CONTROL);
    CHECK_EQ(cg_on_link_loss(CG_PHASE_ADVISORY), CG_LOSS_DRIVER_CONTROL);
    CHECK_EQ(cg_on_link_loss(CG_PHASE_MRM_DECEL), CG_LOSS_COMPLETE_STOP);
    CHECK_EQ(cg_on_link_loss(CG_PHASE_IDLE), CG_LOSS_NONE);
    CHECK(strcmp(cg_phase_name(CG_PHASE_MRM_DECEL), "MRM_DECEL") == 0);
}

void test_hostlink(void)
{
    /* CRC-16/CCITT-FALSE check value */
    CHECK_EQ(cg_crc16((const uint8_t *)"123456789", 9), 0x29B1);

    cg_hl_sensor_t s = {0}, s2;
    s.seq = 513;
    s.flags = CG_SF_ADS_OK | CG_SF_IMU_OK;
    s.ecg[0] = 2048;
    s.ecg[1] = 4095;
    s.fsr_l = -5;
    s.gyr[2] = -32768;
    uint8_t pay[64], frame[96];
    size_t n = cg_hl_sensor_pack(&s, pay);
    size_t fl = cg_hl_encode(CG_HL_SENSOR, pay, n, frame, sizeof frame);
    CHECK_EQ(fl, 31u);

    cg_hl_dec_t d;
    cg_hl_dec_init(&d);
    uint8_t stream[100];
    stream[0] = 0x00;
    stream[1] = 0xA5; /* false sync */
    memcpy(&stream[2], frame, fl);
    size_t used = 0;
    CHECK_EQ(cg_hl_feed(&d, stream, fl + 2, &used), 1);
    CHECK_EQ(used, fl + 2);
    CHECK_EQ(d.type, CG_HL_SENSOR);
    CHECK(cg_hl_sensor_unpack(d.buf, d.len, &s2));
    CHECK_EQ(s2.seq, 513);
    CHECK_EQ(s2.ecg[1], 4095);
    CHECK_EQ(s2.fsr_l, -5);
    CHECK_EQ(s2.gyr[2], -32768);

    frame[10] ^= 0x40; /* corrupt */
    CHECK_EQ(cg_hl_feed(&d, frame, fl, &used), 0);
    CHECK_EQ(d.crc_errors, 1u);

    cg_hl_proposal_t p = {CG_EVT_STROKE, 3, 92, 0, CG_AV_CAMERA, CG_SIGN_FACE, 7}, p2;
    n = cg_hl_proposal_pack(&p, pay);
    CHECK(cg_hl_proposal_unpack(pay, n, &p2));
    CHECK_EQ(p2.confidence, 92);
    pay[2] = 101;
    CHECK(!cg_hl_proposal_unpack(pay, n, &p2));

    cg_hl_status_t st = {6, 2, 3, 2, {1, 2, 3}, 1, 0, 1, 20, 2, 0}, st2;
    n = cg_hl_status_pack(&st, pay);
    CHECK(cg_hl_status_unpack(pay, n, &st2));
    CHECK_EQ(st2.deficit_side, 1);
    CHECK_EQ(st2.squeeze_ai, 20);
    CHECK_EQ(cg_hl_encode(CG_HL_LOG, pay, 251, frame, sizeof frame), 0u);
}
