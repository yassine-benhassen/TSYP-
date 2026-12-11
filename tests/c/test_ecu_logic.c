/**
 * @file test_ecu_logic.c
 * @brief Native tests of the car ECU logic: key exchange, s6 gate, adjacent phases,
 *        lease and commit rule, shoulder check, horn pattern, SECURITY-DEGRADED, override.
 */
#include "cg_test.h"
#include "ecu_logic.h"

#define MAXLOG 64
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

static uint8_t g_rng;
static void det_rng(uint8_t *out, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        out[i] = g_rng++;
    }
}

static const ecu_cfg_t CFG = {
    .cruise_pwm = 200, .spinup_ms = 400, .decel_pwm_per_s = 40, .creep_pwm = 120, .steer_pwm = 40, .min_wheel_pwm = 90,
    .shift_pwm = 50, .shoulder_clear_cm = 30, .shoulder_clear_n = 3, .shoulder_wait_ms = 5000,
    .shift_timeout_ms = 6000, .offroad_confirm_ms = 100, .horn_burst_ms = 500, .horn_gap_ms = 500,
    .horn_period_ms = 5000, .horn_standstill_ms = 30000, .blink_half_ms = 400, .hello_ms = 500,
};

static const uint8_t KM[16] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16};

/** Test double of the SDM side of the bus. */
typedef struct {
    cg_cmac_key_t key;
    uint32_t fv;
} sdm_sim_t;

static void flush(ecu_t *e, sdm_sim_t *s, cg_kx_sdm_t *kx, uint32_t now, bool *done)
{
    ecu_frame_t f;
    uint8_t out[8];
    while (ecu_pop_frame(e, &f)) {
        if (f.id != CG_ID_KEYX_ECU || kx == NULL) {
            continue;
        }
        cg_kx_rc_t rc = cg_kx_sdm_rx(kx, f.data, now, out);
        if (rc == CG_KX_SEND) {
            ecu_on_frame(e, CG_ID_KEYX_SDM, out, now);
        } else if (rc == CG_KX_DONE) {
            cg_cmac_init(&s->key, kx->ks);
            s->fv = 0;
            *done = true;
        }
    }
}

static void connect(ecu_t *e, sdm_sim_t *s, uint32_t now)
{
    cg_kx_sdm_t kx;
    uint8_t nonce[7] = {9, 9, 9, 9, 9, 9, 9}, out[8];
    bool done = false;
    cg_kx_sdm_begin(&kx, KM, nonce, now, out);
    ecu_on_frame(e, CG_ID_KEYX_SDM, out, now);
    for (int i = 0; i < 4 && !done; i++) {
        flush(e, s, &kx, now, &done);
    }
    CHECK(done);
}

static void send_cmd(ecu_t *e, sdm_sim_t *s, cg_phase_t ph, uint8_t state, bool pull, uint32_t now)
{
    cg_cmd_t c = {ph, ph >= CG_PHASE_MRM_DECEL, CG_EVT_STROKE, state, true, pull};
    uint8_t p[3], f[8];
    cg_cmd_pack(&c, p);
    cg_frame_seal(&s->key, CG_ID_CMD, p, cg_tx_next(&s->fv), f);
    ecu_on_frame(e, CG_ID_CMD, f, now);
}

static void send_detect(ecu_t *e, sdm_sim_t *s, uint8_t state, uint32_t now)
{
    cg_detect_t d = {CG_EVT_STROKE, state, 95, false, 0xFF};
    uint8_t p[3], f[8];
    cg_detect_pack(&d, p);
    cg_frame_seal(&s->key, CG_ID_DETECT, p, cg_tx_next(&s->fv), f);
    ecu_on_frame(e, CG_ID_DETECT, f, now);
}

/** Run the ECU for ms milliseconds in 20 ms steps, refreshing the SDM stream if s != NULL. */
static void run(ecu_t *e, sdm_sim_t *s, cg_phase_t ph, ecu_in_t *in, uint32_t *now, uint32_t ms,
                ecu_out_t *out)
{
    for (uint32_t t = 0; t < ms; t += 20) {
        *now += 20;
        in->now_ms = *now;
        if (s != NULL && (*now % 100u) == 0u) {
            send_detect(e, s, 6, *now);
            send_cmd(e, s, ph, 6, true, *now);
        }
        ecu_step(e, in, out);
        ecu_frame_t f;
        while (ecu_pop_frame(e, &f)) {
        }
    }
}

