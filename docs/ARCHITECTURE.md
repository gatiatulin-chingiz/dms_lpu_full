# Архитектура приложения «Сверка ЛПУ (ДМС)»

Документ описывает, как устроено приложение: слои, модули, поток данных, точки расширения и
жёсткие инварианты. Рассчитан на разработчика, который впервые открывает проект.

- Версия документа: см. `CHANGELOG.md` (последнее изменение — 2026-09-27).
- Точка входа в UI: [`app.py`](../app.py) · Точка входа в логику: [`src/pipeline.py`](../src/pipeline.py)
- Пошаговое объяснение «для пользователя» (без кода): [`docs/how-it-works.html`](how-it-works.html)
- Словарь кодов ЛПУ (регион, тип, филиалы): [`docs/lpu_codes_dictionary.md`](lpu_codes_dictionary.md) (пересборка: [`scripts/export_lpu_code_dictionary.py`](../scripts/export_lpu_code_dictionary.py))
- Пользовательская инструкция: [`README.md`](../README.md)

---

## 1. Назначение и границы

Приложение сопоставляет **ЛПУ из задания заказчика** (файл ЗАДАНИЕ) со **справочником ЛПУ страховой
компании** (файл СПИСОК ЛПУ) и проставляет в задание код ЛПУ и служебные колонки сверки. Затем
выполняется **второй барьер** — проверка найденного ЛПУ по справочнику действующего договора
(«ЛПУ из договора»).

| | |
|---|---|
| **Вход** | ЗАДАНИЕ (xlsx/xls/csv/pdf) + СПИСОК ЛПУ (xlsx/xls/csv/pdf) + необязательный файл «ЛПУ из договора» |
| **Выход** | Excel: исходное ЗАДАНИЕ, дозаполненное колонками сверки, + лист «Сводка»; предпросмотр в UI (до 100 строк) |
| **Тип** | Локальное однопроцессное приложение: Streamlit UI + библиотека `src/` |
| **Состояние** | Дисковый кэш нормализованного справочника (`cache/lpu_list/`); в остальном stateless |
| **Сеть** | Только один внешний вызов — нормализация адресов через Ahunter (опционально, по `.env`) |
| **Не является** | Не сервис, не БД, не очередь. API/CLI-контур отсутствует (см. §11–12) |

Приложение **не обучается** и не использует ML: совпадение считается детерминированными правилами
(нормализация + rapidfuzz/Левенштейн + бонусы + пороги из YAML).

---

## 2. Слои

```
┌───────────────────────────────────────────────────────────────────────────────┐
│ Слой 1. ПРЕДСТАВЛЕНИЕ            app.py (Streamlit)                           │
│  3 режима загрузки · этапы · прогресс/ETA · Стоп · метрики · предпросмотр     │
│  · кнопка «Скачать результат Excel» · ручная правка шапки и маппинга          │
└───────────────────────────────┬───────────────────────────────────────────────┘
                                │ run_matching(...)  ← единственный вызов логики
┌───────────────────────────────▼───────────────────────────────────────────────┐
│ Слой 2. ОРКЕСТРАЦИЯ              src/pipeline.py                              │
│  RunStats · PipelineResult · порядок этапов · склейка колонок договора        │
│  · сборка Excel · лист «Сводка» · warnings                                    │
└──┬──────────┬──────────┬──────────┬──────────┬──────────┬───────────────────┘
   │          │          │          │          │          │
┌──▼───────┐┌─▼────────┐┌▼─────────┐┌▼────────┐┌▼───────┐┌▼──────────────────┐
│ Слой 3.  ││ Слой 4.  ││ Слой 5.  ││ Слой 6. ││ Слой 7.││ Слой 8.           │
│ ВВОД     ││ СТРУКТУРА││ СПРАВОЧ- ││ МАТЧИНГ ││ ОБОГА- ││ ВТОРОЙ БАРЬЕР     │
│          ││ ТАБЛИЦ   ││ НИК+КЭШ  ││         ││ ЩЕНИЕ  ││ (договор)         │
│ file_    ││ header_  ││ lpu_     ││ match.py││ enrich ││ contract_lpu.py   │
│ reader   ││ detect   ││ cache    ││         ││ .py    ││                   │
│ combined ││ normalize││          ││         ││        ││                   │
│ parse_*  ││ firewall ││          ││         ││        ││                   │
│ db_source││          ││          ││         ││        ││                   │
└──────────┘└──────────┘└──────────┘└─────────┘└────────┘└───────────────────┘
   │                                                 │
┌──▼─────────────────────────────────────────────────▼──────────────────────────┐
│ Слой 9. ВЫГРУЗКА                     src/export.py                            │
│  дозаполнение исходного xlsx · цвет/переносы · «Сводка»                       │
└───────────────────────────────────────────────────────────────────────────────┘
┌───────────────────────────────────────────────────────────────────────────────┐
│ Слой 0. ИНФРАСТРУКТУРА   config_utils · config/*.yaml · progress_bar           │
│                          ahunter_client (внешний/локальный нормализатор)      │
└───────────────────────────────────────────────────────────────────────────────┘
┌───────────────────────────────────────────────────────────────────────────────┐
│ ОФФЛАЙН-КОНТУР (вне прода)  parity.py · mainslab_firewall.py · scripts/*      │
└───────────────────────────────────────────────────────────────────────────────┘
```

