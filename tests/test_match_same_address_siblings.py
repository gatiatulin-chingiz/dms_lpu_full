"""Коды-дубли одной семьи по тому же адресу попадают в «Код» как варианты."""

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
        "_lpu_region": "г. Москва",
        "_lpu_vmp": "АПП",
        "_lpu_age": "взр",
    }


def test_same_family_same_address_exact_query_gets_single_code():
    index = LpuIndex(
        prepare_lpu_dataframe(
            pd.DataFrame(
                [
                    _lpu_row(
                        "Сеть Клиника (КДЦ)",
                        "г. Москва, ул. Ленина, д. 5",
                        "77ПК00001-КДЦ",
                    ),
                    _lpu_row(
                        "Сеть Клиника (ММЦ)",
                        "г. Москва, ул. Ленина, д. 5",
                        "77ПК00001-ММЦ",
                    ),
                    _lpu_row(
                        "Сеть Клиника (филиал)",
                        "г. Москва, ул. Мира, д. 1",
                        "77ПК00001-2",
                    ),
                ]
            ),
            normalizer=StubAddressNormalizer(),
        )
    )
    res = match_one(
        name="Сеть Клиника (КДЦ)",
        address="г. Москва, ул. Ленина, д. 5",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert res.status == "Найдено", (res.status, res.comment)
    assert res.confidence == 100.0, res.confidence
    codes = [c.strip() for c in str(res.enrich.get("code") or "").splitlines() if c.strip()]
    assert codes == ["77ПК00001-КДЦ"], codes


def test_multi_codes_enrich_fields_are_line_aligned():
    index = LpuIndex(
        prepare_lpu_dataframe(
            pd.DataFrame(
                [
                    _lpu_row(
                        "Сеть Клиника (КДЦ)",
                        "г. Москва, ул. Ленина, д. 5",
                        "77ПК00001-КДЦ",
                    ),
                    _lpu_row(
                        "Сеть Клиника (ММЦ)",
                        "г. Москва, ул. Ленина, д. 5",
                        "77ПК00001-ММЦ",
                    ),
                ]
            ),
            normalizer=StubAddressNormalizer(),
        )
    )
    # дом не совпадает с точкой — адрес не подтверждает однозначность
    res = match_one(
        name="Сеть Клиника",
        address="г. Москва, ул. Ленина, д. 7",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert res.status == "Много вариантов", (res.status, res.comment)
    codes = [c.strip() for c in str(res.enrich.get("code") or "").splitlines() if c.strip()]
    names = str(res.enrich.get("name_short") or "").splitlines()
    addresses = str(res.enrich.get("address_list") or "").splitlines()
    full_names = str(res.enrich.get("name_full") or "").splitlines()
    assert len(codes) == 2, codes
    assert len(names) == len(addresses) == len(full_names) == len(codes)
    by_code = dict(zip(codes, names))
    assert by_code["77ПК00001-КДЦ"] == "Сеть Клиника (КДЦ)"
    assert by_code["77ПК00001-ММЦ"] == "Сеть Клиника (ММЦ)"
    assert all(a == "г. Москва, ул. Ленина, д. 5" for a in addresses)
