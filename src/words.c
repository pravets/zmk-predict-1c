/* D1C1 dictionary reader: front-coded blocks stored in flash.
 * Format details live in firmware/pack_assets.py. */
#include "rp1c.h"

#include <string.h>

enum { DICT_BLOCK = 32, DICT_MAX_WORD = 36, DICT_HEADER = 8 };

static unsigned g_blocks;
static unsigned g_words;

static unsigned u16(unsigned offset) {
    return (unsigned)rp_dict_data[offset] | ((unsigned)rp_dict_data[offset + 1] << 8);
}

static unsigned u32(unsigned offset) {
    return u16(offset) | (u16(offset + 2) << 16);
}

static unsigned block_offset(unsigned block) {
    return u32(DICT_HEADER + 4 * block);
}

static unsigned case_mask_bytes(unsigned length) {
    return (length + 7) / 8;
}

bool rp_dict_init(void) {
    if (rp_dict_size < DICT_HEADER + 4 || rp_dict_size > 0xFFFFFFFFu) {
        return false;
    }
    if (memcmp(rp_dict_data, "D1C1", 4) != 0 || u16(6) != DICT_BLOCK) {
        return false;
    }
    g_words = u16(4);
    g_blocks = (g_words + DICT_BLOCK - 1) / DICT_BLOCK;
    const unsigned first_block = DICT_HEADER + 4 * (g_blocks + 1);
    if (g_words == 0 || first_block >= rp_dict_size || block_offset(0) != first_block ||
        block_offset(g_blocks) != rp_dict_size) {
        return false;
    }
    for (unsigned b = 0; b < g_blocks; ++b) {
        if (block_offset(b) >= block_offset(b + 1)) {
            return false;
        }
    }
    return true;
}

/* Decode one record into `word`; the first `previous_len` bytes are the
 * previous word in the block. Returns the next offset, or 0 on bad data. */
static unsigned decode_entry(unsigned offset, uint8_t *word, uint8_t previous_len,
                             uint8_t *out_len, uint8_t *out_tier, uint8_t *out_flags,
                             uint32_t *out_mask) {
    if (offset + 3 > rp_dict_size) {
        return 0;
    }
    const unsigned shared = rp_dict_data[offset];
    const unsigned length = (unsigned)rp_dict_data[offset + 1] + 1u;
    const uint8_t flags = rp_dict_data[offset + 2];
    const unsigned mask_len = case_mask_bytes(length);
    if (shared > previous_len || length > DICT_MAX_WORD || length < 1 ||
        offset + 3 + mask_len > rp_dict_size) {
        return 0;
    }
    uint32_t mask = 0;
    for (unsigned i = 0; i < mask_len && i < 4; ++i) {
        mask |= (uint32_t)rp_dict_data[offset + 3 + i] << (8 * i);
    }
    offset += 3 + mask_len;
    const unsigned tail = length - shared;
    if (offset + tail > rp_dict_size) {
        return 0;
    }
    memcpy(word + shared, rp_dict_data + offset, tail);
    *out_len = (uint8_t)length;
    *out_tier = flags & 3u;
    *out_flags = flags;
    *out_mask = mask;
    return offset + tail;
}

void rp_dict_lookup(const uint8_t *prefix, uint8_t length, rp_visit_fn visit,
                    bool (*cancelled)(void)) {
    if (!prefix || !visit || length == 0 || length > DICT_MAX_WORD) {
        return;
    }
    uint8_t word[DICT_MAX_WORD];
    uint8_t word_len, tier, flags;
    uint32_t mask;

    /* Binary search finds the first block whose first word is >= prefix.
     * The preceding block is scanned too: a match can start there and
     * continue into the found block. */
    unsigned left = 0, right = g_blocks;
    while (left < right) {
        if (cancelled && cancelled()) {
            return;
        }
        const unsigned middle = (left + right) / 2;
        if (!decode_entry(block_offset(middle), word, 0, &word_len, &tier, &flags, &mask)) {
            return;
        }
        const unsigned common = word_len < length ? word_len : length;
        const int order = memcmp(word, prefix, common);
        const bool before = order < 0 || (order == 0 && word_len < length);
        if (before) {
            left = middle + 1;
        } else {
            right = middle;
        }
    }

    const unsigned first = left > 0 ? left - 1 : 0;
    for (unsigned b = first; b < g_blocks; ++b) {
        if (cancelled && cancelled()) {
            return;
        }
        unsigned offset = block_offset(b);
        uint8_t previous = 0;
        for (unsigned j = 0; j < DICT_BLOCK && b * DICT_BLOCK + j < g_words; ++j) {
            offset = decode_entry(offset, word, previous, &word_len, &tier, &flags, &mask);
            if (offset == 0) {
                return;
            }
            previous = word_len;
            const unsigned common = word_len < length ? word_len : length;
            const int order = memcmp(word, prefix, common);
            if (order > 0) {
                return;
            }
            if (order == 0 && word_len >= length) {
                if (visit(word, word_len, tier, flags, mask)) {
                    return;
                }
            }
        }
    }
}