**Правило зависимостей:** слои знают только «вниз». `app.py` и `pipeline.py` не импортируют
`parity` и Mainslab-функции — это проверяется автотестом (§10).

---

## 3. Карта модулей

### 3.1 Продакшен-контур (`src/`)

| Модуль | Строк | Ответственность | Ключевые сущности |
|---|---:|---|---|
| [`app.py`](../app.py) | 610 | Streamlit-UI: режимы, этапы, прогресс, метрики, скачивание | `PIPELINE_STEPS`, `_init_state`, `_mapping_editor` |
| [`pipeline.py`](../src/pipeline.py) | 339 | Оркестрация сверки, сбор статистики, финальный Excel | `run_matching`, `RunStats`, `PipelineResult` |
| [`file_reader.py`](../src/file_reader.py) | 391 | Чтение xlsx/xlsm/xls/csv/pdf в «сырые» листы | `read_tables`, `SheetTable`, `FileReadError` |
| [`header_detect.py`](../src/header_detect.py) | 495 | Поиск строки шапки + маппинг колонок по алиасам | `detect_header_and_map`, `HeaderCandidate`, `ColumnMappingResult` |
| [`normalize.py`](../src/normalize.py) | 288 | Нормализация имён/шапок, распил «имя+адрес» | `normalize_name`, `split_name_and_address`, `coalesce_name_address` |
| [`mainslab_firewall.py`](../src/mainslab_firewall.py) | 69 | Отсечение колонок/листов — ответов Mainslab | `is_mainslab_result_sheet`, `filter_input_columns` |
| [`parse_zadanie.py`](../src/parse_zadanie.py) | 382 | Разбор ЗАДАНИЯ: листы, гейт пригодности, материализация | `load_zadanie`, `materialize_sheet`, `sheet_eligible_for_matching` |
| [`parse_lpu_list.py`](../src/parse_lpu_list.py) | 123 | Разбор файла СПИСОК ЛПУ | `load_lpu_list`, `materialize_lpu_list`, `LpuListDocument` |
| [`combined.py`](../src/combined.py) | 122 | Разделение комбо-файла (ЗАДАНИЕ + СПИСОК в одном Excel) | `split_combined_file` |
| [`db_source.py`](../src/db_source.py) | 35 | Заглушка источника «БД» | `load_lpu_from_database`, `DatabaseSourceError` |
| [`contract_lpu.py`](../src/contract_lpu.py) | 663 | Второй барьер: индекс договора и проверка строк | `build_contract_index`, `ContractIndex`, `check_rows`, `ContractStats` |
| [`lpu_cache.py`](../src/lpu_cache.py) | 436 | Fingerprint, дедуп, фильтр статусов, дисковый кэш | `get_or_build_lpu_cache`, `prepare_lpu_dataframe`, `file_content_hash` |
| [`ahunter_client.py`](../src/ahunter_client.py) | 362 | Нормализация адресов: Ahunter / локальная заглушка | `get_address_normalizer`, `AddressParts`, `AddressNormCounters` |
| [`match.py`](../src/match.py) | 1678 | Индекс, shortlist, скоринг, статусы, потоки | `LpuIndex`, `match_one`, `match_dataframe`, `score_pair`, `MatchResult` |
| [`enrich.py`](../src/enrich.py) | 232 | Перенос полей справочника в строки ТЗ, сводка статусов | `enrich_sheet`, `summarize_matches` |
| [`export.py`](../src/export.py) | 535 | Дозаполнение исходного xlsx, цвет, группы колонок | `export_filled_zadanie`, `export_result_excel`, `build_column_groups` |
| [`config_utils.py`](../src/config_utils.py) | 49 | Пути проекта, загрузка YAML с кэшем по mtime | `load_column_mapping`, `load_matching_config`, `load_sources_config` |
| [`progress_bar.py`](../src/progress_bar.py) | 160 | Консольный прогресс (для скриптов/паритета) | `ProgressBar` |

