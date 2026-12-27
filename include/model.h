/* MKS1 inference engine interface for zmk-predict-1c.
 *
 * Runs a packed character model (format written by training/model1c.py)
 * in place from flash and scores the next symbol one step at a time.
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define MS_SYMBOLS 100  /* BSL / Russian / English alphabet, see training/symbols1c.py */
#define MS_CONTEXT 64   /* maximum number of symbols in the model context */

/* Point the engine at a packed model and reset the context.
 * Returns false if the packed header is unsupported by this build. */
bool ms_open(const uint8_t *packed);

/* Number of symbols currently held in the context. */
uint8_t ms_length(void);

/* Drop everything after the first `length` symbols. */
void ms_truncate(uint8_t length);

/* Process one symbol (caller keeps ms_length() < MS_CONTEXT) and write
 * log-probabilities of all possible next symbols into `next`. */
void ms_step(uint8_t symbol, float next[MS_SYMBOLS]);
