/* ZMK event listener, model worker and completion accept entry point. */
#include <zephyr/kernel.h>
#include <string.h>

#include <zmk/ble.h>
#include <zmk/endpoints.h>
#include <zmk/event_manager.h>
#include <zmk/events/keycode_state_changed.h>
#include <zmk/events/layer_state_changed.h>
#include <zmk/hid.h>
#include <zmk/keys.h>
#include <zmk/keymap.h>
#include <zmk/usb.h>

#include "rp1c.h"
#include "symbols_1c.h"

static struct rp_session g_session;
static struct k_spinlock g_lock;
static K_SEM_DEFINE(g_wake, 0, 1);
static atomic_t g_failed;
static uint8_t g_layout; /* 0 = EN base layer, 1 = RU base layer */
static rp_result_t g_status;
static uint32_t g_status_ticket;
static bool g_status_valid;

bool rp_failed(void) {
    return atomic_get(&g_failed) != 0;
}

static void abort_session(void) {
    const k_spinlock_key_t key = k_spin_lock(&g_lock);
    rp_break(&g_session);
    k_spin_unlock(&g_lock, key);
    k_sem_give(&g_wake);
}

void rp1c_reset_cache(void) {
    abort_session();
    rp_led_signal(RP_LED_RESET);
}

static bool is_layout_macro(uint32_t keycode, uint8_t mods) {
    /* Ctrl+Shift+1 / Ctrl+Shift+2: our layer macros switch OS layout and must
     * not split a word like CRMЛокализация. */
    const bool digit = keycode == 0x1E || keycode == 0x1F;
    return digit && (mods & 0x01) && (mods & 0x22) && ((mods & ~0x23) == 0);
}

static int rp_event_handler(const zmk_event_t *event) {
    const struct zmk_layer_state_changed *layer = as_zmk_layer_state_changed(event);
    if (layer != NULL) {
        if (layer->state && layer->layer <= 1) {
            g_layout = layer->layer;
            const k_spinlock_key_t key = k_spin_lock(&g_lock);
            g_session.os = layer->layer;
            k_spin_unlock(&g_lock, key);
        }
        return ZMK_EV_EVENT_BUBBLE;
    }

    const struct zmk_keycode_state_changed *key = as_zmk_keycode_state_changed(event);
    if (key == NULL) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    if (key->usage_page != HID_USAGE_KEY) {
        abort_session();
        return ZMK_EV_EVENT_BUBBLE;
    }

    const uint32_t keycode = key->keycode;
    if (keycode >= 0xE0 && keycode <= 0xE7) {
        return ZMK_EV_EVENT_BUBBLE; /* modifiers themselves */
    }
    if (!key->state) {
        return ZMK_EV_EVENT_BUBBLE;
    }

    const uint8_t mods =
        zmk_hid_get_explicit_mods() | key->implicit_modifiers | key->explicit_modifiers;
    if (is_layout_macro(keycode, mods)) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    if ((mods & ~0x22) != 0 || keycode >= 64) {
        abort_session();
        return ZMK_EV_EVENT_BUBBLE;
    }

    if (keycode == 0x2A) { /* Backspace edits the current word */
        const k_spinlock_key_t lock_key = k_spin_lock(&g_lock);
        rp_input_erase(&g_session, k_uptime_get_32());
        k_spin_unlock(&g_lock, lock_key);
        k_sem_give(&g_wake);
        return ZMK_EV_EVENT_BUBBLE;
    }

    const bool shift = (mods & 0x22) != 0;
    uint8_t symbol = rp_in_map[g_layout][shift ? 1 : 0][keycode];
    if (symbol == 0 && (keycode == 0x28 || keycode == 0x2B || keycode == 0x58)) {
        symbol = RP_SPACE; /* Enter, Tab and keypad Enter act as whitespace */
    }
    if (symbol == 0) {
        abort_session();
        return ZMK_EV_EVENT_BUBBLE;
    }

    const bool upper = shift && symbol >= 3 && symbol <= 61;
    const k_spinlock_key_t lock_key = k_spin_lock(&g_lock);
    rp_input(&g_session, symbol, upper, k_uptime_get_32());
    k_spin_unlock(&g_lock, lock_key);
    k_sem_give(&g_wake);
    return ZMK_EV_EVENT_BUBBLE;
}

ZMK_LISTENER(rp1c_events, rp_event_handler);
ZMK_SUBSCRIPTION(rp1c_events, zmk_keycode_state_changed);
ZMK_SUBSCRIPTION(rp1c_events, zmk_layer_state_changed);

