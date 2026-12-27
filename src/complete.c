/* Candidate ranking for dictionary-driven completion.
 *
 * Candidates sharing the typed prefix are narrowed one symbol at a time using
 * the model's log-probabilities plus a per-tier bonus. The path stops when
 * confidence drops below the gate, when a shorter dictionary word ends, or
 * when a branch is too uncertain to guess a single letter.
 */
#include "rp1c.h"

#include <math.h>
#include <string.h>

#if defined(__GNUC__) && !defined(__clang__)
#    pragma GCC optimize("O2")
#endif

#include "model.h"
#include "symbols_1c.h"

#define TIER_BONUS 0.69314718f
#define MIN_CONFIDENCE 0.80f
#define DIVERGE_CONFIDENCE 0.95f

typedef struct {
    uint8_t suffix[RP_SUFFIX_MAX];
    uint8_t suffix_len;
    uint8_t tier;
    uint32_t upper;
    bool exact_case;
    bool member;
} option_t;

static struct {
    uint8_t prefix_len;
    uint8_t prefix[RP_PREFIX_MAX];
    uint32_t prefix_upper;
    uint8_t os;
    uint8_t count;
    bool stop;
    bool any_exact;
    bool after_dot;
    bool exact_word;
    bool too_many;
    option_t options[RP_MAX_OPTIONS];
} g;

static rp_result_t g_result = RP_RESULT_NO_WORD;

rp_result_t rp_last_result(void) {
    return g_result;
}

static bool is_letter(uint8_t symbol) {
    return symbol >= 3 && symbol <= 61;
}

bool rp_is_word(uint8_t symbol) {
    return is_letter(symbol) || (symbol >= 62 && symbol <= 71) || symbol == 88;
}

static bool prefix_matches_case(uint32_t form) {
    for (unsigned i = 0; i < g.prefix_len; ++i) {
        const unsigned wanted = (g.prefix_upper >> i) & 1u;
        const unsigned have = (form >> i) & 1u;
        if (wanted != have) {
            return false;
        }
    }
    return true;
}

/* Pick the dictionary spelling variant that matches the typed prefix case. */
static uint32_t choose_upper(uint8_t flags, const uint8_t *word, uint8_t length,
                             uint32_t mask, bool *exact) {
    uint32_t forms[4];
    unsigned form_count = 0;
    forms[form_count++] = mask;
    if (flags & 4) {
        forms[form_count++] = 0;
    }
    if (flags & 8 || flags & 16) {
        uint32_t letters = 0;
        for (unsigned i = 0; i < length && i < 32; ++i) {
            if (is_letter(word[i])) {
                letters |= 1u << i;
            }
        }
        if (flags & 8) {
            forms[form_count++] = letters;
        }
        if (flags & 16) {
            forms[form_count++] = letters & 1u;
        }
    }
    uint32_t chosen = mask;
    for (unsigned f = 0; f < form_count; ++f) {
        if (prefix_matches_case(forms[f])) {
            chosen = forms[f];
            *exact = true;
            g.any_exact = true;
            break;
        }
    }
    return chosen;
}

/* Dictionary callback: keep words usable in the current context. */
static bool collect_option(const uint8_t *word, uint8_t length, uint8_t tier, uint8_t flags,
                           uint32_t mask) {
    if (g.stop) {
        return true;
    }
    const bool member = (flags & 32) != 0;
    const bool top = (flags & 64) != 0;
    if (g.after_dot) {
        if (!member) {
            return false;
        }
        if (tier < 3) {
            tier = 3;
        }
    } else if (!top) {
        return false;
    }
    if (length < g.prefix_len || memcmp(word, g.prefix, g.prefix_len) != 0) {
        return false;
    }
    if (length == g.prefix_len) {
        g.stop = true; /* already a complete dictionary word */
        g.exact_word = true;
        return true;
    }
    const unsigned tail_len = (unsigned)length - g.prefix_len;
    if (tail_len > RP_SUFFIX_MAX) {
        return false;
    }
    for (unsigned i = 0; i < tail_len; ++i) {
        if (rp_out_map[g.os][word[g.prefix_len + i]] == 0) {
            return false; /* character cannot be injected in this layout */
        }
    }
    if (g.count == RP_MAX_OPTIONS) {
        g.stop = true; /* too many alternatives */
        g.too_many = true;
        return true;
    }

    option_t *option = &g.options[g.count];
    memcpy(option->suffix, word + g.prefix_len, tail_len);
    option->suffix_len = (uint8_t)tail_len;
    option->tier = tier;
    option->member = member;
    option->exact_case = false;

    bool exact = false;
    const uint32_t chosen = choose_upper(flags, word, length, mask, &exact);
    option->exact_case = exact;
    option->upper = g.prefix_len < 32
                        ? (chosen >> g.prefix_len) & ((1u << tail_len) - 1u)
                        : 0u;
    ++g.count;
    return false;
}

static void emit_option(const option_t *option, unsigned length, bool mask_upper,
                        uint8_t *out_syms, uint32_t *out_upper, unsigned *result) {
    memcpy(out_syms, option->suffix, length);
    *out_upper = mask_upper ? option->upper & ((1u << length) - 1u) : option->upper;
    *result = length;
}

