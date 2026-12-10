/**
 * @file ecu_logic.c
 * @brief Car ECU: authenticated command handling, MRM, shoulder check, horn and lights.
 *
 * Log lines are short and fixed so they can be shown in the demo video and parsed by
 * tools/logs_to_results.py.
 */
#include "ecu_logic.h"

#include <stdio.h>
#include <string.h>

static void logf_(ecu_t *e, const char *fmt, const char *arg)
{
    char line[96];
    if (e->log == NULL) {
        return;
    }
    snprintf(line, sizeof line, fmt, arg);
    e->log(e->log_ctx, line);
}

#define LOG(e, s) logf_((e), "%s", (s))

static void push(ecu_t *e, uint16_t id, const uint8_t d[8])
{
    if (e->nout < ECU_OUTBOX) {
        e->outbox[e->nout].id = id;
        memcpy(e->outbox[e->nout].data, d, 8);
        e->nout++;
    }
}

bool ecu_pop_frame(ecu_t *e, ecu_frame_t *f)
{
    if (e->nout == 0) {
        return false;
    }
    *f = e->outbox[0];
    memmove(&e->outbox[0], &e->outbox[1], (size_t)(e->nout - 1) * sizeof(ecu_frame_t));
    e->nout--;
    return true;
}

static void set_phase(ecu_t *e, cg_phase_t p, uint32_t now)
{
    if (p != e->phase) {
        e->phase = p;
        e->t_phase = now;
        logf_(e, "phase %s", cg_phase_name(p));
    }
}

void ecu_init(ecu_t *e, const ecu_cfg_t *cfg, const uint8_t km[16], ecu_log_fn log, void *log_ctx,
              ecu_rng_fn rng, uint32_t now_ms)
{
    memset(e, 0, sizeof *e);
    e->cfg = *cfg;
    e->log = log;
    e->log_ctx = log_ctx;
    e->rng = rng;
    cg_kx_ecu_init(&e->kx, km);
    cg_rx_reset(&e->rx, now_ms);
    e->phase = CG_PHASE_IDLE;
    e->t_phase = now_ms;
    e->t_hello = now_ms - cfg->hello_ms;
    e->t_step = now_ms;
    LOG(e, "ECU ready, waiting for key exchange");
}

static void on_keyx(ecu_t *e, const uint8_t data[8], uint32_t now)
{
    uint8_t nonce[CG_NONCE_LEN], out[8], ks[16];
    e->rng(nonce, sizeof nonce);
    cg_kx_rc_t rc = cg_kx_ecu_rx(&e->kx, data, nonce, out, ks);
    if (rc == CG_KX_SEND) {
        push(e, CG_ID_KEYX_ECU, out);
    } else if (rc == CG_KX_DONE) {
        if (e->session) {
            cg_cmac_free(&e->key);
        }
        cg_cmac_init(&e->key, ks);
        memset(ks, 0, sizeof ks);
        e->session = true;
        cg_rx_reset(&e->rx, now);
        e->tx_fv = 0;
        e->missing_logged = false;
        push(e, CG_ID_KEYX_ECU, out);
        LOG(e, "session key confirmed");
    } else if (rc == CG_KX_BAD) {
        LOG(e, "REJECTED key confirmation");
    }
}

/** Common freshness/MAC check; returns true if the frame is authentic and fresh. */
static bool authentic(ecu_t *e, uint16_t id, const uint8_t data[8], uint32_t now)
{
    if (!e->session) {
        LOG(e, "REJECTED no session");
        return false;
    }
    bool was_degraded = e->rx.degraded;
    cg_rx_result_t r = (id == CG_ID_SYNC) ? cg_rx_accept_sync(&e->rx, &e->key, data, now)
                                          : cg_rx_accept(&e->rx, &e->key, id, data, now);
    switch (r) {
    case CG_RX_OK:
        return true;
    case CG_RX_STALE:
        LOG(e, "REJECTED stale counter");
        break;
    case CG_RX_MAC_FAIL:
        LOG(e, "REJECTED MAC fail");
        break;
    default:
        LOG(e, "REJECTED counter exhausted -> rekey");
        break;
    }
    if (e->rx.consec_rejects >= CG_MISSING_REJECTS) {
        e->resync_req = true;
    }
    if (e->rx.degraded && !was_degraded) {
        e->degraded = true;
        e->faults |= CG_FAULT_SECURITY;
        e->hazards_latched = true;
        LOG(e, "SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on");
    }
    return false;
}

