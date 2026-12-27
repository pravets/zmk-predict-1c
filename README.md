# zmk-predict-1c

![License](https://img.shields.io/github/license/pravets/zmk-predict-1c)
[![Telegram](https://telegram-badge.vercel.app/api/telegram-badge?channelId=@pravets_IT)](https://t.me/+GKGRmAwghxllYzIy)

**Язык:** Русский | [English](README.en.md)

Подключаемый модуль ZMK с предиктивным дополнением слов для **1С:Предприятие (BSL)**
прямо на клавиатуре: компактная нейросеть (MKS1, 37 428 байт) + сжатый словарь
платформенных и проектных имён, без софта на хосте.

Лицензия — MIT (`LICENSE`). Формат весов — MKS1 (`training/model1c.py`). В комплекте —
скрипты разбора
справочных файлов 1С (`.hbk`) и исходников конфигураций (EDT / Designer), пайплайн
обучения модели и сборки словаря, а также документация по подключению к своей клавиатуре.

**В поставку не входят никакие материалы 1С и никакие обученные данные**: ни справочные
`.hbk`, ни выгрузки конфигураций, ни словари/модели, полученные из них. Пользователь сам
готовит обучающие данные из принадлежащих/лицензированных ему источников и генерирует
`src/gen/` (см. [`docs/training.md`](docs/training.md)).

## Что умеет

- дополняет текущее слово по нажатию отдельного биндинга `&predict_accept` (обычно на комбо,
  не на настоящий Tab — Tab остаётся свободным для 1С);
- контекстное правило: после точки — только имена-члены (методы/свойства), после пробела —
  только верхнеуровневые имена (типы, ключевые слова, общие модули);
- регистр восстанавливается по словарю; поддерживаются раскладки EN/RU (Windows);
- развилка: при нескольких кандидатах подставляет только общий префикс, а модель выбирает
  букву только при уверенности ≥ 0.95; иначе предложения нет;
- Backspace откатывает последний символ в модели и заново считает подсказку, не стирая контекст;
- биндинг `&predict_reset` (обычно на отдельное комбо) сбрасывает состояние модели и текущее слово — если в контексте накопился мусор;
- если в плате есть `zmk,backlight` с алиасами `led0`/`led1`/`led2` (Keyatura: красный/зелёный/синий), комбо accept сигналит результатом: зелёный — дополнение вставлено, красный — слова нет в словаре, синий — неоднозначность; сброс мигает всеми тремя;
- принятое дополнение остаётся частью слова (можно продолжать длинный идентификатор);
- контекст модели непрерывный, включая Enter/табуляцию (как пробел), скользящее окно 64 символа.

## Состав репозитория

```
zephyr/module.yml          описание ZMK-модуля (build: cmake, kconfig, dts_root)
CMakeLists.txt, Kconfig    сборка библиотеки zmk_predict_1c и CONFIG_ZMK_PREDICT_1C
include/model.h            интерфейс MKS1-движка
src/
  model.c                  инференс MKS1 (int8-веса, RoPE, softmax)
  predict.c                обёртка модели: история, скользящее окно, undo
  words.c                  чтение словаря D1C1 из flash (фронт-кодированные блоки)
  complete.c               выбор кандидатов, confidence-gate, развилка, предпочтение короткого
  session.c                префикс/очередь ввода/готовое предложение (под спинлоком)
  adapter.c                слушатель ZMK-событий, воркер модели, биндинг принятия
  accept.c                 HID-инъекция суффикса
  behavior_predict_accept.c  behavior `zmk,behavior-predict-accept`
  gen/                     генерируется локально (в .gitignore): assets_1c.c + symbols_1c.h
dts/bindings/behaviors/    binding для `zmk,behavior-predict-accept`
training/                  разбор HBK, конфигураций 1С, обучение и симуляция (Python)
firmware/                  упаковка ассетов и host-тесты паритета C ↔ Python
docs/integration.md        как подключить модуль к своей клавиатуре
docs/training.md           как разобрать HBK/конфигурацию и обучить свою модель/словарь
docs/build.md              локальная сборка прошивки: Docker или свой тулчейн + west
```

Учебные данные, артефакты и сгенерированные ассеты (`corpus/`, `artifacts/`, `src/gen/`,
`.venv/`) в `.gitignore` — в репозитории лежат только исходники и скрипты.

## Быстрое подключение

1. Добавьте репозиторий модуля в `west.yml` вашей конфигурации:

   ```yaml
   manifest:
     projects:
       - name: zmk-predict-1c
         url: https://github.com/pravets/zmk-predict-1c
         revision: <закреплённый коммит или тег>
         path: modules/zmk-predict-1c
   ```

   Для локальной сборки достаточно `-DZMK_EXTRA_MODULES=/путь/к/zmk-predict-1c`.

2. В `.conf` (только для central, если клавиатура split):

   ```ini
   CONFIG_ZMK_PREDICT_1C=y
   ```

3. В devicetree (`<keymap>.dtsi` или `.keymap`) добавьте behavior и биндинг, например
   комбо на двух клавишах, доступное на базовых слоях:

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
               key-positions = <25 26>;       /* ваши позиции в transform */
               layers = <0 1>;
               timeout-ms = <60>;
               require-prior-idle-ms = <200>;
           };

           cmbReset {
               bindings = <&rp_reset>;
               key-positions = <15 16>;       /* хоткей сброса кэша модели */
               layers = <0 1>;
               timeout-ms = <60>;
               require-prior-idle-ms = <200>;
           };
       };
   };
   ```

4. Перед первой сборкой подготовьте собственные данные и сгенерируйте `src/gen/`:
   разберите свои `.hbk` и выгрузку конфигурации, обучите модель и упакуйте ассеты по
   [`docs/training.md`](docs/training.md). Без `src/gen/assets_1c.c` и `src/gen/symbols_1c.h`
   CMake остановит сборку с понятной ошибкой — готовых данных в модуле нет.

5. Соберите прошивку локально — в Docker-контейнере ZMK или со своим тулчейном (west +
   Zephyr SDK): пошагово в [`docs/build.md`](docs/build.md).

Подробности и ограничения (раскладки, слои, смена языка, миграция на другую клавиатуру) —
в [`docs/integration.md`](docs/integration.md).

## Проверки

Host-паритет C ↔ Python (после сборки `firmware/test_host`):

```bash
python firmware/test_host.py --dict artifacts/dict_hbk/dict.json \
    --model artifacts/run2/model.bin --corpus corpus/ssl
