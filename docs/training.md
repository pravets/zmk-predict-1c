# Обучение модели и сборка словаря

В репозитории нет никаких материалов 1С и результатов обучения: `.hbk`, выгрузки
конфигураций, корпус и готовые ассеты пользователь готовит из своих источников сам. Все
пути ниже — локальные каталоги (`corpus/`, `artifacts/`, `src/gen/`), они в `.gitignore`.

Пайплайн состоит из четырёх независимых частей:

1. разбор справочных файлов 1С (`.hbk`) → имена платформы (словарь и поток для обучения);
2. разбор выгрузки вашей конфигурации (EDT или Designer) → имена общих модулей и их
   экспортных API-методов (тексты модулей не выгружаются);
3. обучение/дообучение модели MKS1 и сборка словаря;
4. упаковка ассетов в `src/gen/` и проверка паритета.

Все команды выполняются из корня репозитория модуля (или с путями относительно него).
Нужны Python 3.13, `torch` (CPU достаточно) и `numpy`:

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python --extra-index-url https://download.pytorch.org/whl/cpu \
    torch numpy
# или: .venv/bin/pip install -r requirements.txt
```

Скрипты `training/*.py` сами добавляют соседние модули в `sys.path`, поэтому запускать их
можно как `python training/<script>.py ...` из корня репозитория.

## 1. Разбор `.hbk` (справочная система 1С)

Нужны три файла из установленной платформы 1С (положить в `corpus/hbk/`, этот каталог в
`.gitignore`):

| Файл | Содержимое |
|---|---|
| `shcntx_ru.hbk` | синтакс-помощник: объекты, методы, свойства, события, конструкторы |
| `shlang_ru.hbk` | ключевые слова и инструкции языка BSL |
| `shquery_ru.hbk` | ключевые слова языка запросов |

`.hbk` — это связанный список блоков, внутри которого ZIP с HTML/ST-деревом.
Распаковка и извлечение:

```bash
python training/unpack_hbk.py corpus/hbk/shcntx_ru.hbk artifacts/hbk_html/objects
python training/unpack_hbk.py corpus/hbk/shlang_ru.hbk artifacts/hbk_html/lang
python training/unpack_hbk.py corpus/hbk/shquery_ru.hbk artifacts/hbk_html/query

python training/hbk_extract.py --src artifacts/hbk_html/objects --out artifacts/hbk
python training/hbk_keywords.py --lang artifacts/hbk_html/lang \
    --query artifacts/hbk_html/query --out artifacts/hbk_keywords.json
python training/hbk_streams.py --hbk artifacts/hbk   # ids_stream.bsl + syntax_stream.bsl
```

Что получается:

- `artifacts/hbk/identifiers.json` — по записи на страницу: имя RU/EN, вид, тип, синтаксис,
  описание, примеры кода;
- `artifacts/hbk/identifiers.txt` — уникальные имена;
- `artifacts/hbk/samples.bsl`, `idents_stream.bsl`, `syntax_stream.bsl` — дополнительные
  текстовые потоки для обучения (опционально);
- `artifacts/hbk_keywords.json` — ключевые слова языка и запросов.

Сборка словаря «платформа из справки» (по умолчанию без корпуса БСП; `--with-corpus`
добавляет токены из корпусного словаря):

```bash
python training/dict_hbk_merge.py --hbk artifacts/hbk/identifiers.json \
    --keywords artifacts/hbk_keywords.json --out artifacts/dict_hbk
```

Записи словаря получают флаги контекста: `member` (метод/свойство/событие/конструктор),
`top` (ключевое слово, тип, глобальный контекст), `corpus` (встречалось в корпусе).
Тиры: top → 3, member → 2. В прошивке: после точки допустимы только `member`,
после пробела — только `top`.

## 2. Разбор исходников конфигурации (EDT / Designer)

Поддерживаются:

- **1C:EDT**: корень — каталог `src` проекта, внутри `Configuration/Configuration.mdo`;
- **выгрузка Designer**: корень — каталог с `Configuration.xml`.

Формат определяется автоматически. Модули берутся из `CommonModules/<Имя>/Module.bsl` (EDT)
или `CommonModules/<Имя>/Ext/Module.bsl` (Designer). Полные тексты модулей **не выгружаются**:
собираются имена общих модулей и экспортные процедуры/функции, объявленные внутри областей
`ПрограммныйИнтерфейс` и `СлужебныйПрограммныйИнтерфейс` (список областей настраивается
`--regions`).

```bash
# 1) разбор метаданных
python training/parse_config.py --src /путь/к/src_проекта --out artifacts/meta_myconfig

# 2) отбор нужных видов: общие модули + экспортные методы
python training/meta_filter.py --src artifacts/meta_myconfig \
    --out artifacts/meta_myconfig_mods --kinds commonModule,exportMethod

# 3) сборка словаря: платформа + имена вашей конфигурации
python training/make_dict.py \
    --platform artifacts/dict_hbk/dict.json \
    --meta artifacts/meta_myconfig_mods/dict_names.jsonl \
    --out artifacts/dict_custom \
    --max-new-methods 2000
```

Пояснения:

- `parse_config.py` пишет `names.jsonl`, `owners.json`, `synonyms.jsonl`, `corpus.txt`,
  `meta.json`, `stats.json`; в `names.jsonl` запись = один идентификатор с владельцем,
  видом, синонимом и частотой;
- `meta_filter.py` оставляет выбранные `kinds`, делает `dict_names.jsonl` (слова 4…36
  символов — окно словаря прошивки) и синтетический `corpus.txt` вида `ОбщийМодуль.Имя`,
  `Имя.Метод`, `Имя.Метод();` для обучения;
- `make_dict.py`: по умолчанию берутся **все** модули и все их API-методы;
  `--max-new-methods N` добавляет только топ-N уникальных методов по частоте, которых ещё нет в
  платформенном словаре (модули при этом добавляются все). `--max-methods N` — ограничение
  всех методов (для симуляций).

## 3. Обучение модели

Базовый текстовый корпус для обучения модели пользователь берёт сам (например, БСП 3.1 —
`1c-syntax/ssl_3_1`, лицензия CC-BY-4.0 — или собственные модули) и кладёт `*.bsl` в
`corpus/ssl/`. Для обучения на именах своей конфигурации добавьте синтетический поток имён
через `--extra` (формат `путь:повторов`):

```bash
python training/data1c.py --corpus corpus/ssl --out artifacts/data3 \
    --extra artifacts/meta_myconfig_mods/corpus.txt:1
```

Модель MKS1: 100 символов (буквы обоих алфавитов в нижнем регистре, цифры, знаки, пробел/BOS),
37 224 параметра, файл `model.bin` 37 428 байт. Обучение с нуля или дообучение с `--init`:

```bash
# базовая модель на корпусе БСП
python training/data1c.py --corpus corpus/ssl --out artifacts/data
python training/train1c.py --data artifacts/data --out artifacts/run2 \
    --steps 4000 --batch 64 --lr 0.0012 --seed 2 --eval-every 500

# дообучение на именах своей конфигурации
python training/train1c.py --data artifacts/data3 --out artifacts/run3 \
    --init artifacts/run2/model.bin \
    --steps 4000 --batch 64 --lr 0.0012 --seed 3 --eval-every 500
```

Метрики (ориентир, получено на БСП + конфигурация автора):

| Модель | val loss (БСП) | loss/char на именах конфигурации |
|---|---|---|
| run2 (БСП, init для run3) | 1.0469 | 1.5211 |
| run3 (+ имена конфигурации) | 1.0330 | 1.2839 (−16 %) |

Оценка:

```bash
python training/evaluate1c.py --model artifacts/run3/model.bin \
    --data artifacts/data3 --out artifacts/run3/evaluation.json
python training/eval_names.py --text artifacts/meta_myconfig_mods/corpus.txt \
    --model run2=artifacts/run2/model.bin --model run3=artifacts/run3/model.bin
```

Симуляция правил прошивки (контекст, развилка, порог) на тексте без железа:

```bash
python training/firmware_sim.py --warm --diverge-conf 0.95 --threshold 0.80 \
    --model artifacts/run3/model.bin --dict artifacts/dict_custom/dict.json \
    --text мой_фрагмент.bsl --limit 60000
```

`--limit` здесь должен быть не меньше числа записей в словаре (ограничение имитирует
размер упакованного словаря в прошивке).

## 4. Упаковка ассетов и прошивка

```bash
python firmware/pack_assets.py \
    --dict artifacts/dict_custom/dict.json \
    --model artifacts/run3/model.bin \
    --limit 12000 \
    --c-out src/gen
```

Скрипт печатает `{"entries": ..., "dict_bytes": ..., "model_bytes": ...}` и проверяет
round-trip словаря. Он создаёт `src/gen/assets_1c.c` и `src/gen/symbols_1c.h` (каталог
`src/gen/` в `.gitignore`; в поставке его нет). После этого пересоберите прошивку
клавиатуры (см. `docs/integration.md`).

Формат словаря D1C1 (подробно в docstring `firmware/pack_assets.py`): заголовок
`"D1C1"`, число записей, размер блока 32, смещения блоков; фронт-кодированные записи
(общий префикс с предыдущим словом блока), маска регистра и флаги контекста.

### Размеры и лимиты

Ваш образ должен влезть в окно приложения, которое задаёт бутлоадер:

- nice!nano с бутлоадером 0.6.0: максимум **552 960 Б (540 КиБ)**;
- после обновления бутлоадера до Adafruit 0.11.0: **802 816 Б (784 КиБ)**.

Ориентиры по локальным замерам (приватные данные, в поставку не входят):

| Сборка | FLASH | UF2 |
|---|---|---|
| платформенный словарь 8 224 / 132 331 Б + модель run2 | 403 236 Б | 806 912 Б |
| + модули и топ-2000 методов (12 251 / 204 365 Б + run3, `-O2`/RoPE) | 475 268 Б | 950 784 Б |

Оценка по размеру словаря (ключ к подбору `--limit` и `--max-new-methods`):
+2000 методов ≈ 204 КБ словаря и ~475 КБ FLASH; +5000 ≈ 266 КБ / ~535 КБ (впритык к 540 КиБ);
+7000 и «все методы» в 540 КиБ уже не влезают. Оставляйте запас на обновления кода.

## 5. Проверки паритета C ↔ Python

Сборка host-харнесса:

```bash
gcc -O2 -std=c99 -I include -I src -I src/gen \
    firmware/test_host.c src/model.c src/predict.c src/words.c \
    src/complete.c src/gen/assets_1c.c -lm -o firmware/test_host
```

Тесты (сверяют `complete.c`/`words.c`/`predict.c` с `complete1c.py` на префиксах из корпуса):

```bash
python firmware/test_host.py --dict artifacts/dict_hbk/dict.json \
    --model artifacts/run2/model.bin --corpus corpus/ssl
python firmware/test_slide.py --dict artifacts/dict_hbk/dict.json \
    --model artifacts/run2/model.bin --corpus corpus/ssl
```

После изменения `complete.c`/`words.c`/`predict.c` и перед публикацией прошивки убедитесь,
что оба теста дают `mismatches=0`.

## Приватность и лицензии

- БСП 3.1 распространяется под CC-BY-4.0 — базовую модель можно публиковать;
- имена и методы из **проприетарных** конфигураций (1С:ERP, типовые конфигурации, ваши
  проекты) — приватные данные. Не публикуйте словари/модели, обученные на них, и не
  коммитьте `artifacts/`, `corpus/`, а также перегенерированный `src/gen/assets_1c.c`
  в публичный репозиторий;
- тексты модулей конфигурации парсер не выгружает (только имена и экспортные API-методы),
  но и они могут быть чувствительными — храните `meta_*` локально.
