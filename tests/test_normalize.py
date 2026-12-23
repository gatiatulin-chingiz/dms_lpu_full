"""Тесты нормализации названий и адресов."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.normalize import normalize_name, split_name_and_address


def test_normalize_lowercase_yo():
    assert "е" in normalize_name("Ёлки")
    assert normalize_name("КЛИНИКА") == normalize_name("клиника")


def test_normalize_quotes_and_legal_form():
    a = normalize_name('ООО "Медси"')
    b = normalize_name("Медси")
    assert "медси" in a
    assert "ооо" not in a
    assert a == b or "медси" in b


def test_normalize_abbreviation():
    a = normalize_name("ГБУЗ Городская больница №1")
    b = normalize_name("Городская больница N 1")
    assert "num1" in a
    assert "num1" in b
    assert "гбуз" not in a


def test_normalize_keeps_clinic_words():
    n = normalize_name("Филиал поликлиники стоматология Центр")
    assert "филиал" in n
    assert "поликлиника" in n or "поликлиники" in n or "поликлиник" in n
    # "поликлиники" -> token поликлиники, keep_words has поликлиника
    # stemming not applied — check филиал and стоматология and центр
    assert "филиал" in n
    assert "стоматология" in n
    assert "центр" in n


def test_normalize_facility_number_variants():
    variants = ["№1", "№ 1", "N1", "N 1", "no. 1"]
    norms = [normalize_name(f"Больница {v}") for v in variants]
    assert all("num1" in n for n in norms)


def test_split_name_and_address_parens():
    name, addr = split_name_and_address(
        'ООО "ВЕЛЮМ" (Можайское ш, дом № 2, м. Кунцевская)'
    )
    assert "ВЕЛЮМ" in name or "велюм" in name.lower()
    assert "Можайское" in addr or "можайское" in addr.lower()


def test_split_prefers_last_address_paren():
    name, addr = split_name_and_address(
        '"Дубненская городская больница" МУЗ (МО, Дубна г, Карла Маркса ул, дом № 30) '
        "(141986, Московская обл., г. Дубна, ул. 9 Мая, д. 1)"
    )
    assert "Дубненская" in name
    assert "141986" in addr or "9 Мая" in addr or "мая" in addr.lower()
    assert "Амбулаторно" not in addr


def test_split_medsi_trailing_junk():
    name, addr = split_name_and_address(
        '"ГК "Медси" ЗАО (КДЦ "Медси" в Грохольском переулке"), КДЦГ '
        "(Проспект Мира, д. 26, стр.6, м. Проспект Мира)"
    )
    assert "Медси" in name
    assert "Мира" in addr
    assert "26" in addr


def test_looks_like_address_rejects_vmp_text():
    from src.normalize import _looks_like_address

    assert not _looks_like_address("Амбулаторно-поликлиническая помощь")
    assert not _looks_like_address("Стоматологическая помощь")
    assert not _looks_like_address("Франшиза 50%")
    assert _looks_like_address("г. Москва, ул. Мира, д. 10")
    assert _looks_like_address("МО, Дубна г, Карла Маркса ул, дом № 30")


def test_stub_address_parts():
    stub = StubAddressNormalizer()
    parts = stub.normalize_address(
        "г. Москва, 129090, пр-кт. Мира, д. 26, стр. 6"
    )
    assert parts.postal_code == "129090" or "129090" in parts.raw
    assert parts.house == "26" or "26" in parts.normalized
    assert parts.source == "stub"


def test_stub_parses_admin_chain_without_prefixes():
    stub = StubAddressNormalizer()
    parts = stub.normalize_address(
        "634021, Россия, Томская область, Томск, Сибирская, 104/4"
    )
    assert parts.postal_code == "634021"
    assert parts.city == "томск"
    assert parts.street == "сибирская"
    assert parts.house == "104/4"


def test_stub_parses_bare_allee_with_house_letter():
    stub = StubAddressNormalizer()
    parts = stub.normalize_address("Зеленоград, Сосновая аллея, д.2А")
    assert parts.city == "зеленоград"
    assert parts.street == "сосновая"
    assert parts.house == "2а"


def test_stub_prefers_earliest_city_in_long_chain():
    stub = StubAddressNormalizer()
    parts = stub.normalize_address(
        "г. Москва, 124489, г. Зеленоград, р-н Савелки, аллея. Сосновая, д. 2А"
    )
    assert parts.city == "москва"
    assert parts.street == "сосновая"
    assert parts.house == "2а"


def test_stub_worker_settlement_is_not_city():
    stub = StubAddressNormalizer()
    parts = stub.normalize_address(
        "Московская область, 140030, рп. Малаховка, г. Люберцы, ул. Пушкина, д. 14"
    )
    assert parts.city == "люберцы"
    assert parts.street == "пушкина"
    assert parts.house == "14"


def test_stub_explicit_city_beats_settlement():
    stub = StubAddressNormalizer()
    parts = stub.normalize_address(
        "Иркутская область, 665709, п. Белореченский, г. Иркутск, ул. Мира, д. 1"
    )
    assert parts.city == "иркутск"
    assert parts.street == "мира"
    assert parts.house == "1"


def test_stub_street_without_type_is_street_not_city():
    stub = StubAddressNormalizer()
    p = stub.normalize_address("Маршала Катукова, д.24, корп. 5, м. Строгино")
    assert p.city == ""
    assert p.street == "маршала катукова"
    assert p.house == "24"
    assert p.building == "5"


def test_stub_metro_is_not_city():
    stub = StubAddressNormalizer()
    p = stub.normalize_address("ул. Москворечье, д. 20, м. Каширская")
    assert p.city == ""
    assert p.street == "москворечье"
    assert p.house == "20"


def test_stub_latin_homoglyph_in_street_type():
    stub = StubAddressNormalizer()
    p = stub.normalize_address("Комсомольский пp-т, д.22, м. Фрунзенская")
    assert p.street == "комсомольский"
    assert p.house == "22"


def test_stub_expands_street_abbreviations():
    stub = StubAddressNormalizer()
    p = stub.normalize_address("ул. Электродный пр-д, д. 6, стр. 1, оф. 20")
    assert p.street == "электродный проезд"
    assert p.house == "6"
    assert p.building == "1"


def test_stub_keeps_city_before_street():
    stub = StubAddressNormalizer()
    p = stub.normalize_address("Томск, Сибирская, 104/4")
    assert p.city == "томск"
    assert p.street == "сибирская"
    assert p.house == "104/4"


def test_stub_parses_poyezd_and_adjacent_short_street():
    stub = StubAddressNormalizer()
    p = stub.normalize_address(
        "г. Москва, 123007, р-н. Хорошевский, проезд. 3-й Хорошёвский, д. 1, стр. 2"
    )
    assert p.street == "3-й хорошевский", p.street
    assert p.house == "1", p.house
    assert p.building == "2", p.building
    p2 = stub.normalize_address(
        "г. Москва, 125284, р-н. Беговой, проезд. 2-й Боткинский, д. 5, к. 3, кв. 4"
    )
    assert p2.street == "2-й боткинский", p2.street
    assert p2.house == "5", p2.house
    assert p2.building == "3", p2.building


def test_stub_expands_short_street_qualifier():
    stub = StubAddressNormalizer()
    p = stub.normalize_address("119180, Москва г, Полянка М. ул, дом № 7/7, строение 1")
    assert p.street == "малая полянка", p.street
    assert p.house == "7/7", p.house
    assert p.building == "1", p.building
    p2 = stub.normalize_address("Москва г, Серпуховская Б. ул, дом № 30, строение 1")
    assert p2.street == "большая серпуховская", p2.street
    assert p2.house == "30", p2.house


def test_stub_parses_spaced_house_letter_and_full_korpus():
    stub = StubAddressNormalizer()
    p = stub.normalize_address(
        "454020, Челябинская обл, Челябинск г, Воровского ул, дом № 38 В"
    )
    assert p.house == "38в", p.house
    p2 = stub.normalize_address(
        "664033, Иркутская обл, Иркутск г, Лермонтова ул, дом № 267, корпус 2"
    )
    assert p2.house == "267", p2.house
    assert p2.building == "2", p2.building


def test_split_multiline_name_and_address():
    name, addr = split_name_and_address(
        "ООО «Ромашка»\nг. Москва, ул. Мира, д. 10\nм. Кунцевская"
    )
    assert "Ромашка" in name
    assert "Мира" in addr
    assert "Кунцевская" in addr
