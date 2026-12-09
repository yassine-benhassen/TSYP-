/**
 * @file cg_hostlink.h
 * @brief USB-serial link between the SDM (sensor ESP32) and the Raspberry Pi.
 *
 * Frame: 0xA5 0x5A | type | len | payload[len] | CRC-16/CCITT-FALSE (big-endian)
 * The CRC covers type, len and payload. The sensor packet is 31 bytes at 125 Hz.
 * Multi-byte payload fields are little-endian.
 */
#ifndef CG_HOSTLINK_H
#define CG_HOSTLINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define CG_HL_SYNC0 0xA5u
#define CG_HL_SYNC1 0x5Au
#define CG_HL_MAX_PAYLOAD 250u
#define CG_HL_OVERHEAD 6u

/* SDM -> Pi */
#define CG_HL_SENSOR    0x01u /**< 125 Hz raw samples */
#define CG_HL_STATUS    0x02u /**< 10 Hz safety state */
#define CG_HL_PROMPT    0x03u /**< a prompt is being played (id, attempt) */
#define CG_HL_AUDIO     0x04u /**< microphone samples, only during an answer window */
#define CG_HL_AUDIO_END 0x05u /**< end of an answer window */
#define CG_HL_LOG       0x06u /**< one short log line (ASCII) */
/* Pi -> SDM */
#define CG_HL_PROPOSAL  0x81u /**< 10 Hz detector proposal */
#define CG_HL_SPEECH    0x82u /**< speech verdict for one attempt */
#define CG_HL_ENROL     0x83u /**< ask for one enrolment recording (accepted only in s0) */

/* Sensor flags */
#define CG_SF_LO_PLUS  (1u << 0)
#define CG_SF_LO_MINUS (1u << 1)
#define CG_SF_ADS_OK   (1u << 2)
#define CG_SF_IMU_OK   (1u << 3)

/* Proposal sign bits */
#define CG_SIGN_FACE       (1u << 0) /**< one-sided mouth droop held */
#define CG_SIGN_FACE_RIGHT (1u << 1) /**< droop side: 1 = driver's right, 0 = left */
#define CG_SIGN_GAZE       (1u << 2)
#define CG_SIGN_COLLAPSE   (1u << 3) /**< eyes closed >= 2 s or head drop */
#define CG_SIGN_STEER      (1u << 4)
#define CG_SIGN_EYE        (1u << 5)
#define CG_SIGN_AUTONOMIC  (1u << 6)

/* Speech verdicts and channel results */
#define CG_CH_INVALID 0u
#define CG_CH_PASS    1u
#define CG_CH_FAIL    2u

typedef struct {
    uint16_t seq;
    uint8_t flags;
    uint16_t ecg[2];   /**< two 250 Hz ECG samples, 12-bit ADC counts */
    int16_t gsr;       /**< ADS1115 A0 counts */
    int16_t fsr_l;     /**< ADS1115 A1 counts */
    int16_t fsr_r;     /**< ADS1115 A2 counts */
    int16_t acc[3];    /**< MPU-6050 raw, +-2 g */
    int16_t gyr[3];    /**< MPU-6050 raw, +-250 deg/s */
} cg_hl_sensor_t;

typedef struct {
    uint8_t state;        /**< s0..s6 (authoritative, from the SDM) */
    uint8_t event;        /**< cg_event_t */
    uint8_t phase;        /**< commanded cg_phase_t */
    uint8_t attempt;      /**< verification attempt 0..2 */
    uint8_t ecu[3];       /**< last authenticated CG_ECU_STATUS payload */
    uint8_t flags;        /**< bit0 session, bit1 degraded, bit2 ECU stream ok, bit3 verifying */
    uint8_t mac_fails;    /**< MAC failures seen by the SDM this cycle */
    uint8_t deficit_side; /**< 0 none, 1 left, 2 right */
    uint8_t squeeze_ai;   /**< last asymmetry index x100 */
    uint8_t squeeze;      /**< last squeeze channel result CG_CH_* */
    uint8_t speech;       /**< last speech channel result CG_CH_* */
} cg_hl_status_t;

typedef struct {
    uint8_t event;      /**< cg_event_t proposed by the Pi */
    uint8_t state;      /**< proposed state s0..s3 */
    uint8_t confidence; /**< fused probability, % */
    uint8_t uncertain;
    uint8_t avail;      /**< CG_AV_* bits the Pi knows (camera, CAN, audio) */
    uint8_t signs;      /**< CG_SIGN_* bits */
    uint8_t seq;
} cg_hl_proposal_t;

/** CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF). */
uint16_t cg_crc16(const uint8_t *data, size_t len);

/** Encode a frame; returns its length or 0 if the payload is too long. */
size_t cg_hl_encode(uint8_t type, const uint8_t *payload, size_t len, uint8_t *out, size_t out_cap);

/** Streaming decoder. */
typedef struct {
    uint8_t st;
    uint8_t type;
    uint8_t len;
    uint8_t idx;
    uint8_t buf[CG_HL_MAX_PAYLOAD];
    uint16_t crc;
    uint32_t crc_errors;
} cg_hl_dec_t;

void cg_hl_dec_init(cg_hl_dec_t *d);

/**
 * Feed bytes. Stops after the first complete frame and returns 1 (type, len, buf valid),
 * 0 if all bytes were used without completing a frame. *used tells how many bytes were consumed.
 */
int cg_hl_feed(cg_hl_dec_t *d, const uint8_t *data, size_t n, size_t *used);

size_t cg_hl_sensor_pack(const cg_hl_sensor_t *s, uint8_t *p);
bool cg_hl_sensor_unpack(const uint8_t *p, size_t len, cg_hl_sensor_t *s);
size_t cg_hl_status_pack(const cg_hl_status_t *s, uint8_t *p);
bool cg_hl_status_unpack(const uint8_t *p, size_t len, cg_hl_status_t *s);
size_t cg_hl_proposal_pack(const cg_hl_proposal_t *s, uint8_t *p);
bool cg_hl_proposal_unpack(const uint8_t *p, size_t len, cg_hl_proposal_t *s);

#ifdef __cplusplus
}
#endif
#endif /* CG_HOSTLINK_H */
