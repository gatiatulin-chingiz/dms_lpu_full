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


def test_headerless_confidence_roles_skip_confirmation():
    rows = [
        ["13.1.", "Программа ВИП", None],
        ["Амбулаторно-поликлиническое обслуживание", None, None],
    ]
    for i in range(12):
        rows.append(
            [
                f'ООО "Клиника {i}"',
                f"690000, Приморский край, г. Владивосток, ул. Ленина, д. {i + 1}",
                None,
            ]
        )
    raw = pd.DataFrame(rows)
    det = detect_header_and_map(raw, section="zadanie")

    assert det.header_row == 0
    assert det.needs_confirmation is False
    assert det.mapping.get("name") == "13.1"
    assert det.mapping.get("address") == "программа вип"
    assert det.mapping.get("variant") != det.mapping.get("address")


def test_same_column_for_name_and_address_splits_values(tmp_path):
    from src.parse_zadanie import load_zadanie, materialize_sheet

    rows = [
        ["Колонка 1", "Колонка 2"],
        [
            'ООО "Клиника А" 690000, Приморский край, г. Владивосток, ул. Ленина, д. 1',
            "Да",
        ],
        [
            'ООО "Клиника Б" 690000, Приморский край, г. Владивосток, ул. Мира, д. 2',
            "Да",
        ],
    ]
    path = tmp_path / "same_col.xlsx"
    pd.DataFrame(rows).to_excel(path, index=False, header=False)
    doc = load_zadanie(path=path)
    sheet = doc.sheets[0]
    col = sheet.detection.columns[0]
    df = materialize_sheet(sheet, header_row=0, mapping={"name": col, "address": col})

    assert df.iloc[0]["_lpu_name"] == 'ООО "Клиника А"'
    assert df.iloc[0]["_lpu_address"] == (
        "690000, Приморский край, г. Владивосток, ул. Ленина, д. 1"
    )
