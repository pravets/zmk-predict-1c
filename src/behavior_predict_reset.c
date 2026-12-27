/* ZMK behavior: drop the predictive model state and the current word. */
#define DT_DRV_COMPAT zmk_behavior_predict_reset

#include <zephyr/device.h>
#include <zephyr/logging/log.h>
#include <drivers/behavior.h>
#include <zmk/behavior.h>

#include "rp1c.h"

LOG_MODULE_DECLARE(zmk, CONFIG_ZMK_LOG_LEVEL);

#if DT_HAS_COMPAT_STATUS_OKAY(DT_DRV_COMPAT)

static int predict_reset_pressed(struct zmk_behavior_binding *binding,
                                 struct zmk_behavior_binding_event event) {
    rp1c_reset_cache();
    LOG_DBG("predict reset binding");
    return ZMK_BEHAVIOR_OPAQUE;
}

static int predict_reset_released(struct zmk_behavior_binding *binding,
                                  struct zmk_behavior_binding_event event) {
    return ZMK_BEHAVIOR_OPAQUE;
}

static const struct behavior_driver_api predict_reset_driver = {
    .binding_pressed = predict_reset_pressed,
    .binding_released = predict_reset_released,
#if IS_ENABLED(CONFIG_ZMK_BEHAVIOR_METADATA)
    .get_parameter_metadata = zmk_behavior_get_empty_param_metadata,
#endif
};

BEHAVIOR_DT_INST_DEFINE(0, NULL, NULL, NULL, NULL, POST_KERNEL,
                        CONFIG_KERNEL_INIT_PRIORITY_DEFAULT, &predict_reset_driver);

#endif
