/**
 * @file sdm_logic.c
 * @brief SDM: policy gate, safety states s0..s6, verification and CAN sender.
 */
#include "sdm_logic.h"

#include <stdio.h>
#include <string.h>

#define FACE_SIDE(s) ((s)->face_right ? 2u : 1u)

static void say(sdm_t *s, const char *line)
{
    if (s->log != NULL) {
        s->log(s->log_ctx, line);
    }
}

static void push(sdm_t *s, uint16_t id, const uint8_t d[8])
{
    if (s->nout < SDM_OUTBOX) {
        s->outbox[s->nout].id = id;
        memcpy(s->outbox[s->nout].data, d, 8);
        s->nout++;
    }
}

bool sdm_pop_frame(sdm_t *s, sdm_frame_t *f)
{
    if (s->nout == 0) {
        return false;
    }
    *f = s->outbox[0];
    memmove(&s->outbox[0], &s->outbox[1], (size_t)(s->nout - 1) * sizeof(sdm_frame_t));
    s->nout--;
    return true;
}

static const char *ch_name(uint8_t r)
{
    return r == CG_CH_PASS ? "PASS" : r == CG_CH_FAIL ? "FAIL" : "INVALID";
}

static const char *evt_name(cg_event_t e)
{
    static const char *const n[] = {"N", "H", "S", "F", "U", "G", "I"};
    return (unsigned)e <= CG_EVT_INDETERMINATE ? n[e] : "?";
}

void sdm_init(sdm_t *s, const sdm_cfg_t *cfg, const uint8_t km[16], sdm_log_fn log, void *log_ctx,
              uint32_t now_ms)
{
    memset(s, 0, sizeof *s);
    s->cfg = *cfg;
    s->log = log;
    s->log_ctx = log_ctx;
    memcpy(s->km, km, 16);
    cg_rx_reset(&s->rx_ecu, now_ms);
    s->need_nonce = true;
    s->t_state = now_ms;
    s->ads_ok = true;
    say(s, "SDM ready");
}

void sdm_begin_keyx(sdm_t *s, const uint8_t nonce[7], uint32_t now_ms)
{
    uint8_t f[8];
    cg_kx_sdm_begin(&s->kx, s->km, nonce, now_ms, f);
    push(s, CG_ID_KEYX_SDM, f);
    s->need_nonce = false;
    say(s, "key exchange started");
}

bool sdm_needs_nonce(const sdm_t *s)
{
    return s->need_nonce;
}

bool sdm_enrol_allowed(const sdm_t *s)
{
    return s->state == 0 && s->vs == VS_IDLE;
}

/* ------------------------------------------------------------------ CAN */

/** Either side latched SECURITY-DEGRADED (the ECU reports its own in CG_ECU_STATUS). */
static bool security_degraded(const sdm_t *s)
{
    return s->degraded || (s->ecu.faults & CG_FAULT_SECURITY) != 0;
}

static void send_sync(sdm_t *s, uint32_t now)
{
    uint8_t f[8];
    cg_sync_seal(&s->key, cg_tx_next(&s->tx_fv), f);
    push(s, CG_ID_SYNC, f);
    s->t_sync = now;
}

