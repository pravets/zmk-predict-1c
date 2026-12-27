/* Optional status indication on the keyboard's three PWM LEDs.
 * Enabled automatically when the board/shield provides a zmk,backlight LED
 * device with led0/led1/led2 aliases. LED0 = red, LED1 = green, LED2 = blue. */
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/devicetree.h>

#include "rp1c.h"

#if DT_HAS_CHOSEN(zmk_backlight)

#include <zephyr/drivers/led.h>

#define LED_BIT_RED 0x01u
#define LED_BIT_GREEN 0x02u
#define LED_BIT_BLUE 0x04u
#define LED_BIT_ALL (LED_BIT_RED | LED_BIT_GREEN | LED_BIT_BLUE)
#define LED_BRIGHTNESS 100

static const struct device *const g_led_dev = DEVICE_DT_GET(DT_CHOSEN(zmk_backlight));
static const uint8_t g_led_idx[] = {
    DT_NODE_CHILD_IDX(DT_ALIAS(led0)),
    DT_NODE_CHILD_IDX(DT_ALIAS(led1)),
    DT_NODE_CHILD_IDX(DT_ALIAS(led2)),
};
static K_SEM_DEFINE(g_led_sem, 0, 1);
static atomic_t g_led_event;

static void led_mask(uint8_t mask, bool on) {
    for (unsigned i = 0; i < 3; ++i) {
        if (mask & (1u << i)) {
            led_set_brightness(g_led_dev, g_led_idx[i], on ? LED_BRIGHTNESS : 0);
        }
    }
}

static void led_pulses(uint8_t mask, uint8_t pulses, uint16_t on_ms, uint16_t off_ms) {
    for (uint8_t i = 0; i < pulses; ++i) {
        led_mask(mask, true);
        k_msleep(on_ms);
        led_mask(mask, false);
        if (i + 1 < pulses) {
            k_msleep(off_ms);
        }
    }
}

static void led_thread(void *unused_a, void *unused_b, void *unused_c) {
    for (;;) {
        k_sem_take(&g_led_sem, K_FOREVER);
        switch ((rp_led_event_t)atomic_get(&g_led_event)) {
        case RP_LED_SUCCESS:
            led_pulses(LED_BIT_GREEN, 1, 220, 0);
            break;
        case RP_LED_NO_WORD:
            led_pulses(LED_BIT_RED, 3, 70, 140);
            break;
        case RP_LED_AMBIGUOUS:
            led_pulses(LED_BIT_BLUE, 2, 160, 150);
            break;
        case RP_LED_RESET:
            led_pulses(LED_BIT_ALL, 2, 180, 140);
            break;
        }
    }
}

void rp_led_signal(rp_led_event_t event) {
    atomic_set(&g_led_event, (atomic_val_t)event);
    k_sem_give(&g_led_sem);
}

K_THREAD_DEFINE(rp1c_led_worker, 1024, led_thread, NULL, NULL, NULL, 14, 0, 0);

#else

void rp_led_signal(rp_led_event_t event) {
    (void)event;
}

#endif
