"""Объединённые ячейки наименования ЛПУ: без дублей маппингов и строк результата."""

from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.match import STATUS_FOUND, MatchResult
from src.parse_zadanie import load_zadanie, materialize_sheet
from src.pipeline import run_matching
from src.result_page import ResultSheetInput, build_result_page

_MERGED_ROWS = [
    (
        "1",
        'ГК "Медси" ЗАО (КДЦ "Медси" в Грохольском переулке), КДЦГ',
        "г. Москва, Проспект Мира, д. 26, стр. 6",
        "Амбулаторно-поликлиническая помощь",
        "Франшиза 50%",
    ),
    (None, None, None, "Амбулаторно-поликлиническая помощь", "Франшиза 50%"),
    ("2", 'АО "СМ-Клиника"', "г. Москва, ул. Расковой, д. 14", "АПП", None),
    (
        None,
        None,
        "Московская область, г. Солнечногорск, ул. Красная, д. 1",
        "АПП",
        None,
    ),
    ("3", 'ООО "Дубль"', "г. Москва, ул. Мира, д. 1", "АПП", None),
    (None, None, "г. Москва, ул. Мира, д. 1", "АПП", None),
    ("4", 'ГБУЗ "Городская поликлиника № 1"', "г. Москва, ул. Ленина, д. 2", "АПП", None),
    ("5", 'ГБУЗ "Городская поликлиника № 2"', "г. Москва, ул. Ленина, д. 3", "АПП", None),
    ("6", 'ФГБУ "Поликлиника № 3"', "г. Москва, ул. Ленина, д. 4", "АПП", None),
    ("7", 'ООО "Клиника А"', "г. Москва, ул. Ленина, д. 5", "АПП", None),
    ("8", 'ООО "Клиника Б"', "г. Москва, ул. Ленина, д. 6", "АПП", None),
]


def _task_xlsx(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "ЛПУ"
    ws.append(["№ п/п", "Наименование ЛПУ", "Адрес ЛПУ", "Вид помощи", "Франшиза"])
    for row in _MERGED_ROWS:
        ws.append(list(row))
    ws.merge_cells("B2:B3")
    ws.merge_cells("C2:C3")
    ws.merge_cells("B4:B5")
    ws.merge_cells("B6:B7")
    wb.save(path)
    wb.close()


def _lpu_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "_lpu_name": [
                'ГК "Медси" ЗАО (КДЦ "Медси" в Грохольском переулке), КДЦГ',
                'АО "СМ-Клиника"',
                'ООО "Дубль"',
                'ГБУЗ "Городская поликлиника № 1"',
                'ГБУЗ "Городская поликлиника № 2"',
                'ФГБУ "Поликлиника № 3"',
                'ООО "Клиника А"',
                'ООО "Клиника Б"',
            ],
            "_lpu_address": [
                "г. Москва, Проспект Мира, д. 26, стр. 6",
                "г. Москва, ул. Расковой, д. 14",
                "г. Москва, ул. Мира, д. 1",
                "г. Москва, ул. Ленина, д. 2",
                "г. Москва, ул. Ленина, д. 3",
                "г. Москва, ул. Ленина, д. 4",
                "г. Москва, ул. Ленина, д. 5",
                "г. Москва, ул. Ленина, д. 6",
            ],
            "_lpu_code": [f"77БК0000{i}" for i in range(8)],
            "_lpu_status": ["АКТИВ"] * 8,
        }
    )


def test_materialize_marks_duplicate_merged_rows_only(tmp_path: Path) -> None:
    path = tmp_path / "task.xlsx"
    _task_xlsx(path)
    doc = load_zadanie(path=path, filename=path.name)
    df = materialize_sheet(doc.sheets[0])
    flags = df["_merged_continuation"].tolist()
    assert flags == [False, True, False, False, False, True, False, False, False, False, False]
    # имя развёрнуто в строку-продолжение, но она помечена
    assert df.iloc[1]["_lpu_name"] == df.iloc[0]["_lpu_name"]
    # строка с другим собственным адресом при объединённом имени не считается дублем
    assert df.iloc[3]["_lpu_address"] == "Московская область, г. Солнечногорск, ул. Красная, д. 1"
    assert not flags[3]


def test_result_page_skips_merged_continuations() -> None:
    df = pd.DataFrame(
        [
            {
                "_source_row": 2,
                "name": "Клиника А",
                "addr": "г. Москва, ул. Ленина, 1",
                "_lpu_name": "Клиника А",
                "_lpu_address": "г. Москва, ул. Ленина, 1",
                "_merged_continuation": False,
            },
            {
                "_source_row": 3,
                "name": "Клиника А",
                "addr": "г. Москва, ул. Ленина, 1",
                "_lpu_name": "Клиника А",
                "_lpu_address": "г. Москва, ул. Ленина, 1",
                "_merged_continuation": True,
            },
            {
                "_source_row": 4,
                "name": "Клиника Б",
                "addr": "г. Москва, ул. Мира, 2",
                "_lpu_name": "Клиника Б",
                "_lpu_address": "г. Москва, ул. Мира, 2",
                "_merged_continuation": False,
            },
        ]
    )
    df["_row_empty"] = False
    match = MatchResult(
        status=STATUS_FOUND,
        confidence=95.0,
        matched_name="Клиника А",
        enrich={"code": "77ПК1"},
    )
    page = build_result_page(
        [
            ResultSheetInput(
                sheet_name="ЛПУ",
                z_df=df,
                matches=[match, match, match],
                header_row=0,
                raw=None,
                mapping={"name": "name", "address": "addr"},
            )
        ]
    )
    assert len(page) == 2
    assert list(page["Наименование ЛПУ"]) == ["Клиника А", "Клиника Б"]


def test_export_writes_mapping_only_to_first_row_of_merged_lpu(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr("src.lpu_cache.CACHE_DIR", tmp_path / "cache")
    path = tmp_path / "task.xlsx"
    _task_xlsx(path)
    doc = load_zadanie(path=path, filename=path.name)
    pipe = run_matching(
        doc,
        _lpu_df(),
        source_xlsx_name=path.name,
        source_bytes=path.read_bytes(),
    )
    assert len(pipe.result_page) == 9
    wb = load_workbook(BytesIO(pipe.result_bytes))
    ws = wb["ЛПУ"]
    header = {
        ws.cell(1, c).value: c for c in range(1, ws.max_column + 1)
    }
    code_col = header["Код ЛПУ"]
    status_col = header["Статус сверки"]
    # первая строка блока объединённого ЛПУ — маппинг есть
    assert ws.cell(2, code_col).value == "77БК00000"
    assert ws.cell(2, status_col).value
    # вторая строка объединённого блока — маппингов нет
    assert ws.cell(3, code_col).value is None
    assert ws.cell(3, status_col).value is None
    # дубль адреса внутри объединённого имени — тоже без маппинга
    assert ws.cell(7, code_col).value is None
    assert ws.cell(7, status_col).value is None
    # строка с собственным другим адресом при объединённом имени сверяется
    assert ws.cell(5, status_col).value
    wb.close()