void sdm_on_frame(sdm_t *s, uint16_t id, const uint8_t data[8], uint32_t now_ms)
{
    if (id == CG_ID_KEYX_ECU) {
        uint8_t out[8];
        cg_kx_rc_t rc = cg_kx_sdm_rx(&s->kx, data, now_ms, out);
        if (rc == CG_KX_SEND) {
            push(s, CG_ID_KEYX_SDM, out);
        } else if (rc == CG_KX_DONE) {
            if (s->session) {
                cg_cmac_free(&s->key);
            }
            cg_cmac_init(&s->key, s->kx.ks);
            memset(s->kx.ks, 0, sizeof s->kx.ks);
            s->session = true;
            s->tx_fv = 0;
            cg_rx_reset(&s->rx_ecu, now_ms);
            say(s, "session key confirmed");
        } else if (rc == CG_KX_RESTART) {
            s->need_nonce = true;
        } else if (rc == CG_KX_BAD) {
            say(s, "REJECTED key confirmation");
        }
        return;
    }
    if (id != CG_ID_ECU_STATUS || !s->session || cg_kx_sdm_busy(&s->kx)) {
        return;
    }
    bool was = s->rx_ecu.degraded;
    cg_rx_result_t r = cg_rx_accept(&s->rx_ecu, &s->key, id, data, now_ms);
    if (r == CG_RX_OK) {
        cg_ecu_status_t st;
        if (cg_status_unpack(data, &st)) {
            if ((st.faults & CG_FAULT_SECURITY) && !(s->ecu.faults & CG_FAULT_SECURITY)) {
                say(s, "ECU reports SECURITY-DEGRADED -> driver warned");
                s->t_advisory = now_ms - s->cfg.advisory_repeat_ms; /* warn at once */
            }
            s->ecu = st;
            if (st.resync_req && now_ms - s->t_sync >= 200u) {
                send_sync(s, now_ms);
            }
        }
    } else {
        say(s, r == CG_RX_STALE ? "REJECTED stale counter (ECU)" : "REJECTED MAC fail (ECU)");
    }
    if (s->rx_ecu.degraded && !was) {
        s->degraded = true;
        s->t_advisory = now_ms - s->cfg.advisory_repeat_ms; /* warn at once */
        say(s, "SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on");
    }
}

/* ------------------------------------------------------------- Pi input */

void sdm_on_proposal(sdm_t *s, const cg_hl_proposal_t *p, uint32_t now_ms)
{
    if (p->state == 0 && (s->prop.state != 0 || !s->pi_ok)) {
        s->t_prop_s0 = now_ms;
    }
    s->prop = *p;
    s->t_prop = now_ms;
    s->pi_ok = true;
    if (p->signs & CG_SIGN_FACE) {
        s->face_seen = true;
        s->face_right = (p->signs & CG_SIGN_FACE_RIGHT) != 0;
    }
    bool c = (p->signs & CG_SIGN_COLLAPSE) != 0;
    if (c && !s->collapse) {
        s->t_collapse = now_ms;
    }
    s->collapse = c;
}

void sdm_on_speech(sdm_t *s, uint8_t attempt, uint8_t verdict, uint32_t now_ms)
{
    (void)now_ms;
    if ((s->vs == VS_WINDOW || s->vs == VS_VERDICT) && attempt == s->attempt && verdict <= CG_CH_FAIL) {
        s->speech_res = verdict;
        s->speech_rx = true;
    }
}

/* ------------------------------------------------------- squeeze scoring */

void sdm_on_grip(sdm_t *s, int32_t left, int32_t right, bool ok)
{
    s->ads_ok = ok;
    if (!ok) {
        return;
    }
    int32_t v[2] = {left, right};
    for (int h = 0; h < 2; h++) {
        sdm_hand_t *hd = &s->hand[h];
        int32_t x16 = v[h] * 16;
        if (s->vs != VS_WINDOW) {
            hd->base = (hd->base == 0) ? x16 : hd->base + (x16 - hd->base) / 32;
            continue;
        }
        int32_t base = hd->base / 16;
        int32_t thr = (int32_t)s->cfg.sqz_min_delta;
        int32_t rel = base * (int32_t)s->cfg.sqz_rel_delta_pct / 100;
        if (rel > thr) {
            thr = rel;
        }
        int32_t level = v[h] - base;
        if (!hd->above && level >= thr) {
            hd->above = true;
            hd->peak_max = level;
        } else if (hd->above) {
            if (level > hd->peak_max) {
                hd->peak_max = level;
            }
            if (level < thr / 2) {
                hd->above = false;
                hd->peaks++;
                hd->amp_sum += hd->peak_max;
            }
        }
    }
}

static void hands_reset(sdm_t *s)
{
    for (int h = 0; h < 2; h++) {
        s->hand[h].above = false;
        s->hand[h].peaks = 0;
        s->hand[h].peak_max = 0;
        s->hand[h].amp_sum = 0;
    }
}