static void reset(ecu_t *e, sdm_sim_t *s, uint32_t *now)
{
    g_nlog = 0;
    *now = 1000;
    ecu_init(e, &CFG, KM, cap_log, NULL, det_rng, *now);
    memset(s, 0, sizeof *s);
}

static void enter_mrm(ecu_t *e, sdm_sim_t *s, uint32_t *now)
{
    connect(e, s, *now);
    send_cmd(e, s, CG_PHASE_VERIFY, 3, true, *now);
    CHECK_EQ(e->phase, CG_PHASE_VERIFY);
    send_detect(e, s, 6, *now);
    send_cmd(e, s, CG_PHASE_MRM_DECEL, 6, true, *now);
    CHECK_EQ(e->phase, CG_PHASE_MRM_DECEL);
    CHECK(saw("s6 -> MRM: hazards on, decelerating"));
}

static void test_no_session_and_hello(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    ecu_in_t in = {now, true, true, 100, false};
    ecu_out_t out;
    ecu_step(&e, &in, &out);
    ecu_frame_t f;
    CHECK(ecu_pop_frame(&e, &f));
    CHECK_EQ(f.id, CG_ID_KEYX_ECU);
    CHECK_EQ(f.data[0], CG_KX_T_ECU_HELLO);
    uint8_t junk[8] = {0};
    ecu_on_frame(&e, CG_ID_CMD, junk, now);
    CHECK(saw("REJECTED no session"));
    cg_ecu_status_t st;
    ecu_status(&e, &st);
    CHECK(st.faults & CG_FAULT_NO_SESSION);
}

static void test_stroke_shoulder_stop(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    ecu_in_t in = {now, true, true, 100, false};
    ecu_out_t out;

    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 400, &out);
    CHECK(out.pwm_left > 150 && out.pwm_right > 150);
    /* lane keeping on the black road: left sensor off the road -> steer right, gently */
    in.ir_left = false;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 20, &out);
    CHECK(out.pwm_left > out.pwm_right);
    CHECK(out.pwm_right >= 90);
    in.ir_left = true;
    in.ir_right = false;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 20, &out);
    CHECK(out.pwm_right > out.pwm_left);
    in.ir_right = true;

    /* 200 -> 120 at 40 PWM/s takes 2 s */
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 2100, &out);
    CHECK_EQ(e.phase, CG_PHASE_POSITIONING);

    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 100, &out);
    CHECK(saw("shoulder clear -> right indicator, moving to shoulder"));
    CHECK(out.pwm_left > out.pwm_right);
    /* indicator: right LED alone */
    bool right_only = false;
    for (int i = 0; i < 50; i++) {
        run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 20, &out);
        if (out.led_right && !out.led_left) {
            right_only = true;
        }
        CHECK(!out.led_left);
    }
    CHECK(right_only);
    /* the inner (right) wheel keeps spinning during the turn */
    CHECK(out.pwm_right >= 90);
    /* one sensor leaves the road: not yet the shoulder */
    in.ir_right = false;
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 300, &out);
    CHECK_EQ(e.phase, CG_PHASE_POSITIONING);
    /* both sensors off the road, but only briefly (< 100 ms): still moving */
    in.ir_left = false;
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 60, &out);
    in.ir_left = true;
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 20, &out);
    CHECK_EQ(e.phase, CG_PHASE_POSITIONING);
    /* both off the road for 100 ms: on the shoulder */
    in.ir_left = false;
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 140, &out);
    CHECK_EQ(e.phase, CG_PHASE_STANDSTILL);
    CHECK_EQ(e.stop, CG_STOP_SHOULDER);
    CHECK(saw("left the road -> stop on shoulder"));
    run(&e, &s, CG_PHASE_STANDSTILL, &in, &now, 400, &out);
    CHECK(out.brake);
    CHECK_EQ(out.pwm_left, 0);
    bool hazard = false;
    for (int i = 0; i < 40; i++) {
        run(&e, &s, CG_PHASE_STANDSTILL, &in, &now, 20, &out);
        hazard = hazard || (out.led_left && out.led_right);
    }
    CHECK(hazard);
    cg_ecu_status_t st;
    ecu_status(&e, &st);
    CHECK(st.parked && st.standstill && st.hazards);
    CHECK_EQ(st.stop, CG_STOP_SHOULDER);
    /* horn stops after horn_standstill_ms */
    run(&e, &s, CG_PHASE_STANDSTILL, &in, &now, 31000, &out);
    bool horn = false;
    for (int i = 0; i < 300; i++) {
        run(&e, &s, CG_PHASE_STANDSTILL, &in, &now, 20, &out);
        horn = horn || out.horn;
    }
    CHECK(!horn);
}

