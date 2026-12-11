/**
 * @file main.cpp
 * @brief Car ECU firmware: hardware I/O around ecu_logic (pins in include/car_config.h).
 *
 * Every decision is taken in lib/ecu_logic (tested natively); this file only reads the
 * sensors, drives motors, lights and buzzer (lib/car_hw), and moves CAN frames.
 *
 * USB serial input: the line "OVERRIDE" simulates a deliberate driver override
 * (the stand-in car has no accelerator or steering sensor; see docs/ASSUMPTIONS.md).
 */
#include <Arduino.h>

#include "car_hw.h"
#include "cg_board.h"
#include "cg_master_key.h"
#include "car_config.h"
#include "ecu_logic.h"

static SPIClass g_spi(FSPI);
static MCP2515 g_can(PIN_CAN_CS, CAN_SPI_HZ, &g_spi);
static ecu_t g_ecu;
static bool g_can_ok;
static bool g_override;

static void serial_input()
{
    static char buf[16];
    static uint8_t n;
    while (Serial.available() > 0) {
        char c = (char)Serial.read();
        if (c == '\n' || c == '\r') {
            buf[n] = '\0';
            if (strcmp(buf, "OVERRIDE") == 0) {
                g_override = true;
                cgb_log(nullptr, "simulated driver input: OVERRIDE");
            }
            n = 0;
        } else if (n < sizeof buf - 1) {
            buf[n++] = c;
        }
    }
}

void setup()
{
    Serial.begin(SERIAL_BAUD);
    bool wdt_reset = cgb_watchdog_begin(WATCHDOG_S);
    cgb_random_begin();
    car_hw_begin();
    pinMode(PIN_CAN_INT, INPUT);
    g_can_ok = cgb_can_begin(g_can, g_spi, PIN_CAN_SCK, PIN_CAN_MISO, PIN_CAN_MOSI, PIN_CAN_CS,
                             CAN_CRYSTAL_MHZ, CAN_BITRATE_KBPS);
    if (g_can_ok) {
        cgb_can_filter_cabinguard(g_can);
    } else {
        cgb_log(nullptr, "CAN controller not responding");
    }

    static const ecu_cfg_t cfg = {
        MRM_CRUISE_PWM,     MRM_SPINUP_MS,     MRM_DECEL_PWM_PER_S, MRM_CREEP_PWM,    MRM_STEER_PWM,
        MRM_MIN_WHEEL_PWM,  MRM_SHIFT_PWM,     SHOULDER_CLEAR_CM,   SHOULDER_CLEAR_N, SHOULDER_WAIT_MS,
        SHIFT_TIMEOUT_MS,   OFFROAD_CONFIRM_MS, HORN_BURST_MS,      HORN_GAP_MS,      HORN_PERIOD_MS,
        HORN_STANDSTILL_MS,
        BLINK_HALF_MS,   HELLO_MS,
    };
    static const uint8_t km[16] = CG_MASTER_KEY_BYTES;
    ecu_init(&g_ecu, &cfg, km, cgb_log, nullptr, cgb_random, millis());
    if (wdt_reset) {
        cgb_log(nullptr, "restarted by watchdog");
    }
}

void loop()
{
    static uint32_t t_ctrl;
    uint32_t now = millis();
    cgb_watchdog_feed();

    uint16_t id;
    uint8_t data[8];
    while (g_can_ok && cgb_can_recv(g_can, &id, data)) {
        ecu_on_frame(&g_ecu, id, data, millis());
    }
    serial_input();
    int16_t side_cm = car_side_cm(now);

    if (now - t_ctrl >= CONTROL_PERIOD_MS) {
        t_ctrl = now;
        ecu_in_t in;
        in.now_ms = now;
        car_ir(&in.ir_left, &in.ir_right);
        in.side_cm = side_cm;
        in.override_ = g_override;
        ecu_out_t out;
        ecu_step(&g_ecu, &in, &out);
        car_motors(out.pwm_left, out.pwm_right, out.brake);
        car_lights(out.led_left, out.led_right, out.horn);

        ecu_frame_t f;
        while (ecu_pop_frame(&g_ecu, &f)) {
            if (!g_can_ok || !cgb_can_send(g_can, f.id, f.data)) {
                break; // TX busy: the next status frame follows in 100 ms
            }
        }
    }
}