/** Close the window: returns the squeeze channel result and sets AI / weak side. */
static uint8_t squeeze_result(sdm_t *s, uint8_t avail_local, uint8_t *weak_side)
{
    int32_t amp[2];
    uint8_t peaks_max = 0;
    *weak_side = 0;
    for (int h = 0; h < 2; h++) {
        sdm_hand_t *hd = &s->hand[h];
        if (hd->above) { /* still pressed at the end of the window */
            hd->peaks++;
            hd->amp_sum += hd->peak_max;
            hd->above = false;
        }
        amp[h] = hd->peaks ? hd->amp_sum / hd->peaks : 0;
        if (hd->peaks > peaks_max) {
            peaks_max = hd->peaks;
        }
    }
    if (!s->ads_ok || (avail_local & (CG_AV_FSR_L | CG_AV_FSR_R)) != (CG_AV_FSR_L | CG_AV_FSR_R)) {
        s->last_ai_pct = 0;
        return CG_CH_INVALID;
    }
    int32_t hi = amp[0] > amp[1] ? amp[0] : amp[1];
    int32_t lo = amp[0] > amp[1] ? amp[1] : amp[0];
    s->last_ai_pct = (uint8_t)(hi > 0 ? lo * 100 / hi : 100);
    if (hi >= (int32_t)s->cfg.sqz_min_delta && s->last_ai_pct < s->cfg.ai_threshold_pct) {
        *weak_side = amp[0] < amp[1] ? 1u : 2u;
    }
    return peaks_max >= 2 ? CG_CH_PASS : CG_CH_FAIL;
}

/* ------------------------------------------------------- safety states */

static void set_state(sdm_t *s, uint8_t st, uint32_t now)
{
    char line[64];
    if (st == s->state) {
        return;
    }
    s->state = st;
    s->t_state = now;
    s->t_advisory = now - s->cfg.advisory_repeat_ms; /* advisory states speak at once */
    snprintf(line, sizeof line, "state s%u event %s", (unsigned)st, evt_name(s->event));
    say(s, line);
    if (st == 0) {
        s->face_seen = false;
        s->verified = false;
        s->deficit_side = 0;
        s->event = CG_EVT_NORMAL;
    }
    if (st == 6) {
        s->t_detect = now - CG_PERIOD_DETECT_MS; /* send CG_DETECT(s6) before the command */
        s->t_cmd = now - CG_PERIOD_CMD_MS;
        say(s, s->degraded ? "s6: security degraded -> no actuation, emergency call only"
                           : "s6 EMERGENCY -> MRM requested");
    }
}

static void request_prompt(sdm_t *s, sdm_prompt_t p, sdm_out_t *out)
{
    out->prompt = p;
    s->prompt_busy = true;
}

static void start_verification(sdm_t *s, uint8_t state, bool loud, uint8_t attempts, uint32_t now,
                               sdm_out_t *out)
{
    if (state != s->state) {
        set_state(s, state, now);
    }
    s->vs = VS_PROMPT;
    s->attempt = 1;
    s->max_attempts = attempts;
    s->outcome_pass = 0;
    s->outcome_fail = 0;
    s->t_vs = now;
    request_prompt(s, loud ? SDM_PROMPT_VERIFY_LOUD : SDM_PROMPT_VERIFY, out);
    say(s, "verification: prompt 1");
}

static bool emergency_gate(const sdm_t *s)
{
    if (s->event == CG_EVT_UNRESPONSIVE) {
        return true; /* collapse rule: no model gate */
    }
    return s->pi_ok && !s->prop.uncertain && s->prop.confidence >= s->cfg.gate_emergency_pct;
}