python firmware/test_slide.py --dict artifacts/dict_hbk/dict.json \
    --model artifacts/run2/model.bin --corpus corpus/ssl
```

Ожидаемо: `mismatches=0`. Симуляция правил подсказок на тексте:

```bash
python training/firmware_sim.py --warm --diverge-conf 0.95 --threshold 0.80 \
    --model artifacts/run2/model.bin --dict artifacts/dict_hbk/dict.json \
    --text текст.bsl
```

## Производительность и лимиты

- поиск по словарю — бинарный поиск по блокам + фронт-кодированный скан (доли миллисекунды);
- ощущаемая задержка — пауза `RP_PAUSE_MS` (120 мс) + до одного `ms_step` на символ суффикса;
  горячие `model.c`/`complete.c` собраны с `-O2`, cos/sin для RoPE считаются один раз на шаг;
- префикс 3…32 символа, суффикс до 20, словарь слов 4…36 символов, до 64 кандидатов;
- лимит образа задаёт бутлоадер: nice!nano 0.6.0 — 540 КиБ, обновлённый 0.11.0 — 784 КиБ;
  локальный пример сборки с пользовательскими данными (словарь 12 251 запись + дообученная
  модель, в поставку не входят): FLASH 475 268 Б, UF2 950 784 Б. Подробнее — в `docs/training.md`.

## Лицензии и приватность

- весь код репозитория (модуль, скрипты, документация) — **MIT**, см. `LICENSE`;
- сторонних исходников в репозитории нет; заметка о данных 1С — в [`THIRD_PARTY.md`](THIRD_PARTY.md);
- в репозитории нет данных 1С: ни `.hbk`, ни выгрузок конфигураций, ни производных словарей
  и моделей; все скрипты только обрабатывают данные, которые пользователь предоставляет сам;
- пользователь отвечает за лицензию исходных материалов (справка 1С, БСП, конфигурации);
  результаты обучения на проприетарных данных (имена модулей, методы, словари, веса) не
  должны попадать в публичный репозиторий — `corpus/`, `artifacts/`, `src/gen/` в `.gitignore`.
