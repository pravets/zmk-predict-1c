# Локальная сборка прошивки

Готовых обученных данных в модуле нет (`src/gen/` генерируется только локально), поэтому
прошивку с предиктором нельзя собрать «из коробки» на чужом CI — сборка выполняется у себя:
либо в Docker-контейнере ZMK, либо с локально установленным тулчейном + west. Ниже оба пути.

## Что понадобится

- исходники вашей клавиатуры (config-репозиторий с `config/` и при необходимости `boards/shields/`);
- этот модуль (`zmk-predict-1c`);
- ZMK v0.3 (или ваша закреплённая ревизия ZMK) как west-проект;
- сгенерированные `src/gen/assets_1c.c` и `src/gen/symbols_1c.h` (см. `docs/training.md`);
- образец конфигурации: `CONFIG_ZMK_PREDICT_1C=y` и DT-узлы `predict_accept` + combo
  (см. `docs/integration.md`).

Пример ниже — для `keyatura` на `nice_nano_v2`; подставьте свои `board`, `shield`, сниппеты
и пути.

## Вариант 1. Docker (ничего не ставим на хост)

Образ `zmkfirmware/zmk-dev-arm:3.5` — официальный dev-образ ZMK v0.3 (тот же, что в
`.devcontainer/` шаблонов ZMK): внутри уже есть west, cmake, ninja и ARM-тулчейн Zephyr.

```bash
# один раз: общий том для кэша ZMK и workspace, чтобы не скачивать ZMK каждый раз
mkdir -p ~/zmk-ws
docker run --rm -it \
  -v ~/zmk-ws:/work \
  -v zmk-dev-home:/root \
  -v "$PWD/zmk-predict-1c":/modules/zmk-predict-1c \
  -v "$PWD/my-keyboard-config":/config:ro \
  zmkfirmware/zmk-dev-arm:3.5 bash
```

Внутри контейнера:

```bash
cd /work

# первый раз: workspace ZMK v0.3 (можно пропустить, если /work уже инициализирован)
west init -m https://github.com/zmkfirmware/zmk.git --mr v0.3
west update
west zephyr-export

west build -s zmk/app -d /work/build/keyatura -b nice_nano_v2 \
  -S studio-rpc-usb-uart -- \
  -DSHIELD=keyatura \
  -DCONFIG_ZMK_STUDIO=y \
  -DZMK_CONFIG=/config \
  -DZMK_EXTRA_MODULES=/modules/zmk-predict-1c
```

Модуль смонтирован с записью: сгенерированный `src/gen/` останется на хосте и переживёт
пересоздание контейнера. Контейнер работает от root — если генерируете ассеты внутри него,
поправьте владельца файлов на хосте (`chown -R "$USER" ...`) или генерируйте ассеты на
хосте до запуска контейнера.

Результат: `/work/build/keyatura/zephyr/zmk.uf2` (на хосте — `~/zmk-ws/build/keyatura/zephyr/zmk.uf2`).

Особенности:

- `-S studio-rpc-usb-uart` — флаг **west**, ставится ДО `--`; после `--` он превращается в
  CMake-аргумент и молча игнорируется;
- если ваш config-репозиторий уже содержит свой `config/west.yml` с модулями, вместо
  ручного `west init -m ...` инициализируйте workspace по нему (`west init -l config` из
  корня его workspace) и добавьте туда `zmk-predict-1c` проектом или через
  `-DZMK_EXTRA_MODULES`;
- для split-клавиатур собирайте только central-цель; периферия модуль не включает
  (Kconfig-зависимость).

## Вариант 2. Локальный тулчейн (без Docker)

Проверенная связка на Linux x86_64: Python 3.13 + Zephyr SDK 0.16.5 + west.

### 1. Python-окружение для west

```bash
python3.13 -m venv ~/zmk-venv
~/zmk-venv/bin/pip install \
  west ninja pyelftools intelhex canopen packaging pyyaml pykwalify \
  anytree python-dateutil jsonschema 'setuptools<81' 'protobuf<5'
export PATH="$HOME/zmk-venv/bin:$PATH"
```

