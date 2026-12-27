/* MKS1 inference engine for zmk-predict-1c.
 *
 * Independent implementation of the packed model format produced by
 * training/model1c.py: a small Llama-style character transformer with
 * per-table int8 weights, 16-bit quantized KV cache and RoPE.
 */
#include "model.h"

#include <math.h>
#include <string.h>

/* The application is built with -Os; the inference loops benefit from -O2. */
#if defined(__GNUC__) && !defined(__clang__)
#    pragma GCC optimize("O2")
#endif

#ifndef MS_MAX_WIDTH
#    define MS_MAX_WIDTH 24
#endif
#ifndef MS_MAX_LAYERS
#    define MS_MAX_LAYERS 5
#endif
#ifndef MS_MAX_HIDDEN
#    define MS_MAX_HIDDEN 64
#endif

/* One quantized matrix/vector: a float scale and signed 8-bit entries. */
typedef struct {
    float scale;
    const int8_t *data;
} qtable_t;

typedef struct {
    qtable_t attn_norm;
    qtable_t q, k, v, out;
    qtable_t mlp_norm;
    qtable_t gate, up, down;
} block_t;

static uint8_t g_width, g_layers, g_heads, g_hidden, g_head_dim, g_position;
static float g_attn_scale;                   /* 1 / sqrt(head_dim) */
static float g_rope_rate[MS_MAX_WIDTH / 2];  /* RoPE base frequency per pair */

static qtable_t g_tokens;                    /* embedding table, tied with output */
static qtable_t g_norm_out;
static block_t g_blocks[MS_MAX_LAYERS];

/* Quantized key/value history per layer and position. */
static int16_t g_key_cache[MS_MAX_LAYERS][MS_CONTEXT][MS_MAX_WIDTH];
static int16_t g_value_cache[MS_MAX_LAYERS][MS_CONTEXT][MS_MAX_WIDTH];
static float g_key_scale[MS_MAX_LAYERS][MS_CONTEXT];
static float g_value_scale[MS_MAX_LAYERS][MS_CONTEXT];

static const uint8_t *read_table(const uint8_t *p, qtable_t *table, uint32_t count) {
    memcpy(&table->scale, p, sizeof(float));
    table->data = (const int8_t *)(p + sizeof(float));
    return p + sizeof(float) + count;
}

bool ms_open(const uint8_t *packed) {
    if (!packed || memcmp(packed, "MKS1", 4) != 0) {
        return false;
    }

    const uint8_t symbols = packed[4];
    const uint8_t width = packed[5];
    const uint8_t layers = packed[6];
    const uint8_t heads = packed[7];
    const uint8_t hidden = packed[8];
    const uint8_t context = packed[9];

    if (symbols != MS_SYMBOLS || context != MS_CONTEXT) {
        return false;
    }
    if (width == 0 || width > MS_MAX_WIDTH || layers == 0 || layers > MS_MAX_LAYERS ||
        hidden == 0 || hidden > MS_MAX_HIDDEN || heads == 0) {
        return false;
    }
    if (width % heads != 0) {
        return false;
    }
    const uint8_t head_dim = width / heads;
    if (head_dim == 0 || (head_dim % 2) != 0) {
        return false;
    }

    float theta;
    memcpy(&theta, packed + 12, sizeof(float));
    if (!(theta > 0.0f) || !isfinite(theta)) {
        return false;
    }

    g_width = width;
    g_layers = layers;
    g_heads = heads;
    g_hidden = hidden;
    g_head_dim = head_dim;
    g_attn_scale = 1.0f / sqrtf((float)head_dim);

    const uint8_t *p = packed + 16;
    p = read_table(p, &g_tokens, (uint32_t)symbols * width);

    for (uint8_t l = 0; l < layers; ++l) {
        block_t *b = &g_blocks[l];
        const uint32_t ww = (uint32_t)width * width;
        p = read_table(p, &b->attn_norm, width);
        p = read_table(p, &b->q, ww);
        p = read_table(p, &b->k, ww);
        p = read_table(p, &b->v, ww);
        p = read_table(p, &b->out, ww);
        p = read_table(p, &b->mlp_norm, width);
        p = read_table(p, &b->gate, (uint32_t)hidden * width);
        p = read_table(p, &b->up, (uint32_t)hidden * width);
        p = read_table(p, &b->down, (uint32_t)width * hidden);
    }
    p = read_table(p, &g_norm_out, width);
    (void)p;

    for (uint8_t j = 0; j < head_dim / 2; ++j) {
        g_rope_rate[j] = powf(theta, -2.0f * (float)j / (float)head_dim);
    }
    g_position = 0;
    return true;
}

