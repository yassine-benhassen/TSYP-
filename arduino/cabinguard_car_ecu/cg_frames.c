/**
 * @file cg_frames.c
 * @brief Bit packing and MAC sealing of the CabinGuard CAN frames.
 */
#include "cg_frames.h"

#include <string.h>

static void put_be32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

static uint32_t get_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

void cg_cmd_pack(const cg_cmd_t *c, uint8_t p[3])
{
    p[0] = (uint8_t)(((unsigned)c->phase & 0x07u) | (c->hazards ? 0x08u : 0u));
    p[1] = (uint8_t)((((unsigned)c->event & 0x0Fu) << 4) | (c->state & 0x0Fu));
    p[2] = (uint8_t)((c->acoustic ? 0x01u : 0u) | (c->pullover ? 0x02u : 0u));
}

bool cg_cmd_unpack(const uint8_t p[3], cg_cmd_t *c)
{
    unsigned phase = p[0] & 0x07u;
    if (phase >= CG_PHASE_COUNT || (p[0] & 0xF0u) || (p[2] & 0xFCu) || (p[1] & 0x0Fu) > 6u) {
        return false; /* reserved bits set or values out of range */
    }
    c->phase = (cg_phase_t)phase;
    c->hazards = (p[0] & 0x08u) != 0;
    c->event = (cg_event_t)(p[1] >> 4);
    c->state = (uint8_t)(p[1] & 0x0Fu);
    c->acoustic = (p[2] & 0x01u) != 0;
    c->pullover = (p[2] & 0x02u) != 0;
    return c->event <= CG_EVT_INDETERMINATE;
}

void cg_detect_pack(const cg_detect_t *d, uint8_t p[3])
{
    uint8_t conf = d->confidence > 100u ? 100u : d->confidence;
    p[0] = (uint8_t)((((unsigned)d->event & 0x0Fu) << 4) | (d->state & 0x0Fu));
    p[1] = (uint8_t)((conf & 0x7Fu) | (d->uncertain ? 0x80u : 0u));
    p[2] = d->avail;
}

bool cg_detect_unpack(const uint8_t p[3], cg_detect_t *d)
{
    if ((p[0] & 0x0Fu) > 6u || (p[0] >> 4) > CG_EVT_INDETERMINATE || (p[1] & 0x7Fu) > 100u) {
        return false;
    }
    d->event = (cg_event_t)(p[0] >> 4);
    d->state = (uint8_t)(p[0] & 0x0Fu);
    d->confidence = (uint8_t)(p[1] & 0x7Fu);
    d->uncertain = (p[1] & 0x80u) != 0;
    d->avail = p[2];
    return true;
}

void cg_status_pack(const cg_ecu_status_t *s, uint8_t p[3])
{
    p[0] = (uint8_t)(((unsigned)s->phase & 0x07u) | (s->override_ ? 0x08u : 0u) |
                     (s->standstill ? 0x10u : 0u) | (s->hazards ? 0x20u : 0u) |
                     (s->resync_req ? 0x40u : 0u));
    p[1] = s->faults;
    p[2] = (uint8_t)(((unsigned)s->stop & 0x03u) | (s->horn ? 0x04u : 0u) | (s->parked ? 0x08u : 0u) |
                     (s->doors_unlocked ? 0x10u : 0u) | (s->cmd_rejected ? 0x20u : 0u));
}

bool cg_status_unpack(const uint8_t p[3], cg_ecu_status_t *s)
{
    unsigned phase = p[0] & 0x07u;
    if (phase >= CG_PHASE_COUNT || (p[0] & 0x80u) || (p[2] & 0xC0u)) {
        return false;
    }
    s->phase = (cg_phase_t)phase;
    s->override_ = (p[0] & 0x08u) != 0;
    s->standstill = (p[0] & 0x10u) != 0;
    s->hazards = (p[0] & 0x20u) != 0;
    s->resync_req = (p[0] & 0x40u) != 0;
    s->faults = p[1];
    s->stop = (cg_stop_t)(p[2] & 0x03u);
    s->horn = (p[2] & 0x04u) != 0;
    s->parked = (p[2] & 0x08u) != 0;
    s->doors_unlocked = (p[2] & 0x10u) != 0;
    s->cmd_rejected = (p[2] & 0x20u) != 0;
    return true;
}

static void mac_auth(const cg_cmac_key_t *key, uint16_t id, const uint8_t payload[3], uint32_t fv,
                     uint8_t tag[16])
{
    uint8_t m[9];
    m[0] = (uint8_t)(id >> 8);
    m[1] = (uint8_t)id;
    memcpy(&m[2], payload, 3);
    put_be32(&m[5], fv);
    cg_cmac_compute(key, m, sizeof m, tag);
}

void cg_frame_seal(const cg_cmac_key_t *key, uint16_t id, const uint8_t payload[3], uint32_t fv,
                   uint8_t out[8])
{
    uint8_t tag[16];
    mac_auth(key, id, payload, fv, tag);
    memcpy(out, payload, 3);
    out[3] = (uint8_t)fv;
    memcpy(&out[4], tag, CG_MAC_LEN);
}

bool cg_frame_mac_ok(const cg_cmac_key_t *key, uint16_t id, const uint8_t data[8], uint32_t fv)
{
    uint8_t tag[16];
    if ((uint8_t)fv != data[3]) {
        return false;
    }
    mac_auth(key, id, data, fv, tag);
    return cg_ct_equal(tag, &data[4], CG_MAC_LEN);
}

static void mac_sync(const cg_cmac_key_t *key, uint32_t fv, uint8_t tag[16])
{
    uint8_t m[10] = {(uint8_t)(CG_ID_SYNC >> 8), (uint8_t)CG_ID_SYNC, 0, 0, 0, 0, 'S', 'Y', 'N', 'C'};
    put_be32(&m[2], fv);
    cg_cmac_compute(key, m, sizeof m, tag);
}

void cg_sync_seal(const cg_cmac_key_t *key, uint32_t fv, uint8_t out[8])
{
    uint8_t tag[16];
    mac_sync(key, fv, tag);
    put_be32(out, fv);
    memcpy(&out[4], tag, CG_MAC_LEN);
}

bool cg_sync_open(const cg_cmac_key_t *key, const uint8_t data[8], uint32_t *fv)
{
    uint8_t tag[16];
    uint32_t v = get_be32(data);
    mac_sync(key, v, tag);
    if (!cg_ct_equal(tag, &data[4], CG_MAC_LEN)) {
        return false;
    }
    *fv = v;
    return true;
}
