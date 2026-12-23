"""Тесты страницы Result_Service_Lab."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook

from src.export import write_result_page_sheet
from src.config_utils import load_column_mapping
from src.mainslab_firewall import is_mainslab_result_sheet
from src.match import STATUS_FOUND, STATUS_NO_DATA, STATUS_NOT_FOUND, MatchResult
from src.parse_zadanie import load_zadanie
from src.result_page import RESULT_SHEET_NAME, ResultSheetInput, build_result_page


def _zdf(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["_row_empty"] = df["_lpu_name"].map(lambda v: not str(v or "").strip())
    return df


def _match_found() -> MatchResult:
    return MatchResult(
        status=STATUS_FOUND,
        confidence=93.0,
        matched_name="Клиника А",
        comment="Тот же дом, другая улица;",
        enrich={
            "code": "77ПК1",
            "vmp": "АПП/ С/",
            "age_category": "взр",
            "fozl": "ГП",
            "name_full": "ООО Клиника А",
            "name_short": "Клиника А",
            "address_list": "г. Москва, ул. Ленина, 1",
            "region": "г. Москва",
            "status": "АКТИВ",
            "rating": "ВИП",
            "go_to": "ТО",
        },
    )


def _sheets() -> list[ResultSheetInput]:
    df1 = _zdf(
        [
            {
                "_source_row": 2,
                "id исх": 7,
                "вид помощи": "Поликлиническая помощь, вызов врача на дом",
                "фозл": "ПД/ГП",
                "возраст": "",
                "_lpu_name": "Клиника А",
                "_lpu_address": "г. Москва, ул. Ленина, 1",
                "_lpu_city": "",
            },
            {
                "_source_row": 3,
                "id исх": None,
                "вид помощи": "Франшиза 50%",
                "фозл": None,
                "возраст": "",
                "_lpu_name": "",
                "_lpu_address": "",
                "_lpu_city": "",
            },
            {
                "_source_row": 4,
                "id исх": 9,
                "вид помощи": "Поликлиника",
                "фозл": "нет",
                "возраст": "1-18 лет",
                "_lpu_name": "Клиника Б",
                "_lpu_address": "",
                "_lpu_city": "",
            },
        ]
    )
    df2 = _zdf(
        [
            {
                "_source_row": 2,
                "программа": "Программа 2",
                "вид помощи": "Стоматология",
                "_lpu_name": "Клиника В",
                "_lpu_address": "г. Тверь, ул. Советская, 5",
            }
        ]
    )
    return [
        ResultSheetInput(
            sheet_name="1 Тест",
            z_df=df1,
            matches=[
                _match_found(),
                MatchResult(status=STATUS_NO_DATA, confidence=0.0),
                MatchResult(status=STATUS_NOT_FOUND, confidence=0.0, comment="Нет кандидатов"),
            ],
            checks=[
                SimpleNamespace(status="Найдено"),
                SimpleNamespace(status="Нет данных в строке"),
                SimpleNamespace(status="Нет в договоре"),
            ],
            header_row=0,
            raw=None,
            mapping={"age_category": "возраст"},
        ),
        ResultSheetInput(
            sheet_name="2 Тест",
            z_df=df2,
            matches=[_match_found()],
            checks=[SimpleNamespace(status="Найдено")],
            header_row=0,
            raw=None,
            mapping={},
        ),
    ]


def test_page_rows_columns_and_extensions():
    page = build_result_page(_sheets(), contract_present=True)
    assert list(page.columns)[:3] == ["ID исх", "ID", "Вкладка"]
    for col in [
        "ФОЗЛ по ТЗ",
        "Предупреждение: ФОЗЛ",
        "Франшиза",
        "Наличие ЛПУ в текущем договоре",
    ]:
        assert col in page.columns
    assert len(page) == 3
    assert list(page["Наименование ЛПУ"]) == ["Клиника А", "Клиника Б", "Клиника В"]
    assert list(page["ID"]) == [0, 1, 2]
    assert list(page["ID исх"]) == [7, 9, 1]


def test_page_values_match_our_checks():
    page = build_result_page(_sheets(), contract_present=True)
    a = page.iloc[0]
    b = page.iloc[1]
    assert a["predicted_code"] == "77ПК1"
    assert a["Уверенность модели"] == 0.93
    assert a["Франшиза"] == "Франшиза 50%"
    assert a["ФОЗЛ по ТЗ"] == "ПД/ГП"
    assert "ФОЗЛ по ТЗ: ПД/ГП" in a["Предупреждение: ФОЗЛ"]
    assert a["Риски из запроса"] == "АПП/ ВВ"
    assert a["Предупреждение: риски"] == "ВВ не оказывается в ЛПУ"
    assert a["Комментарий: адрес ЛПУ"] == "Тот же дом, другая улица"
    assert a["Наличие ЛПУ в текущем договоре"] == "да"
    assert a["Адрес ЛПУ"] == "г. Москва, ул. Ленина, 1"

    assert b["Возраст"] == "Дети после года"
    assert b["Возраст из запроса"] == "дети"
    assert b["Адрес ЛПУ"] == "-"
    assert b["predicted_code"] == ""
    assert b["Наличие ЛПУ в текущем договоре"] == "нет"
    assert "Не найдено" in b["Проработать"]


def test_page_without_contract_has_no_contract_column():
    page = build_result_page(_sheets(), contract_present=False)
    assert "Наличие ЛПУ в текущем договоре" not in page.columns
    assert "Проработать" in page.columns


def test_extension_columns_are_highlighted():
    page = build_result_page(_sheets(), contract_present=True)
    wb = Workbook()
    write_result_page_sheet(wb, page, load_column_mapping())
    ws = wb[RESULT_SHEET_NAME]
    header = [c.value for c in ws[1]]
    vkladka = ws.cell(1, header.index("Вкладка") + 1)
    base = ws.cell(1, header.index("Программа") + 1)
    code = ws.cell(1, header.index("predicted_code") + 1)
    assert vkladka.fill.fill_type == "solid"
    assert str(vkladka.fill.fgColor.rgb).upper().endswith("F8CBAD")
    assert base.fill.fill_type == "solid"
    assert str(base.fill.fgColor.rgb).upper().endswith("F8CBAD")
    assert str(code.fill.fgColor.rgb).upper().endswith("FFF2CC")


def test_export_forces_black_font_but_keeps_bold():
    from io import BytesIO

    from openpyxl import load_workbook
    from openpyxl.styles import Font

    from src.export import _wrap_multiline_bytes

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Белый на заливке"
    ws["A1"].font = Font(color="FFFFFFFF", bold=True)
    ws["A2"] = "Красный"
    ws["A2"].font = Font(color="FFFF0000")
    buffer = BytesIO()
    wb.save(buffer)

    out = load_workbook(BytesIO(_wrap_multiline_bytes(buffer.getvalue())))
    cell = out.active["A1"]
    assert str(cell.font.color.rgb).upper().endswith("000000")
    assert cell.font.bold is True
    assert str(out.active["A2"].font.color.rgb).upper().endswith("000000")


def test_export_centers_cells_and_fits_content():
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import _wrap_multiline_bytes

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Короткий"
    ws["A2"] = "Первая строка\nВторая строка"
    ws["B1"] = "Очень длинное содержимое " * 10
    buffer = BytesIO()
    wb.save(buffer)

    out = load_workbook(BytesIO(_wrap_multiline_bytes(buffer.getvalue()))).active
    for ref in ("A1", "A2", "B1"):
        alignment = out[ref].alignment
        assert alignment.horizontal == "center"
        assert alignment.vertical == "center"
        assert alignment.wrap_text is True

    assert out.column_dimensions["A"].width >= len("Вторая строка")
    assert out.column_dimensions["B"].width > out.column_dimensions["A"].width
    assert out.row_dimensions[1].height > 15
    assert out.row_dimensions[2].height >= 30


def test_franchise_fractions_are_shown_as_percent():
    df = _zdf(
        [
            {
                "_source_row": 2,
                "% Франшизы": 0.1,
                "_lpu_name": "Клиника А",
                "_lpu_address": "г. Москва, ул. Ленина, 1",
            },
            {
                "_source_row": 3,
                "% Франшизы": "0,5",
                "_lpu_name": "Клиника Б",
                "_lpu_address": "г. Тверь, ул. Советская, 5",
            },
            {
                "_source_row": 4,
                "% Франшизы": "Франшиза 20%",
                "_lpu_name": "Клиника В",
                "_lpu_address": "г. Казань, ул. Баумана, 1",
            },
        ]
    )
    sheet = ResultSheetInput(
        sheet_name="1 Тест",
        z_df=df,
        matches=[_match_found(), _match_found(), _match_found()],
        checks=[SimpleNamespace(status="Найдено")] * 3,
        header_row=0,
        raw=None,
        mapping={},
    )
    page = build_result_page([sheet], contract_present=False)
    assert list(page["Франшиза"]) == ["10%", "50%", "Франшиза 20%"]


def test_task_sheet_has_color_legend():
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_filled_zadanie

    src = Workbook()
    ws = src.active
    ws.title = "Задание"
    ws.append(["Наименование ЛПУ", "Адрес ЛПУ"])
    ws.append(["Клиника А", "г. Москва, ул. Ленина, 1"])
    buf = BytesIO()
    src.save(buf)

    enriched = pd.DataFrame(
        [
            {
                "Наименование ЛПУ": "Клиника А",
                "Адрес ЛПУ": "г. Москва, ул. Ленина, 1",
                "Код ЛПУ": "77ПК1",
                "Статус сверки": "Найдено",
                "Уверенность, %": 95,
                "Найденное ЛПУ": "Клиника А",
                "Найденный адрес": "г. Москва, ул. Ленина, 1",
                "Альтернативы": "",
                "Комментарий": "",
            }
        ]
    )
    payloads = {
        "Задание": {
            "header_row": 0,
            "enriched": enriched,
            "enrich_columns": ["Код ЛПУ"],
            "technical_columns": [
                "Статус сверки",
                "Уверенность, %",
                "Найденное ЛПУ",
                "Найденный адрес",
                "Альтернативы",
                "Комментарий",
            ],
            "contract_columns": [],
            "fill_columns": [],
        }
    }
    data = export_filled_zadanie(buf.getvalue(), payloads)
    out = load_workbook(BytesIO(data))["Задание"]

    header = [out.cell(1, c).value for c in range(1, out.max_column + 1)]
    assert "Легенда" in header
    legend_col = header.index("Легенда") + 1
    texts = [
        str(out.cell(row, legend_col + 1).value or "")
        for row in range(2, 10)
    ]
    assert any("Данные из задания" in text for text in texts)
    assert any("справочника ЛПУ" in text for text in texts)
    assert any("Служебные колонки" in text for text in texts)
    assert not any("Высокая уверенность" in text for text in texts)


def test_contract_extension_has_own_color_and_legend():
    page = build_result_page(_sheets(), contract_present=True)
    wb = Workbook()
    write_result_page_sheet(wb, page, load_column_mapping())
    ws = wb[RESULT_SHEET_NAME]
    header = [c.value for c in ws[1]]
    contract_cell = ws.cell(
        1, header.index("Наличие ЛПУ в текущем договоре") + 1
    )
    assert str(contract_cell.fill.fgColor.rgb).upper().endswith("E4DFEC")

    legend_col = len(page.columns) + 2
    assert ws.cell(1, legend_col).value == "Легенда"
    labels = [
        str(ws.cell(row, legend_col + 1).value or "") for row in range(2, 6)
    ]
    assert any("Данные из задания" in text for text in labels)
    assert any("договора" in text for text in labels)


def test_service_sheet_is_not_mainslab_gold():
    assert is_mainslab_result_sheet("Result_Service_Lab") is False
    assert is_mainslab_result_sheet("Result_Mains_Lab") is True
    assert is_mainslab_result_sheet("result_Mains_Lab_Лист") is True


def test_load_zadanie_skips_service_result_sheet(tmp_path):
    path = tmp_path / "task.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "ЛПУ по ТЗ"
    ws.append(["Наименование ЛПУ", "Адрес ЛПУ"])
    ws.append(["Клиника А", "г. Москва, ул. Ленина, 1"])
    ws2 = wb.create_sheet("Result_Service_Lab")
    ws2.append(["ID исх", "ID", "Наименование ЛПУ", "Адрес ЛПУ"])
    ws2.append([7, 0, "Клиника А", "г. Москва, ул. Ленина, 1"])
    wb.save(path)

    doc = load_zadanie(path=path, filename=path.name)
    assert [s.name for s in doc.sheets] == ["ЛПУ по ТЗ"]


def test_pdf_export_appends_result_sheet():
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_result_workbook

    page = build_result_page(_sheets(), contract_present=True)
    data = export_result_workbook(
        {"Тест": pd.DataFrame({"Наименование ЛПУ": ["Клиника А"]})},
        result_page=page,
    )
    wb = load_workbook(BytesIO(data))
    assert RESULT_SHEET_NAME in wb.sheetnames
    assert wb[RESULT_SHEET_NAME].max_row >= len(page) + 1


def test_result_workbook_sheet_has_color_legend():
    """result_MI (PDF-выгрузка) закрашен и имеет легенду, как лист задания Excel."""
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_result_workbook

    df = pd.DataFrame(
        [
            {
                "наименование": "Клиника А",
                "адрес": "г. Москва, ул. Ленина, 1",
                "Код ЛПУ": "77ПК1",
                "Статус сверки": "Найдено",
                "Комментарий": "",
                "ЛПУ в текущем договоре": "Договор не подгружен",
            }
        ]
    )
    data = export_result_workbook(
        {"PDF": df}, contract_columns=["ЛПУ в текущем договоре"]
    )
    ws = load_workbook(BytesIO(data))["result_MI"]
    header = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    assert "Легенда" in header
    fill_of = {
        ws.cell(1, c).value: ws.cell(1, c).fill.start_color.rgb
        for c in range(1, ws.max_column + 1)
    }
    assert str(fill_of["наименование"]).upper().endswith("F8CBAD")
    assert str(fill_of["Код ЛПУ"]).upper().endswith("FFF2CC")
    assert str(fill_of["Статус сверки"]).upper().endswith("DDEBF7")
    assert str(fill_of["ЛПУ в текущем договоре"]).upper().endswith("E4DFEC")
    legend_col = header.index("Легенда") + 1
    labels = [
        str(ws.cell(row, legend_col + 1).value or "") for row in range(2, 6)
    ]
    assert any("Данные из задания" in t for t in labels)
    assert any("справочника ЛПУ" in t for t in labels)
    assert any("Служебные колонки" in t for t in labels)
    assert any("договора" in t for t in labels)


def test_export_result_workbook_without_sheets_keeps_visible_sheet():
    """Пустой набор листов (все пропущены) не должен ронять выгрузку."""
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_result_workbook

    page = build_result_page([], contract_present=False)
    data = export_result_workbook({}, result_page=page)
    wb = load_workbook(BytesIO(data))
    assert RESULT_SHEET_NAME in wb.sheetnames
    assert any(ws.sheet_state == "visible" for ws in wb.worksheets)


def _workbook_bytes_all_hidden() -> bytes:
    import io
    import zipfile

    wb = Workbook()
    ws = wb.active
    ws.title = "Задание"
    ws.append(["Наименование ЛПУ", "Адрес ЛПУ"])
    ws.append(["Клиника А", "г. Москва, ул. Ленина, 1"])
    buf = io.BytesIO()
    wb.save(buf)
    zin = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/workbook.xml":
                data = data.replace(b'state="visible"', b'state="hidden"')
            zout.writestr(item, data)
    return out.getvalue()


def test_export_filled_zadanie_makes_hidden_sheet_visible():
    """Если в исходной книге все листы скрыты, книга всё равно сохраняется."""
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_filled_zadanie

    data = export_filled_zadanie(_workbook_bytes_all_hidden(), {}, result_page=None)
    wb = load_workbook(BytesIO(data))
    assert any(ws.sheet_state == "visible" for ws in wb.worksheets)


def test_task_sheet_includes_all_result_columns():
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_filled_zadanie

    src = Workbook()
    ws = src.active
    ws.title = "Задание"
    ws.append(["Наименование ЛПУ", "Адрес ЛПУ"])
    ws.append(["Клиника А", "г. Москва, ул. Ленина, 1"])
    buf = BytesIO()
    src.save(buf)

    enriched = pd.DataFrame(
        [
            {
                "Наименование ЛПУ": "Клиника А",
                "Адрес ЛПУ": "г. Москва, ул. Ленина, 1",
                "Код ЛПУ": "77ПК1",
                "Статус сверки": "Найдено",
                "Уверенность, %": 95,
                "Найденное ЛПУ": "Клиника А",
                "Найденный адрес": "г. Москва, ул. Ленина, 1",
                "Альтернативы": "",
                "Комментарий": "",
                "ФОЗЛ": "ГП",
                "predicted_code": "77ПК1",
                "Уверенность модели": 0.95,
                "Проработать": "",
                "Вкладка": "Задание",
                "Франшиза": "10%",
                "Наличие ЛПУ в текущем договоре": "да",
            }
        ]
    )
    payloads = {
        "Задание": {
            "header_row": 0,
            "enriched": enriched,
            "enrich_columns": ["Код ЛПУ", "ФОЗЛ"],
            "technical_columns": [
                "Статус сверки",
                "Уверенность, %",
                "Найденное ЛПУ",
                "Найденный адрес",
                "Альтернативы",
                "Комментарий",
            ],
            "contract_columns": [],
            "fill_columns": [],
            "result_base_columns": [
                "predicted_code",
                "Уверенность модели",
                "Проработать",
            ],
            "result_task_extension_columns": ["Вкладка", "Франшиза"],
            "result_contract_extension_columns": [
                "Наличие ЛПУ в текущем договоре"
            ],
        }
    }
    data = export_filled_zadanie(buf.getvalue(), payloads)
    out = load_workbook(BytesIO(data))["Задание"]
    header = [out.cell(1, c).value for c in range(1, out.max_column + 1)]
    for title in [
        "predicted_code",
        "Уверенность модели",
        "Проработать",
        "Вкладка",
        "Франшиза",
        "Наличие ЛПУ в текущем договоре",
    ]:
        assert title in header

    def fill_of(name: str) -> str | None:
        cell = out.cell(1, header.index(name) + 1)
        if cell.fill.fill_type != "solid":
            return None
        return str(cell.fill.fgColor.rgb).upper()

    assert fill_of("predicted_code").endswith("FFF2CC")
    assert fill_of("ФОЗЛ").endswith("FFF2CC")
    assert fill_of("Уверенность модели").endswith("DDEBF7")
    assert fill_of("Наименование ЛПУ").endswith("F8CBAD")
    assert fill_of("Франшиза").endswith("F8CBAD")
    assert fill_of("Наличие ЛПУ в текущем договоре").endswith("E4DFEC")

    values = {
        name: out.cell(2, header.index(name) + 1).value
        for name in [
            "predicted_code",
            "Франшиза",
            "Наличие ЛПУ в текущем договоре",
        ]
    }
    assert values["predicted_code"] == "77ПК1"
    assert values["Франшиза"] == "10%"
    assert values["Наличие ЛПУ в текущем договоре"] == "да"


def _legend_labels(ws) -> list[str]:
    for cell in next(ws.iter_rows(min_row=1, max_row=1)):
        if cell.value != "Легенда":
            continue
        labels: list[str] = []
        row = 2
        while True:
            value = ws.cell(row, cell.column + 1).value
            if not value:
                return labels
            labels.append(str(value))
            row += 1
    raise AssertionError("Легенда не найдена")


def test_legends_identical_on_task_and_result_sheets():
    from io import BytesIO

    from openpyxl import load_workbook

    from src.export import export_filled_zadanie

    page = build_result_page(_sheets(), contract_present=True)

    src = Workbook()
    ws = src.active
    ws.title = "1 Тест"
    ws.append(["Наименование ЛПУ", "Адрес ЛПУ"])
    ws.append(["Клиника А", "г. Москва, ул. Ленина, 1"])
    ws.append(["Клиника Б", ""])
    ws.append(["Клиника В", "г. Тверь, ул. Советская, 5"])
    buf = BytesIO()
    src.save(buf)

    enriched = pd.DataFrame(
        [
            {
                "Наименование ЛПУ": "Клиника А",
                "Адрес ЛПУ": "г. Москва, ул. Ленина, 1",
                "Код ЛПУ": "77ПК1",
                "Статус сверки": "Найдено",
                "Уверенность, %": 95,
                "Альтернативы": "",
            },
            {
                "Наименование ЛПУ": "Клиника Б",
                "Адрес ЛПУ": "",
                "Код ЛПУ": "",
                "Статус сверки": "Нет данных в строке",
                "Уверенность, %": 0,
                "Альтернативы": "",
            },
            {
                "Наименование ЛПУ": "Клиника В",
                "Адрес ЛПУ": "г. Тверь, ул. Советская, 5",
                "Код ЛПУ": "",
                "Статус сверки": "Не найдено",
                "Уверенность, %": 0,
                "Альтернативы": "",
            },
        ]
    )
    payloads = {
        "1 Тест": {
            "header_row": 0,
            "enriched": enriched,
            "enrich_columns": ["Код ЛПУ"],
            "technical_columns": [
                "Статус сверки",
                "Уверенность, %",
                "Альтернативы",
            ],
            "contract_columns": [],
            "fill_columns": [],
        }
    }
    data = export_filled_zadanie(
        buf.getvalue(), payloads, result_page=page
    )
    out = load_workbook(BytesIO(data))
    task_legend = _legend_labels(out["1 Тест"])
    result_legend = _legend_labels(out[RESULT_SHEET_NAME])
    assert task_legend == result_legend
    assert any("Данные из задания" in text for text in task_legend)
    assert any("справочника ЛПУ" in text for text in task_legend)
    assert any("Служебные колонки" in text for text in task_legend)
    assert any("договора" in text for text in task_legend)
    assert not any("Высокая уверенность" in text for text in task_legend)


def test_combined_name_column_and_total_row():
    """ТЗ с одной колонкой «наименование, адрес»: имя как в эталоне, итог не в странице."""
    raw_col = "наименование лечебного учреждения, адрес"
    df = _zdf(
        [
            {
                "_source_row": 6,
                raw_col: '12. ООО "Веста-СВЭМ", 1-й Нагатинский проезд, 11',
                "_lpu_name": "",
                "_lpu_address": '12. ООО "Веста-СВЭМ", 1-й Нагатинский проезд, 11',
            },
            {
                "_source_row": 7,
                raw_col: "Итого страховая премия на одного застрахованного",
                "_lpu_name": "Итого страховая премия на одного застрахованного",
                "_lpu_address": "",
            },
        ]
    )
    page = build_result_page(
        [
            ResultSheetInput(
                sheet_name="1 Тест",
                z_df=df,
                matches=[
                    MatchResult(status=STATUS_NOT_FOUND, confidence=0.0),
                    MatchResult(status=STATUS_NOT_FOUND, confidence=0.0),
                ],
                header_row=0,
                mapping={"name_and_address": raw_col},
            )
        ]
    )
    assert len(page) == 1
    assert page.iloc[0]["Наименование ЛПУ"] == '12. ООО "Веста-СВЭМ", 1-й Нагатинский проезд, 11'
    assert page.iloc[0]["Адрес ЛПУ"] == "-"
