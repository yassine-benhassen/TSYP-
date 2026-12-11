/**
 * @file test_sdm_logic.c
 * @brief Native tests of the SDM logic, and end-to-end runs of SDM + ECU logic over a
 *        simulated CAN bus (stroke stop, gates, hypoglycemia, collapse, cancel).
 */
#include "cg_test.h"
#include "ecu_logic.h"
#include "sdm_logic.h"

#define MAXLOG 160
static char g_log[MAXLOG][96];
static int g_nlog;

static void cap_log(void *ctx, const char *line)
{
    (void)ctx;
    if (g_nlog < MAXLOG) {
        strncpy(g_log[g_nlog++], line, 95);
    }
}

static int saw(const char *line)
{
    for (int i = 0; i < g_nlog; i++) {
        if (strcmp(g_log[i], line) == 0) {
            return 1;
        }
    }
    return 0;
}

static uint8_t g_rng = 0x40;
static void det_rng(uint8_t *out, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        out[i] = g_rng++;
    }
}

static const uint8_t KM[16] = {0xA0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15};

static const sdm_cfg_t SCFG = {
    .gate_verify_pct = 70, .gate_emergency_pct = 90, .pi_timeout_ms = 500, .prompt_timeout_ms = 6000,
    .answer_window_ms = 4000, .speech_wait_ms = 1500, .collapse_hold_ms = 10000,
    .advisory_repeat_ms = 60000, .s5_hold_ms = 60000, .clear_ms = 30000, .mrm_reprompt_ms = 10000,
    .sqz_min_delta = 1500, .sqz_rel_delta_pct = 25, .ai_threshold_pct = 50, .pullover_permitted = true,
};

static const ecu_cfg_t ECFG = {
    .cruise_pwm = 200, .spinup_ms = 400, .decel_pwm_per_s = 40, .creep_pwm = 120, .steer_pwm = 40, .min_wheel_pwm = 90,
    .shift_pwm = 50, .shoulder_clear_cm = 30, .shoulder_clear_n = 3, .shoulder_wait_ms = 5000,
    .shift_timeout_ms = 6000, .offroad_confirm_ms = 100, .horn_burst_ms = 500, .horn_gap_ms = 500,
    .horn_period_ms = 5000, .horn_standstill_ms = 30000, .blink_half_ms = 400, .hello_ms = 500,
};

/** What the simulated driver does with the hands during an answer window. */
typedef enum { HANDS_NONE, HANDS_BOTH, HANDS_RIGHT_ONLY } hands_t;

typedef struct {
    sdm_t sdm;
    ecu_t ecu;
    uint32_t now;
    cg_hl_proposal_t prop;    /**< what the Pi proposes every 100 ms */
    bool pi_alive;
    hands_t hands;
    uint8_t speech;           /**< verdict the Pi returns (CG_CH_*), 0xFF = never answers */
    bool prompt_works;
    bool fsr_ok;
    uint32_t prompt_end;      /**< simulated playback end, 0 = idle */
    uint8_t prompts_played;
    int side_cm;
    bool off_road;            /**< both IR sensors see the light floor (car on the shoulder) */
    bool drop_bus;            /**< SDM frames do not reach the ECU */
} sim_t;

static void sim_init(sim_t *w)
{
    memset(w, 0, sizeof *w);
    g_nlog = 0;
    w->now = 1000;
    sdm_init(&w->sdm, &SCFG, KM, cap_log, NULL, w->now);
    ecu_init(&w->ecu, &ECFG, KM, cap_log, NULL, det_rng, w->now);
    w->pi_alive = true;
    w->speech = 0xFF;
    w->prompt_works = true;
    w->fsr_ok = true;
    w->side_cm = 100;
}

static void bus(sim_t *w)
{
    sdm_frame_t sf;
    ecu_frame_t ef;
    for (int round = 0; round < 3; round++) {
        while (sdm_pop_frame(&w->sdm, &sf)) {
            if (!w->drop_bus) {
                ecu_on_frame(&w->ecu, sf.id, sf.data, w->now);
            }
        }
        while (ecu_pop_frame(&w->ecu, &ef)) {
            sdm_on_frame(&w->sdm, ef.id, ef.data, w->now);
        }
    }
}