### 3.2 Оффлайн-контур (метрики, вне прода)

| Модуль | Ответственность |
|---|---|
| [`parity.py`](../src/parity.py) | Сравнение результата сервиса с эталоном Mainslab: эталонный код есть в нашем списке (все строки, вкл. MULTI), первый код и семейный паритет как диагностика, разбор листов `result*`. **Импортировать в прод нельзя** |
| [`scripts/parity_examples.py`](../scripts/parity_examples.py) | Прогон паритета по `examples/{train,valid,test}` на сэмпле строк, JSON в `out/` |
| [`scripts/filter_parity_eligible.py`](../scripts/filter_parity_eligible.py) | Пересчёт JSON без листов, не проходящих прод-гейт |
| [`scripts/export_valid_annotated.py`](../scripts/export_valid_annotated.py) | Копия задания с колонками сервиса и флагом совпадения с Mainslab (для ручного разбора) |
| [`scripts/build_nightly_report.py`](../scripts/build_nightly_report.py) | Сборка `docs/nightly-report.html` из `out/parity_examples_*.json` |

### 3.3 Данные и конфиги

| Путь | Роль |
|---|---|
| [`config/column_mapping.yaml`](../config/column_mapping.yaml) | Алиасы колонок, якоря шапок, правила договора, enrich-колонки, цвета |
| [`config/matching.yaml`](../config/matching.yaml) | Пороги, веса, стоп-слова, бренды/регионы/филиалы, `normalization_version` |
| [`config/sources.yaml`](../config/sources.yaml) | Источник справочника (`file` / заглушка БД) |
| `cache/lpu_list/*.parquet` + `*.meta.json` | Кэш нормализованного справочника и договора |
| `examples/{train,valid,test}/` | Примеры для паритета: `train` — можно править код, `valid`/`test` — только метрики |
| `samples/*.csv`, `out/*.json`, `docs/nightly-report.html` | Датасеты и артефакты оффлайн-прогонов |

---

## 4. Поток данных (главный сценарий)

Нумерация совпадает с `PIPELINE_STEPS` в [`app.py`](../app.py), которые видит пользователь.