static void decide(sdm_t *s, uint32_t now)
{
    char line[64];
    s->vs = VS_IDLE;
    s->t_prompts_done = now;
    s->verified = true;
    if (s->state == 6) { /* re-check during the manoeuvre */
        if (s->outcome_pass > 0 && s->event != CG_EVT_STROKE) {
            s->cancel_pending = true;
            s->t_cancel = now;
            say(s, "driver responded during MRM -> CANCEL");
        }
        s->t_vs = now;
        return;
    }
    if (s->outcome_fail == s->max_attempts) {
        if (emergency_gate(s)) {
            if (s->event == CG_EVT_STROKE) {
                say(s, "stroke confirmed: one-sided weakness on both attempts");
            }
            set_state(s, 6, now);
        } else {
            snprintf(line, sizeof line, "emergency gate blocked (p=%u%s)", (unsigned)s->prop.confidence,
                     s->prop.uncertain ? ", uncertain" : "");
            say(s, line);
            set_state(s, 2, now);
        }
    } else if (s->outcome_pass > 0) {
        say(s, "driver responsive -> s5");
        set_state(s, 5, now);
    } else if (s->state == 4 && s->collapse) {
        say(s, "verification unavailable, collapse sign held -> waiting");
    } else {
        say(s, "verification unavailable -> advisory only");
        set_state(s, 2, now);
    }
}

static void end_attempt(sdm_t *s, uint8_t sqz, uint8_t speech, uint8_t weak, uint32_t now, sdm_out_t *out)
{
    char line[80];
    bool s_conf = false;
    if (s->event == CG_EVT_STROKE && s->face_seen) {
        s_conf = (sqz != CG_CH_INVALID && weak != 0 && weak == FACE_SIDE(s)) || speech == CG_CH_FAIL;
    }
    if (weak != 0) {
        s->deficit_side = weak;
    }
    s->last_sqz = sqz;
    s->last_speech = speech;
    bool pass = (sqz == CG_CH_PASS || speech == CG_CH_PASS);
    if (s->event == CG_EVT_STROKE) {
        if (s_conf) {
            s->outcome_fail++;
        } else if (pass) {
            s->outcome_pass++;
        }
    } else if (pass) {
        s->outcome_pass++;
    } else if (sqz == CG_CH_FAIL && speech == CG_CH_FAIL) {
        s->outcome_fail++;
    }
    snprintf(line, sizeof line, "attempt %u: squeeze %s speech %s AI %u%s", (unsigned)s->attempt, ch_name(sqz),
             ch_name(speech), (unsigned)s->last_ai_pct,
             weak ? (weak == 1 ? " weak left" : " weak right") : "");
    say(s, line);

    if (s->attempt < s->max_attempts) {
        s->attempt++;
        s->vs = VS_PROMPT;
        s->t_vs = now;
        request_prompt(s, SDM_PROMPT_VERIFY_LOUD, out);
        say(s, "verification: prompt 2 (louder)");
    } else {
        decide(s, now);
    }
}

static void verification_step(sdm_t *s, const sdm_in_t *in, sdm_out_t *out)
{
    uint32_t now = in->now_ms;
    switch (s->vs) {
    case VS_PROMPT:
        if (in->prompt_done || now - s->t_vs > s->cfg.prompt_timeout_ms) {
            if (in->prompt_done && in->prompt_delivered) {
                s->vs = VS_WINDOW;
                s->t_vs = now;
                s->speech_rx = false;
                hands_reset(s);
            } else {
                say(s, "prompt not delivered");
                end_attempt(s, CG_CH_INVALID, CG_CH_INVALID, 0, now, out);
            }
        }
        break;
    case VS_WINDOW:
        out->mic_on = in->mic_ok;
        out->mic_attempt = s->attempt;
        if (now - s->t_vs >= s->cfg.answer_window_ms) {
            out->mic_on = false;
            out->mic_closed = in->mic_ok;
            s->vs = VS_VERDICT;
            s->t_vs = now;
        }
        break;
    case VS_VERDICT:
        if (s->speech_rx || !in->mic_ok || !s->pi_ok || now - s->t_vs >= s->cfg.speech_wait_ms) {
            uint8_t weak = 0;
            uint8_t sqz = squeeze_result(s, in->avail_local, &weak);
            uint8_t sp = (s->speech_rx && in->mic_ok) ? s->speech_res : CG_CH_INVALID;
            end_attempt(s, sqz, sp, weak, now, out);
        }
        break;
    default:
        break;
    }
}

