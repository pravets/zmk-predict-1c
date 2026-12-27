# zmk-predict-1c

![License](https://img.shields.io/github/license/pravets/zmk-predict-1c)
[![Telegram](https://telegram-badge.vercel.app/api/telegram-badge?channelId=@pravets_IT)](https://t.me/+GKGRmAwghxllYzIy)

**Language:** [Русский](README.md) | English

A pluggable ZMK module for predictive word completion for **1C:Enterprise (BSL)**
directly on the keyboard: a compact neural network (MKS1, 37,428 bytes) + a compressed
dictionary of platform and project names, with no host-side software.

License — MIT (`LICENSE`). Weight format — MKS1 (`training/model1c.py`). The module ships
with scripts for parsing 1C reference files (`.hbk`) and configuration sources
(EDT / Designer), a pipeline for training the model and building the dictionary, and
documentation for connecting it to your keyboard.

**No 1C materials or trained data are included in the distribution**: no `.hbk` reference
files, no configuration dumps, and no dictionaries/models derived from them. Users prepare
their own training data from sources they own or are licensed to use, and generate
`src/gen/` themselves (see [`docs/training.md`](docs/training.md), docs are currently in Russian).

## Features

- completes the current word when a separate `&predict_accept` binding is pressed (usually
  on a combo, not on the real Tab key — Tab stays free for 1C);
- contextual rule: after a dot — only member names (methods/properties), after a space —
  only top-level names (types, keywords, common modules);
- case is restored from the dictionary; both EN/RU layouts are supported (Windows);
- fork handling: with several candidates it inserts only the common prefix, while the model
  chooses a letter only when confidence ≥ 0.95; otherwise no suggestion is offered;
- Backspace rolls back the last character in the model and recomputes the suggestion
  without dropping the context;
- the `&predict_reset` binding (usually on a separate combo) resets the model state and the
  current word — useful if junk has accumulated in the context;
- if the board has `zmk,backlight` with `led0`/`led1`/`led2` aliases (Keyatura:
  red/green/blue), the accept combo signals the result: green — completion inserted,
  red — word not in the dictionary, blue — ambiguity; reset blinks all three;
- an accepted completion remains part of the word (you can keep typing a longer identifier);
- the model context is continuous, including Enter/Tab (treated as space), with a sliding
  window of 64 characters.

## Repository layout

```
zephyr/module.yml          ZMK module description (build: cmake, kconfig, dts_root)
CMakeLists.txt, Kconfig    builds the zmk_predict_1c library and CONFIG_ZMK_PREDICT_1C
include/model.h            MKS1 engine interface
src/
  model.c                  MKS1 inference (int8 weights, RoPE, softmax)
  predict.c                model wrapper: history, sliding window, undo
  words.c                  reads the D1C1 dictionary from flash (front-coded blocks)
  complete.c               candidate selection, confidence gate, fork handling, short-word preference
  session.c                prefix/input queue/offer (under a spinlock)
  adapter.c                ZMK event listener, model worker, accept binding
  accept.c                 HID suffix injection
  behavior_predict_accept.c  `zmk,behavior-predict-accept` behavior
  gen/                     generated locally (in .gitignore): assets_1c.c + symbols_1c.h
dts/bindings/behaviors/    binding for `zmk,behavior-predict-accept`
training/                  HBK/1C configuration parsing, training and simulation (Python)
firmware/                  asset packing and host C ↔ Python parity tests
docs/integration.md        how to connect the module to your keyboard
docs/training.md           how to parse HBK/configuration and train your model/dictionary
docs/build.md              local firmware build: Docker or your own toolchain + west
```

Training data, artifacts and generated assets (`corpus/`, `artifacts/`, `src/gen/`,
`.venv/`) are in `.gitignore` — the repository contains only sources and scripts.

## Quick integration

1. Add the module repository to your configuration's `west.yml`:

   ```yaml
   manifest:
     projects:
       - name: zmk-predict-1c
         url: https://github.com/pravets/zmk-predict-1c
         revision: <pinned commit or tag>
         path: modules/zmk-predict-1c
   ```

   For a local build, `-DZMK_EXTRA_MODULES=/path/to/zmk-predict-1c` is enough.

2. In `.conf` (only for the central half, if the keyboard is split):

   ```ini
   CONFIG_ZMK_PREDICT_1C=y
   ```

3. In devicetree (`<keymap>.dtsi` or `.keymap`), add the behaviors and bindings, for
   example combos on two keys available on the base layers:

   ```dts
   / {
       behaviors {
           rp_accept: predict_accept {
               compatible = "zmk,behavior-predict-accept";
               #binding-cells = <0>;
               display-name = "Predict Accept";
           };

           rp_reset: predict_reset {
               compatible = "zmk,behavior-predict-reset";
               #binding-cells = <0>;
               display-name = "Predict Reset";
           };
       };

       combos {
           compatible = "zmk,combos";
           cmbAccept {
               bindings = <&rp_accept>;
               key-positions = <25 26>;       /* your positions in the transform */
               layers = <0 1>;
               timeout-ms = <60>;
               require-prior-idle-ms = <200>;
           };

           cmbReset {
               bindings = <&rp_reset>;
               key-positions = <15 16>;       /* model cache reset hotkey */
               layers = <0 1>;
               timeout-ms = <60>;
               require-prior-idle-ms = <200>;
           };
       };
   };
   ```

4. Before the first build, prepare your own data and generate `src/gen/`: parse your
   `.hbk` files and configuration dump, train the model and pack the assets according to
   [`docs/training.md`](docs/training.md). Without `src/gen/assets_1c.c` and
   `src/gen/symbols_1c.h`, CMake stops the build with a clear error — no ready-made data
   is included in the module.

5. Build the firmware locally — in a ZMK Docker container or with your own toolchain
   (west + Zephyr SDK): step by step in [`docs/build.md`](docs/build.md).

Details and limitations (layouts, layers, language switching, migrating to another
keyboard) are in [`docs/integration.md`](docs/integration.md).

## Checks

Host C ↔ Python parity (after building `firmware/test_host`):

```bash
python firmware/test_host.py --dict artifacts/dict_hbk/dict.json \
    --model artifacts/run2/model.bin --corpus corpus/ssl
python firmware/test_slide.py --dict artifacts/dict_hbk/dict.json \
    --model artifacts/run2/model.bin --corpus corpus/ssl
```

Expected: `mismatches=0`. Simulation of suggestion rules on text:

```bash
python training/firmware_sim.py --warm --diverge-conf 0.95 --threshold 0.80 \
    --model artifacts/run2/model.bin --dict artifacts/dict_hbk/dict.json \
    --text text.bsl
```

## Performance and limits

- dictionary lookup — binary search over blocks + front-coded scan (sub-millisecond);
- perceived latency — the `RP_PAUSE_MS` pause (120 ms) + at most one `ms_step` per suffix
  character; the hot `model.c`/`complete.c` files are built with `-O2`, cos/sin for RoPE are
  computed once per step;
- prefix 3…32 characters, suffix up to 20, dictionary words 4…36 characters, up to 64
  candidates;
- image size is limited by the bootloader: nice!nano 0.6.0 — 540 KiB, updated 0.11.0 —
  784 KiB; a local build example with user data (a 12,251-entry dictionary + a fine-tuned
  model, not included): FLASH 475,268 B, UF2 950,784 B. More in `docs/training.md`.

## Licenses and privacy

- all code in the repository (module, scripts, documentation) is **MIT**, see `LICENSE`;
- no third-party sources are bundled; a note on 1C data is in
  [`THIRD_PARTY.md`](THIRD_PARTY.en.md);
- the repository contains no 1C data: no `.hbk` files, no configuration dumps, and no
  derived dictionaries or models; all scripts only process data supplied by the user;
- users are responsible for the license of their source materials (1C reference
  documentation, БСП, configurations); results trained on proprietary data (module names,
  methods, dictionaries, weights) must not be published in a public repository —
  `corpus/`, `artifacts/`, `src/gen/` are in `.gitignore`.