```
 1. Чтение исходных файлов
    upload ─► temp-файл ─► read_tables() ─► [SheetTable(name, raw, source_format)]
                                     │
                    ┌────────────────┼──────────────────────┐
                    ▼                ▼                      ▼
              load_zadanie     load_lpu_list        materialize_contract_sheet
              (листы ТЗ)       (справочник)          (лист(ы) договора)
                    │                │                      │
                    └────► ZadanieDocument / LpuListDocument / ContractLpuFrame
                           + contract_sheets из ЗАДАНИЯ

 2. Определение структуры таблиц
    detect_header_and_map(raw, section) ─► ColumnMappingResult
        {header_row, mapping (logical→колонка), confidence, needs_confirmation}
    needs_confirmation ─► UI спрашивает шапку и маппинг (overrides)

 3. Подготовка СПИСКА ЛПУ (кэш)
    get_or_build_lpu_cache(lpu_df, hash, ...)
        fingerprint → cache_key → HIT? parquet
                                └ MISS: дедуп → фильтр статусов → нормализация → parquet+meta
    (то же для договора, cache_prefix="contract", skip_dedup=True)

 4. Сверка строк ЗАДАНИЯ
    match_dataframe(z_df, prepared) ─► [MatchResult]  (пул потоков ≤32)
        нормализация адреса → LpuIndex.shortlist (~60) → score_pair → статус
    check_rows(contract_index, rows) ─► [ContractCheck]  (второй барьер)

 5. Обогащение и формирование Excel
    enrich_sheet(z_df, matches) ─► DataFrame с колонками сверки
    _attach_contract_columns(...) ─► + колонки договора
    export_filled_zadanie / export_result_excel ─► bytes
    _append_summary_sheet(bytes, stats) ─► лист «Сводка»

 6. Готово → метрики, предупреждения, предпросмотр, download_button
```

### Что происходит «внутри» сверки одной строки

```
строка ТЗ (_lpu_name, _lpu_address, город, ИНН/ОГРН, код)
   │
   ├─ нормализация адреса: Ahunter → stub → stub_fallback (счётчики)
   ├─ город: колонка строки / название листа / справочник из текста имени+адреса;
   │     чужие города отсекаются до выбора лучшего кандидата
   ├─ LpuIndex.candidates(): пересечение индексов
   │     улица+дом → токены имени → n-граммы  ⇒ shortlist ≤ candidate_top_k (60)
   ├─ score_pair(): 0…100 = weights.name·имя + weights.address·адрес + бонусы
   │     (город/улица/дом, бренд, регион, филиал семьи кода, ВМП/ФОЗЛ/возраст)
   ├─ правила семей кодов (_code_family, «реорганизовано в…», co-location)
   └─ статус по порогам:
         score ≥ found_min (85) и отрыв ≥ top_gap (5)  ─► «Найдено»
         score ≥ review_min (65)                       ─► «Низкая уверенность»
         несколько равных кандидатов                  ─► «Много вариантов»
         нет кандидатов                               ─► «Не найдено»
         пустая строка (нет имени и адреса)           ─► «Нет данных в строке»
```

Статусы объявлены константами в [`match.py`](../src/match.py) и агрегируются
`enrich.summarize_matches()` в `RunStats.match` (total/found/partial_or_review/multi/not_found/no_data).

### Второй барьер (договор)

```
ContractLpuFrame (лист договора) ─► prepare_lpu_dataframe(fallback_columns) ─► кэш "contract"
   ─► build_contract_index() ─► ContractIndex
        by_code · by_family · by_name · by_street_house · токены
   ─► find(code=…, name=…, address=…, task_name/task_address — фолбэк)
        ─► ContractCheck{status, code, name, address, enrich, matched}
             «Найдено» / «Нет в договоре» / «Договор не подгружен» / «Нет данных в строке»
```

- Запрос строится по **найденному из СПИСКА** ЛПУ; если код/имя не найдены — берётся строка ТЗ.
- Все прочие колонки листа договора переносятся в результат с суффиксом ` (договор)`
  (до 4 уникальных значений через `; `).
- Источник договора: лист внутри ЗАДАНИЯ (или комбо-файла) **либо** отдельный файл из загрузчика.
- Если источник не найден — статус `Договор не подгружен`, в UI предупреждение, `RunStats.warnings`.

---

## 5. Ключевые контракты (интерфейсы)

```python
# src/pipeline.py — единственная публичная точка входа логики
def run_matching(
    z_doc: ZadanieDocument,
    lpu_df: pd.DataFrame,                       # None только для stub-БД (падает раньше)
    *,
    lpu_hash: str = "",
    force_rebuild: bool = False,
    overrides: dict[str, dict] | None = None,    # {лист: {"header_row": int, "mapping": {...}}}
    progress_callback: Callable[[int, int, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    source_xlsx_name: str = "",
    source_bytes: bytes | None = None,           # для дозаполнения исходного xlsx
    contract_df: pd.DataFrame | None = None,     # второй барьер
    contract_hash: str = "",
) -> PipelineResult
```

