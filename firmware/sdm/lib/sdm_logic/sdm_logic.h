/**
 * @file sdm_logic.h
 * @brief Safety Decision Module logic (sensor ESP32), independent of the hardware.
 *
 * The Raspberry Pi only proposes (event, state s0..s4, confidence, signs). The SDM:
 *  - applies the policy gate (fused probability >= 0.70 to verify, >= 0.90 for an
 *    emergency, not for the collapse rule; uncertain output never escalates past s3);
 *  - runs the verification itself: it triggers each prompt, scores the double squeeze
 *    from its own grip sensors, and takes only the speech verdict from the Pi, so the
 *    Pi alone can never produce FAIL+FAIL;
 *  - owns the safety state s0..s6 and alone issues authenticated CAN commands.
 *
 * Safety states: s0 idle, s1 watch, s2 advisory, s3 verify, s4 verify after collapse,
 * s5 impaired but responsive, s6 emergency (minimum-risk manoeuvre).
 */
#ifndef SDM_LOGIC_H
#define SDM_LOGIC_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "cabinguard.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Prompt identifiers (audio files on the SDM flash, see docs/PROMPTS). */
typedef enum {
    SDM_PROMPT_NONE = 0,
    SDM_PROMPT_ADVISORY = 1,         /**< "You seem impaired. Please stop safely." */
    SDM_PROMPT_ADVISORY_GLUCOSE = 2, /**< advisory + "Check your glucose." */
    SDM_PROMPT_VERIFY = 3,           /**< "Squeeze the wheel twice and repeat your sentence." */
    SDM_PROMPT_VERIFY_LOUD = 4,      /**< same, louder */
    SDM_PROMPT_SECURITY = 5          /**< "Safety system fault. Please stop safely." */
} sdm_prompt_t;

/** Tuning values (sdm_config.h on the board). */
typedef struct {
    uint8_t gate_verify_pct;      /**< 70 */
    uint8_t gate_emergency_pct;   /**< 90 */
    uint16_t pi_timeout_ms;       /**< proposal older than this -> Pi missing */
    uint16_t prompt_timeout_ms;   /**< prompt not finished -> "not delivered" */
    uint16_t answer_window_ms;    /**< 4000 */
    uint16_t speech_wait_ms;      /**< wait for the Pi's speech verdict after the window */
    uint16_t collapse_hold_ms;    /**< collapse sign held this long after the prompts -> s6 */
    uint32_t advisory_repeat_ms;  /**< repeat advisories in s2 / s5 */
    uint32_t s5_hold_ms;          /**< minimum time after a verification before the next one */
    uint32_t clear_ms;            /**< Pi proposes s0 this long -> leave s5 */
    uint32_t mrm_reprompt_ms;     /**< re-check the driver during the manoeuvre */
    uint16_t sqz_min_delta;       /**< minimum squeeze rise above the resting grip (ADC counts) */
    uint8_t sqz_rel_delta_pct;    /**< or this percentage of the resting grip, whichever is larger */
    uint8_t ai_threshold_pct;     /**< asymmetry index below this = one-sided weakness (50) */
    bool pullover_permitted;      /**< vehicle supports a shoulder stop */
} sdm_cfg_t;

/** Inputs sampled every step. */
typedef struct {
    uint32_t now_ms;
    uint8_t avail_local;     /**< CG_AV_ECG/FSR_L/FSR_R/IMU/GSR bits measured on the SDM */
    bool speaker_ok;
    bool mic_ok;
    bool prompt_done;        /**< the prompt requested earlier has finished */
    bool prompt_delivered;   /**< ... and was actually played */
} sdm_in_t;

/** Outputs of one step. */
typedef struct {
    sdm_prompt_t prompt;     /**< play this prompt now (NONE = nothing new) */
    bool mic_on;             /**< microphone window open (stream audio to the Pi) */
    uint8_t mic_attempt;     /**< attempt number for AUDIO_END */
    bool mic_closed;         /**< the window just closed: send AUDIO_END */
} sdm_out_t;

typedef void (*sdm_log_fn)(void *ctx, const char *line);

typedef enum { VS_IDLE = 0, VS_PROMPT, VS_WINDOW, VS_VERDICT } sdm_vstate_t;