unsigned rp_accept(uint8_t *out, uint32_t *out_upper, uint8_t *out_os, rp_result_t *out_status) {
    if (rp_failed()) {
        if (out_status) {
            *out_status = RP_RESULT_NO_WORD;
        }
        return 0;
    }
    const k_spinlock_key_t key = k_spin_lock(&g_lock);
    if (out_status) {
        *out_status = (g_status_valid && g_status_ticket == g_session.ticket)
                          ? g_status
                          : RP_RESULT_NO_WORD;
    }
    const unsigned count =
        rp_take_offer(&g_session, out, out_upper, out_os, k_uptime_get_32());
    k_spin_unlock(&g_lock, key);
    if (count != 0) {
        k_sem_give(&g_wake);
    }
    return count;
}

void rp_injected(const uint8_t *symbols, uint32_t upper, uint8_t n) {
    const k_spinlock_key_t key = k_spin_lock(&g_lock);
    g_session.offer_valid = false;
    g_session.offered = 0;
    rp_append_word(&g_session, symbols, upper, n);
    if (n != 0) {
        g_session.last = k_uptime_get_32();
    }
    for (unsigned i = 0; i < n; ++i) {
        if (g_session.count == RP_QUEUE) {
            rp_discard(&g_session);
            break;
        }
        const uint8_t tail = (uint8_t)((g_session.head + g_session.count) % RP_QUEUE);
        g_session.pending[tail] = symbols[i];
        ++g_session.count;
        ++g_session.ticket;
    }
    k_spin_unlock(&g_lock, key);
    k_sem_give(&g_wake);
}

static struct rp_job g_running;

static bool worker_cancelled(void) {
    const k_spinlock_key_t key = k_spin_lock(&g_lock);
    const bool stale = !rp_eligible(&g_session, g_running, k_uptime_get_32());
    k_spin_unlock(&g_lock, key);
    return stale || rp_failed();
}

static void schedule_offer(struct rp_job job) {
    if (job.key == RP_SPACE) {
        return;
    }
    g_running = job;

    uint8_t prefix[RP_PREFIX_MAX];
    uint8_t suffix[RP_SUFFIX_MAX];
    uint32_t prefix_upper = 0, suffix_upper = 0;
    uint8_t length = 0, layout = 0;
    bool after_dot = false;

    for (;;) {
        const k_spinlock_key_t key = k_spin_lock(&g_lock);
        const uint32_t now = k_uptime_get_32();
        if (!rp_eligible(&g_session, job, now)) {
            k_spin_unlock(&g_lock, key);
            return;
        }
        const uint32_t elapsed = now - g_session.last;
        if (elapsed >= RP_PAUSE_MS) {
            length = g_session.length;
            memcpy(prefix, g_session.prefix, sizeof prefix);
            prefix_upper = g_session.prefix_upper;
            layout = g_session.os;
            after_dot = g_session.after_dot;
            k_spin_unlock(&g_lock, key);
            break;
        }
        k_spin_unlock(&g_lock, key);
        k_sem_take(&g_wake, K_MSEC(RP_PAUSE_MS - elapsed));
    }

    const unsigned count = rp_complete(
        prefix, prefix_upper, length, layout, after_dot, rp_scores(), suffix,
        &suffix_upper, worker_cancelled);
    if (!worker_cancelled()) {
        const rp_result_t status = rp_last_result();
        const k_spinlock_key_t key = k_spin_lock(&g_lock);
        if (count != 0) {
            rp_offer(&g_session, job, suffix, suffix_upper, (uint8_t)count, layout,
                     k_uptime_get_32());
        }
        g_status = status;
        g_status_ticket = job.ticket;
        g_status_valid = true;
        k_spin_unlock(&g_lock, key);
    }
}

static void model_worker(void *unused_a, void *unused_b, void *unused_c) {
    bool ready = false;
    uint32_t generation = 0;
    k_sem_take(&g_wake, K_FOREVER);

    for (;;) {
        const k_spinlock_key_t key = k_spin_lock(&g_lock);
        const uint32_t now = k_uptime_get_32();
        rp_idle(&g_session, now);
        const struct rp_job job = rp_take(&g_session);
        const k_timeout_t timeout =
            g_session.length != 0 ? K_MSEC(RP_IDLE_MS - (now - g_session.last)) : K_FOREVER;
        k_spin_unlock(&g_lock, key);

        if (ready && generation != job.generation) {
            rp_reset();
        }
        generation = job.generation;

        if (job.key == 0) {
            k_sem_take(&g_wake, timeout);
            continue;
        }
        if (!ready) {
            if (!rp_init() || !rp_dict_init()) {
                atomic_set(&g_failed, 1);
                const k_spinlock_key_t lock_key = k_spin_lock(&g_lock);
                rp_discard(&g_session);
                k_spin_unlock(&g_lock, lock_key);
                return;
            }
            ready = true;
        }
        if (job.key == RP_ERASE) {
            rp_undo();
        } else {
            rp_next(job.key);
        }
        schedule_offer(job);
    }
}

K_THREAD_DEFINE(rp1c_worker, 4096, model_worker, NULL, NULL, NULL, 12, 0, 0);
