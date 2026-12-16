"""Варианты названий ЛПУ и адресов: нормализация + матчинг через сервис.

Цель: любые реальные написания ООО/юридической формы и форматы адреса
должны сходиться к одному канону и находить ту же запись в справочнике.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.lpu_cache import prepare_lpu_dataframe
from src.match import (
    STATUS_FOUND,
    STATUS_REVIEW,
    LpuIndex,
    infer_cities_from_sheet_name,
    match_one,
)
from src.normalize import normalize_name, split_name_and_address

# ---------------------------------------------------------------------------
# Фикстура: мини-справочник с одной «Ромашкой» и одной записью на бульваре
# ---------------------------------------------------------------------------

CANON_CODE = "77ПК09999"
CANON_NAME = 'ООО «Ромашка»'
CANON_ADDR = "г. Москва, ул. Мира, д. 10"

LITOV_CODE = "77БГ08888"
LITOV_NAME = "НКЦ №2 РНЦХ"
LITOV_ADDR = "г. Москва, б-р. Литовский, д. 1А"


def _row(name: str, address: str, code: str) -> dict:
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
        "_lpu_rating": "Стандарт",
        "_lpu_status": "АКТИВ",
        "_lpu_go_to": "ТО",
        "_lpu_fozl": "ПД",
        "_lpu_region": "г. Москва",
        "_lpu_vmp": "АПП",
        "_lpu_age": "взр",
    }


@pytest.fixture(scope="module")
def mini_index() -> LpuIndex:
    rows = [
        _row(CANON_NAME, CANON_ADDR, CANON_CODE),
        _row(
            'ООО "Другая клиника"',
            "г. Москва, ул. Тверская, д. 1",
            "77ПК00001",
        ),
        _row(LITOV_NAME, LITOV_ADDR, LITOV_CODE),
    ]
    prepared = prepare_lpu_dataframe(
        pd.DataFrame(rows), normalizer=StubAddressNormalizer()
    )
    return LpuIndex(prepared)


def _match(name: str, address: str, index: LpuIndex):
    return match_one(
        name=name,
        address=address,
        city="",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )


# ---------------------------------------------------------------------------
# Названия: все должны нормализоваться к «ромашка» и матчиться в CANON_CODE
# ---------------------------------------------------------------------------

NAME_VARIANTS = [
    'ООО "Ромашка"',
    "ООО «Ромашка»",
    "ООО Ромашка",
    'ООО"Ромашка"',
    "ооо «ромашка»",
    'ООО "РОМАШКА"',
    '"Ромашка" ООО',
    "«Ромашка» ООО",
    "Ромашка ООО",
    'Ромашка" ООО',
    'ООО "Ромашка" клиника',
    "Клиника ООО «Ромашка»",
    'Общество с ограниченной ответственностью "Ромашка"',
    "Общество с ограниченной ответственностью «Ромашка»",
    "Общество с ограниченной ответственностью Ромашка",
    'Общество ОО "Ромашка"',  # опечатка/сокр. «ОО»
    "Общество ООО «Ромашка»",
    "Акционерное общество Ромашка",
    'АО "Ромашка"',
    "АО «Ромашка»",
    "ИП Ромашка",
    'ГБУЗ "Ромашка"',
    "ГАУЗ Ромашка",
    "ФГБУ Ромашка",
    "НКО Ромашка",
    "АНО Ромашка",
    "Ромашка",
    "  Ромашка  ",
    "Ромашка,",
    "«Ромашка»",
    '"Ромашка"',
]


@pytest.mark.parametrize("name", NAME_VARIANTS, ids=lambda s: s[:40])
def test_name_variant_normalizes_to_romashka(name: str):
    norm = normalize_name(name)
    assert "ромашка" in norm, f"normalize({name!r}) -> {norm!r}"
    # юр. формы не должны оставаться в каноне
    for junk in ("ооо", "ао", "ип", "гбуз", "общество", "ограниченной", "ответственностью"):
        assert junk not in norm.split(), f"{junk!r} остался в {norm!r} для {name!r}"


@pytest.mark.parametrize("name", NAME_VARIANTS, ids=lambda s: s[:40])
def test_name_variant_matches_canon_lpu(name: str, mini_index: LpuIndex):
    r = _match(name, CANON_ADDR, mini_index)
    assert r.status in {STATUS_FOUND, STATUS_REVIEW}, (
        f"{name!r}: status={r.status} conf={r.confidence} code={r.enrich.get('code')}"
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == CANON_CODE, f"{name!r}: got {got!r}, comment={r.comment!r}"
    assert r.confidence >= 60


# ---------------------------------------------------------------------------
# Адреса: stub ловит улицу/дом; матч находит ту же Ромашку
# ---------------------------------------------------------------------------

# (raw_address, expected_street_substr, expected_house)
ADDRESS_PARSE_CASES = [
    # тип улицы перед названием
    ("г. Москва, ул. Мира, д. 10", "мира", "10"),
    ("г.Москва, ул.Мира, д.10", "мира", "10"),
    ("г Москва, ул Мира, д 10", "мира", "10"),
    ("город Москва, улица Мира, дом 10", "мира", "10"),
    ("Москва, улица Мира, дом № 10", "мира", "10"),
    ("Москва, ул. Мира, дом №10", "мира", "10"),
    ("Москва, ул. Мира, д.10", "мира", "10"),
    ("Москва, ул. Мира д. 10", "мира", "10"),
    ("Москва, ул. Мира, д 10", "мира", "10"),
    ("129090, г. Москва, ул. Мира, д. 10", "мира", "10"),
    ("г. Москва, 129090, ул. Мира, д. 10", "мира", "10"),
    ("г. Москва, р-н. Мещанский, ул. Мира, д. 10", "мира", "10"),
    # тип улицы после названия
    ("г. Москва, Мира ул., д. 10", "мира", "10"),
    ("Москва, Мира улица, дом 10", "мира", "10"),
    ("Москва, Мира ул, д.10", "мира", "10"),
    # проспект / бульвар / переулок / шоссе
    ("г. Москва, пр-кт. Мира, д. 26", "мира", "26"),
    ("г. Москва, проспект Мира, д. 26", "мира", "26"),
    ("г. Москва, Мира пр-кт, д. 26", "мира", "26"),
    ("г. Москва, б-р. Литовский, д. 1А", "литовский", "1а"),
    ("г. Москва, бульвар Литовский, д. 1а", "литовский", "1а"),
    ("г. Москва, Литовский бульвар, д. 1А", "литовский", "1а"),
    ("г. Москва, Литовский бульвар 1а", "литовский", "1а"),
    ("г. Москва, Литовский бульвар 1а, ул. Фотиевой, 10", "литовский", "1а"),
    ("г. Москва, пер. Мира, д. 5", "мира", "5"),
    ("г. Москва, переулок Мира, д. 5", "мира", "5"),
    ("г. Москва, ш. Энтузиастов, д. 12", "энтузиастов", "12"),
    ("г. Москва, Энтузиастов шоссе, д. 12", "энтузиастов", "12"),
    # корпус / строение
    ("г. Москва, ул. Мира, д. 10, стр. 1", "мира", "10"),
    ("г. Москва, ул. Мира, д. 10 стр.1", "мира", "10"),
    ("г. Москва, ул. Мира, д.10к1", "мира", "10"),
    ("г. Москва, ул. Мира, дом 10, корпус 2", "мира", "10"),
    # двухсловная улица
    ("г. Москва, ул. Большая Пироговская, д. 7", "большая пироговская", "7"),
    ("г. Москва, Большая Пироговская ул., д. 7", "большая пироговская", "7"),
    ("г. Москва, ул. Верхняя Первомайская, д. 48", "верхняя первомайская", "48"),
]


@pytest.mark.parametrize(
    "raw,street_sub,house",
    ADDRESS_PARSE_CASES,
    ids=[c[0][:50] for c in ADDRESS_PARSE_CASES],
)
def test_stub_parses_address_variants(raw: str, street_sub: str, house: str):
    parts = StubAddressNormalizer().normalize_address(raw)
    street = (parts.street or "").lower().replace("ё", "е")
    got_house = (parts.house or "").lower().replace("ё", "е")
    assert street_sub in street, (
        f"street: expected containing {street_sub!r}, got {parts.street!r} "
        f"(norm={parts.normalized!r}) for {raw!r}"
    )
    assert got_house == house.lower(), (
        f"house: expected {house!r}, got {parts.house!r} for {raw!r}"
    )


# Адреса той же точки «ул. Мира, д. 10» — матч на Ромашку
MIRA_10_ADDRS = [
    "г. Москва, ул. Мира, д. 10",
    "г.Москва, ул.Мира, д.10",
    "город Москва, улица Мира, дом 10",
    "Москва, улица Мира, дом № 10",
    "Москва, ул. Мира, дом №10",
    "Москва, ул. Мира, д.10",
    "Москва, ул. Мира д. 10",
    "Москва, ул. Мира, д 10",
    "129090, г. Москва, ул. Мира, д. 10",
    "г. Москва, 129090, ул. Мира, д. 10",
    "г. Москва, Мира ул., д. 10",
    "Москва, Мира улица, дом 10",
    "Москва, Мира ул, д.10",
]


@pytest.mark.parametrize("addr", MIRA_10_ADDRS, ids=lambda s: s[:45])
def test_address_variant_matches_romashka(addr: str, mini_index: LpuIndex):
    r = _match(CANON_NAME, addr, mini_index)
    assert r.status in {STATUS_FOUND, STATUS_REVIEW}, (
        f"addr={addr!r} status={r.status} conf={r.confidence} code={r.enrich.get('code')}"
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == CANON_CODE, f"addr={addr!r} got={got!r} comment={r.comment!r}"


@pytest.mark.parametrize(
    "addr",
    [
        "г. Москва, Литовский бульвар 1а",
        "г. Москва, Литовский бульвар 1а, ул. Фотиевой, 10",
        "г. Москва, б-р. Литовский, д. 1А",
        "г. Москва, бульвар Литовский, д. 1а",
    ],
    ids=lambda s: s[:45],
)
def test_litovsky_boulevard_matches(addr: str, mini_index: LpuIndex):
    r = _match(LITOV_NAME, addr, mini_index)
    assert r.status in {STATUS_FOUND, STATUS_REVIEW}
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == LITOV_CODE, f"addr={addr!r} got={got!r}"


# Сетка: несколько имён × несколько адресов — все должны бить в один код
_GRID = [
    (n, a)
    for n in (
        'ООО "Ромашка"',
        '"Ромашка" ООО',
        "Общество с ограниченной ответственностью «Ромашка»",
        "Ромашка",
    )
    for a in (
        "г. Москва, ул. Мира, д. 10",
        "Москва, Мира ул., д. 10",
        "г. Москва, ул. Мира, дом № 10",
    )
]


@pytest.mark.parametrize("name,addr", _GRID, ids=[f"{n[:18]}|{a[:22]}" for n, a in _GRID])
def test_name_x_address_grid_matches(name: str, addr: str, mini_index: LpuIndex):
    r = _match(name, addr, mini_index)
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == CANON_CODE, (
        f"name={name!r} addr={addr!r} -> {got!r} "
        f"status={r.status} conf={r.confidence}"
    )


# ---------------------------------------------------------------------------
# Комбо «имя + адрес» (в т.ч. адрес в скобках) — как на листах ТЗ
# ---------------------------------------------------------------------------

COMBINED_CASES = [
    'ООО "Ромашка" (г. Москва, ул. Мира, д. 10)',
    'ООО "Ромашка" (Москва, ул. Мира, дом № 10)',
    'ООО «Ромашка» (129090, г. Москва, ул. Мира, д. 10)',
    '"Ромашка" ООО (г. Москва, ул. Мира, д. 10, м. Алексеевская)',
    'ООО "Ромашка" (филиал на севере) (г. Москва, ул. Мира, д. 10)',
    'НКЦ №2 РНЦХ (г. Москва, б-р. Литовский, д. 1А)',
]


@pytest.mark.parametrize("combined", COMBINED_CASES, ids=lambda s: s[:45])
def test_combined_name_address_split_and_match(combined: str, mini_index: LpuIndex):
    name, addr = split_name_and_address(combined)
    assert name, f"empty name from {combined!r}"
    assert addr, f"empty addr from {combined!r}"
    assert "Мира" in addr or "Литовский" in addr or "литовский" in addr.lower()
    r = _match(name, addr, mini_index)
    got = str(r.enrich.get("code") or "").splitlines()[0]
    expect = LITOV_CODE if "Литовский" in combined or "РНЦХ" in combined else CANON_CODE
    assert got == expect, (
        f"combined={combined!r} split=({name!r},{addr!r}) -> {got!r} "
        f"status={r.status} conf={r.confidence}"
    )


def test_sheet_city_inference_is_data_derived(mini_index: LpuIndex):
    # города берутся только из справочника; в мини-индексе есть лишь Москва
    assert infer_cities_from_sheet_name("1 Москва", mini_index) == ["москва"]
    assert infer_cities_from_sheet_name("ЛПУ Москва_СПБ", mini_index) == ["москва"]
    assert infer_cities_from_sheet_name("11 НН", mini_index) == []
    assert infer_cities_from_sheet_name("13 Кра", mini_index) == []
