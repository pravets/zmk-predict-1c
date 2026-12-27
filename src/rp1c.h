/* Shared interface for the 1C BSL predictor module.
 *
 * Layers: predict.c wraps the MKS1 model, words.c reads the D1C1 dictionary,
 * complete.c ranks candidates, session.c tracks input, adapter.c glues ZMK
 * events to the model worker, accept.c injects accepted suffixes over HID.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    RP_SYMBOL_COUNT = 100,
    RP_BOS = 1,
    RP_SPACE = 2,
    RP_PREFIX_MIN = 3,
    RP_PREFIX_MAX = 32,
    RP_SUFFIX_MAX = 20,
    RP_MAX_OPTIONS = 64,
    RP_QUEUE = 32,
    RP_IDLE_MS = 30000,
    RP_PAUSE_MS = 120,
    RP_OFFER_MS = 5000,
    RP_ERASE = 255, /* queued marker for Backspace */
};

/* Generated assets (firmware/pack_assets.py). */
extern const uint8_t rp_model_data[];
extern const size_t rp_model_size;
extern const uint8_t rp_dict_data[];
extern const size_t rp_dict_size;

/* Model wrapper (predict.c). */
const float *rp_scores(void);
void rp_reset(void);
bool rp_init(void);
void rp_next(uint8_t symbol);
void rp_undo(void);

/* Dictionary reader (words.c). */
typedef bool (*rp_visit_fn)(const uint8_t *word, uint8_t length, uint8_t tier, uint8_t flags,
                            uint32_t mask);
bool rp_dict_init(void);
void rp_dict_lookup(const uint8_t *prefix, uint8_t length, rp_visit_fn visit,
                    bool (*cancelled)(void));

/* Candidate ranking (complete.c). */
unsigned rp_complete(const uint8_t *prefix, uint32_t prefix_upper, uint8_t length, uint8_t os,
                     bool after_dot, const float *scores, uint8_t *out_syms, uint32_t *out_upper,
                     bool (*cancelled)(void));

/* Input session, offer and pending queue (session.c), guarded by adapter lock. */
struct rp_job {
    uint32_t generation;
    uint32_t ticket;
    uint8_t key;
};

struct rp_session {
    uint32_t generation;
    uint32_t ticket;
    uint32_t last;
    uint8_t pending[RP_QUEUE];
    uint8_t head;
    uint8_t count;
    uint8_t prefix[RP_PREFIX_MAX];
    uint32_t prefix_upper;
    uint8_t length;
    uint8_t os;
    uint8_t last_symbol;
    bool after_dot;
    bool offer_valid;
    uint8_t suffix[RP_SUFFIX_MAX];
    uint32_t suffix_upper;
    uint8_t offered;
    uint8_t offer_os;
    uint32_t offer_ticket;
};

void rp_discard(struct rp_session *s);
void rp_break(struct rp_session *s);
bool rp_idle(struct rp_session *s, uint32_t now);
bool rp_is_word(uint8_t symbol);
bool rp_input(struct rp_session *s, uint8_t symbol, bool upper, uint32_t now);
bool rp_input_erase(struct rp_session *s, uint32_t now);
void rp_append_word(struct rp_session *s, const uint8_t *symbols, uint32_t upper, uint8_t n);
struct rp_job rp_take(struct rp_session *s);
bool rp_eligible(const struct rp_session *s, struct rp_job job, uint32_t now);
bool rp_offer(struct rp_session *s, struct rp_job job, const uint8_t *suffix, uint32_t upper,
              uint8_t n, uint8_t os, uint32_t now);
unsigned rp_take_offer(struct rp_session *s, uint8_t *out, uint32_t *out_upper, uint8_t *out_os,
                       uint32_t now);

/* Adapter and HID injection (adapter.c / accept.c). */
typedef enum {
    RP_RESULT_OK = 0,
    RP_RESULT_NO_WORD,
    RP_RESULT_AMBIGUOUS,
} rp_result_t;

typedef enum {
    RP_LED_SUCCESS = 0,
    RP_LED_NO_WORD,
    RP_LED_AMBIGUOUS,
    RP_LED_RESET,
} rp_led_event_t;

rp_result_t rp_last_result(void);
void rp_led_signal(rp_led_event_t event);
unsigned rp_accept(uint8_t *out, uint32_t *out_upper, uint8_t *out_os, rp_result_t *out_status);
void rp_injected(const uint8_t *symbols, uint32_t upper, uint8_t n);
bool rp_failed(void);
bool rp1c_accept_and_inject(void);
void rp1c_reset_cache(void);