| Сущность | Поля | Смысл |
|---|---|---|
| `PipelineResult` | `sheets`, `sheet_payloads`, `stats`, `preview`, `result_bytes` | Всё, что нужно UI для показа и выгрузки |
| `RunStats` | `match`, `address_norm`, `lpu_hash`, `lpu_cache_mode`, `lpu_from_cache`, `lpu_rows_*`, `normalization_version`, `warnings`, `sheets_matched/skipped`, `contract`, `contract_columns` | Метаданные прогона, попадают в лист «Сводка» через `metadata_rows()` |
| `MatchResult` | `status`, `confidence`, `matched_name`, `matched_address`, `comment`, `alternatives`, `lpu_index`, `enrich` | Результат по одной строке ТЗ |
| `ContractCheck` / `ContractStats` | статус, код/имя/адрес, `enrich`; счётчики источника и строк | Результат второго барьера |
| `AddressNormCounters` | `ahunter`, `stub`, `stub_fallback`, `total` | Прозрачность: сколько адресов ушло во внешний сервис |

Прерывание: `should_stop() == True` → `match_dataframe` / `check_rows` / `run_matching` бросают
`InterruptedError`, UI показывает «Остановлено пользователем» и помечает текущий этап `fail`.

---

## 6. Подготовка справочника и кэш

`get_or_build_lpu_cache()` — центральная точка производительности:

1. **Fingerprint** (`raw_table_fingerprint`) — `sha256` от числа строк и ячеек значимых колонок
   (`_RAW_FINGERPRINT_COLS`), без обращения к Ahunter.
2. **Ключ кэша** = `sha256("{prefix}|{CACHE_VERSION}|{normalization_version}|{mode}|{fingerprint}")[:32]`,
   где `mode` — `ahunter` или `stub`.
3. **HIT** (meta совпала по `raw_fingerprint` и числу строк) → сразу parquet, без нормализации.
4. **MISS** → дедуп (`deduplicate_lpu_list`) → фильтр по `allowed_statuses`
   (`filter_lpu_by_status`) → `prepare_lpu_dataframe` (нормализация имён и адресов, `_name_norm`,
   `_street_norm`, `_house_norm`, части адреса) → запись `.parquet` + `.meta.json`.

Пространства кэша разделены `cache_prefix`:

| Пространство | `prefix` | `skip_dedup` | Особенность |
|---|---|---|---|
| СПИСОК ЛПУ | `""` | `False` | дедуп + фильтр статусов |
| ЛПУ из договора | `"contract"` | `True` | строки — варианты/доступы, не дубли; `fallback_columns` подставляет `_contract_*` |

`CACHE_VERSION` (сейчас `"12"`) инкрементируется при смене схемы кэша, правил дедупа или
нормализации — это дешёвый способ инвалидировать всё разом. Сброс также доступен чекбоксом
«Пересобрать кэш СПИСКА ЛПУ» (`force_rebuild=True`).

---

## 7. Нормализация адресов

`get_address_normalizer()` ([`ahunter_client.py`](../src/ahunter_client.py)) возвращает реализацию
протокола `AddressNormalizer`:

```
.env заполнен (AHUNTER_URL + AHUNTER_API_KEY)?
   ├─ да  → AhunterClient.normalize_address() ─► AddressParts(source="ahunter")
   │          сбой/таймаут ─► StubAddressNormalizer ─► source="stub_fallback"
   └─ нет → StubAddressNormalizer (regex)      ─► source="stub"
```

- `AddressParts`: `raw, normalized, region, city, street, house, building, room, postal_code, source`.
- `AddressNormCounters` считает источники и показывается в UI, листе «Сводка» и метаданных прогона.
- Внешние запросы идут **только** при заполненных переменных окружения; иначе всё локально.
- Режим нормализатора входит в ключ кэша: смена «stub ↔ ahunter» автоматически пересобирает справочник.

