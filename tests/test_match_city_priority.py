"""Город из адреса задания важнее колонки: филиал в адресном городе + MULTI."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.lpu_cache import prepare_lpu_dataframe
from src.match import LpuIndex, match_one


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
        "_lpu_region": "Приморский край",
        "_lpu_vmp": "АПП",
        "_lpu_age": "взр",
    }


def test_address_city_beats_column_and_gives_multi():
    index = LpuIndex(
        prepare_lpu_dataframe(
            pd.DataFrame(
                [
                    _lpu_row(
                        "ООО ЮНИЛАБ-Владивосток",
                        "г. Владивосток, ул. Луговая, д. 35",
                        "25ПК00099",
                    ),
                    _lpu_row(
                        "ООО Юнилаб-Владивосток ЗАТО Фокино",
                        "Приморский край, р-н Шкотовский",
                        "25ПК00099-1",
                    ),
                    _lpu_row(
                        "ООО Юнилаб-Владивосток г. Артем",
                        "г. Артем, ул. Кирова, д. 14",
                        "25ПК00099-2",
                    ),
                ]
            ),
            normalizer=StubAddressNormalizer(),
        )
    )
    res = match_one(
        name='4542 "ЮНИЛАБ-ВЛАДИВОСТОК" ООО (ЮНИЛАБ)',
        address="692880, Приморский край, Фокино г, Клубная ул, дом № 15, корпус А",
        city="Владивосток",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert res.status == "Много вариантов", res.status
    codes = [c.strip() for c in str(res.enrich.get("code") or "").splitlines() if c.strip()]
    assert codes[0] == "25ПК00099-1", codes
    assert "25ПК00099" in codes, codes
    assert "25ПК00099-2" not in codes, "филиал другого города не вариант"
