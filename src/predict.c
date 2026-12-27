/* Model wrapper: keeps the symbol history and exposes log-probabilities. */
#include "rp1c.h"

#include <string.h>

#include "model.h"

/* Leave room for speculative suffix decoding in complete.c: the model window
 * never exceeds MS_CONTEXT - RP_SUFFIX_MAX symbols. When full, rebuild from
 * the newest RP_HISTORY_KEEP symbols plus BOS instead of restarting cold. */
#define RP_WINDOW_MAX (MS_CONTEXT - RP_SUFFIX_MAX)
#define RP_HISTORY_KEEP 32

static float g_logp[RP_SYMBOL_COUNT];
static uint8_t g_history[MS_CONTEXT];
static uint8_t g_history_len;

static void rebuild_from_history(void) {
    ms_truncate(0);
    ms_step(RP_BOS, g_logp);
    for (uint8_t i = 0; i < g_history_len; ++i) {
        ms_step(g_history[i], g_logp);
    }
}

const float *rp_scores(void) {
    return g_logp;
}

void rp_reset(void) {
    ms_truncate(0);
    g_history_len = 0;
    memset(g_logp, 0, sizeof g_logp);
}

bool rp_init(void) {
    if (!ms_open(rp_model_data)) {
        return false;
    }
    rp_reset();
    return true;
}

void rp_undo(void) {
    if (g_history_len == 0) {
        return;
    }
    --g_history_len;
    rebuild_from_history();
}

void rp_next(uint8_t symbol) {
    if (symbol == 0) {
        rp_reset();
        return;
    }
    if (g_history_len == 0 && ms_length() == 0) {
        ms_step(RP_BOS, g_logp);
    }
    if (ms_length() >= RP_WINDOW_MAX) {
        const uint8_t keep = RP_HISTORY_KEEP;
        const uint8_t drop = g_history_len - keep;
        memmove(g_history, g_history + drop, keep);
        g_history_len = keep;
        rebuild_from_history();
    }
    g_history[g_history_len++] = symbol;
    ms_step(symbol, g_logp);
}