static void test_shoulder_occupied_and_fault(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    ecu_in_t in = {now, true, true, 10, false}; /* something 10 cm to the right */
    ecu_out_t out;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 2600, &out);
    CHECK_EQ(e.phase, CG_PHASE_POSITIONING);
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 4600, &out); /* 4.8 s into the 5 s wait */
    CHECK_EQ(e.phase, CG_PHASE_POSITIONING);
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 400, &out);
    CHECK_EQ(e.phase, CG_PHASE_STANDSTILL);
    CHECK_EQ(e.stop, CG_STOP_CENTERED);
    CHECK(saw("shoulder occupied -> stop in lane"));

    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    in.side_cm = -1;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 2700, &out);
    CHECK_EQ(e.phase, CG_PHASE_STANDSTILL);
    CHECK_EQ(e.stop, CG_STOP_CENTERED);
    CHECK(saw("shoulder sensor fault -> stop in lane"));

    /* fault while already moving to the shoulder: stop at once */
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    in.side_cm = 100;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 2600, &out);
    CHECK_EQ(e.pos, POS_SHIFT);
    in.side_cm = -1;
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 40, &out);
    CHECK_EQ(e.phase, CG_PHASE_STANDSTILL);
    CHECK_EQ(e.stop, CG_STOP_RIGHT_EDGE);
    CHECK(saw("shoulder sensor fault during move -> stop"));

    /* the road edge is never found: stop with the line fault */
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    in.side_cm = 100;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 2600, &out);
    run(&e, &s, CG_PHASE_POSITIONING, &in, &now, 6200, &out);
    CHECK_EQ(e.phase, CG_PHASE_STANDSTILL);
    CHECK(saw("road edge not found -> stop"));
    CHECK(e.faults & CG_FAULT_LINE);
}

static void test_gates_and_phase_rule(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    connect(&e, &s, now);
    send_detect(&e, &s, 6, now);
    send_cmd(&e, &s, CG_PHASE_MRM_DECEL, 6, true, now);
    CHECK_EQ(e.phase, CG_PHASE_IDLE);
    CHECK(saw("REJECTED phase jump IDLE->MRM_DECEL"));

    send_cmd(&e, &s, CG_PHASE_VERIFY, 3, true, now);
    send_detect(&e, &s, 3, now); /* not s6 */
    send_cmd(&e, &s, CG_PHASE_MRM_DECEL, 6, true, now);
    CHECK_EQ(e.phase, CG_PHASE_VERIFY);
    CHECK(saw("REJECTED MRM: no fresh s6 detect"));

    send_detect(&e, &s, 6, now);
    send_cmd(&e, &s, CG_PHASE_MRM_DECEL, 6, true, now + 301); /* detect now 301 ms old */
    CHECK_EQ(e.phase, CG_PHASE_VERIFY);
}

static void test_lease_and_commit(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    connect(&e, &s, now);
    send_cmd(&e, &s, CG_PHASE_VERIFY, 3, true, now);
    ecu_in_t in = {now, true, true, 100, false};
    ecu_out_t out;
    run(&e, NULL, CG_PHASE_VERIFY, &in, &now, 300, &out);
    CHECK_EQ(e.phase, CG_PHASE_VERIFY);
    run(&e, NULL, CG_PHASE_VERIFY, &in, &now, 20, &out);
    CHECK_EQ(e.phase, CG_PHASE_IDLE);
    CHECK(saw("lease expired -> driver control"));
    CHECK(saw("last command 320 ms before"));

    /* after commit: SDM silent, the stop still completes */
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    in.side_cm = 100;
    run(&e, NULL, CG_PHASE_MRM_DECEL, &in, &now, 3000, &out);
    CHECK(saw("lease expired after commit -> stop completes"));
    CHECK(e.phase == CG_PHASE_POSITIONING || e.phase == CG_PHASE_STANDSTILL);
    in.ir_left = false;
    in.ir_right = false;
    run(&e, NULL, CG_PHASE_MRM_DECEL, &in, &now, 200, &out);
    CHECK_EQ(e.phase, CG_PHASE_STANDSTILL);
}