/** Grip-sensor squeeze detector for one hand. */
typedef struct {
    int32_t base;      /**< resting grip, x16 fixed point */
    bool above;
    uint8_t peaks;
    int32_t peak_max;
    int32_t amp_sum;
} sdm_hand_t;

typedef struct {
    uint16_t id;
    uint8_t data[8];
} sdm_frame_t;

#define SDM_OUTBOX 8

typedef struct {
    sdm_cfg_t cfg;
    sdm_log_fn log;
    void *log_ctx;
    uint8_t km[16];

    /* CAN session */
    cg_kx_sdm_t kx;
    bool session;
    cg_cmac_key_t key;
    uint32_t tx_fv;
    cg_rx_t rx_ecu;
    bool ecu_ok;
    cg_ecu_status_t ecu;
    bool degraded;
    bool need_nonce;
    uint32_t t_cmd, t_detect, t_sync;

    /* Pi proposal */
    cg_hl_proposal_t prop;
    uint32_t t_prop;
    bool pi_ok;
    uint32_t t_prop_s0;      /**< since when the Pi proposes s0 */
    bool face_seen;          /**< face sign seen during this event */
    bool face_right;
    uint32_t t_collapse;     /**< collapse sign continuously since */
    bool collapse;

    /* safety state */
    uint8_t state;
    cg_event_t event;
    uint32_t t_state;
    uint32_t t_advisory;
    bool cancel_pending;
    uint32_t t_cancel;
    uint8_t avail;

    /* verification */
    sdm_vstate_t vs;
    uint8_t attempt;         /**< 1 or 2 (1 only during the manoeuvre) */
    uint8_t max_attempts;
    uint32_t t_vs;
    uint8_t res_sqz[3];
    uint8_t res_speech[3];
    bool s_confirm[3];
    uint8_t outcome_pass;    /**< attempts that passed */
    uint8_t outcome_fail;    /**< attempts that failed (incl. S confirmations) */
    bool speech_rx;
    uint8_t speech_res;
    uint32_t t_prompts_done;
    bool verified;           /**< a verification already ran for this event */
    sdm_hand_t hand[2];      /**< 0 = left, 1 = right */
    bool ads_ok;
    uint8_t last_ai_pct;
    uint8_t deficit_side;    /**< 0 none, 1 left, 2 right */
    uint8_t last_sqz;
    uint8_t last_speech;
    bool prompt_busy;

    sdm_frame_t outbox[SDM_OUTBOX];
    uint8_t nout;
} sdm_t;

void sdm_init(sdm_t *s, const sdm_cfg_t *cfg, const uint8_t km[16], sdm_log_fn log, void *log_ctx,
              uint32_t now_ms);

/** Start or restart the key exchange with a fresh random nonce. */
void sdm_begin_keyx(sdm_t *s, const uint8_t nonce[7], uint32_t now_ms);

/** True when the caller must draw a new nonce and call sdm_begin_keyx. */
bool sdm_needs_nonce(const sdm_t *s);

/** Handle a received CAN frame. */
void sdm_on_frame(sdm_t *s, uint16_t id, const uint8_t data[8], uint32_t now_ms);

/** Handle a Pi proposal (host link). */
void sdm_on_proposal(sdm_t *s, const cg_hl_proposal_t *p, uint32_t now_ms);

/** Handle a Pi speech verdict for an attempt. */
void sdm_on_speech(sdm_t *s, uint8_t attempt, uint8_t verdict, uint32_t now_ms);

/** Feed one grip sample pair (ADS1115 counts, ~50 Hz). ok = false on a bus error. */
void sdm_on_grip(sdm_t *s, int32_t left, int32_t right, bool ok);

/** May the Pi record an enrolment sentence now? (only in s0) */
bool sdm_enrol_allowed(const sdm_t *s);

/** Run one step (every 10-20 ms). */
void sdm_step(sdm_t *s, const sdm_in_t *in, sdm_out_t *out);

/** Take the next CAN frame to send. */
bool sdm_pop_frame(sdm_t *s, sdm_frame_t *f);

/** Fill the host-link status for the Pi. */
void sdm_status(const sdm_t *s, cg_hl_status_t *st);

/** Phase commanded for the current state. */
cg_phase_t sdm_phase(const sdm_t *s);

#ifdef __cplusplus
}
#endif
#endif /* SDM_LOGIC_H */
