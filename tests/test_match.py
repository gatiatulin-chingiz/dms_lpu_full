"""Тесты сравнения ЛПУ."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.lpu_cache import prepare_lpu_dataframe
from src.match import (
    STATUS_FOUND,
    STATUS_NO_DATA,
    STATUS_NOT_FOUND,
    STATUS_REVIEW,
    LpuIndex,
    match_one,
)
from src.normalize import normalize_name


def _lpu_row(
    name: str,
    address: str,
    code: str = "X1",
    name_full: str = "",
    address_old: str = "",
) -> dict:
    return {
        "_lpu_name": name,
        "_lpu_name_full": name_full or name,
        "_lpu_name_short": name,
        "_lpu_address": address,
        "_lpu_address_old": address_old,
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


def _prepared_index(rows: list[dict]) -> LpuIndex:
    df = pd.DataFrame(rows)
    prepared = prepare_lpu_dataframe(df, normalizer=StubAddressNormalizer())
    return LpuIndex(prepared)


def test_exact_match_by_name_and_address():
    index = _prepared_index(
        [
            _lpu_row(
                'АО "Группа компаний "Медси" (КДЦ)',
                "г. Москва, пр-кт. Мира, д. 26, стр. 6",
                code="77БК00074-КДЦГ",
            ),
            _lpu_row(
                'АО "Медси" Марьино',
                "г. Москва, ул. Перерва, д. 53",
                code="77БК00074-КДЦМ",
            ),
        ]
    )
    r = match_one(
        name='АО "Группа компаний "Медси" (КДЦ "МЕДСИ")',
        address="г. Москва, 129090, р-н. Мещанский, пр-кт. Мира, д. 26, стр. 6",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status in {STATUS_FOUND, STATUS_REVIEW}
    assert r.enrich["code"] == "77БК00074-КДЦГ"
    assert r.confidence >= 65


def test_exact_address_match_excludes_other_branch_from_multi():
    """Точный адрес лучшего отличает его от тёзки-сети на другом адресе."""
    index = _prepared_index(
        [
            _lpu_row(
                "ФБУЗ «Лечебно-реабилитационный центр Минэкономразвития России»",
                "г. Москва, 119192, р-н. Раменки, пр-кт. Ломоносовский, д. 43",
                code="77ПК00164",
            ),
            _lpu_row(
                'ФБУЗ "Лечебно-реабилитационный центр Минэкономразвития России"',
                "г. Москва, 121069, р-н. Пресненский, пер. Скатертный, д. 10-12, стр. 1",
                code="77ПГ00090",
            ),
        ]
    )
    r = match_one(
        name='ФБУЗ "Лечебно- реабилитационный центр Минэкономразвития России"',
        address="119192, Москва г, Ломоносовский пр-кт, дом № 43",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_FOUND
    assert r.enrich["code"] == "77ПК00164"
    assert "77ПГ00090" in r.alternatives


def test_exact_branch_gets_single_code_and_full_confidence():
    """Точный адрес и бренд: один код и 100%, другие филиалы сети не размывают."""
    index = _prepared_index(
        [
            _lpu_row(
                'АО "Сеть Медси" (КПП)',
                "г. Москва, ул. Ленина, д. 5",
                code="77БК00001-КПП 1",
            ),
            _lpu_row(
                'АО "Сеть Медси" (КПП)',
                "г. Москва, ул. Мира, д. 7",
                code="77БК00001-КПП 2",
            ),
            _lpu_row(
                'АО "Сеть Медси" (КПП)',
                "г. Москва, ул. Ленина, д. 9",
                code="77БК00001-КПП 3",
            ),
        ]
    )
    r = match_one(
        name='АО "Сеть Медси" (КПП)',
        address="г. Москва, ул. Ленина, д. 5",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_FOUND, (r.status, r.comment)
    assert r.confidence == 100.0, r.confidence
    assert r.enrich["code"] == "77БК00001-КПП 1"


def test_similar_name_different_address_format():
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Абакан ДЦ",
                "Хакасия Респ, Абакан г, Тараса Шевченко ул, дом № 85",
                code="19ПК00050",
            )
        ]
    )
    r = match_one(
        name='"АБАКАН" ДЦ" ООО',
        address="655017, Хакасия Респ, Абакан г, Тараса Шевченко ул, дом № 85",
        city="Абакан",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status in {STATUS_FOUND, STATUS_REVIEW}
    assert r.enrich["code"] == "19ПК00050"


def test_abbreviation_vs_full():
    index = _prepared_index(
        [
            _lpu_row(
                "Общество с ограниченной ответственностью ПРАКТИК",
                "г. Челябинск, пр-кт. Комсомольский, д. 1",
                code="74ПК00391",
                name_full="Общество с ограниченной ответственностью «ПРАКТИК»",
            )
        ]
    )
    r = match_one(
        name='ООО «ПРАКТИК»',
        address="Челябинская область, г. Челябинск, пр-кт. Комсомольский, д. 1",
        city="Челябинск",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.confidence >= 65
    assert "ПРАКТИК" in r.matched_name.upper() or r.enrich["code"] == "74ПК00391"


def test_quotes_variants():
    assert normalize_name('ООО "Медси"') == normalize_name("ООО «Медси»")


def test_branch_by_address():
    index = _prepared_index(
        [
            _lpu_row("Медси КДЦ", "г. Москва, пр-кт. Мира, д. 26", code="A"),
            _lpu_row("Медси КДЦ", "г. Москва, ул. Перерва, д. 53", code="B"),
        ]
    )
    r = match_one(
        name="Медси КДЦ",
        address="Москва, Перерва, дом 53",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.enrich["code"].splitlines()[0] == "B"


def test_no_match():
    index = _prepared_index(
        [_lpu_row("Совершенно другая клиника", "г. Казань, ул. Баумана, д. 1", code="Z")]
    )
    r = match_one(
        name="Несуществующий госпиталь XYZQQQ",
        address="г. Владивосток, ул. Светланская, д. 99",
        city="Владивосток",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_NOT_FOUND


def test_not_found_does_not_expose_weak_candidate():
    """Совпал только номер дома: стоматология не должна стать нашим ответом."""
    index = _prepared_index(
        [
            _lpu_row(
                'ООО "Стоматологический Центр "Дента Престиж"',
                "Ивановская область, г. Иваново, ул. Революционная, д. 16А",
                code="37СК00017",
            )
        ]
    )
    r = match_one(
        name='"КСМ" ООО',
        address="153048, Ивановская, Иваново, Московский мкр, дом № 16А",
        city="Иваново",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_NOT_FOUND
    assert r.matched_name == ""
    assert r.matched_address == ""
    assert r.alternatives == ""
    assert r.enrich == {}
    assert r.lpu_index is None


def test_empty_row():
    index = _prepared_index([_lpu_row("Клиника", "Москва, ул. Тверская, д. 1")])
    r = match_one(
        name="",
        address="",
        city="",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
        row_empty=True,
    )
    assert r.status == STATUS_NO_DATA


def test_ids_not_used_for_match():
    """ИНН / ОГРН / код / № списка не дают hit — только fuzzy по имени и адресу."""
    index = _prepared_index(
        [_lpu_row("Клиника А", "Москва, ул. Ленина, д. 1", code="77ПК00999")]
    )
    index.df.at[0, "_lpu_inn"] = "7707083893"
    index.df.at[0, "_lpu_ogrn"] = "1027700132195"
    index.df.at[0, "_lpu_list_no"] = "4242"
    r = match_one(
        name="Совершенно другая клиника",
        address="г. Казань, ул. Баумана, д. 1",
        city="",
        inn="7707083893",
        ogrn="1027700132195",
        code="77ПК00999",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status != STATUS_FOUND or r.confidence < 100.0
    assert "ИНН" not in (r.comment or "")
    assert "ОГРН" not in (r.comment or "")