static void test_attacks(void)
{
    ecu_t e;
    sdm_sim_t s, attacker;
    uint32_t now;
    reset(&e, &s, &now);
    connect(&e, &s, now);

    /* replay a captured frame */
    cg_cmd_t c = {CG_PHASE_VERIFY, false, CG_EVT_STROKE, 3, false, false};
    uint8_t p[3], f[8];
    cg_cmd_pack(&c, p);
    cg_frame_seal(&s.key, CG_ID_CMD, p, cg_tx_next(&s.fv), f);
    ecu_on_frame(&e, CG_ID_CMD, f, now);
    ecu_on_frame(&e, CG_ID_CMD, f, now + 5);
    CHECK(saw("REJECTED stale counter"));

    /* forgeries with a wrong key: the 8th MAC failure degrades */
    uint8_t wrong[16];
    memset(wrong, 0xEE, sizeof wrong);
    cg_cmac_init(&attacker.key, wrong);
    attacker.fv = s.fv;
    for (int i = 0; i < (int)CG_MAC_FAIL_LIMIT; i++) {
        send_cmd(&e, &attacker, CG_PHASE_VERIFY, 3, true, now + 10);
    }
    CHECK(saw("REJECTED MAC fail"));
    CHECK(saw("SECURITY-DEGRADED: 8 MAC failures, no new actuation, hazards on"));
    CHECK(e.degraded);
    CHECK(e.resync_req);

    /* legitimate frames still authenticate, but no MRM is accepted */
    s.fv = e.rx.fv_last;
    send_cmd(&e, &s, CG_PHASE_VERIFY, 3, true, now + 20);
    CHECK_EQ(e.phase, CG_PHASE_VERIFY);
    send_detect(&e, &s, 6, now + 20);
    send_cmd(&e, &s, CG_PHASE_MRM_DECEL, 6, true, now + 20);
    CHECK_EQ(e.phase, CG_PHASE_VERIFY);
    CHECK(saw("REJECTED MRM: security degraded"));

    /* CG_SYNC resynchronises the counter upward */
    uint8_t sy[8];
    s.fv += 100;
    cg_sync_seal(&s.key, s.fv, sy);
    ecu_on_frame(&e, CG_ID_SYNC, sy, now + 30);
    CHECK(saw("resynchronised by CG_SYNC"));
    CHECK(!e.resync_req);
    CHECK_EQ(e.rx.fv_last, s.fv);
}

static void test_override_and_cancel(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    ecu_in_t in = {now, true, true, 100, true};
    ecu_out_t out;
    run(&e, &s, CG_PHASE_MRM_DECEL, &in, &now, 40, &out);
    CHECK_EQ(e.phase, CG_PHASE_CANCEL);
    CHECK(saw("driver override -> driver control, hazards on"));
    CHECK(out.brake);

    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    send_cmd(&e, &s, CG_PHASE_CANCEL, 5, false, now);
    CHECK_EQ(e.phase, CG_PHASE_CANCEL);
    CHECK(saw("CANCEL -> driver control, hazards on"));
}

static void test_horn_pattern(void)
{
    ecu_t e;
    sdm_sim_t s;
    uint32_t now;
    reset(&e, &s, &now);
    enter_mrm(&e, &s, &now);
    uint32_t t0 = e.t_phase;
    ecu_in_t in = {now, true, true, 100, false};
    ecu_out_t out;
    int on_ms = 0;
    for (uint32_t t = 0; t < 5000; t += 20) {
        now = t0 + t;
        in.now_ms = now;
        if (t % 100 == 0) {
            send_detect(&e, &s, 6, now);
            send_cmd(&e, &s, cg_phase_committed(e.phase) ? e.phase : CG_PHASE_MRM_DECEL, 6, true, now);
        }
        ecu_step(&e, &in, &out);
        ecu_frame_t f;
        while (ecu_pop_frame(&e, &f)) {
        }
        if (out.horn) {
            on_ms += 20;
            CHECK(t < 500 || (t >= 1000 && t < 1500));
        }
    }
    CHECK_EQ(on_ms, 1000); /* two 0.5 s bursts per 5 s */
}

void test_ecu_logic(void)
{
    test_no_session_and_hello();
    test_stroke_shoulder_stop();
    test_shoulder_occupied_and_fault();
    test_gates_and_phase_rule();
    test_lease_and_commit();
    test_attacks();
    test_override_and_cancel();
    test_horn_pattern();
}
