/**
 * @file main.cpp
 * @brief Car ECU firmware: hardware I/O around ecu_logic (pins in include/config.h).
 *
 * Every decision is taken in lib/ecu_logic (tested natively); this file only reads the
 * sensors, drives motors, lights and buzzer, and moves CAN frames.
 *
 * USB serial input: the line "OVERRIDE" simulates a deliberate driver override
 * (the stand-in car has no accelerator or steering sensor; see docs/ASSUMPTIONS.md).
 */
#include <Arduino.h>

#include "cg_board.h"
#include "cg_master_key.h"
#include "config.h"
#include "ecu_logic.h"

static SPIClass g_spi(FSPI);
static MCP2515 g_can(PIN_CAN_CS, CAN_SPI_HZ, &g_spi);
static ecu_t g_ecu;
static bool g_can_ok;
static bool g_override;

// ---- HC-SR04: non-blocking ping, echo timed by interrupt
static volatile uint32_t g_echo_rise_us;
static volatile uint32_t g_echo_width_us;
static volatile bool g_echo_done;
static volatile bool g_echo_rose;
static uint32_t g_ping_ms;
static uint8_t g_misses;
static int16_t g_side_cm = -1;

static void IRAM_ATTR on_echo()
{
    uint32_t now = micros();
    if (digitalRead(PIN_ECHO) == HIGH) {
        g_echo_rise_us = now;
        g_echo_rose = true;
    } else if (g_echo_rose) {
        g_echo_width_us = now - g_echo_rise_us;
        g_echo_done = true;
    }
}

static void ultrasonic_update(uint32_t now_ms)
{
    if (now_ms - g_ping_ms < US_PERIOD_MS) {
        return;
    }
    // evaluate the previous ping
    if (g_echo_done) {
        uint32_t cm = g_echo_width_us / 58u;
        g_side_cm = (int16_t)(cm > US_OUT_OF_RANGE_CM ? US_OUT_OF_RANGE_CM : cm);
        g_misses = 0;
    } else if (!g_echo_rose || now_ms - g_ping_ms > US_NO_ECHO_MS) {
        // echo never rose: wiring or sensor fault; a long high pulse means "nothing in range"
        if (g_echo_rose) {
            g_side_cm = US_OUT_OF_RANGE_CM;
            g_misses = 0;
        } else if (++g_misses >= US_FAULT_MISSES) {
            g_side_cm = -1;
        }
    }
    g_echo_done = false;
    g_echo_rose = false;
    g_ping_ms = now_ms;
    digitalWrite(PIN_TRIG, HIGH);
    delayMicroseconds(10);
    digitalWrite(PIN_TRIG, LOW);
}

// ---- motors
static void motor(uint8_t ch, int in_a, int in_b, int16_t pwm, bool brake, bool invert)
{
    if (brake) {
        digitalWrite(in_a, HIGH);
        digitalWrite(in_b, HIGH);
        ledcWrite(ch, 255);
        return;
    }
    if (pwm < 0) {
        pwm = 0; // the manoeuvre never reverses
    }
    if (pwm > 255) {
        pwm = 255;
    }
    digitalWrite(in_a, invert ? LOW : HIGH);
    digitalWrite(in_b, invert ? HIGH : LOW);
    ledcWrite(ch, (uint32_t)pwm);
}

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
    cgb_random_begin();

    pinMode(PIN_IN1, OUTPUT);
    pinMode(PIN_IN2, OUTPUT);
    pinMode(PIN_IN3, OUTPUT);
    pinMode(PIN_IN4, OUTPUT);
    ledcSetup(0, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_BITS);
    ledcSetup(1, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_BITS);
    ledcAttachPin(PIN_ENA, 0);
    ledcAttachPin(PIN_ENB, 1);
    motor(0, PIN_IN1, PIN_IN2, 0, false, MOTOR_L_INVERT);
    motor(1, PIN_IN3, PIN_IN4, 0, false, MOTOR_R_INVERT);

    pinMode(PIN_TRIG, OUTPUT);
    pinMode(PIN_ECHO, INPUT);
    attachInterrupt(digitalPinToInterrupt(PIN_ECHO), on_echo, CHANGE);
    pinMode(PIN_IR_L, INPUT);
    pinMode(PIN_IR_R, INPUT);
    pinMode(PIN_LED_L, OUTPUT);
    pinMode(PIN_LED_R, OUTPUT);
    pinMode(PIN_BUZZ, OUTPUT);
    gpio_set_drive_capability((gpio_num_t)PIN_BUZZ, GPIO_DRIVE_CAP_3);
    pinMode(PIN_CAN_INT, INPUT);

    g_can_ok = cgb_can_begin(g_can, g_spi, PIN_CAN_SCK, PIN_CAN_MISO, PIN_CAN_MOSI, PIN_CAN_CS,
                             CAN_CRYSTAL_MHZ, CAN_BITRATE_KBPS);
    if (g_can_ok) {
        cgb_can_filter_cabinguard(g_can);
    } else {
        cgb_log(nullptr, "CAN controller not responding");
    }

    static const ecu_cfg_t cfg = {
        MRM_CRUISE_PWM, MRM_SPINUP_MS,  MRM_DECEL_PWM_PER_S, MRM_CREEP_PWM,     MRM_STEER_PWM,
        MRM_SHIFT_PWM,  SHOULDER_CLEAR_CM, SHOULDER_CLEAR_N, SHOULDER_WAIT_MS,  SHIFT_TIMEOUT_MS,
        CURB_LINE_EDGES, HORN_BURST_MS, HORN_GAP_MS,         HORN_PERIOD_MS,    HORN_STANDSTILL_MS,
        BLINK_HALF_MS,  HELLO_MS,
    };
    static const uint8_t km[16] = CG_MASTER_KEY_BYTES;
    ecu_init(&g_ecu, &cfg, km, cgb_log, nullptr, cgb_random, millis());
}

void loop()
{
    static uint32_t t_ctrl;
    uint32_t now = millis();

    uint16_t id;
    uint8_t data[8];
    while (g_can_ok && cgb_can_recv(g_can, &id, data)) {
        ecu_on_frame(&g_ecu, id, data, millis());
    }
    serial_input();
    ultrasonic_update(now);

    if (now - t_ctrl >= CONTROL_PERIOD_MS) {
        t_ctrl = now;
        ecu_in_t in;
        in.now_ms = now;
        in.ir_left = digitalRead(PIN_IR_L) == IR_ON_TAPE_LEVEL;
        in.ir_right = digitalRead(PIN_IR_R) == IR_ON_TAPE_LEVEL;
        in.side_cm = g_side_cm;
        in.override_ = g_override;
        ecu_out_t out;
        ecu_step(&g_ecu, &in, &out);

        motor(0, PIN_IN1, PIN_IN2, out.pwm_left, out.brake, MOTOR_L_INVERT);
        motor(1, PIN_IN3, PIN_IN4, out.pwm_right, out.brake, MOTOR_R_INVERT);
        digitalWrite(PIN_LED_L, out.led_left ? HIGH : LOW);
        digitalWrite(PIN_LED_R, out.led_right ? HIGH : LOW);
        digitalWrite(PIN_BUZZ, out.horn ? HIGH : LOW);

        ecu_frame_t f;
        while (ecu_pop_frame(&g_ecu, &f)) {
            if (!g_can_ok || !cgb_can_send(g_can, f.id, f.data)) {
                break; // TX busy: the next status frame follows in 100 ms
            }
        }
    }
}
