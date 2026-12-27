/* Accepts a pending completion and types its suffix through the HID stack.
 * Runs on the keymap thread; synthetic HID reports do not re-enter input. */
#include <zephyr/kernel.h>
#include <string.h>

#include <dt-bindings/zmk/modifiers.h>
#include <zmk/ble.h>
#include <zmk/endpoints.h>
#include <zmk/hid.h>
#include <zmk/keys.h>
#include <zmk/usb.h>

#include "rp1c.h"
#include "symbols_1c.h"

#define KEY_GAP_MS 4

static bool host_ready(void) {
    if (rp_failed() || zmk_hid_get_explicit_mods() != 0) {
        return false;
    }
    const struct zmk_endpoint_instance endpoint = zmk_endpoints_selected();
    if (endpoint.transport == ZMK_TRANSPORT_BLE) {
        if (!zmk_ble_active_profile_is_connected()) {
            return false;
        }
    } else if (endpoint.transport == ZMK_TRANSPORT_USB) {
        if (!zmk_usb_is_hid_ready()) {
            return false;
        }
    } else {
        return false;
    }

    const struct zmk_hid_keyboard_report_body *report = &zmk_hid_get_keyboard_report()->body;
    if (report->modifiers != 0) {
        return false;
    }
    for (size_t i = 0; i < sizeof report->keys; ++i) {
        if (report->keys[i] != 0) {
            return false;
        }
    }
    return true;
}

bool rp1c_accept_and_inject(void) {
    uint8_t symbols[RP_SUFFIX_MAX];
    uint32_t upper_bits = 0;
    uint8_t layout = 0;

    if (!host_ready()) {
        return false;
    }
    rp_result_t status = RP_RESULT_NO_WORD;
    const unsigned count = rp_accept(symbols, &upper_bits, &layout, &status);
    if (count == 0 || count > RP_SUFFIX_MAX || layout > 1) {
        rp_led_signal(status == RP_RESULT_AMBIGUOUS ? RP_LED_AMBIGUOUS : RP_LED_NO_WORD);
        return false;
    }
    for (unsigned i = 0; i < count; ++i) {
        if (rp_out_map[layout][symbols[i]] == 0) {
            rp_led_signal(status == RP_RESULT_AMBIGUOUS ? RP_LED_AMBIGUOUS : RP_LED_NO_WORD);
            return false;
        }
    }

    unsigned typed = 0;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t map = rp_out_map[layout][symbols[i]];
        const uint8_t keycode = map & 0x7Fu;
        bool shift = (map & 0x80u) != 0;
        if ((upper_bits >> i) & 1u) {
            shift = !shift;
        }
        if (shift) {
            zmk_hid_implicit_modifiers_press(MOD_LSFT);
        }
        zmk_hid_keyboard_press(keycode);
        zmk_endpoints_send_report(HID_USAGE_KEY);
        k_msleep(KEY_GAP_MS);

        zmk_hid_keyboard_release(keycode);
        if (shift) {
            zmk_hid_implicit_modifiers_release();
        }
        zmk_endpoints_send_report(HID_USAGE_KEY);
        k_msleep(KEY_GAP_MS);
        ++typed;
    }

    const uint32_t applied_upper =
        typed != 0 ? upper_bits & ((1u << typed) - 1u) : 0u;
    rp_injected(symbols, applied_upper, (uint8_t)typed);
    if (typed == 0) {
        rp_led_signal(status == RP_RESULT_AMBIGUOUS ? RP_LED_AMBIGUOUS : RP_LED_NO_WORD);
        return false;
    }
    rp_led_signal(status == RP_RESULT_AMBIGUOUS ? RP_LED_AMBIGUOUS : RP_LED_SUCCESS);
    return true;
}