---

## 8. Конфигурация

Конфиги читаются через [`config_utils.py`](../src/config_utils.py) с кэшем по `mtime` (правка YAML
подхватывается без перезапуска). Callers получают shallow-copy и могут мутировать словарь.

**[`config/column_mapping.yaml`](../config/column_mapping.yaml)**

| Секция | Назначение |
|---|---|
| `header_detection` | Пороги уверенности при поиске шапки |
| `semantic_anchors` | Якоря заголовков по логическим полям (единственное место для якорей) |
| `zadanie` / `lpu_list` / `contract_lpu` | Алиасы колонок по секциям |
| `contract_sheet_name_patterns` | Regex-шаблоны имён листов договора |
| `contract_result_columns` | Заголовки и статусы колонок договора в результате (суффикс ` (договор)`) |
| `address_priority` | Приоритет адресов: факт → юр. → старый |
| `enrich_columns`, `fill_existing_columns` | Что переносим из СПИСКА и куда пишем в ТЗ |
| `result_columns`, `colors`, `franchise_column_aliases` | Оформление результата и конверсия франшизы |

**[`config/matching.yaml`](../config/matching.yaml)**

| Ключ | Значение | Смысл |
|---|---|---|
| `thresholds.found_min` / `review_min` / `top_gap` / `org_name_min` | 85 / 65 / 5 / 88 | Границы статусов |
| `candidate_top_k` | 60 | Размер shortlist на строку |
| `min_token_length` | 3 | Минимальная длина токена для индекса |
| `weights` | name 0.60, address 0.40 + бонусы | Вклад в балл 0…100 |
| `status_values_known` / `allowed_statuses` | — | Словарь статусов справочника и рабочие статусы |
| `glossary`, `vmp_name_hints`, `bonuses` | — | Расшифровки ВМП/ГО-ТО/ФОЗЛ и бонусы |
| `stop_words`, `keep_words` | — | Нормализация названий |
| `brand_markers`, `brand_soft`, `brand_generic`, `region_prefixes`, `region_near_pairs`, `branch_families` | — | Правила «сетевых» ЛПУ и филиалов |
| `code_family_aliases` | `{}` (прод) | Склейка семей кодов; в проде пусто (проверяется тестом) |
| `normalization_version` | `"3"` | Входит в ключ кэша |

**[`config/sources.yaml`](../config/sources.yaml)** — `default: file`, секция `database`
(`enabled: false`) читается заглушкой `db_source`. Реализация БД отсутствует: при включении
`load_lpu_from_database()` бросает `DatabaseSourceError` с понятным текстом.

---

## 9. Экспорт

Три ветки в `run_matching`, выбор по имени/типу исходника:

| Условие | Функция | Результат |
|---|---|---|
| `.xlsx`/`.xlsm` + есть `source_bytes` | `export_filled_zadanie` | **дозаполнение исходного файла**: книга открывается `openpyxl.load_workbook`, поэтому сохраняются форматирование, объединённые ячейки и изображения; дописываются колонки сверки (шрифт/выравнивание/границы копируются у соседних ячеек), цвет — только у новых колонок, переносы строк для multi-значений |
| `.pdf` | `export_result_workbook` | новая книга из DataFrame (формат исходника невосстановим) |
| всё остальное | `export_result_excel` | новая книга из DataFrame |

Далее `_append_summary_sheet()` вставляет первым листом **«Сводка»**: `RunStats.metadata_rows()`
(хэш справочника, кэш hit/rebuild, режим нормализатора, счётчики Ahunter/Stub/Fallback, листы
сверено/пропущено, метрики договора) + предупреждения. `build_column_groups()` даёт UI списки
enrich/technical/contract-колонок; `detect_filled_columns()` — какие колонки уже заполнены.

---

## 10. Инварианты и их защита

