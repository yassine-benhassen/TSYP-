/**
 * @file test_main.c
 * @brief Runs every native C test group and reports the result.
 */
#include <ctype.h>

#include "cg_test.h"

int cg_test_failures = 0;
int cg_test_checks = 0;

size_t cg_hex(const char *hex, unsigned char *out)
{
    size_t n = 0;
    int hi = -1;
    for (; *hex; hex++) {
        if (!isxdigit((unsigned char)*hex)) {
            continue;
        }
        int v = isdigit((unsigned char)*hex) ? *hex - '0' : (tolower((unsigned char)*hex) - 'a' + 10);
        if (hi < 0) {
            hi = v;
        } else {
            out[n++] = (unsigned char)((hi << 4) | v);
            hi = -1;
        }
    }
    return n;
}

int main(void)
{
    test_cmac();
    test_frames();
    test_fresh();
    test_keyx();
    test_phase();
    test_hostlink();
    test_ecu_logic();
    test_sdm_logic();
    printf("%d checks, %d failures\n", cg_test_checks, cg_test_failures);
    return cg_test_failures == 0 ? 0 : 1;
}