static void commit_mrm(ecu_t *e, uint32_t now)
{
    if (e->degraded) {
        LOG(e, "REJECTED MRM: security degraded");
        e->cmd_rejected = true;
        return;
    }
    if (!cg_s6_gate(e->have_detect, e->det_state, now - e->det_t)) {
        LOG(e, "REJECTED MRM: no fresh s6 detect");
        e->cmd_rejected = true;
        return;
    }
    e->hazards_latched = true;
    e->speed_milli = 0;
    e->spun_up = false;
    e->stop = CG_STOP_NONE;
    e->lease_logged = false;
    e->t_mrm = now;
    set_phase(e, CG_PHASE_MRM_DECEL, now);
    LOG(e, "s6 -> MRM: hazards on, decelerating");
}

static void on_cmd(ecu_t *e, const uint8_t data[8], uint32_t now)
{
    cg_cmd_t c;
    if (!cg_cmd_unpack(data, &c)) {
        LOG(e, "REJECTED bad payload");
        e->cmd_rejected = true;
        return;
    }
    if (!cg_phase_allowed(e->phase, c.phase)) {
        char what[40];
        snprintf(what, sizeof what, "%s->%s", cg_phase_name(e->phase), cg_phase_name(c.phase));
        logf_(e, "REJECTED phase jump %s", what);
        e->cmd_rejected = true;
        return;
    }
    e->cmd_rejected = false;
    cg_lease_renew(&e->lease, now);
    e->acoustic = c.acoustic;
    e->pullover = c.pullover;
    e->cmd_hazards = c.hazards;

    if (c.phase == CG_PHASE_MRM_DECEL && e->phase == CG_PHASE_VERIFY) {
        commit_mrm(e, now);
    } else if (c.phase == CG_PHASE_CANCEL && cg_phase_committed(e->phase)) {
        e->hazards_latched = true;
        set_phase(e, CG_PHASE_CANCEL, now);
        LOG(e, "CANCEL -> driver control, hazards on");
    } else if (!cg_phase_committed(e->phase) && c.phase <= CG_PHASE_VERIFY) {
        set_phase(e, c.phase, now);
    }
    /* In the MRM phases the SDM echoes the ECU's phase: only the lease is renewed. */
}

void ecu_on_frame(ecu_t *e, uint16_t id, const uint8_t data[8], uint32_t now_ms)
{
    if (id == CG_ID_KEYX_SDM) {
        on_keyx(e, data, now_ms);
        return;
    }
    if (id != CG_ID_CMD && id != CG_ID_DETECT && id != CG_ID_SYNC) {
        return; /* not a CabinGuard frame for the ECU */
    }
    if (!authentic(e, id, data, now_ms)) {
        return;
    }
    if (id == CG_ID_SYNC) {
        if (e->resync_req) {
            LOG(e, "resynchronised by CG_SYNC");
        }
        e->resync_req = false;
    } else if (id == CG_ID_DETECT) {
        cg_detect_t d;
        if (cg_detect_unpack(data, &d)) {
            e->have_detect = true;
            e->det_state = d.state;
            e->det_t = now_ms;
        }
    } else {
        on_cmd(e, data, now_ms);
    }
}

/* ---------------------------------------------------------------- actuation */

static bool blink(const ecu_t *e, uint32_t now)
{
    return ((now / e->cfg.blink_half_ms) % 2u) == 0u;
}

static bool horn_pattern(const ecu_t *e, uint32_t t)
{
    uint32_t p = t % e->cfg.horn_period_ms;
    uint32_t b = e->cfg.horn_burst_ms, g = e->cfg.horn_gap_ms;
    return p < b || (p >= b + g && p < 2u * b + g);
}

/** Gentle differential steering for a front-wheel-drive car with a rear caster:
    left = base + diff, right = base - diff, each kept in [min_wheel_pwm, 255] so the
    inner wheel never stops (no pivot turns). */
static void wheels(const ecu_t *e, int16_t base, int16_t diff, ecu_out_t *out)
{
    int16_t lo = (int16_t)e->cfg.min_wheel_pwm;
    int16_t l = (int16_t)(base + diff), r = (int16_t)(base - diff);
    out->pwm_left = l < lo ? lo : l > 255 ? 255 : l;
    out->pwm_right = r < lo ? lo : r > 255 ? 255 : r;
}

/** The road is black: ir_* = "this sensor sees the road". A sensor that sees the light floor
    means the car is leaving the road on that side: steer back toward the other side. */