uint8_t ms_length(void) {
    return g_position;
}

void ms_truncate(uint8_t length) {
    if (length < g_position) {
        g_position = length;
    }
}

/* out = x / rms(x) * gain. */
static void rms_norm(const qtable_t *gain, const float *x, float *out, uint8_t width) {
    float square_sum = 0.0f;
    for (uint8_t i = 0; i < width; ++i) {
        square_sum += x[i] * x[i];
    }
    const float inv_rms = 1.0f / sqrtf(square_sum / (float)width + 1e-6f);
    for (uint8_t i = 0; i < width; ++i) {
        out[i] = x[i] * inv_rms * (gain->scale * (float)gain->data[i]);
    }
}

/* out = table * x, with one int8 row of `in_dim` entries per output. */
static void matvec(const qtable_t *table, const float *x, float *out,
                   uint16_t in_dim, uint16_t out_dim) {
    const int8_t *row = table->data;
    for (uint16_t o = 0; o < out_dim; ++o, row += in_dim) {
        float sum = 0.0f;
        for (uint16_t i = 0; i < in_dim; ++i) {
            sum += (float)row[i] * x[i];
        }
        out[o] = sum * table->scale;
    }
}

/* Precompute cos/sin for every pair of a head at `position`. */
static void rope_tables(uint8_t position, uint8_t pairs, float *cos_tab, float *sin_tab) {
    for (uint8_t j = 0; j < pairs; ++j) {
        const float angle = (float)position * g_rope_rate[j];
        cos_tab[j] = cosf(angle);
        sin_tab[j] = sinf(angle);
    }
}

/* Rotate each head's pairs (j, j + half) in place. */
static void rope_apply(float *vec, const float *cos_tab, const float *sin_tab) {
    const uint8_t half = g_head_dim / 2;
    for (uint8_t h = 0; h < g_heads; ++h) {
        float *head = vec + (uint32_t)h * g_head_dim;
        for (uint8_t j = 0; j < half; ++j) {
            const float a = head[j];
            const float b = head[j + half];
            head[j] = a * cos_tab[j] - b * sin_tab[j];
            head[j + half] = b * cos_tab[j] + a * sin_tab[j];
        }
    }
}

/* Quantize a vector to int16 with a shared scale, matching _kv() in model1c.py. */
static void kv_store(const float *src, int16_t *dst, float *scale_out, uint8_t width) {
    float largest = 1e-12f;
    for (uint8_t i = 0; i < width; ++i) {
        const float magnitude = fabsf(src[i]);
        if (magnitude > largest) {
            largest = magnitude;
        }
    }
    const float scale = largest / 32767.0f;
    *scale_out = scale;
    for (uint8_t i = 0; i < width; ++i) {
        const float value = src[i] / scale;
        dst[i] = (int16_t)(value + (value < 0.0f ? -0.5f : 0.5f));
    }
}

static float silu(float x) {
    return x / (1.0f + expf(-x));
}