static void escalation_step(sdm_t *s, uint32_t now, sdm_out_t *out)
{
    if (!s->pi_ok) {
        return; /* never escalate on stale data */
    }
    const cg_hl_proposal_t *p = &s->prop;
    cg_event_t ev = (cg_event_t)p->event;
    bool cooldown = s->verified && now - s->t_prompts_done < s->cfg.s5_hold_ms;
    bool can_verify = !cooldown && (s->state <= 2 || s->state == 5);

    if (p->state == 4 && ev == CG_EVT_UNRESPONSIVE && (s->state <= 2 || s->state == 5)) {
        s->event = ev;
        start_verification(s, 4, true, 2, now, out);
    } else if (p->state == 3 && can_verify &&
               (ev == CG_EVT_HYPO || ev == CG_EVT_GRADUAL || ev == CG_EVT_STROKE)) {
        if (p->confidence >= s->cfg.gate_verify_pct) {
            s->event = ev;
            start_verification(s, 3, false, 2, now, out);
        } else if (s->state < 2) {
            s->event = ev;
            set_state(s, 2, now);
            say(s, "verification gate blocked -> advisory");
        }
    } else if (p->state == 2 && s->state <= 1) {
        s->event = ev;
        set_state(s, 2, now);
    } else if (p->state == 1 && s->state == 0) {
        s->event = ev;
        set_state(s, 1, now);
    } else if (p->state == 0 && (s->state == 1 || s->state == 2)) {
        set_state(s, 0, now);
    } else if (p->state == 0 && s->state == 5 && now - s->t_prop_s0 >= s->cfg.clear_ms) {
        set_state(s, 0, now);
    }
}

cg_phase_t sdm_phase(const sdm_t *s)
{
    if (s->cancel_pending) {
        return CG_PHASE_CANCEL;
    }
    switch (s->state) {
    case 6:
        if (cg_phase_committed(s->ecu.phase)) {
            return s->ecu.phase; /* echo the phase the ECU chose */
        }
        return s->degraded ? CG_PHASE_VERIFY : CG_PHASE_MRM_DECEL;
    case 3:
    case 4:
        return CG_PHASE_VERIFY;
    case 2:
    case 5:
        return CG_PHASE_ADVISORY;
    default:
        return CG_PHASE_IDLE;
    }
}

static void can_step(sdm_t *s, uint32_t now)
{
    uint8_t f[8], p[3];
    cg_kx_rc_t rc = cg_kx_sdm_poll(&s->kx, now, f);
    if (rc == CG_KX_SEND) {
        push(s, CG_ID_KEYX_SDM, f);
    } else if (rc == CG_KX_RESTART) {
        s->need_nonce = true;
    }
    s->ecu_ok = s->session && !cg_rx_missing(&s->rx_ecu, now);
    if (!s->session || cg_kx_sdm_busy(&s->kx)) {
        return; /* no authenticated traffic during a handshake */
    }
    if (now - s->t_detect >= CG_PERIOD_DETECT_MS) {
        cg_detect_t d;
        d.event = s->event;
        d.state = s->state;
        d.confidence = s->pi_ok ? s->prop.confidence : 0;
        d.uncertain = !s->pi_ok || s->prop.uncertain;
        d.avail = s->avail;
        cg_detect_pack(&d, p);
        cg_frame_seal(&s->key, CG_ID_DETECT, p, cg_tx_next(&s->tx_fv), f);
        push(s, CG_ID_DETECT, f);
        s->t_detect = now;
    }
    if (now - s->t_cmd >= CG_PERIOD_CMD_MS) {
        cg_cmd_t c;
        c.phase = sdm_phase(s);
        c.hazards = s->state == 6 || security_degraded(s);
        c.event = s->event;
        c.state = s->state;
        c.acoustic = s->state == 6 && !s->prompt_busy;
        c.pullover = s->cfg.pullover_permitted;
        cg_cmd_pack(&c, p);
        cg_frame_seal(&s->key, CG_ID_CMD, p, cg_tx_next(&s->tx_fv), f);
        push(s, CG_ID_CMD, f);
        s->t_cmd = now;
    }
    if (now - s->t_sync >= CG_PERIOD_SYNC_MS) {
        send_sync(s, now);
    }
}

