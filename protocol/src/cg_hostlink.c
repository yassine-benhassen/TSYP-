/**
 * @file cg_hostlink.c
 * @brief Framing, CRC and payload layouts of the SDM <-> Pi USB link.
 */
#include "cg_hostlink.h"

#include <string.h>

#define SENSOR_LEN 25u
#define STATUS_LEN 13u
#define PROPOSAL_LEN 7u

enum { ST_SYNC0 = 0, ST_SYNC1, ST_TYPE, ST_LEN, ST_DATA, ST_CRC0, ST_CRC1 };

uint16_t cg_crc16(const uint8_t *data, size_t len)
{
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u) : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

size_t cg_hl_encode(uint8_t type, const uint8_t *payload, size_t len, uint8_t *out, size_t out_cap)
{
    if (len > CG_HL_MAX_PAYLOAD || out_cap < len + CG_HL_OVERHEAD) {
        return 0;
    }
    out[0] = CG_HL_SYNC0;
    out[1] = CG_HL_SYNC1;
    out[2] = type;
    out[3] = (uint8_t)len;
    if (len > 0) {
        memcpy(&out[4], payload, len);
    }
    uint16_t crc = cg_crc16(&out[2], len + 2u);
    out[4 + len] = (uint8_t)(crc >> 8);
    out[5 + len] = (uint8_t)crc;
    return len + CG_HL_OVERHEAD;
}

void cg_hl_dec_init(cg_hl_dec_t *d)
{
    memset(d, 0, sizeof *d);
}

int cg_hl_feed(cg_hl_dec_t *d, const uint8_t *data, size_t n, size_t *used)
{
    for (size_t i = 0; i < n; i++) {
        uint8_t b = data[i];
        switch (d->st) {
        case ST_SYNC0:
            if (b == CG_HL_SYNC0) {
                d->st = ST_SYNC1;
            }
            break;
        case ST_SYNC1:
            d->st = (b == CG_HL_SYNC1) ? ST_TYPE : (b == CG_HL_SYNC0 ? ST_SYNC1 : ST_SYNC0);
            break;
        case ST_TYPE:
            d->type = b;
            d->st = ST_LEN;
            break;
        case ST_LEN:
            if (b > CG_HL_MAX_PAYLOAD) {
                d->st = ST_SYNC0;
                break;
            }
            d->len = b;
            d->idx = 0;
            d->st = (b == 0) ? ST_CRC0 : ST_DATA;
            break;
        case ST_DATA:
            d->buf[d->idx++] = b;
            if (d->idx == d->len) {
                d->st = ST_CRC0;
            }
            break;
        case ST_CRC0:
            d->crc = (uint16_t)((uint16_t)b << 8);
            d->st = ST_CRC1;
            break;
        default: { /* ST_CRC1: CRC over type | len | payload */
            uint16_t rx = (uint16_t)(d->crc | b);
            uint8_t tmp[CG_HL_MAX_PAYLOAD + 2];
            tmp[0] = d->type;
            tmp[1] = d->len;
            memcpy(&tmp[2], d->buf, d->len);
            uint16_t crc = cg_crc16(tmp, (size_t)d->len + 2u);
            d->st = ST_SYNC0;
            if (crc == rx) {
                *used = i + 1;
                return 1;
            }
            d->crc_errors++;
            break;
        }
        }
    }
    *used = n;
    return 0;
}

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

size_t cg_hl_sensor_pack(const cg_hl_sensor_t *s, uint8_t *p)
{
    put16(&p[0], s->seq);
    p[2] = s->flags;
    put16(&p[3], s->ecg[0]);
    put16(&p[5], s->ecg[1]);
    put16(&p[7], (uint16_t)s->gsr);
    put16(&p[9], (uint16_t)s->fsr_l);
    put16(&p[11], (uint16_t)s->fsr_r);
    for (int i = 0; i < 3; i++) {
        put16(&p[13 + 2 * i], (uint16_t)s->acc[i]);
        put16(&p[19 + 2 * i], (uint16_t)s->gyr[i]);
    }
    return SENSOR_LEN;
}

bool cg_hl_sensor_unpack(const uint8_t *p, size_t len, cg_hl_sensor_t *s)
{
    if (len != SENSOR_LEN) {
        return false;
    }
    s->seq = get16(&p[0]);
    s->flags = p[2];
    s->ecg[0] = get16(&p[3]);
    s->ecg[1] = get16(&p[5]);
    s->gsr = (int16_t)get16(&p[7]);
    s->fsr_l = (int16_t)get16(&p[9]);
    s->fsr_r = (int16_t)get16(&p[11]);
    for (int i = 0; i < 3; i++) {
        s->acc[i] = (int16_t)get16(&p[13 + 2 * i]);
        s->gyr[i] = (int16_t)get16(&p[19 + 2 * i]);
    }
    return true;
}

size_t cg_hl_status_pack(const cg_hl_status_t *s, uint8_t *p)
{
    p[0] = s->state;
    p[1] = s->event;
    p[2] = s->phase;
    p[3] = s->attempt;
    memcpy(&p[4], s->ecu, 3);
    p[7] = s->flags;
    p[8] = s->mac_fails;
    p[9] = s->deficit_side;
    p[10] = s->squeeze_ai;
    p[11] = s->squeeze;
    p[12] = s->speech;
    return STATUS_LEN;
}

bool cg_hl_status_unpack(const uint8_t *p, size_t len, cg_hl_status_t *s)
{
    if (len != STATUS_LEN) {
        return false;
    }
    s->state = p[0];
    s->event = p[1];
    s->phase = p[2];
    s->attempt = p[3];
    memcpy(s->ecu, &p[4], 3);
    s->flags = p[7];
    s->mac_fails = p[8];
    s->deficit_side = p[9];
    s->squeeze_ai = p[10];
    s->squeeze = p[11];
    s->speech = p[12];
    return true;
}

size_t cg_hl_proposal_pack(const cg_hl_proposal_t *s, uint8_t *p)
{
    p[0] = s->event;
    p[1] = s->state;
    p[2] = s->confidence;
    p[3] = s->uncertain;
    p[4] = s->avail;
    p[5] = s->signs;
    p[6] = s->seq;
    return PROPOSAL_LEN;
}

bool cg_hl_proposal_unpack(const uint8_t *p, size_t len, cg_hl_proposal_t *s)
{
    if (len != PROPOSAL_LEN || p[1] > 6u || p[2] > 100u) {
        return false;
    }
    s->event = p[0];
    s->state = p[1];
    s->confidence = p[2];
    s->uncertain = p[3];
    s->avail = p[4];
    s->signs = p[5];
    s->seq = p[6];
    return true;
}
