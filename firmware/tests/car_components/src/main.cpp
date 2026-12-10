/**
 * @file main.cpp
 * @brief Car component test: MCP2515, IR sensors, HC-SR04, LEDs, buzzer, motors.
 *
 * Put the car on a stand (wheels free) before the motor step. Each check prints
 * "PASS", "FAIL" or "CHECK" (look or listen and confirm yourself). Same drivers and
 * pins as the car firmware (lib/car_hw, include/car_config.h).
 */
#include <Arduino.h>

#include "car_config.h"
#include "car_hw.h"
#include "cg_board.h"

static int g_fail;

static void result(const char *part, bool ok, const char *detail)
{
    Serial.printf("%s %-14s %s\n", ok ? "PASS" : "FAIL", part, detail);
    g_fail += ok ? 0 : 1;
}

static void check(const char *part, const char *what)
{
    Serial.printf("CHECK %-13s %s\n", part, what);
}

static void test_can()
{
    static SPIClass spi(FSPI);
    static MCP2515 mcp(PIN_CAN_CS, CAN_SPI_HZ, &spi);
    bool ok = cgb_can_begin(mcp, spi, PIN_CAN_SCK, PIN_CAN_MISO, PIN_CAN_MOSI, PIN_CAN_CS, CAN_CRYSTAL_MHZ,
                            CAN_BITRATE_KBPS);
    result("MCP2515 SPI", ok, ok ? "controller answers (SPI, SO divider)" : "no answer: check SPI wires, 5 V, SO divider");
    if (!ok) {
        return;
    }
    mcp.setLoopbackMode();
    uint8_t tx[8] = {0xC6, 1, 2, 3, 4, 5, 6, 7}, rx[8];
    uint16_t id = 0;
    bool sent = cgb_can_send(mcp, 0x0A7, tx);
    delay(10);
    bool got = cgb_can_recv(mcp, &id, rx) && id == 0x0A7 && memcmp(tx, rx, 8) == 0;
    result("MCP2515 loop", sent && got, "internal loopback frame");
    result("MCP2515 INT", digitalRead(PIN_CAN_INT) == HIGH, "INT idle high (divider)");
    mcp.setNormalMode();
    Serial.println("INFO listening 3 s on the bus (start the SDM to see its frames)...");
    uint32_t t0 = millis();
    int frames = 0;
    while (millis() - t0 < 3000) {
        if (cgb_can_recv(mcp, &id, rx)) {
            frames++;
        }
    }
    Serial.printf("INFO %d frames received at %d kbit/s\n", frames, CAN_BITRATE_KBPS);
}

static void test_ir()
{
    bool l, r;
    Serial.println("INFO IR: hold the car over the black road, then over the light floor (5 s)");
    bool l_on = false, l_off = false, r_on = false, r_off = false;
    uint32_t t0 = millis();
    while (millis() - t0 < 5000) {
        car_ir(&l, &r);
        l_on |= l;
        l_off |= !l;
        r_on |= r;
        r_off |= !r;
        delay(10);
    }
    result("IR left", l_on && l_off, "saw both black road and light floor (tune the pot if not)");
    result("IR right", r_on && r_off, "saw both black road and light floor (tune the pot if not)");
}

static void test_ultrasonic()
{
    Serial.println("INFO HC-SR04: move a hand 5-50 cm from the right side (3 s)");
    int16_t lo = 1000, hi = -2;
    uint32_t t0 = millis();
    while (millis() - t0 < 3000) {
        int16_t cm = car_side_cm(millis());
        if (cm >= 0) {
            lo = cm < lo ? cm : lo;
            hi = cm > hi ? cm : hi;
        } else {
            hi = hi < -1 ? -1 : hi;
        }
        delay(5);
    }
    char d[64];
    snprintf(d, sizeof d, "range %d..%d cm (-1 = no echo: TRIG/ECHO divider)", lo, hi);
    result("HC-SR04", lo < 1000 && hi >= 0 && hi != lo, d);
}

static void test_lights()
{
    for (int i = 0; i < 6; i++) {
        car_lights(i % 2 == 0, false, false);
        delay(300);
    }
    check("LED left", "amber left blinked 3 times");
    for (int i = 0; i < 6; i++) {
        car_lights(false, i % 2 == 0, false);
        delay(300);
    }
    check("LED right", "amber right blinked 3 times");
    car_lights(false, false, true);
    delay(500);
    car_lights(false, false, false);
    delay(500);
    car_lights(false, false, true);
    delay(500);
    car_lights(false, false, false);
    check("buzzer", "two 0.5 s beeps (horn burst pattern)");
}

static void test_motors()
{
    Serial.println("INFO motors in 3 s: put the car on a stand");
    delay(3000);
    car_motors(MRM_CRUISE_PWM, 0, false);
    delay(1000);
    car_motors(0, 0, true);
    check("motor left", "left wheel turned forward (else set MOTOR_L_INVERT)");
    delay(500);
    car_motors(0, MRM_CRUISE_PWM, false);
    delay(1000);
    car_motors(0, 0, true);
    check("motor right", "right wheel turned forward (else set MOTOR_R_INVERT)");
    delay(500);
    car_motors(MRM_CREEP_PWM, MRM_CREEP_PWM, false);
    delay(1500);
    car_motors(0, 0, true);
    check("motor creep", "both wheels turn at MRM_CREEP_PWM (raise it if they stall)");
    delay(300);
    car_motors(0, 0, false);
}

void setup()
{
    Serial.begin(115200);
    delay(2000);
    Serial.println("== CabinGuard car component test ==");
    car_hw_begin();
    pinMode(PIN_CAN_INT, INPUT);
    test_can();
    test_ir();
    test_ultrasonic();
    test_lights();
    test_motors();
    Serial.printf("== done: %d automatic check(s) failed ==\n", g_fail);
}

void loop() {}
