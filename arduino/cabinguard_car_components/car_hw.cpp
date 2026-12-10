/**
 * @file car_hw.cpp
 * @brief Car hardware drivers; pins and constants come from include/car_config.h.
 */
#include "car_hw.h"

#include "car_config.h"

static volatile uint32_t g_rise_us;
static volatile uint32_t g_width_us;
static volatile bool g_rose;
static volatile bool g_done;
static uint32_t g_ping_ms;
static uint8_t g_misses;
static int16_t g_cm = -1;

static void IRAM_ATTR on_echo()
{
    uint32_t now = micros();
    if (digitalRead(PIN_ECHO) == HIGH) {
        g_rise_us = now;
        g_rose = true;
    } else if (g_rose) {
        g_width_us = now - g_rise_us;
        g_done = true;
    }
}

void car_hw_begin()
{
    const int outs[] = {PIN_IN1, PIN_IN2, PIN_IN3, PIN_IN4, PIN_TRIG, PIN_LED_L, PIN_LED_R, PIN_BUZZ};
    for (int p : outs) {
        pinMode(p, OUTPUT);
        digitalWrite(p, LOW);
    }
    ledcSetup(0, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_BITS);
    ledcSetup(1, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_BITS);
    ledcAttachPin(PIN_ENA, 0);
    ledcAttachPin(PIN_ENB, 1);
    ledcWrite(0, 0);
    ledcWrite(1, 0);
    gpio_set_drive_capability((gpio_num_t)PIN_BUZZ, GPIO_DRIVE_CAP_3);
    pinMode(PIN_ECHO, INPUT);
    attachInterrupt(digitalPinToInterrupt(PIN_ECHO), on_echo, CHANGE);
    pinMode(PIN_IR_L, INPUT);
    pinMode(PIN_IR_R, INPUT);
}

static void motor(uint8_t ch, int in_a, int in_b, int16_t pwm, bool brake, bool invert)
{
    if (brake) {
        digitalWrite(in_a, HIGH);
        digitalWrite(in_b, HIGH);
        ledcWrite(ch, 255);
        return;
    }
    pwm = pwm < 0 ? 0 : pwm > 255 ? 255 : pwm; // the manoeuvre never reverses
    digitalWrite(in_a, invert ? LOW : HIGH);
    digitalWrite(in_b, invert ? HIGH : LOW);
    ledcWrite(ch, (uint32_t)pwm);
}

void car_motors(int16_t left, int16_t right, bool brake)
{
    motor(0, PIN_IN1, PIN_IN2, left, brake, MOTOR_L_INVERT);
    motor(1, PIN_IN3, PIN_IN4, right, brake, MOTOR_R_INVERT);
}

int16_t car_side_cm(uint32_t now_ms)
{
    if (now_ms - g_ping_ms < US_PERIOD_MS) {
        return g_cm;
    }
    if (g_done) {
        uint32_t cm = g_width_us / 58u;
        g_cm = (int16_t)(cm > US_OUT_OF_RANGE_CM ? US_OUT_OF_RANGE_CM : cm);
        g_misses = 0;
    } else if (g_rose) {
        g_cm = US_OUT_OF_RANGE_CM; // echo still high: nothing within range
        g_misses = 0;
    } else if (++g_misses >= US_FAULT_MISSES) {
        g_cm = -1; // echo never rose: wiring or sensor fault
    }
    g_done = false;
    g_rose = false;
    g_ping_ms = now_ms;
    digitalWrite(PIN_TRIG, HIGH);
    delayMicroseconds(10);
    digitalWrite(PIN_TRIG, LOW);
    return g_cm;
}

void car_ir(bool *left, bool *right)
{
    *left = digitalRead(PIN_IR_L) == IR_ON_ROAD_LEVEL;
    *right = digitalRead(PIN_IR_R) == IR_ON_ROAD_LEVEL;
}

void car_lights(bool left, bool right, bool horn)
{
    digitalWrite(PIN_LED_L, left ? HIGH : LOW);
    digitalWrite(PIN_LED_R, right ? HIGH : LOW);
    digitalWrite(PIN_BUZZ, horn ? HIGH : LOW);
}
