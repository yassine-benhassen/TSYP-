/**
 * @file cg_phase.h
 * @brief Adjacent-phase rule, command lease, s6 plausibility gate and commit rule.
 *
 * The ECU accepts a commanded phase only if it is adjacent to its own phase
 * (cg_phase_allowed). Before deceleration starts, commands hold a lease of
 * CG_LEASE_MS; its expiry, sync loss or SDM failure returns control to the driver.
 * Once deceleration has started (committed), the ECU completes the stop.
 */
#ifndef CG_PHASE_H
#define CG_PHASE_H

#include <stdbool.h>
#include <stdint.h>

#include "cg_frames.h"

#ifdef __cplusplus
extern "C" {
#endif

/** True if the ECU, now in phase cur, may accept a command for phase cmd. */
bool cg_phase_allowed(cg_phase_t cur, cg_phase_t cmd);

/** True once deceleration has started: MRM_DECEL, POSITIONING or STANDSTILL. */
bool cg_phase_committed(cg_phase_t p);

/** Lease held by the latest accepted CG_CMD. */
typedef struct {
    uint32_t t_renew;
    bool valid;
} cg_lease_t;

void cg_lease_renew(cg_lease_t *l, uint32_t now_ms);
void cg_lease_drop(cg_lease_t *l);
bool cg_lease_expired(const cg_lease_t *l, uint32_t now_ms);

/** s6 gate: deceleration only if the latest authenticated CG_DETECT is <= 300 ms old and reports s6. */
bool cg_s6_gate(bool have_detect, uint8_t detect_state, uint32_t detect_age_ms);

/** What the ECU does when the lease expires or the SDM stream is lost. */
typedef enum {
    CG_LOSS_NONE = 0,          /**< nothing to do (already driver control) */
    CG_LOSS_DRIVER_CONTROL,    /**< before commit: return control to the driver */
    CG_LOSS_COMPLETE_STOP      /**< after commit: finish the stop */
} cg_loss_action_t;

cg_loss_action_t cg_on_link_loss(cg_phase_t current);

/** Short human-readable phase name ("IDLE", "MRM_DECEL", ...). */
const char *cg_phase_name(cg_phase_t p);

#ifdef __cplusplus
}
#endif
#endif /* CG_PHASE_H */
