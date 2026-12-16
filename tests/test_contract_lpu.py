"""Тесты второго барьера: лист «ЛПУ из договора» и проверка по договору."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer  # noqa: E402
from src.contract_lpu import (  # noqa: E402
    build_contract_index,
    check_rows,
    combine_contract_frames,
    contract_column_names,
    contract_columns_from_header,
    is_contract_lpu_sheet,
    materialize_contract_sheet,
    normalize_org_name,
    result_column_spec,
    variant_key,
)
from src.lpu_cache import get_or_build_lpu_cache  # noqa: E402
from src.match import match_dataframe  # noqa: E402
from src.parse_zadanie import load_zadanie, materialize_sheet  # noqa: E402
from src.pipeline import run_matching  # noqa: E402

SPEC = result_column_spec()

CONTRACT_HEADER = [
    "Наименование варианта",
    "Код ЛПУ",
    "Наименование ЛПУ",
    "Адрес ЛПУ",
    "Доступ в ЛПУ",
    "АПП",
]
CONTRACT_ROWS = [
    ["Вариант А", "77ПК00001", "ООО «Ромашка»", "г. Москва, ул. Мира, д. 1", "ГП", "Да"],
    ["Вариант Б", "77ПК00001", "ООО «Ромашка»", "г. Москва, ул. Мира, д. 1", "Прямой", "Нет"],
    ["Вариант А", "77БГ00002", "АО «Василёк»", "г. Москва, ул. Ленина, д. 5", "ГП", "Да"],
]


def _contract_raw() -> pd.DataFrame:
    return pd.DataFrame([CONTRACT_HEADER, *CONTRACT_ROWS], dtype=object)


# «ул. им. …» не сворачивается в улицу+дом — адрес сравниваем целиком
VOLGOGRAD_ADDR = (
    "Волгоградская область, 400117, г. Волгоград, р-н. Дзержинский, "
    "ул. им. Землячки, влд. 74"
)


def _build_index(
    raw: pd.DataFrame | None = None,
    *,
    sheet_name: str = "ЛПУ из договора",
):
    raw = _contract_raw() if raw is None else raw
    frame = materialize_contract_sheet(raw, sheet_name=sheet_name)
    combined = combine_contract_frames([frame])
    assert combined is not None
    index = build_contract_index(combined.df, normalizer=StubAddressNormalizer())
    assert index is not None
    return index, combined


# --- детект листа ---


@pytest.mark.parametrize(
    "name",
    [
        "ЛПУ из договора",
        "ЛПУ текущий договор",
        "ЛПУ по договору",
        "Перечень ЛПУ по договору",
        "Список ЛПУ из договора",
        "лпу договор",
        "ЛПУ договор 2025",
        "Текущий договор ЛПУ",
        "ЛПУ  из  договора ",  # лишние пробелы
        "ЛПУ из договора  ",  # хвостовые пробелы
    ],
)
def test_contract_sheet_names_detected(name: str) -> None:
    assert is_contract_lpu_sheet(name)


@pytest.mark.parametrize(
    "name",
    [
        "ЛПУ по ТЗ",
        "Список ЛПУ по ТЗ",
        "Доп.ЛПУ",
        "Общий бюджет",
        "Реестр договоров",
        "Договор 2025",
        "result_Mains_Lab",
        "",
    ],
)
def test_non_contract_sheet_names(name: str) -> None:
    assert not is_contract_lpu_sheet(name)


# --- разбор листа ---


def test_contract_columns_from_header() -> None:
    columns, mapping = contract_columns_from_header(CONTRACT_HEADER)
    assert columns == [
        "наименование варианта",
        "код лпу",
        "наименование лпу",
        "адрес лпу",
        "доступ в лпу",
        "апп",
    ]
    assert mapping["code"] == "код лпу"
    assert mapping["name"] == "наименование лпу"
    assert mapping["address"] == "адрес лпу"
    assert mapping["variant"] == "наименование варианта"


def test_materialize_contract_sheet_maps_fields_and_carries_rest() -> None:
    frame = materialize_contract_sheet(_contract_raw(), sheet_name="ЛПУ из договора")
    assert frame.code_col == "код лпу"
    assert frame.name_col == "наименование лпу"
    assert frame.address_col == "адрес лпу"
    # имя и адрес не дублируются в «прочих» колонках
    assert "наименование лпу" not in frame.carried_columns
    assert "адрес лпу" not in frame.carried_columns
    assert "код лпу" not in frame.carried_columns
    assert frame.carried_columns == [
        "наименование варианта",
        "доступ в лпу",
        "апп",
    ]
    assert frame.df["_contract_code"].tolist() == [
        "77ПК00001",
        "77ПК00001",
        "77БГ00002",
    ]
    assert frame.df["_contract_name"].iloc[0] == "ООО «Ромашка»"
    assert frame.df["_contract_variant"].tolist() == [
        "Вариант А",
        "Вариант Б",
        "Вариант А",
    ]


def test_variant_key_normalization() -> None:
    assert variant_key("Стандарт (for Person 1)") == variant_key("Стандарт")
    assert variant_key("VIP2 для Иванова И.И.") == variant_key("VIP2")
    # числовые возрастные скобки — часть варианта, их не снимаем
    assert variant_key("VIP2 (0-1)") != variant_key("VIP2 (1-18)")


def test_normalize_org_name_legal_forms() -> None:
    assert normalize_org_name(
        "Общество с ограниченной ответственностью «Ромашка»"
    ) == normalize_org_name("ООО «Ромашка»")


def test_combine_contract_frames_unions_sources() -> None:
    a = materialize_contract_sheet(_contract_raw(), sheet_name="ЛПУ из договора")
    b = materialize_contract_sheet(_contract_raw(), sheet_name="ЛПУ текущий договор")
    combined = combine_contract_frames([a, b])
    assert combined is not None
    assert len(combined.df) == 6
    assert combined.source_sheets == ["ЛПУ из договора", "ЛПУ текущий договор"]


def test_combine_empty_returns_none() -> None:
    assert combine_contract_frames([]) is None


# --- проверка строк ---


def test_find_by_code_family_and_aggregate_variants() -> None:
    index, _ = _build_index()
    check = index.find(code="77ПК00001", name="ООО «Ромашка»")
    assert check.status == SPEC["found"]
    assert check.code == "77ПК00001"
    assert check.name == "ООО «Ромашка»"
    # оба варианта доступа попали в колонку
    assert "ГП" in check.enrich["доступ в лпу"]
    assert "Прямой" in check.enrich["доступ в лпу"]


def test_find_by_name_when_code_is_empty() -> None:
    index, _ = _build_index()
    check = index.find(code="", name="АО «Василёк»")
    assert check.status == SPEC["found"]
    assert check.code == "77БГ00002"


def test_find_checks_variant_when_present() -> None:
    index, _ = _build_index()
    ok = index.find(code="77ПК00001", name="ООО «Ромашка»", variant="Вариант А")
    assert ok.status == SPEC["found"]
    assert ok.enrich["доступ в лпу"] == "ГП"
    bad = index.find(code="77ПК00001", name="ООО «Ромашка»", variant="Вариант В")
    assert bad.status == SPEC["not_found"]


def test_code_family_not_substituted_and_fallback_by_variant() -> None:
    raw = pd.DataFrame(
        [
            ["Наименование варианта", "Код ЛПУ", "Наименование ЛПУ", "Адрес ЛПУ"],
            ["Вариант А", "54БК00049", "ООО «Ромашка»", "г. Москва, ул. Мира, д. 1"],
            ["Вариант А", "77ПК00033", "ООО «Вектор»", "г. Новосибирск, ул. Ленина, д. 7"],
        ],
        dtype=object,
    )
    index, _ = _build_index(raw)
    sibling = index.find(
        code="54БК00049-1",
        name="ООО «Ромашка»",
        address="г. Москва, ул. Мира, д. 1",
        variant="Вариант А",
    )
    assert sibling.status == SPEC["not_found"]
    other = index.find(
        code="77ПК99999",
        name="ООО «Вектор»",
        address="г. Новосибирск, ул. Ленина, д. 7",
        variant="Вариант А",
    )
    assert other.status == SPEC["found"]
    assert other.code == "77ПК00033"


def test_multiline_candidates_are_checked_one_by_one() -> None:
    """MULTI/REVIEW складывают альтернативы в одну ячейку — каждую сверяем отдельно."""
    raw = pd.DataFrame(
        [
            ["Наименование варианта", "Код ЛПУ", "Наименование ЛПУ", "Адрес ЛПУ"],
            ["Волгоград", "34БГ00055", "ГУЗ \"ГКБ СМП № 25\"", VOLGOGRAD_ADDR],
        ],
        dtype=object,
    )
    index, _ = _build_index(raw)
    check = index.find(
        code="34БГ00222\n34БГ00055",
        name="ГУЗ \"ГКБ Скорой помощи № 25\" ГУЗ \"ГКБ СМП № 25\"",
        address=VOLGOGRAD_ADDR + "\n" + VOLGOGRAD_ADDR,
        task_name="Государственное учреждение здравоохранения "
        "\"Городская клиническая больница скорой медицинской помощи № 25\"",
        task_address=VOLGOGRAD_ADDR,
        variant="Волгоград",
    )
    assert check.status == SPEC["found"]
    assert check.code == "34БГ00055"


def test_ambiguous_alternative_from_another_point_does_not_count() -> None:
    """Альтернатива первого барьера — другая точка той же сети: в договоре её нет."""
    raw = pd.DataFrame(
        [
            ["Наименование варианта", "Код ЛПУ", "Наименование ЛПУ", "Адрес ЛПУ"],
            ["СПб", "78СК00001", "ООО «БестСмайл»", "г. Санкт-Петербург, ул. Торжковская, д. 5"],
        ],
        dtype=object,
    )
    index, _ = _build_index(raw)
    kwargs = dict(
        code="78СК00001\n78СК00002",
        name="ООО «БестСмайл»\nООО «БестСмайл»",
        address="г. Санкт-Петербург, ул. Торжковская, д. 5\nг. Санкт-Петербург, ул. Киевская, д. 6",
        variant="СПб",
    )
    other_point = index.find(
        task_name="ООО «БестСмайл»",
        task_address="г. Санкт-Петербург, ул. Киевская, д. 6",
        **kwargs,
    )
    assert other_point.status == SPEC["not_found"]
    same_point = index.find(
        task_name="ООО «БестСмайл»",
        task_address="г. Санкт-Петербург, ул. Торжковская, д. 5",
        **kwargs,
    )
    assert same_point.status == SPEC["found"]


def test_contract_abbreviation_matched_by_same_address() -> None:
    """В договоре ЛПУ записан сокращённо: решает совпадение адресов, а не название."""
    raw = pd.DataFrame(
        [
            ["Наименование варианта", "Код ЛПУ", "Наименование ЛПУ", "Адрес ЛПУ"],
            ["Волгоград", "34СГ00011", "ГАУЗ «Стомполиклиника № 9»",
             "г. Волгоград, ул. Козловская, д. 25"],
            ["Волгоград", "34БГ00020", "ГУЗ \"Больница №16\"", VOLGOGRAD_ADDR],
        ],
        dtype=object,
    )
    index, _ = _build_index(raw)
    check = index.find(
        code="34СГ00011\n34БГ00020",
        name="ГАУЗ «Стоматологическая поликлиника № 9»\nГУЗ \"Больница №16\"",
        address="г. Волгоград, ул. Козловская, д. 25\n" + VOLGOGRAD_ADDR,
        task_name="Государственное учреждение здравоохранения \"Больница №16\"",
        task_address=VOLGOGRAD_ADDR,
        variant="Волгоград",
    )
    assert check.status == SPEC["found"]
    assert check.code == "34БГ00020"


def test_zadanie_extracts_variant_column(tmp_path: Path) -> None:
    path = tmp_path / "task_variant.xlsx"
    rows = [["Наименование ЛПУ", "Адрес ЛПУ", "Программа"]]
    for i in range(20):
        rows.append(
            [
                f"ООО «Ромашка» №{i}",
                f"г. Москва, ул. Мира, д. {i + 1}",
                "Вариант А" if i % 2 else "Вариант Б",
            ]
        )
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(
            writer, sheet_name="ЛПУ по ТЗ", header=False, index=False
        )
    doc = load_zadanie(path=path, filename=path.name)
    materialize_sheet(doc.sheets[0])
    assert doc.sheets[0].mapping["variant"] == "программа"
    z_df = doc.sheets[0].data
    assert z_df is not None
    assert z_df["_lpu_variant"].tolist()[:2] == ["Вариант Б", "Вариант А"]


def test_not_found_for_unknown_lpu() -> None:
    index, _ = _build_index()
    check = index.find(code="77ПК99999", name="ООО «Неизвестная клиника»")
    assert check.status == SPEC["not_found"]


def test_no_source_status_when_contract_missing() -> None:
    checks, stats = check_rows(None, [{"code": "77ПК00001", "name": "ООО «Ромашка»"}])
    assert checks[0].status == SPEC["no_source"]
    assert stats.source_found is False
    assert stats.rows == 0
    assert "не подгружен" in stats.summary_line()


def test_no_data_status_for_empty_row() -> None:
    index, _ = _build_index()
    checks, stats = check_rows(index, [{"code": "", "name": "", "address": ""}])
    assert checks[0].status == SPEC["no_data"]
    assert stats.no_data == 1


def test_check_rows_stats() -> None:
    index, _ = _build_index()
    rows = [
        {"code": "77ПК00001", "name": "ООО «Ромашка»"},
        {"code": "77БГ00002", "name": "АО «Василёк»"},
        {"code": "77ПК99999", "name": "ООО «Неизвестная клиника»"},
        {"code": "", "name": ""},
    ]
    checks, stats = check_rows(index, rows)
    assert [c.status for c in checks] == [
        SPEC["found"],
        SPEC["found"],
        SPEC["not_found"],
        SPEC["no_data"],
    ]
    assert stats.found == 2
    assert stats.not_found == 1
    assert stats.no_data == 1
    assert stats.checked == 3
    assert stats.rows == len(index.df)


def test_contract_column_names_include_status_and_carried() -> None:
    names = contract_column_names(["наименование варианта", "апп"])
    assert names[0] == SPEC["status"]
    assert SPEC["matched_code"] in names
    assert "наименование варианта (договор)" in names
    assert "апп (договор)" in names


# --- загрузка ЗАДАНИЯ ---


def test_load_zadanie_splits_contract_sheet(tmp_path: Path) -> None:
    path = tmp_path / "task.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(
            [
                ["Наименование ЛПУ", "Адрес ЛПУ"],
                ["ООО «Ромашка»", "г. Москва, ул. Мира, д. 1"],
                ["ООО «Ромашка»", "г. Москва, ул. Мира, д. 1"],
            ]
        ).to_excel(writer, sheet_name="ЛПУ по ТЗ", header=False, index=False)
        _contract_raw().to_excel(
            writer, sheet_name="ЛПУ из договора", header=False, index=False
        )
    doc = load_zadanie(path=path, filename=path.name)
    assert [s.name for s in doc.sheets] == ["ЛПУ по ТЗ"]
    assert [t.name for t in doc.contract_sheets] == ["ЛПУ из договора"]


# --- пайплайн ---


def _pipeline_inputs(tmp_path: Path):
    """ЗАДАНИЕ (1 лист) + СПИСОК ЛПУ + источник договора."""
    task_path = tmp_path / "task.xlsx"
    rows = [["Наименование ЛПУ", "Адрес ЛПУ"]]
    for i in range(20):
        rows.append([f"ООО «Ромашка» №{i}", f"г. Москва, ул. Мира, д. {i + 1}"])
    with pd.ExcelWriter(task_path, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(
            writer, sheet_name="ЛПУ по ТЗ", header=False, index=False
        )
        _contract_raw().to_excel(
            writer, sheet_name="ЛПУ из договора", header=False, index=False
        )
    return task_path, rows


def test_pipeline_adds_contract_columns_and_statuses(tmp_path: Path) -> None:
    task_path, rows = _pipeline_inputs(tmp_path)
    doc = load_zadanie(path=task_path, filename=task_path.name)
    assert doc.contract_sheets

    lpu_df = pd.DataFrame(
        {
            "_lpu_name": ["ООО «Ромашка»"],
            "_lpu_address": ["г. Москва, ул. Мира, д. 1"],
            "_lpu_code": ["77ПК00001"],
            "_lpu_status": ["АКТИВ"],
        }
    )
    frame = materialize_contract_sheet(
        doc.contract_sheets[0].raw, sheet_name="ЛПУ из договора"
    )
    combined = combine_contract_frames([frame])
    assert combined is not None

    pipe = run_matching(
        doc,
        lpu_df,
        contract_df=combined.df,
        contract_hash="test",
    )
    assert pipe.stats.contract.source_found is True
    assert SPEC["status"] in pipe.stats.contract_columns
    assert "наименование варианта (договор)" in pipe.stats.contract_columns

    enriched = pipe.sheets["ЛПУ по ТЗ"]
    assert SPEC["status"] in enriched.columns
    assert enriched[SPEC["status"]].isin({SPEC["found"], SPEC["not_found"]}).all()
    assert enriched[SPEC["status"]].eq(SPEC["found"]).any()


def test_pipeline_marks_contract_not_loaded(tmp_path: Path) -> None:
    task_path = tmp_path / "task.xlsx"
    rows = [["Наименование ЛПУ", "Адрес ЛПУ"]]
    for i in range(20):
        rows.append([f"ООО «Ромашка» №{i}", f"г. Москва, ул. Мира, д. {i + 1}"])
    with pd.ExcelWriter(task_path, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(
            writer, sheet_name="ЛПУ по ТЗ", header=False, index=False
        )
    doc = load_zadanie(path=task_path, filename=task_path.name)
    assert not doc.contract_sheets

    lpu_df = pd.DataFrame(
        {
            "_lpu_name": ["ООО «Ромашка»"],
            "_lpu_address": ["г. Москва, ул. Мира, д. 1"],
            "_lpu_code": ["77ПК00001"],
            "_lpu_status": ["АКТИВ"],
        }
    )
    pipe = run_matching(doc, lpu_df, lpu_hash="test")
    assert pipe.stats.contract.source_found is False
    enriched = pipe.sheets["ЛПУ по ТЗ"]
    assert enriched[SPEC["status"]].eq(SPEC["no_source"]).all()
    assert any("Договор не подгружен" in w for w in pipe.stats.warnings)


def test_contract_sheet_is_not_matched_as_task(tmp_path: Path) -> None:
    """Лист договора не уходит в сверку со СПИСКОМ ЛПУ."""
    task_path, _rows = _pipeline_inputs(tmp_path)
    doc = load_zadanie(path=task_path, filename=task_path.name)
    assert all(s.name != "ЛПУ из договора" for s in doc.sheets)

    lpu_df = pd.DataFrame(
        {
            "_lpu_name": ["ООО «Ромашка»"],
            "_lpu_address": ["г. Москва, ул. Мира, д. 1"],
            "_lpu_code": ["77ПК00001"],
            "_lpu_status": ["АКТИВ"],
        }
    )
    pipe = run_matching(doc, lpu_df, lpu_hash="test")
    assert "ЛПУ из договора" not in pipe.sheets


def test_contract_cache_keeps_all_rows_with_same_code() -> None:
    """Строки договора с одним кодом — не дубли, а варианты: их нельзя схлопывать."""
    raw = pd.DataFrame(
        [CONTRACT_HEADER, *CONTRACT_ROWS], dtype=object
    )
    frame = materialize_contract_sheet(raw, sheet_name="ЛПУ из договора")
    combined = combine_contract_frames([frame])
    assert combined is not None
    prepared, _key, _hit = get_or_build_lpu_cache(
        combined.df,
        normalizer=StubAddressNormalizer(),
        cache_prefix="contract",
        skip_dedup=True,
        fallback_columns={
            "_lpu_name": "_contract_name",
            "_lpu_address": "_contract_address",
            "_lpu_code": "_contract_code",
        },
    )
    assert len(prepared) == len(CONTRACT_ROWS)
    assert (prepared["_name_norm"].astype(str).str.strip() != "").all()


def test_export_survives_merged_cells(tmp_path: Path) -> None:
    """Объединённые ячейки в исходном ЗАДАНИИ не ломают выгрузку (Пример 3)."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    task_path = tmp_path / "merged.xlsx"
    rows = [["Наименование ЛПУ", "Адрес ЛПУ"]]
    for i in range(20):
        rows.append([f"ООО «Ромашка» №{i}", f"г. Москва, ул. Мира, д. {i + 1}"])
    with pd.ExcelWriter(task_path, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(
            writer, sheet_name="ЛПУ по ТЗ", header=False, index=False
        )
        _contract_raw().to_excel(
            writer, sheet_name="ЛПУ из договора", header=False, index=False
        )
    # объединяем две пустые колонки справа от данных — туда попадут новые колонки
    wb = load_workbook(task_path)
    ws = wb["ЛПУ по ТЗ"]
    first_new = get_column_letter(3)
    last_new = get_column_letter(4)
    ws.merge_cells(f"{first_new}1:{last_new}1")
    ws.merge_cells(f"{first_new}2:{last_new}2")
    wb.save(task_path)
    wb.close()

    doc = load_zadanie(path=task_path, filename=task_path.name)
    frame = materialize_contract_sheet(
        doc.contract_sheets[0].raw, sheet_name="ЛПУ из договора"
    )
    combined = combine_contract_frames([frame])
    assert combined is not None

    lpu_df = pd.DataFrame(
        {
            "_lpu_name": ["ООО «Ромашка»"],
            "_lpu_address": ["г. Москва, ул. Мира, д. 1"],
            "_lpu_code": ["77ПК00001"],
            "_lpu_status": ["АКТИВ"],
        }
    )
    pipe = run_matching(
        doc,
        lpu_df,
        contract_df=combined.df,
        contract_hash="merged",
        source_xlsx_name=task_path.name,
        source_bytes=task_path.read_bytes(),
    )
    assert pipe.result_bytes
    from io import BytesIO

    result = load_workbook(BytesIO(pipe.result_bytes))
    result_ws = result["ЛПУ по ТЗ"]
    header = [
        result_ws.cell(1, c).value for c in range(1, result_ws.max_column + 1)
    ]
    assert SPEC["status"] in header
    assert "наименование варианта (договор)" in header
    result.close()


def test_multi_program_variant_cell_matches_contract_variant() -> None:
    header = ["Наименование варианта", "Код ЛПУ", "Наименование ЛПУ", "Адрес ЛПУ"]
    variants = ["Программа ДМС 1", "1(1)", "2", "2(1)", "3", "3(1)"]
    rows = [
        [v, "77ПК00001", "ООО «Ромашка»", "г. Москва, ул. Мира, д. 1"]
        for v in variants
    ]
    index, _ = _build_index(pd.DataFrame([header, *rows], dtype=object))
    found = index.find(
        code="77ПК00001",
        name="ООО «Ромашка»",
        address="г. Москва, ул. Мира, д. 1",
        variant="Р, 1(1), 2(1), 3(1)",
    )
    assert found.status == SPEC["found"]
    assert "1(1)" in str(found.enrich)
    exact = index.find(
        code="77ПК00001",
        name="ООО «Ромашка»",
        address="г. Москва, ул. Мира, д. 1",
        variant="2",
    )
    assert exact.status == SPEC["found"]
    space_list = index.find(
        code="77ПК00001",
        name="ООО «Ромашка»",
        address="г. Москва, ул. Мира, д. 1",
        variant="1(1) 2(1) 3(1)",
    )
    assert space_list.status == SPEC["found"]
    unknown = index.find(
        code="77ПК00001",
        name="ООО «Ромашка»",
        address="г. Москва, ул. Мира, д. 1",
        variant="Спец",
    )
    assert unknown.status == SPEC["not_found"]


def test_zadanie_shifted_repeated_header_block_is_realigned(tmp_path: Path) -> None:
    path = tmp_path / "task_shift.xlsx"
    header = [
        "", "", "№", "Федеральный округ", "Область/край", "Город",
        "ИНН", "Наименование МО", "Адрес МО", "Уровень программы",
        "Вид медицинской помощи", "", "", "", "", "ID исх", "Код ЛПУ",
    ]
    rows: list[list[object]] = [header]
    for i in range(1, 15):
        rows.append([
            str(i), f"ООО «Клиника {i}»", str(i), "ЦФО", "Московская область",
            "Москва", f"77000000{i:02d}", f"ООО «Клиника {i}»",
            f"г. Москва, ул. Мира, д. {i}", "Р, 1(1)", "П",
            "77ПК00001", None, None, None, str(i), "77ПК00001",
        ])
    rows.append([
        None, "№", "ЦФО", "Область/край", "Город", "ИНН",
        "Наименование МО", "Адрес МО", "Уровень программы",
        "Вид медицинской помощи", None, None, None, None, None, "99", None,
    ])
    rows.append([
        None, "15", "ЦФО", "Московская область", "Химки", "500000000000",
        "ООО «Хвостовая клиника»", "г. Химки, ул. Лесная, д. 7",
        "Р, 2", "П", "50ПК00015", None, None, None, None, "100", "50ПК00015",
    ])
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(
            writer, sheet_name="СВОД", header=False, index=False
        )
    doc = load_zadanie(path=path, filename=path.name)
    sheet = doc.sheets[0]
    materialize_sheet(sheet)
    assert sheet.mapping["name"] == "наименование мо"
    z_df = sheet.data
    assert z_df is not None
    tail = z_df[z_df["_source_row"] == len(rows)].iloc[0]
    assert tail["_lpu_name"] == "ООО «Хвостовая клиника»"
    assert "Лесная" in tail["_lpu_address"]
    assert tail["_lpu_variant"] == "Р, 2"
    repeat_header = z_df[z_df["_source_row"] == len(rows) - 1].iloc[0]
    assert repeat_header["_lpu_name"] == ""