| Инвариант | Где закреплён |
|---|---|
| Прод-код не знает про Mainslab/parity | `FORBIDDEN` в [`tests/test_pipeline_boundary.py`](../tests/test_pipeline_boundary.py) — AST-проверка импортов `src/pipeline.py` и `app.py` |
| Колонки/листы-ответы Mainslab **никогда** не вход сверки | [`mainslab_firewall.py`](../src/mainslab_firewall.py) + `filter_input_columns` в `header_detect` и `parse_zadanie` |
| Гейт пригодности листа — одна функция | `pipeline._sheet_has_name_address` только делегирует в `parse_zadanie.sheet_eligible_for_matching` (тест) |
| `code_family_aliases` в проде пуст | тест `test_code_family_aliases_empty_in_prod_config` |
| Счётчики нормализации считаются корректно | тест `test_address_norm_counters` |
| Паритет 1:1 с продом | общий гейт листов + `scripts/filter_parity_eligible.py` |
| Правки правил — только по `train` | регламент в [`README.md`](../README.md) и `parity_examples --split` |

Тесты: [`tests/`](../tests/) — `test_pipeline_boundary`, `test_match`, `test_normalize`,
`test_contract_lpu`, `test_name_address_variants`, `test_lpu_dedup_cache`, `test_enrich_fill`,
`test_result_parity` (marker `parity`, запускается вручную: `pytest -m parity -s`).

---

## 11. Точки расширения

| Что нужно | Куда встраиваться |
|---|---|
| Новый формат входного файла | `file_reader.read_tables()` — добавить ветку по расширению, вернуть `SheetTable` |
| Новые названия колонок заказчика | `config/column_mapping.yaml`: алиасы секции + при необходимости `semantic_anchors` |
| Новый источник справочника (БД, API) | реализовать `load_lpu_from_database()` в [`db_source.py`](../src/db_source.py) и включить `config/sources.yaml → database.enabled`; вернуть DataFrame в схеме `_lpu_*` |
| Изменение правил/порогов матчинга | `config/matching.yaml` + `score_pair()` в [`match.py`](../src/match.py); проверять метрики на `train`, затем `valid` |
| Инвалидация кэша после правок правил | поднять `CACHE_VERSION` или `normalization_version` |
| Новое поле в результате | `enrich_columns` / `fill_existing_columns` в `column_mapping.yaml` |
| Программный запуск без UI (API/CLI/батч) | вызывать `pipeline.run_matching()` напрямую — она не зависит от Streamlit |
| Новый отчёт по качеству | `parity.py` (метрики) + `scripts/build_nightly_report.py` (HTML) |

---

## 12. Ограничения и техдолг

- **Источник БД не реализован** — `db_source` заглушка, режим «Только ЗАДАНИЕ + база ЛПУ» в UI
  всегда завершается ошибкой с подсказкой загрузить файл.
- **Нет API/CLI-контура** — вся оркестрация живёт внутри Streamlit-скрипта; логика уже отделена
  (`pipeline.run_matching`), но обвязки (JSON-ответы, вход из командной строки) нет.
- **PDF-ветка эвристична** — таблицы собираются pdfplumber, шапку следует проверять вручную
  (UI показывает `st.info`); экспорт из PDF всегда в новую книгу.
- **Ручная правка шапки/маппинга хранится в session_state** — при перезапуске страницы
  `overrides` теряются.
- **Кэш — обычные файлы без блокировок** — параллельные прогоны в одном каталоге могут
  конкурировать за запись (для одиночного локального использования приемлемо).
- **`app.py` — монолитный скрипт** (~610 строк): этапы, прогресс и рендер результата в одном файле;
  дальнейший рост UI требует распила на `ui/`.

---

## 13. Быстрый старт для разработчика

```bash
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # AHUNTER_URL / AHUNTER_API_KEY (можно оставить пустыми)
streamlit run app.py            # UI
pytest                          # тесты
python scripts/parity_examples.py --split train   # метрики (оффлайн)
```

Порядок правок при расхождениях: воспроизвести на `examples/train` → поправить YAML/код →
`pytest` → метрики на `train` → подтвердить на `valid` → `test` только для итоговой оценки.
