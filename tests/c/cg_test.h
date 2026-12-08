/**
 * @file cg_test.h
 * @brief Minimal test harness for the native C tests (no external framework).
 */
#ifndef CG_TEST_H
#define CG_TEST_H

#include <stdio.h>
#include <string.h>

extern int cg_test_failures;
extern int cg_test_checks;

#define CHECK(cond)                                                                    \
    do {                                                                               \
        cg_test_checks++;                                                              \
        if (!(cond)) {                                                                 \
            cg_test_failures++;                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);            \
        }                                                                              \
    } while (0)

#define CHECK_EQ(a, b) CHECK((a) == (b))
#define CHECK_MEM(a, b, n) CHECK(memcmp((a), (b), (n)) == 0)

/** Parse a hex string into bytes; returns the number of bytes written. */
size_t cg_hex(const char *hex, unsigned char *out);

/* Test groups, one per source file. */
void test_cmac(void);
void test_frames(void);
void test_fresh(void);
void test_keyx(void);
void test_phase(void);
void test_hostlink(void);
void test_ecu_logic(void);
void test_sdm_logic(void);

#endif /* CG_TEST_H */