/** Grip level of one hand at time t inside an answer window (two squeezes at 1 s and 2 s). */
static int32_t grip(const sim_t *w, int hand, bool window, uint32_t t_in_window)
{
    bool on_wheel = !(w->hands == HANDS_RIGHT_ONLY && hand == 0);
    int32_t base = on_wheel ? 8000 : 50;
    if (!window || w->hands == HANDS_NONE || !on_wheel) {
        return base;
    }
    bool sq = (t_in_window > 1000 && t_in_window < 1400) || (t_in_window > 2000 && t_in_window < 2400);
    return sq ? base + 9000 : base;
}

static void sim_run(sim_t *w, uint32_t ms)
{
    for (uint32_t t = 0; t < ms; t += 20) {
        w->now += 20;
        if (sdm_needs_nonce(&w->sdm)) {
            uint8_t n[7];
            det_rng(n, sizeof n);
            sdm_begin_keyx(&w->sdm, n, w->now);
        }
        if (w->pi_alive && w->now % 100 == 0) {
            w->prop.seq++;
            sdm_on_proposal(&w->sdm, &w->prop, w->now);
        }
        bool window = w->sdm.vs == VS_WINDOW;
        uint32_t tw = w->now - w->sdm.t_vs;
        sdm_on_grip(&w->sdm, grip(w, 0, window, tw), grip(w, 1, window, tw), w->fsr_ok);

        sdm_in_t in = {0};
        in.now_ms = w->now;
        in.avail_local = (uint8_t)(CG_AV_ECG | CG_AV_IMU | CG_AV_GSR | (w->fsr_ok ? CG_AV_FSR_L | CG_AV_FSR_R : 0));
        in.speaker_ok = true;
        in.mic_ok = true;
        if (w->prompt_end != 0 && w->now >= w->prompt_end) {
            in.prompt_done = true;
            in.prompt_delivered = w->prompt_works;
            w->prompt_end = 0;
        }
        sdm_out_t out;
        sdm_step(&w->sdm, &in, &out);
        if (out.prompt != SDM_PROMPT_NONE) {
            w->prompt_end = w->now + 1500;
            w->prompts_played++;
        }
        if (out.mic_closed && w->speech != 0xFF) {
            sdm_on_speech(&w->sdm, out.mic_attempt, w->speech, w->now);
        }

        ecu_in_t ei = {w->now, !w->off_road, !w->off_road, (int16_t)w->side_cm, false};
        ecu_out_t eo;
        ecu_step(&w->ecu, &ei, &eo);
        bus(w);
    }
}

static void propose(sim_t *w, cg_event_t ev, uint8_t state, uint8_t conf, uint8_t signs)
{
    w->prop.event = (uint8_t)ev;
    w->prop.state = state;
    w->prop.confidence = conf;
    w->prop.signs = signs;
    w->prop.avail = CG_AV_CAMERA;
}

static void test_session_and_idle(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    CHECK(w.sdm.session);
    CHECK(w.ecu.session);
    CHECK(saw("session key confirmed"));
    CHECK_EQ(w.sdm.state, 0);
    CHECK_EQ(w.ecu.phase, CG_PHASE_IDLE);
    CHECK(w.sdm.ecu_ok);
    CHECK(!w.ecu.rx.mac_fails);
}

static void test_stroke_end_to_end(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    /* acted stroke: left mouth droop + left hand off the wheel */
    propose(&w, CG_EVT_STROKE, 3, 95, CG_SIGN_FACE);
    w.hands = HANDS_RIGHT_ONLY;
    w.speech = CG_CH_INVALID;
    sim_run(&w, 300);
    CHECK_EQ(w.sdm.state, 3);
    CHECK_EQ(w.ecu.phase, CG_PHASE_VERIFY);
    sim_run(&w, 16000);
    CHECK(saw("attempt 1: squeeze PASS speech INVALID AI 0 weak left"));
    CHECK(saw("attempt 2: squeeze PASS speech INVALID AI 0 weak left"));
    CHECK(saw("stroke confirmed: one-sided weakness on both attempts"));
    CHECK_EQ(w.sdm.state, 6);
    CHECK_EQ(w.sdm.deficit_side, 1);
    CHECK(saw("s6 -> MRM: hazards on, decelerating"));
    CHECK(cg_phase_committed(w.ecu.phase));
    /* the car completes the stop on the shoulder */
    sim_run(&w, 3000);
    CHECK_EQ(w.ecu.phase, CG_PHASE_POSITIONING);
    w.off_road = true; /* the car reaches the light floor beside the road */
    sim_run(&w, 200);
    CHECK_EQ(w.ecu.phase, CG_PHASE_STANDSTILL);
    CHECK_EQ(w.ecu.stop, CG_STOP_SHOULDER);
    sim_run(&w, 300);
    CHECK_EQ(w.sdm.ecu.phase, CG_PHASE_STANDSTILL); /* SDM sees the ECU status */
    CHECK_EQ(sdm_phase(&w.sdm), CG_PHASE_STANDSTILL);
    /* no reprompt cancels a stroke manoeuvre */
    CHECK(!saw("driver responded during MRM -> CANCEL"));
}

