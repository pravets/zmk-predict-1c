if(CONFIG_ZMK_PREDICT_1C)
  if(NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/src/gen/assets_1c.c" OR
     NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/src/gen/symbols_1c.h")
    message(FATAL_ERROR
      "zmk-predict-1c: trained assets are not included. Generate "
      "src/gen/assets_1c.c and src/gen/symbols_1c.h from your own data "
      "(see docs/training.md): python firmware/pack_assets.py "
      "--dict <dict.json> --model <model.bin> --c-out src/gen")
  endif()
  zephyr_library_named(zmk_predict_1c)
  zephyr_library_include_directories(include src src/gen ${CMAKE_SOURCE_DIR}/include)
  zephyr_library_sources(
    src/model.c
    src/gen/assets_1c.c
    src/predict.c
    src/words.c
    src/complete.c
    src/session.c
    src/adapter.c
    src/accept.c
    src/behavior_predict_accept.c
    src/behavior_predict_reset.c
    src/led.c
  )
endif()
