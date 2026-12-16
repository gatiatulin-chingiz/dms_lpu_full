"""Тесты заполнения колонок ТЗ и access_type."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.enrich import enrich_sheet, fozl_to_access_type
from src.match import STATUS_FOUND, STATUS_NOT_FOUND, MatchResult


def test_fozl_to_access():
    assert fozl_to_access_type("ПД") == "прямой"
    assert fozl_to_access_type("ГП") == "через пульт"
    assert "прямой" in fozl_to_access_type("ПД/ГП")
    assert "пульт" in fozl_to_access_type("ПД/ГП")


def test_fill_zadanie_response_columns():
    df = pd.DataFrame(
        {
            "Город": ["Москва"],
            "Наименование ЛПУ": ["Клиника"],
            "Адрес": ["ул. Тест, д. 1"],
            "Работаете \nли с Данным ЛПУ ДА / НЕТ": [None],
            "Вид доступа: прямой / через пульт": [None],
            "Код ЛПУ": [None],
            "Вид помощи ЛПУ": [None],
        }
    )
    matches = [
        MatchResult(
            status=STATUS_FOUND,
            confidence=95,
            matched_name="Клиника",
            matched_address="ул. Тест, д. 1",
            enrich={
                "list_no": "10",
                "code": "77ПК00587",
                "fozl": "ПД/ГП",
                "vmp": "АПП",
                "status": "АКТИВ",
                "rating": "",
                "go_to": "",
                "region": "",
                "age_category": "",
            },
        )
    ]
    out = enrich_sheet(df, matches)
    assert out["Код ЛПУ"].iloc[0] == "77ПК00587"
    assert out["Вид помощи ЛПУ"].iloc[0] == "АПП"
    assert out["Работаете \nли с Данным ЛПУ ДА / НЕТ"].iloc[0] == "ДА"
    assert "прямой" in str(out["Вид доступа: прямой / через пульт"].iloc[0])


def test_not_found_works_with_net():
    df = pd.DataFrame(
        {
            "Наименование ЛПУ": ["X"],
            "Работаете \nли с Данным ЛПУ ДА / НЕТ": [None],
            "Код ЛПУ": [None],
        }
    )
    matches = [MatchResult(status=STATUS_NOT_FOUND, confidence=0.0)]
    out = enrich_sheet(df, matches)
    assert out["Работаете \nли с Данным ЛПУ ДА / НЕТ"].iloc[0] == "НЕТ"
