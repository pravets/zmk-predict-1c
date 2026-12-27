/* ZMK behavior: accept the currently offered completion. */
#define DT_DRV_COMPAT zmk_behavior_predict_accept

#include <zephyr/device.h>
#include <zephyr/logging/log.h>
#include <drivers/behavior.h>
#include <zmk/behavior.h>

#include "rp1c.h"

LOG_MODULE_DECLARE(zmk, CONFIG_ZMK_LOG_LEVEL);

#if DT_HAS_COMPAT_STATUS_OKAY(DT_DRV_COMPAT)

static int predict_accept_pressed(struct zmk_behavior_binding *binding,
                                  struct zmk_behavior_binding_event event) {
    const bool inserted = rp1c_accept_and_inject();
    LOG_DBG("predict accept binding: %s", inserted ? "inserted" : "no offer");
    return ZMK_BEHAVIOR_OPAQUE;
}

static int predict_accept_released(struct zmk_behavior_binding *binding,
                                   struct zmk_behavior_binding_event event) {
    return ZMK_BEHAVIOR_OPAQUE;
}

static const struct behavior_driver_api predict_accept_driver = {
    .binding_pressed = predict_accept_pressed,
    .binding_released = predict_accept_released,
#if IS_ENABLED(CONFIG_ZMK_BEHAVIOR_METADATA)
    .get_parameter_metadata = zmk_behavior_get_empty_param_metadata,
#endif
};

BEHAVIOR_DT_INST_DEFINE(0, NULL, NULL, NULL, NULL, POST_KERNEL,
                        CONFIG_KERNEL_INIT_PRIORITY_DEFAULT, &predict_accept_driver);

#endif