static void test_stroke_symmetric_squeeze(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_STROKE, 3, 95, CG_SIGN_FACE);
    w.hands = HANDS_BOTH;
    sim_run(&w, 16000);
    CHECK(saw("driver responsive -> s5"));
    CHECK_EQ(w.sdm.state, 5);
    CHECK_EQ(w.ecu.phase, CG_PHASE_ADVISORY);
}

static void test_stroke_weak_side_mismatch(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    /* droop on the right, but the left hand is weak: not the same side -> no S confirmation */
    propose(&w, CG_EVT_STROKE, 3, 95, CG_SIGN_FACE | CG_SIGN_FACE_RIGHT);
    w.hands = HANDS_RIGHT_ONLY;
    sim_run(&w, 16000);
    CHECK_EQ(w.sdm.state, 5);
}

static void test_gates(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_STROKE, 3, 60, CG_SIGN_FACE);
    sim_run(&w, 500);
    CHECK_EQ(w.sdm.state, 2);
    CHECK(saw("verification gate blocked -> advisory"));
    CHECK(w.prompts_played >= 1); /* advisory spoken */

    /* uncertain output stops at s3: failed verification but no emergency */
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.prop.uncertain = 1;
    w.hands = HANDS_NONE;
    w.speech = CG_CH_FAIL;
    sim_run(&w, 16000);
    CHECK(saw("emergency gate blocked (p=95, uncertain)"));
    CHECK(w.sdm.state != 6);
    CHECK(!cg_phase_committed(w.ecu.phase));
}

static void test_hypo_paths(void)
{
    sim_t w;
    /* both channels valid and failing on both attempts -> s6 */
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, CG_SIGN_STEER | CG_SIGN_EYE);
    w.hands = HANDS_NONE;
    w.speech = CG_CH_FAIL;
    sim_run(&w, 16000);
    CHECK(saw("attempt 1: squeeze FAIL speech FAIL AI 100"));
    CHECK_EQ(w.sdm.state, 6);
    CHECK(cg_phase_committed(w.ecu.phase));

    /* the Pi alone cannot produce FAIL+FAIL: speech FAIL but a valid squeeze passes */
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.hands = HANDS_BOTH;
    w.speech = CG_CH_FAIL;
    sim_run(&w, 16000);
    CHECK_EQ(w.sdm.state, 5);

    /* speech unavailable and no squeeze: unavailable, never failed */
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.hands = HANDS_NONE;
    w.speech = 0xFF;
    sim_run(&w, 16000);
    CHECK(saw("verification unavailable -> advisory only"));
    CHECK_EQ(w.sdm.state, 2);
    uint8_t played = w.prompts_played;
    sim_run(&w, 30000); /* cool-down: no new verification within 60 s */
    CHECK_EQ(w.sdm.state, 2);
    CHECK_EQ(w.prompts_played, played);

    /* grip sensors faulty: squeeze INVALID, never FAIL */
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.fsr_ok = false;
    w.speech = CG_CH_FAIL;
    sim_run(&w, 16000);
    CHECK(saw("attempt 1: squeeze INVALID speech FAIL AI 0"));
    CHECK_EQ(w.sdm.state, 2);

    /* prompt not delivered: both channels INVALID */
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.prompt_works = false;
    w.speech = CG_CH_FAIL;
    sim_run(&w, 16000);
    CHECK(saw("prompt not delivered"));
    CHECK_EQ(w.sdm.state, 2);
}

static void test_pi_missing(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_STROKE, 2, 95, 0);
    sim_run(&w, 300);
    CHECK_EQ(w.sdm.state, 2);
    w.pi_alive = false;
    sim_run(&w, 700);
    CHECK(saw("Pi link missing -> no escalation"));
    propose(&w, CG_EVT_STROKE, 3, 99, CG_SIGN_FACE); /* never delivered */
    sim_run(&w, 2000);
    CHECK_EQ(w.sdm.state, 2);
    CHECK(!(w.sdm.avail & CG_AV_CAMERA));
}