Почему именно так:

- Python 3.14 плохо сочетается с nanopb в ZMK v0.3: нужен `setuptools<81` (модуль
  `pkg_resources`) и `protobuf<5` (в 4.x ломается `_upb` на 3.14) — надёжнее 3.13;
- nanopb-генератор вызывает системный `protoc`; поставьте `protobuf-compiler`
  (`sudo apt install protobuf-compiler`) или положите совместимый `protoc` в `PATH`;
- системные пакеты для сборки ZMK: `git cmake ninja-build gperf device-tree-compiler
  python3-dev` (обычно хватает `build-essential` + перечисленного).

### 2. Zephyr SDK

```bash
curl -LO https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v0.16.5/zephyr-sdk-0.16.5_linux-x86_64.tar.xz
sudo mkdir -p /opt/zephyr-sdk
sudo tar xf zephyr-sdk-0.16.5_linux-x86_64.tar.xz -C /opt/zephyr-sdk
sudo /opt/zephyr-sdk/zephyr-sdk-0.16.5/setup.sh   # или просто export ниже
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=/opt/zephyr-sdk/zephyr-sdk-0.16.5
```

SDK качается один раз (~1 ГБ), ставится в постоянный каталог (не в `/tmp` и не в
временный кэш, который может быть вычищен). Можно использовать и `arm-zephyr-eabi`-тулчейн
с `ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb`, но SDK 0.16.5 повторяет CI ZMK v0.3.

### 3. Workspace ZMK

```bash
mkdir -p ~/zmk-ws && cd ~/zmk-ws
west init -m https://github.com/zmkfirmware/zmk.git --mr v0.3
west update
west zephyr-export
```

Если у вашего config-репозитория свой `west.yml` — используйте `west init -l <путь-к-config>`
вместо `-m ...` (манифест должен указывать `self.path` на каталог конфигурации).

### 4. Сборка

```bash
cd ~/zmk-ws
west build -s zmk/app -d build/keyatura -b nice_nano_v2 \
  -S studio-rpc-usb-uart -- \
  -DSHIELD=keyatura \
  -DCONFIG_ZMK_STUDIO=y \
  -DZMK_CONFIG=/абсолютный/путь/my-keyboard-config/config \
  -DZMK_EXTRA_MODULES=/абсолютный/путь/zmk-predict-1c
```

- `-d build/<target>` — отдельный каталог на цель, чтобы сборки не мешали друг другу;
- `-p` (`--pristine`) — пересобрать с нуля после правок CMake/ассетов;
- результат — `build/<target>/zephyr/zmk.uf2`;
- если в вашем config-репозитории модуль уже прописан в `west.yml`, `-DZMK_EXTRA_MODULES`
  не нужен;
- для split: центральная половина/донгл — с `-DZMK_CONFIG`, периферия — обычная сборка без
  `CONFIG_ZMK_PREDICT_1C`.

## Прошивка UF2

1. Переведите плату в бутлоадер (двойной сброс) — появится USB-диск `NICENANO` (или другой
   для вашей платы).
2. Скопируйте `build/<target>/zephyr/zmk.uf2` на диск; после записи плата перезагрузится.
3. Для split-клавиатуры перепрошивайте только central (и `settings_reset` при смене привязок
   по инструкции вашей конфигурации).

Ограничение размера образа задаёт бутлоадер: nice!nano 0.6.0 — максимум 552 960 Б (540 КиБ)
на приложение; после обновления бутлоадера до Adafruit 0.11.0 — 802 816 Б (784 КиБ).
Если `west build` зелёный, а UF2 не принимается бутлоадером — проверьте размер
`zephyr/zmk.uf2` (≤ ~1 105 920 Б для 0.6.0) и уменьшите словарь (`--limit`,
`--max-new-methods` в `pack_assets.py` / `make_dict.py`).
