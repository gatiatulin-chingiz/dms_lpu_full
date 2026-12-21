"""Шапка листов задания: composite-заголовок и порог предупреждения."""

from __future__ import annotations

import pandas as pd

from src.header_detect import _composite_name_address, detect_header_and_map

_COMBO_HEADER = [
    "Наименование лечебного учреждения, адрес",
    "Виды помощи",
    "Возможность включения ДА/НЕТ",
]


def _sheet(header: list[str], rows: int = 12) -> pd.DataFrame:
    data: list[list[str]] = [["Титул", "", ""], header]
    for i in range(rows):
        if i % 2 == 0:
            value = (
                f'ООО "Клиника {i}" 690000, Приморский край, г. Владивосток, '
                f"ул. Ленина, д. {i + 1}"
            )
        else:
            value = (
                f"690000, Приморский край, г. Владивосток, ул. Ленина, д. {i + 1}"
            )
        data.append([value, "Иное", "Да"])
    return pd.DataFrame(data)


def test_composite_name_address_recognizes_наименование():
    assert _composite_name_address("наименование лечебного учреждения, адрес")
    assert not _composite_name_address("адрес")


def test_zadanie_single_combo_role_no_warning():
    raw = _sheet(_COMBO_HEADER)
    det = detect_header_and_map(raw, section="zadanie")

    assert det.header_row == 1
    assert det.mapping.get("name_and_address") == "наименование лечебного учреждения, адрес"
    assert det.needs_confirmation is False


def test_zadanie_unrecognized_header_still_warns():
    raw = _sheet(["Колонка 1", "Колонка 2", "Колонка 3"]).iloc[1:].reset_index(drop=True)
    det = detect_header_and_map(raw, section="zadanie")

    assert det.header_row == 0
    assert det.mapping.get("name_and_address") == "колонка 1"
    assert det.needs_confirmation is True
