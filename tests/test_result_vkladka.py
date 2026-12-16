"""Эталон Mainslab: тот же лист ТЗ и Result_* + колонка «Вкладка»."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.parity import (
    codes_from_mainslab_result_sheets,
    find_vkladka_column,
    has_filled_mainslab_gold,
    result_sheet_targets_tz,
    sheet_names_match,
)


def test_sheet_names_match_basic():
    assert sheet_names_match("ЛПУ 2025г", "ЛПУ 2025г")
    assert sheet_names_match("ЛПУ 2025г", "ЛПУ 2025")
    assert sheet_names_match("ЛПУ 0043", "лпу 0043")
    assert not sheet_names_match("ЛПУ 0043", "ЛПУ 0042")


def test_result_sheet_targets_tz_suffix():
    assert result_sheet_targets_tz("Result_Mains_Lab_ЛПУ_2025", "ЛПУ 2025г")
    assert result_sheet_targets_tz("Result_Mains_Lab_ЛПУ_0043", "ЛПУ 0043")
    assert not result_sheet_targets_tz("Result_Mains_Lab", "ЛПУ 0043")
    assert not result_sheet_targets_tz("Result_Mains_Lab_ЛПУ_0043", "ЛПУ 2025г")


def test_find_vkladka_column():
    df = pd.DataFrame({"Вкладка": ["A"], "predicted_code": ["77ПК00001"]})
    assert find_vkladka_column(df) == "Вкладка"
    assert find_vkladka_column(pd.DataFrame({"код": ["1"]})) is None


def test_codes_from_result_with_vkladka(tmp_path: Path):
    """Мини-xlsx: Result с вкладкой → коды только для нужного листа ТЗ."""
    from openpyxl import Workbook

    from src.parse_zadanie import load_zadanie, materialize_sheet

    wb = Workbook()
    # лист ТЗ
    ws = wb.active
    ws.title = "ЛПУ Тест"
    ws.append(["Наименование ЛПУ", "Адрес"])
    ws.append(["Клиника Ромашка", "г. Москва, ул. Мира, д. 10"])
    ws.append(["Клиника Васильки", "г. Москва, ул. Ленина, д. 1"])
    # Result с вкладкой
    wr = wb.create_sheet("Result_Mains_Lab_ЛПУ_Тест")
    wr.append(
        [
            "id исх",
            "Вкладка",
            "Наименование ЛПУ",
            "Адрес ЛПУ",
            "predicted_code",
        ]
    )
    wr.append([2, "ЛПУ Тест", "Клиника Ромашка", "г. Москва, ул. Мира, д. 10", "77ПК09999"])
    wr.append(
        [3, "ЛПУ Тест", "Клиника Васильки", "г. Москва, ул. Ленина, д. 1", "77ПК08888"]
    )
    wr.append(
        [9, "Другой лист", "Чужая клиника", "г. Казань, ул. Баумана, д. 1", "16ПК00001"]
    )
    path = tmp_path / "combo.xlsx"
    wb.save(path)

    doc = load_zadanie(path=path)
    sheet = next(s for s in doc.sheets if s.name == "ЛПУ Тест")
    zad = materialize_sheet(sheet)
    codes, label = codes_from_mainslab_result_sheets(path, "ЛПУ Тест", zad)
    assert codes is not None
    assert has_filled_mainslab_gold(codes)
    assert "result:" in label
    assert "77ПК09999" in codes
    assert "77ПК08888" in codes
    assert "16ПК00001" not in codes