void ms_step(uint8_t symbol, float next[MS_SYMBOLS]) {
    if (symbol >= MS_SYMBOLS || g_width == 0 || g_position >= MS_CONTEXT) {
        return;
    }

    /* Kept off the stack: the firmware main thread has limited stack space. */
    static float x[MS_MAX_WIDTH];
    static float normed[MS_MAX_WIDTH];
    static float q[MS_MAX_WIDTH], k[MS_MAX_WIDTH], v[MS_MAX_WIDTH];
    static float attn[MS_MAX_WIDTH], proj[MS_MAX_WIDTH];
    static float gate[MS_MAX_HIDDEN], up[MS_MAX_HIDDEN];
    static float weights[MS_CONTEXT];

    float rope_cos[MS_MAX_WIDTH / 2], rope_sin[MS_MAX_WIDTH / 2];
    const uint8_t pos = g_position++;
    rope_tables(pos, g_head_dim / 2, rope_cos, rope_sin);

    for (uint8_t i = 0; i < g_width; ++i) {
        x[i] = g_tokens.scale * (float)g_tokens.data[(uint32_t)symbol * g_width + i];
    }

    for (uint8_t l = 0; l < g_layers; ++l) {
        const block_t *b = &g_blocks[l];

        /* Causal self-attention with RoPE and quantized KV history. */
        rms_norm(&b->attn_norm, x, normed, g_width);
        matvec(&b->q, normed, q, g_width, g_width);
        matvec(&b->k, normed, k, g_width, g_width);
        matvec(&b->v, normed, v, g_width, g_width);
        rope_apply(q, rope_cos, rope_sin);
        rope_apply(k, rope_cos, rope_sin);
        kv_store(k, g_key_cache[l][pos], &g_key_scale[l][pos], g_width);
        kv_store(v, g_value_cache[l][pos], &g_value_scale[l][pos], g_width);

        for (uint8_t h = 0; h < g_heads; ++h) {
            const uint8_t base = h * g_head_dim;
            float best = -1e30f;
            for (uint8_t t = 0; t <= pos; ++t) {
                float dot = 0.0f;
                for (uint8_t i = 0; i < g_head_dim; ++i) {
                    dot += q[base + i] * (float)g_key_cache[l][t][base + i];
                }
                weights[t] = dot * g_key_scale[l][t] * g_attn_scale;
                if (weights[t] > best) {
                    best = weights[t];
                }
            }
            float total = 0.0f;
            for (uint8_t t = 0; t <= pos; ++t) {
                weights[t] = expf(weights[t] - best);
                total += weights[t];
            }
            for (uint8_t i = 0; i < g_head_dim; ++i) {
                float sum = 0.0f;
                for (uint8_t t = 0; t <= pos; ++t) {
                    sum += weights[t] * (float)g_value_cache[l][t][base + i] * g_value_scale[l][t];
                }
                attn[base + i] = sum / total;
            }
        }
        matvec(&b->out, attn, proj, g_width, g_width);
        for (uint8_t i = 0; i < g_width; ++i) {
            x[i] += proj[i];
        }

        /* Gated MLP: down(silu(gate(x)) * up(x)). */
        rms_norm(&b->mlp_norm, x, normed, g_width);
        matvec(&b->gate, normed, gate, g_width, g_hidden);
        matvec(&b->up, normed, up, g_width, g_hidden);
        for (uint8_t i = 0; i < g_hidden; ++i) {
            gate[i] = silu(gate[i]) * up[i];
        }
        matvec(&b->down, gate, proj, g_hidden, g_width);
        for (uint8_t i = 0; i < g_width; ++i) {
            x[i] += proj[i];
        }
    }

    /* Output projection tied to the embedding table, then log-softmax. */
    rms_norm(&g_norm_out, x, normed, g_width);
    matvec(&g_tokens, normed, next, g_width, MS_SYMBOLS);

    float best = next[0];
    for (uint8_t s = 1; s < MS_SYMBOLS; ++s) {
        if (next[s] > best) {
            best = next[s];
        }
    }
    float total = 0.0f;
    for (uint8_t s = 0; s < MS_SYMBOLS; ++s) {
        total += expf(next[s] - best);
    }
    const float log_total = best + logf(total);
    for (uint8_t s = 0; s < MS_SYMBOLS; ++s) {
        next[s] -= log_total;
    }
}