static void test_collapse_rule(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_UNRESPONSIVE, 4, 40, CG_SIGN_COLLAPSE);
    w.hands = HANDS_NONE;
    w.speech = 0xFF; /* speech unavailable: attempts are unavailable, not failed */
    sim_run(&w, 15000);
    CHECK(saw("verification unavailable, collapse sign held -> waiting"));
    CHECK_EQ(w.sdm.state, 4);
    sim_run(&w, 10500);
    CHECK(saw("collapse sign held after prompts -> s6"));
    CHECK_EQ(w.sdm.state, 6);
    CHECK(cg_phase_committed(w.ecu.phase));
}

static void test_mrm_cancel_and_link_loss(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.hands = HANDS_NONE;
    w.speech = CG_CH_FAIL;
    w.side_cm = 10; /* shoulder occupied: keeps the car busy positioning */
    sim_run(&w, 16000);
    CHECK_EQ(w.sdm.state, 6);
    /* the driver recovers and answers the prompt repeated during the manoeuvre */
    w.hands = HANDS_BOTH;
    w.speech = CG_CH_PASS;
    sim_run(&w, 12000);
    CHECK(saw("driver responded during MRM -> CANCEL"));
    CHECK(saw("CANCEL -> driver control, hazards on"));
    CHECK_EQ(w.sdm.state, 5);

    /* SDM link lost after the commit: the ECU completes the stop (side sensor faulty -> in lane) */
    sim_init(&w);
    w.side_cm = -1;
    sim_run(&w, 500);
    propose(&w, CG_EVT_HYPO, 3, 95, 0);
    w.hands = HANDS_NONE;
    w.speech = CG_CH_FAIL;
    sim_run(&w, 15000);
    CHECK(cg_phase_committed(w.ecu.phase));
    w.drop_bus = true;
    sim_run(&w, 5000);
    CHECK(saw("lease expired after commit -> stop completes"));
    CHECK_EQ(w.ecu.phase, CG_PHASE_STANDSTILL);
    CHECK_EQ(w.ecu.stop, CG_STOP_CENTERED);
}

static void test_ecu_degraded_warns_driver(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 500);
    /* an attacker without the key forges 8 commands: the ECU degrades */
    uint8_t wrong[16];
    memset(wrong, 0x5C, sizeof wrong);
    cg_cmac_key_t k;
    cg_cmac_init(&k, wrong);
    cg_cmd_t c = {CG_PHASE_MRM_DECEL, true, CG_EVT_STROKE, 6, true, true};
    uint8_t p[3], f[8];
    cg_cmd_pack(&c, p);
    for (uint32_t i = 1; i <= CG_MAC_FAIL_LIMIT; i++) {
        cg_frame_seal(&k, CG_ID_CMD, p, w.ecu.rx.fv_last + i, f);
        ecu_on_frame(&w.ecu, CG_ID_CMD, f, w.now);
    }
    cg_cmac_free(&k);
    CHECK(w.ecu.degraded);
    uint8_t before = w.prompts_played;
    sim_run(&w, 400);
    CHECK(saw("ECU reports SECURITY-DEGRADED -> driver warned"));
    CHECK(w.prompts_played > before); /* security prompt */
    CHECK_EQ(w.ecu.phase, CG_PHASE_IDLE);
}

static void test_enrol_and_status(void)
{
    sim_t w;
    sim_init(&w);
    sim_run(&w, 300);
    CHECK(sdm_enrol_allowed(&w.sdm));
    propose(&w, CG_EVT_STROKE, 3, 95, CG_SIGN_FACE);
    sim_run(&w, 200);
    CHECK(!sdm_enrol_allowed(&w.sdm));
    cg_hl_status_t st;
    sdm_status(&w.sdm, &st);
    CHECK_EQ(st.state, 3);
    CHECK(st.flags & 1u);
    CHECK(st.flags & 8u);
}

void test_sdm_logic(void)
{
    test_session_and_idle();
    test_stroke_end_to_end();
    test_stroke_symmetric_squeeze();
    test_stroke_weak_side_mismatch();
    test_gates();
    test_hypo_paths();
    test_pi_missing();
    test_collapse_rule();
    test_mrm_cancel_and_link_loss();
    test_ecu_degraded_warns_driver();
    test_enrol_and_status();
}