void sdm_step(sdm_t *s, const sdm_in_t *in, sdm_out_t *out)
{
    uint32_t now = in->now_ms;
    memset(out, 0, sizeof *out);
    if (in->prompt_done) {
        s->prompt_busy = false;
    }

    bool pi_ok = s->pi_ok && now - s->t_prop <= s->cfg.pi_timeout_ms;
    if (s->pi_ok && !pi_ok) {
        say(s, "Pi link missing -> no escalation");
    }
    s->pi_ok = pi_ok;
    if (!pi_ok) {
        s->collapse = false;
    }
    s->avail = (uint8_t)((in->avail_local & (CG_AV_ECG | CG_AV_FSR_L | CG_AV_FSR_R | CG_AV_IMU | CG_AV_GSR)) |
                         (pi_ok ? (s->prop.avail & CG_AV_CAMERA) : 0u) | (s->ecu_ok ? CG_AV_CAN : 0u) |
                         ((in->speaker_ok && in->mic_ok) ? CG_AV_AUDIO : 0u));

    if (s->vs != VS_IDLE) {
        verification_step(s, in, out);
    } else if (s->state == 4 && s->collapse && now - s->t_prompts_done >= s->cfg.collapse_hold_ms &&
               now - s->t_collapse >= s->cfg.collapse_hold_ms) {
        say(s, "collapse sign held after prompts -> s6");
        set_state(s, 6, now);
    } else if (s->state == 4 && !s->collapse) {
        say(s, "collapse sign gone -> advisory");
        set_state(s, 2, now);
    } else if (s->state == 6) {
        if (s->event != CG_EVT_STROKE && !s->cancel_pending && cg_phase_committed(s->ecu.phase) &&
            now - s->t_vs >= s->cfg.mrm_reprompt_ms) {
            start_verification(s, 6, true, 1, now, out);
        }
    } else {
        escalation_step(s, now, out);
    }

    if (s->cancel_pending && (s->ecu.phase == CG_PHASE_CANCEL || now - s->t_cancel > 1000u)) {
        s->cancel_pending = false;
        set_state(s, 5, now);
    }

    if (out->prompt == SDM_PROMPT_NONE && !s->prompt_busy && s->vs == VS_IDLE) {
        if (security_degraded(s) && s->state != 6 && now - s->t_advisory >= s->cfg.advisory_repeat_ms) {
            request_prompt(s, SDM_PROMPT_SECURITY, out);
            s->t_advisory = now;
        } else if ((s->state == 2 || s->state == 5) && now - s->t_advisory >= s->cfg.advisory_repeat_ms) {
            bool glucose = s->event == CG_EVT_HYPO || s->event == CG_EVT_GRADUAL;
            request_prompt(s, glucose ? SDM_PROMPT_ADVISORY_GLUCOSE : SDM_PROMPT_ADVISORY, out);
            s->t_advisory = now;
        }
    }
    can_step(s, now);
}

void sdm_status(const sdm_t *s, cg_hl_status_t *st)
{
    memset(st, 0, sizeof *st);
    st->state = s->state;
    st->event = (uint8_t)s->event;
    st->phase = (uint8_t)sdm_phase(s);
    st->attempt = s->vs != VS_IDLE ? s->attempt : 0;
    cg_status_pack(&s->ecu, st->ecu);
    st->flags = (uint8_t)((s->session ? 1u : 0u) | (s->degraded ? 2u : 0u) | (s->ecu_ok ? 4u : 0u) |
                          (s->vs != VS_IDLE ? 8u : 0u));
    st->mac_fails = (uint8_t)(s->rx_ecu.mac_fails > 255u ? 255u : s->rx_ecu.mac_fails);
    st->deficit_side = s->deficit_side;
    st->squeeze_ai = s->last_ai_pct;
    st->squeeze = s->last_sqz;
    st->speech = s->last_speech;
}