unsigned rp_complete(const uint8_t *prefix, uint32_t prefix_upper, uint8_t length, uint8_t os,
                     bool after_dot, const float *scores_in, uint8_t *out_syms,
                     uint32_t *out_upper, bool (*cancelled)(void)) {
    if (!out_syms || !out_upper || !scores_in) {
        return 0;
    }
    out_syms[0] = 0;
    *out_upper = 0;
    if (!prefix || length < RP_PREFIX_MIN || length > RP_PREFIX_MAX || os > 1) {
        return 0;
    }

    g.prefix_len = length;
    memcpy(g.prefix, prefix, length);
    g.prefix_upper = prefix_upper;
    g.os = os;
    g.count = 0;
    g.stop = false;
    g.any_exact = false;
    g.after_dot = after_dot;
    g.exact_word = false;
    g.too_many = false;
    g_result = RP_RESULT_NO_WORD;
    rp_dict_lookup(prefix, length, collect_option, cancelled);
    if (g.exact_word) {
        g_result = RP_RESULT_OK;
        return 0;
    }
    if (g.too_many) {
        g_result = RP_RESULT_AMBIGUOUS;
        return 0;
    }
    if (g.stop || g.count == 0) {
        return 0;
    }
    g_result = RP_RESULT_AMBIGUOUS;

    /* Restrict to case-compatible candidates if at least one matched exactly. */
    uint64_t alive = 0;
    for (unsigned i = 0; i < g.count; ++i) {
        if (!g.any_exact || g.options[i].exact_case) {
            alive |= 1ull << i;
        }
    }

    const uint8_t saved_length = ms_length();
    const float *scores = scores_in;
    float next_scores[RP_SYMBOL_COUNT];
    float confidence = 1.0f;
    unsigned result = 0;
    bool partial = false;
    bool was_cancelled = false;

    for (unsigned step = 0; step <= RP_SUFFIX_MAX; ++step) {
        if (cancelled && cancelled()) {
            was_cancelled = true;
            break;
        }
        uint8_t vote[RP_SYMBOL_COUNT] = {0};
        int winner = -1;
        float highest = -1e30f;
        unsigned alive_count = 0;
        bool has_end = false;
        uint8_t ending_tier = 0;
        uint8_t longer_tier = 0;

        for (unsigned i = 0; i < g.count; ++i) {
            if ((alive & (1ull << i)) == 0) {
                continue;
            }
            ++alive_count;
            const option_t *option = &g.options[i];
            const bool continues = step < option->suffix_len;
            if (continues) {
                if (option->tier > longer_tier) {
                    longer_tier = option->tier;
                }
            } else {
                has_end = true;
                if (option->tier > ending_tier) {
                    ending_tier = option->tier;
                }
            }
            const uint8_t symbol = continues ? option->suffix[step] : RP_SPACE;
            if (vote[symbol] > option->tier) {
                continue;
            }
            vote[symbol] = option->tier + 1;
            const float value = scores[symbol] + TIER_BONUS * option->tier;
            if (winner < 0 || value > highest) {
                winner = symbol;
                highest = value;
            }
        }

        if (has_end && ending_tier >= longer_tier) {
            /* Prefer the shorter complete word over longer extensions. */
            for (unsigned i = 0; i < g.count; ++i) {
                if ((alive & (1ull << i)) && g.options[i].suffix_len == step) {
                    emit_option(&g.options[i], step, false, out_syms, out_upper, &result);
                    break;
                }
            }
            break;
        }

        unsigned alternatives = 0;
        for (unsigned s = 0; s < RP_SYMBOL_COUNT; ++s) {
            if (vote[s]) {
                ++alternatives;
            }
        }
        float total = 1.0f;
        for (unsigned s = 0; s < RP_SYMBOL_COUNT; ++s) {
            if (vote[s] && (int)s != winner) {
                total += expf(scores[s] + TIER_BONUS * (vote[s] - 1) - highest);
            }
        }
        confidence /= total;
        if (!(confidence >= MIN_CONFIDENCE)) {
            break;
        }
        if (alternatives > 1 && confidence < DIVERGE_CONFIDENCE) {
            if (step == 0) {
                break;
            }
            for (unsigned i = 0; i < g.count; ++i) {
                if (alive & (1ull << i)) {
                    emit_option(&g.options[i], step, true, out_syms, out_upper, &result);
                    partial = true;
                    break;
                }
            }
            break;
        }

        const float floor = (alive_count == 1 && length >= 5) ? -4.6f : -2.5f;
        if (winner < 0 || scores[winner] < (step ? -7.5f : floor)) {
            break;
        }
        if (winner == RP_SPACE) {
            for (unsigned i = 0; i < g.count; ++i) {
                if ((alive & (1ull << i)) && g.options[i].suffix_len == step) {
                    emit_option(&g.options[i], step, false, out_syms, out_upper, &result);
                    break;
                }
            }
            break;
        }
        if (step == RP_SUFFIX_MAX) {
            break;
        }

        uint64_t following = 0;
        for (unsigned i = 0; i < g.count; ++i) {
            if ((alive & (1ull << i)) == 0) {
                continue;
            }
            const option_t *option = &g.options[i];
            const uint8_t symbol =
                step < option->suffix_len ? option->suffix[step] : RP_SPACE;
            if (symbol == winner) {
                following |= 1ull << i;
            }
        }
        alive = following;
        if (!alive || ms_length() >= MS_CONTEXT) {
            break;
        }
        ms_step((uint8_t)winner, next_scores);
        scores = next_scores;
    }

    ms_truncate(saved_length);
    if (was_cancelled) {
        return 0;
    }
    if (result != 0) {
        g_result = partial ? RP_RESULT_AMBIGUOUS : RP_RESULT_OK;
    } else {
        g_result = RP_RESULT_AMBIGUOUS;
    }
    return result;
}
