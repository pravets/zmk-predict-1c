/* Host-side smoke test for the firmware port: reads "os prefix_len" then the
 * symbol stream from stdin and prints the completion result. */
#include <stdio.h>
#include <stdlib.h>

#include "rp1c.h"

int main(void) {
    int os = 0, prefix_len = 0, after_dot = 0;
    unsigned prefix_upper = 0;
    if (scanf("%d %d %u %d", &os, &prefix_len, &prefix_upper, &after_dot) != 4) {
        return 2;
    }
    uint8_t seq[256];
    int n = 0, sym = 0;
    while (scanf("%d", &sym) == 1 && n < 256) {
        seq[n++] = (uint8_t)sym;
    }
    if (prefix_len <= 0 || prefix_len > n) {
        return 2;
    }
    if (!rp_init() || !rp_dict_init()) {
        printf("init-fail\n");
        return 1;
    }
    for (int i = 0; i < n; ++i) {
        rp_next(seq[i]);
    }
    uint8_t out[RP_SUFFIX_MAX];
    uint32_t up = 0;
    unsigned r = rp_complete(seq + (n - prefix_len), prefix_upper, (uint8_t)prefix_len,
                             (uint8_t)os, after_dot != 0, rp_scores(), out, &up, NULL);
    printf("%u", r);
    for (unsigned i = 0; i < r; ++i) {
        printf(" %u", out[i]);
    }
    printf(" | %u\n", up);
    return 0;
}
