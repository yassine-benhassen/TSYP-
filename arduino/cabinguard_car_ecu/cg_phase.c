/**
 * @file cg_phase.c
 * @brief Phase adjacency table, lease, s6 gate and commit rule.
 */
#include "cg_phase.h"

/*
 * Rows: ECU's current phase. Columns: commanded phase.
 * I = IDLE, A = ADVISORY, V = VERIFY, D = MRM_DECEL, P = POSITIONING, S = STANDSTILL, C = CANCEL.
 * - IDLE may go straight to VERIFY (stroke and collapse start verification at once).
 * - Only VERIFY may enter MRM_DECEL.
 * - In the MRM phases the SDM echoes the phase the ECU chose (D, P, S) or sends CANCEL.
 * - After CANCEL the SDM returns to ADVISORY (s5) or IDLE.
 */
static const bool k_allowed[CG_PHASE_COUNT][CG_PHASE_COUNT] = {
    /*            I      A      V      D      P      S      C   */
    /* I */ {true, true, true, false, false, false, false},
    /* A */ {true, true, true, false, false, false, false},
    /* V */ {true, true, true, true, false, false, false},
    /* D */ {false, false, false, true, true, true, true},
    /* P */ {false, false, false, true, true, true, true},
    /* S */ {false, false, false, true, true, true, true},
    /* C */ {true, true, false, false, false, false, true},
};

bool cg_phase_allowed(cg_phase_t cur, cg_phase_t cmd)
{
    if ((unsigned)cur >= CG_PHASE_COUNT || (unsigned)cmd >= CG_PHASE_COUNT) {
        return false;
    }
    return k_allowed[cur][cmd];
}

bool cg_phase_committed(cg_phase_t p)
{
    return p == CG_PHASE_MRM_DECEL || p == CG_PHASE_POSITIONING || p == CG_PHASE_STANDSTILL;
}

void cg_lease_renew(cg_lease_t *l, uint32_t now_ms)
{
    l->t_renew = now_ms;
    l->valid = true;
}

void cg_lease_drop(cg_lease_t *l)
{
    l->valid = false;
}

bool cg_lease_expired(const cg_lease_t *l, uint32_t now_ms)
{
    return !l->valid || (uint32_t)(now_ms - l->t_renew) > CG_LEASE_MS;
}

bool cg_s6_gate(bool have_detect, uint8_t detect_state, uint32_t detect_age_ms)
{
    return have_detect && detect_state == 6u && detect_age_ms <= CG_LEASE_MS;
}

cg_loss_action_t cg_on_link_loss(cg_phase_t current)
{
    if (cg_phase_committed(current)) {
        return CG_LOSS_COMPLETE_STOP;
    }
    return current == CG_PHASE_IDLE ? CG_LOSS_NONE : CG_LOSS_DRIVER_CONTROL;
}

const char *cg_phase_name(cg_phase_t p)
{
    static const char *const names[CG_PHASE_COUNT] = {"IDLE",        "ADVISORY",   "VERIFY", "MRM_DECEL",
                                                      "POSITIONING", "STANDSTILL", "CANCEL"};
    return (unsigned)p < CG_PHASE_COUNT ? names[p] : "?";
}
