"""Метрика «эталонный код Mainslab есть в нашем списке» (порядок не важен)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.lpu_cache import prepare_lpu_dataframe
from src.match import LpuIndex
from src.parity import codes_equal, compare_sheet_rows, split_mainslab_codes


def _lpu_row(name: str, address: str, code: str) -> dict:
    return {
        "_lpu_name": name,
        "_lpu_name_full": name,
        "_lpu_name_short": name,
        "_lpu_address": address,
        "_lpu_address_old": "",
        "_lpu_address_legal": "",
        "_lpu_inn": "",
        "_lpu_ogrn": "",
        "_lpu_code": code,
        "_lpu_rating": "ВИП",
        "_lpu_status": "АКТИВ",
        "_lpu_go_to": "ТО",
        "_lpu_fozl": "ПД/ГП",
        "_lpu_region": "г. Москва",
        "_lpu_vmp": "АПП",
        "_lpu_age": "взр",
    }


def test_gold_code_anywhere_in_our_multi_list_counts_as_match():
    index = LpuIndex(
        prepare_lpu_dataframe(
            pd.DataFrame(
                [
                    _lpu_row(
                        "Клиника Здоровье",
                        "г. Москва, ул. Ленина, д. 5",
                        "77ПК00001",
                    ),
                    _lpu_row(
                        "Клиника Здоровье Плюс",
                        "г. Москва, ул. Ленина, д. 7",
                        "77ПК00002",
                    ),
                ]
            ),
            normalizer=StubAddressNormalizer(),
        )
    )
    zad_df = pd.DataFrame(
        {
            "_lpu_name": ["Клиника Здоровье"],
            "_lpu_address": ["г. Москва, ул. Ленина, д. 9"],
            "_lpu_city": ["Москва"],
            "_lpu_inn": [""],
            "_lpu_ogrn": [""],
            "_lpu_vmp": [""],
        }
    )
    stats, results = compare_sheet_rows(
        "Тест",
        zad_df,
        ["77ПК00002"],
        index,
        StubAddressNormalizer(),
        sample_frac=1.0,
    )
    assert results[0].status == "Много вариантов", results[0].status
    first = str(results[0].enrich.get("code") or "").splitlines()[0]
    assert first != "77ПК00002", "эталон должен быть не первым, иначе тест бессмыслен"
    assert stats.first_match == 0, stats.summary()
    assert stats.member_match == 1, stats.summary()
    assert stats.member_match_ex_multi == 0


def test_split_keeps_space_inside_branch_suffix():
    # пробел внутри суффикса филиала — часть кода, а не мусор
    assert split_mainslab_codes("77БК00074-КПП 47") == ["77БК00074-КПП47"]
    assert split_mainslab_codes("77БК00074-КПП 8/1") == ["77БК00074-КПП8", "1"]
    assert split_mainslab_codes("77БК00074-КПП БТ") == ["77БК00074-КППБТ"]
    # хвост-город после кода отрезается
    assert split_mainslab_codes("77ПК00001-1 Москва") == ["77ПК00001-1"]
    assert split_mainslab_codes("77ПК00001 Москва") == ["77ПК00001"]
    assert codes_equal("77БК00074-КПП 47", "77БК00074-КПП 47\n77ПК00791-1")
    assert codes_equal("77БК00074-КПП84", "77БК00074-КПП 84")
