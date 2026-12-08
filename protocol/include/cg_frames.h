/**
 * @file cg_frames.h
 * @brief Layouts of the CabinGuard CAN frames and their authentication.
 *
 * Authenticated frames (CG_CMD, CG_DETECT, CG_ECU_STATUS):
 *   bytes 0-2  payload
 *   byte  3    freshness value, low 8 bits
 *   bytes 4-7  MAC = CMAC(Ks, ID_hi ID_lo | payload[0..2] | FV (32-bit, big-endian))[0..3]
 * CG_SYNC:
 *   bytes 0-3  full 32-bit freshness value (big-endian)
 *   bytes 4-7  MAC = CMAC(Ks, ID_hi ID_lo | FV | "SYNC")[0..3]
 * See docs/PROTOCOL.md for the bit-level tables.
 */
#ifndef CG_FRAMES_H
#define CG_FRAMES_H

#include <stdbool.h>
#include <stdint.h>

#include "cg_cmac.h"
#include "cg_config.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Vehicle phase carried in CG_CMD byte 0 and CG_ECU_STATUS byte 0 (3 bits). */
typedef enum {
    CG_PHASE_IDLE = 0,       /**< driver drives (ECU state DRIVE) */
    CG_PHASE_ADVISORY = 1,
    CG_PHASE_VERIFY = 2,
    CG_PHASE_MRM_DECEL = 3,
    CG_PHASE_POSITIONING = 4,
    CG_PHASE_STANDSTILL = 5,
    CG_PHASE_CANCEL = 6,
    CG_PHASE_COUNT = 7
} cg_phase_t;

/** Detected class (4 bits). Only N, H, S are targets; F is the confuser. */
typedef enum {
    CG_EVT_NORMAL = 0,
    CG_EVT_HYPO = 1,
    CG_EVT_STROKE = 2,
    CG_EVT_FATIGUE = 3,
    CG_EVT_UNRESPONSIVE = 4,
    CG_EVT_GRADUAL = 5,
    CG_EVT_INDETERMINATE = 6
} cg_event_t;

/** Stop location reported by the ECU (2 bits). */
typedef enum {
    CG_STOP_NONE = 0,
    CG_STOP_CENTERED = 1,
    CG_STOP_RIGHT_EDGE = 2,
    CG_STOP_SHOULDER = 3
} cg_stop_t;

/* CG_DETECT availability bits (byte 2). */
#define CG_AV_CAMERA  (1u << 0)
#define CG_AV_ECG     (1u << 1)
#define CG_AV_FSR_L   (1u << 2)
#define CG_AV_FSR_R   (1u << 3)
#define CG_AV_IMU     (1u << 4)
#define CG_AV_GSR     (1u << 5)
#define CG_AV_CAN     (1u << 6)
#define CG_AV_AUDIO   (1u << 7)

/* CG_ECU_STATUS fault bits (byte 1). */
#define CG_FAULT_HORN        (1u << 0)
#define CG_FAULT_HAZARD      (1u << 1)
#define CG_FAULT_PERCEPTION  (1u << 2) /**< shoulder (ultrasonic) check failed */
#define CG_FAULT_LINE        (1u << 3) /**< both IR line sensors lost the lane */
#define CG_FAULT_LEASE       (1u << 4) /**< lease expired before commit -> driver control */
#define CG_FAULT_SECURITY    (1u << 5) /**< SECURITY-DEGRADED */
#define CG_FAULT_SDM_MISSING (1u << 6) /**< SDM stream missing */
#define CG_FAULT_NO_SESSION  (1u << 7) /**< no confirmed session key */

/** CG_CMD payload. */
typedef struct {
    cg_phase_t phase;
    bool hazards;
    cg_event_t event;
    uint8_t state;       /**< safety state s0..s6 (echo) */
    bool acoustic;       /**< horn bursts permitted */
    bool pullover;       /**< right-edge / shoulder move permitted */
} cg_cmd_t;

/** CG_DETECT payload. */
typedef struct {
    cg_event_t event;
    uint8_t state;       /**< s0..s6 */
    uint8_t confidence;  /**< 0..100 % (7 bits) */
    bool uncertain;
    uint8_t avail;       /**< CG_AV_* bits */
} cg_detect_t;

/** CG_ECU_STATUS payload. */
typedef struct {
    cg_phase_t phase;
    bool override_;
    bool standstill;
    bool hazards;
    bool resync_req;
    uint8_t faults;      /**< CG_FAULT_* bits */
    cg_stop_t stop;
    bool horn;
    bool parked;
    bool doors_unlocked;
    bool cmd_rejected;   /**< last command was rejected */
} cg_ecu_status_t;

void cg_cmd_pack(const cg_cmd_t *c, uint8_t p[3]);
bool cg_cmd_unpack(const uint8_t p[3], cg_cmd_t *c);
void cg_detect_pack(const cg_detect_t *d, uint8_t p[3]);
bool cg_detect_unpack(const uint8_t p[3], cg_detect_t *d);
void cg_status_pack(const cg_ecu_status_t *s, uint8_t p[3]);
bool cg_status_unpack(const uint8_t p[3], cg_ecu_status_t *s);

/** Build an authenticated 8-byte frame from a 3-byte payload and the full counter. */
void cg_frame_seal(const cg_cmac_key_t *key, uint16_t id, const uint8_t payload[3], uint32_t fv,
                   uint8_t out[8]);

/** Check the MAC of an authenticated frame against a reconstructed full counter. */
bool cg_frame_mac_ok(const cg_cmac_key_t *key, uint16_t id, const uint8_t data[8], uint32_t fv);

/** Build a CG_SYNC frame. */
void cg_sync_seal(const cg_cmac_key_t *key, uint32_t fv, uint8_t out[8]);

/** Check a CG_SYNC frame; on success writes the carried counter to *fv. */
bool cg_sync_open(const cg_cmac_key_t *key, const uint8_t data[8], uint32_t *fv);

#ifdef __cplusplus
}
#endif
#endif /* CG_FRAMES_H */
