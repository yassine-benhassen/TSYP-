/**
 * @file ecu_logic.h
 * @brief Car ECU decision logic, independent of the hardware (unit-tested natively).
 *
 * States (cg_phase_t): DRIVE (= IDLE), ADVISORY, VERIFY, MRM_DECEL, POSITIONING,
 * STANDSTILL, CANCEL. The ECU accepts only authenticated, fresh, adjacent-phase
 * commands; it decelerates only on a fresh authenticated s6 detection; before the
 * commit a lost lease returns control to the driver, after it the stop completes.
 *
 * The 2WD car does not drive in DRIVE: it only demonstrates the reaction. At the
 * commit it spins up to a configured speed that stands for the vehicle's speed and
 * then runs the minimum-risk manoeuvre.
 */
#ifndef ECU_LOGIC_H
#define ECU_LOGIC_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "cabinguard.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Tuning values (filled from car_config.h on the board, from the tests natively). */
typedef struct {
    uint8_t cruise_pwm;          /**< speed the car stands in for at s6 (0..255) */
    uint16_t spinup_ms;          /**< time to reach cruise_pwm from rest */
    uint16_t decel_pwm_per_s;    /**< gentle deceleration ramp */
    uint8_t creep_pwm;           /**< speed for positioning */
    uint8_t steer_pwm;           /**< wheel-speed difference for lane keeping */
    uint8_t min_wheel_pwm;       /**< no wheel below this while moving (FWD car: gentle turns) */
    uint8_t shift_pwm;           /**< wheel-speed difference for the move onto the shoulder */
    uint16_t shoulder_clear_cm;  /**< side distance above which the shoulder is clear */
    uint8_t shoulder_clear_n;    /**< consecutive clear readings required */
    uint16_t shoulder_wait_ms;   /**< occupied longer than this -> stop in lane */
    uint16_t shift_timeout_ms;   /**< road edge not found within this -> stop */
    uint16_t offroad_confirm_ms; /**< both sensors off the road this long = on the shoulder */
    uint16_t horn_burst_ms;      /**< one burst */
    uint16_t horn_gap_ms;        /**< pause between the two bursts */
    uint16_t horn_period_ms;     /**< two bursts every period */
    uint16_t horn_standstill_ms; /**< horn time after the stop */
    uint16_t blink_half_ms;      /**< hazard/indicator half period */
    uint16_t hello_ms;           /**< HELLO period while there is no session */
} ecu_cfg_t;

/** Inputs sampled every step. */
typedef struct {
    uint32_t now_ms;
    bool ir_left;     /**< left TCRT5000 sees the black road */
    bool ir_right;    /**< right TCRT5000 sees the black road */
    int16_t side_cm;  /**< HC-SR04 side distance; -1 = sensor fault */
    bool override_;   /**< driver override (simulated input, see docs) */
} ecu_in_t;

/** Actuator outputs of one step. */
typedef struct {
    int16_t pwm_left;  /**< 0..255 forward */
    int16_t pwm_right;
    bool brake;        /**< active motor brake */
    bool led_left;
    bool led_right;
    bool horn;
} ecu_out_t;

/** Positioning sub-steps. */
typedef enum { POS_CHECK = 0, POS_SHIFT, POS_DONE } ecu_pos_t;

typedef void (*ecu_log_fn)(void *ctx, const char *line);
typedef void (*ecu_rng_fn)(uint8_t *out, size_t n);

typedef struct {
    uint16_t id;
    uint8_t data[8];
} ecu_frame_t;

#define ECU_OUTBOX 6

typedef struct {
    ecu_cfg_t cfg;
    ecu_log_fn log;
    void *log_ctx;
    ecu_rng_fn rng;

    cg_kx_ecu_t kx;
    cg_cmac_key_t key;
    bool session;
    cg_rx_t rx;
    uint32_t tx_fv;
    bool missing_logged;

    cg_lease_t lease;
    bool lease_logged;
    bool have_detect;
    uint8_t det_state;
    uint32_t det_t;
    bool acoustic;
    bool pullover;
    bool cmd_hazards;

    cg_phase_t phase;
    uint32_t t_phase;
    uint32_t t_mrm;        /**< start of the manoeuvre (horn pattern anchor) */
    int32_t speed_milli;   /**< current PWM x 1000 */
    bool spun_up;
    ecu_pos_t pos;
    uint32_t t_pos;
    uint8_t clear_count;
    uint32_t t_offroad;    /**< since when both sensors are off the road (0 = not) */
    cg_stop_t stop;
    uint32_t t_stop;

    bool hazards_latched;
    bool degraded;
    bool override_;
    bool resync_req;
    bool cmd_rejected;
    uint8_t faults;

    uint32_t t_step;
    uint32_t t_status;
    uint32_t t_hello;
    ecu_frame_t outbox[ECU_OUTBOX];
    uint8_t nout;
} ecu_t;

/** Initialise; km is the 16-byte master key shared with the SDM. */
void ecu_init(ecu_t *e, const ecu_cfg_t *cfg, const uint8_t km[16], ecu_log_fn log, void *log_ctx,
              ecu_rng_fn rng, uint32_t now_ms);

/** Handle one received CAN frame (8 data bytes). */
void ecu_on_frame(ecu_t *e, uint16_t id, const uint8_t data[8], uint32_t now_ms);

/** Run one control step (call every 10-20 ms). */
void ecu_step(ecu_t *e, const ecu_in_t *in, ecu_out_t *out);

/** Take the next frame to transmit; false if none. */
bool ecu_pop_frame(ecu_t *e, ecu_frame_t *f);

/** Current CG_ECU_STATUS content. */
void ecu_status(const ecu_t *e, cg_ecu_status_t *s);

#ifdef __cplusplus
}
#endif
#endif /* ECU_LOGIC_H */