static void lane_keep(const ecu_t *e, const ecu_in_t *in, int16_t base, ecu_out_t *out)
{
    int16_t d = 0;
    if (!in->ir_left && in->ir_right) {
        d = (int16_t)e->cfg.steer_pwm; /* leaving on the left: steer right */
    } else if (!in->ir_right && in->ir_left) {
        d = (int16_t)-e->cfg.steer_pwm; /* leaving on the right: steer left */
    }
    wheels(e, base, d, out);
}

static void to_standstill(ecu_t *e, cg_stop_t where, uint32_t now, const char *msg)
{
    e->stop = where;
    e->t_stop = now;
    e->speed_milli = 0;
    e->pos = POS_DONE;
    LOG(e, msg);
    set_phase(e, CG_PHASE_STANDSTILL, now);
}

static void positioning(ecu_t *e, const ecu_in_t *in, ecu_out_t *out)
{
    uint32_t now = in->now_ms;
    if (e->pos == POS_CHECK) {
        lane_keep(e, in, e->cfg.creep_pwm, out);
        if (!e->pullover) {
            to_standstill(e, CG_STOP_CENTERED, now, "pull-over not permitted -> stop in lane");
            return;
        }
        if (in->side_cm < 0) {
            e->faults |= CG_FAULT_PERCEPTION;
            to_standstill(e, CG_STOP_CENTERED, now, "shoulder sensor fault -> stop in lane");
            return;
        }
        e->clear_count = (in->side_cm >= (int16_t)e->cfg.shoulder_clear_cm)
                             ? (uint8_t)(e->clear_count + (e->clear_count < 255u))
                             : 0u;
        if (e->clear_count >= e->cfg.shoulder_clear_n) {
            e->pos = POS_SHIFT;
            e->t_pos = now;
            e->t_offroad = 0;
            LOG(e, "shoulder clear -> right indicator, moving to shoulder");
        } else if (now - e->t_pos > e->cfg.shoulder_wait_ms) {
            to_standstill(e, CG_STOP_CENTERED, now, "shoulder occupied -> stop in lane");
        }
        return;
    }
    /* POS_SHIFT: turn gently right until both sensors are off the black road (on the
       light shoulder) for offroad_confirm_ms, then stop. */
    if (!in->ir_left && !in->ir_right) {
        if (e->t_offroad == 0) {
            e->t_offroad = now ? now : 1u;
        } else if (now - e->t_offroad >= e->cfg.offroad_confirm_ms) {
            to_standstill(e, CG_STOP_SHOULDER, now, "left the road -> stop on shoulder");
            return;
        }
    } else {
        e->t_offroad = 0;
    }
    if (in->side_cm < 0) {
        e->faults |= CG_FAULT_PERCEPTION;
        to_standstill(e, CG_STOP_RIGHT_EDGE, now, "shoulder sensor fault during move -> stop");
        return;
    }
    if (in->side_cm < (int16_t)e->cfg.shoulder_clear_cm) {
        to_standstill(e, CG_STOP_RIGHT_EDGE, now, "shoulder occupied during move -> stop");
        return;
    }
    if (now - e->t_pos > e->cfg.shift_timeout_ms) {
        e->faults |= CG_FAULT_LINE;
        to_standstill(e, CG_STOP_RIGHT_EDGE, now, "road edge not found -> stop");
        return;
    }
    wheels(e, (int16_t)e->cfg.creep_pwm, (int16_t)e->cfg.shift_pwm, out);
}

static void link_supervision(ecu_t *e, uint32_t now)
{
    bool missing = e->session && cg_rx_missing(&e->rx, now);
    if (missing && !e->missing_logged && e->phase != CG_PHASE_IDLE) {
        LOG(e, "SDM stream missing");
    }
    e->missing_logged = missing;
    if (missing) {
        e->faults |= CG_FAULT_SDM_MISSING;
    } else {
        e->faults &= (uint8_t)~CG_FAULT_SDM_MISSING;
    }

    if (!cg_lease_expired(&e->lease, now)) {
        e->faults &= (uint8_t)~CG_FAULT_LEASE;
        return;
    }
    switch (cg_on_link_loss(e->phase)) {
    case CG_LOSS_DRIVER_CONTROL: {
        char ago[24];
        e->faults |= CG_FAULT_LEASE;
        LOG(e, "lease expired -> driver control");
        snprintf(ago, sizeof ago, "%lu", (unsigned long)(now - e->lease.t_renew));
        logf_(e, "last command %s ms before", ago);
        set_phase(e, CG_PHASE_IDLE, now);
        break;
    }
    case CG_LOSS_COMPLETE_STOP:
        if (!e->lease_logged) {
            LOG(e, "lease expired after commit -> stop completes");
            e->lease_logged = true;
        }
        break;
    default:
        break;
    }
}

void ecu_step(ecu_t *e, const ecu_in_t *in, ecu_out_t *out)
{
    uint32_t now = in->now_ms;
    uint32_t dt = now - e->t_step;
    e->t_step = now;
    memset(out, 0, sizeof *out);

    link_supervision(e, now);

    if (in->override_ && !e->override_ && (cg_phase_committed(e->phase))) {
        e->override_ = true;
        e->hazards_latched = true;
        LOG(e, "driver override -> driver control, hazards on");
        set_phase(e, CG_PHASE_CANCEL, now);
    }

    bool indicator = false;
    bool horn_allowed = e->acoustic && !e->degraded;
    switch (e->phase) {
    case CG_PHASE_MRM_DECEL: {
        uint32_t t = now - e->t_phase;
        if (t < e->cfg.spinup_ms) {
            e->speed_milli = (int32_t)e->cfg.cruise_pwm * 1000 * (int32_t)t / (int32_t)e->cfg.spinup_ms;
        } else if (!e->spun_up) {
            e->speed_milli = (int32_t)e->cfg.cruise_pwm * 1000;
            e->spun_up = true;
        } else {
            e->speed_milli -= (int32_t)e->cfg.decel_pwm_per_s * (int32_t)dt; /* PWM/s x ms = milli-PWM */
            if (e->speed_milli <= (int32_t)e->cfg.creep_pwm * 1000) {
                e->speed_milli = (int32_t)e->cfg.creep_pwm * 1000;
                e->pos = POS_CHECK;
                e->t_pos = now;
                e->clear_count = 0;
                set_phase(e, CG_PHASE_POSITIONING, now);
            }
        }
        lane_keep(e, in, (int16_t)(e->speed_milli / 1000), out);
        if (!in->ir_left && !in->ir_right) { /* both off the road: lane lost */
            e->faults |= CG_FAULT_LINE;
        }
        break;
    }
    case CG_PHASE_POSITIONING:
        positioning(e, in, out);
        indicator = (e->pos == POS_SHIFT);
        break;
    case CG_PHASE_STANDSTILL:
        out->brake = true;
        horn_allowed = horn_allowed && (now - e->t_stop < e->cfg.horn_standstill_ms);
        break;
    case CG_PHASE_CANCEL:
        out->brake = true; /* stand-in car: control returned = motors stopped */
        horn_allowed = false;
        break;
    default:
        horn_allowed = false;
        break;
    }

    bool committed = cg_phase_committed(e->phase);
    out->horn = committed && horn_allowed && horn_pattern(e, now - e->t_mrm);
    bool lamp = blink(e, now);
    if (indicator) {
        out->led_right = lamp; /* right LED alone = indicator */
    } else if (e->hazards_latched || (e->cmd_hazards && !cg_lease_expired(&e->lease, now))) {
        out->led_left = lamp;
        out->led_right = lamp;
    }

    if (e->session && now - e->t_status >= CG_PERIOD_STATUS_MS) {
        cg_ecu_status_t s;
        uint8_t p[3], f[8];
        e->t_status = now;
        ecu_status(e, &s);
        cg_status_pack(&s, p);
        cg_frame_seal(&e->key, CG_ID_ECU_STATUS, p, cg_tx_next(&e->tx_fv), f);
        push(e, CG_ID_ECU_STATUS, f);
    } else if (!e->session && now - e->t_hello >= e->cfg.hello_ms) {
        uint8_t f[8];
        e->t_hello = now;
        cg_kx_ecu_hello(f);
        push(e, CG_ID_KEYX_ECU, f);
    }
    e->cmd_hazards = e->cmd_hazards && !cg_lease_expired(&e->lease, now);
}

void ecu_status(const ecu_t *e, cg_ecu_status_t *s)
{
    memset(s, 0, sizeof *s);
    s->phase = e->phase;
    s->override_ = e->override_;
    s->standstill = e->phase == CG_PHASE_STANDSTILL;
    s->hazards = e->hazards_latched || e->cmd_hazards;
    s->resync_req = e->resync_req;
    s->faults = (uint8_t)(e->faults | (e->session ? 0u : CG_FAULT_NO_SESSION));
    s->stop = e->stop;
    s->horn = e->acoustic && cg_phase_committed(e->phase);
    s->parked = e->phase == CG_PHASE_STANDSTILL;
    s->doors_unlocked = e->phase == CG_PHASE_STANDSTILL;
    s->cmd_rejected = e->cmd_rejected;
}
