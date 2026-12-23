"""Эквивалентность дублей ЛПУ, город-гард и выборка непустых строк."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.lpu_cache import prepare_lpu_dataframe
from src.match import (
    STATUS_FOUND,
    STATUS_MULTI,
    STATUS_NOT_FOUND,
    STATUS_REVIEW,
    LpuIndex,
    cities_mentioned_in_text,
    match_one,
)
from src.parity import (
    codes_equal,
    nonempty_row_positions,
    sampling_row_count,
    select_row_indices,
)


def _lpu_row(
    name: str,
    address: str,
    code: str,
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
    return LpuIndex(prepare_lpu_dataframe(df, normalizer=StubAddressNormalizer()))


def test_same_address_same_name_codes_are_interchangeable():
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Доктор рядом",
                "г. Москва, ул. Братиславская, д. 18, корп. 1",
                code="77ПК00403",
            ),
            _lpu_row(
                "Клиника Доктор рядом",
                "г. Москва, ул. Братиславская, д. 18, корп. 1",
                code="77ПК00559",
            ),
        ]
    )
    assert index.codes_same_location("77ПК00403", "77ПК00559")


def test_exact_family_point_returns_single_code():
    """Точное имя и адрес — один код и 100%, без «много вариантов» по веткам."""
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Тест",
                "г. Москва, ул. Ленина, д. 5",
                code="77ПК00100",
            ),
            _lpu_row(
                "Клиника Тест",
                "г. Москва, ул. Ленина, д. 5",
                code="77ПК00100-1",
            ),
        ]
    )
    res = match_one(
        name="Клиника Тест",
        address="г. Москва, ул. Ленина, д. 5",
        city="Москва",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert res.status == STATUS_FOUND, (res.status, res.comment)
    assert res.confidence == 100.0, res.confidence
    codes = [c.strip() for c in str(res.enrich.get("code") or "").splitlines() if c.strip()]
    assert len(codes) == 1, codes
    assert codes[0] in {"77ПК00100", "77ПК00100-1"}


def test_same_address_different_names_are_not_duplicates():
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Аванта",
                "г. Москва, ул. Братиславская, д. 18, корп. 1",
                code="77ПК00403",
            ),
            _lpu_row(
                "Стоматология Улыбка",
                "г. Москва, ул. Братиславская, д. 18, корп. 1",
                code="77ПК00559",
            ),
        ]
    )
    assert not index.codes_same_location("77ПК00403", "77ПК00559")
    assert not codes_equal("77ПК00403", "77ПК00559", index=index)


def test_rare_shared_brand_token_is_kin():
    index = _prepared_index(
        [
            _lpu_row(
                "Медцентр Медси",
                "г. Москва, ул. Тверская, д. 7",
                code="77ПК00403",
            ),
            _lpu_row(
                "Клиника Медси",
                "г. Москва, ул. Тверская, д. 7",
                code="77ПК00559",
            ),
        ]
    )
    assert index.codes_same_location("77ПК00403", "77ПК00559")


def test_same_street_house_different_building_is_not_duplicate():
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Доктор рядом",
                "г. Москва, ул. Братиславская, д. 18, корп. 1",
                code="77ПК00403",
            ),
            _lpu_row(
                "Клиника Доктор рядом",
                "г. Москва, ул. Братиславская, д. 18, корп. 2",
                code="77ПК00559",
            ),
        ]
    )
    assert not index.codes_same_location("77ПК00403", "77ПК00559")


def test_same_name_other_city_is_not_duplicate():
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Доктор рядом",
                "г. Москва, ул. Братиславская, д. 18",
                code="77ПК00403",
            ),
            _lpu_row(
                "Клиника Доктор рядом",
                "г. Хабаровск, ул. Братиславская, д. 18",
                code="27ПК00559",
            ),
        ]
    )
    assert not index.codes_same_location("77ПК00403", "27ПК00559")


def test_reorg_alias_only_from_directory_mark():
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника А (реорганизовано в 02ПК00043)",
                "г. Уфа, ул. Ленина, д. 5",
                code="02ПК00079",
            ),
            _lpu_row(
                "Клиника А",
                "г. Уфа, ул. Ленина, д. 5",
                code="02ПК00043",
            ),
        ]
    )
    assert index.code_aliases == {"02ПК00079": "02ПК00043"}
    assert codes_equal("02ПК00079", "02ПК00043", aliases=index.code_aliases)
    assert not codes_equal("02ПК00079", "02ПК00043")


def test_city_conflict_rejected_as_other_city():
    """Чужой город не конкурент: строка не должна находить ЛПУ из другого города."""
    index = _prepared_index(
        [
            _lpu_row(
                "Стоматология Ромашка",
                "г. Москва, ул. Тверская, д. 1",
                code="77ПК00403",
            )
        ]
    )
    r = match_one(
        name="Стоматология Ромашка",
        address="г. Хабаровск, ул. Тверская, д. 1",
        city="Хабаровск",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_NOT_FOUND
    assert r.comment == "Другой город"


def test_sampling_skips_empty_xlsx_tail():
    df = pd.DataFrame({"_row_empty": [False, True, False, True, False]})
    assert nonempty_row_positions(df) == [0, 2, 4]
    assert sampling_row_count(df) == 3
    assert select_row_indices(
        5, sample_frac=1.0, eligible_indices=nonempty_row_positions(df)
    ) == [0, 2, 4]
    picked = select_row_indices(
        5, sample_frac=0.5, sample_seed=42, eligible_indices=[0, 2, 4]
    )
    assert len(picked) == 2
    assert set(picked) <= {0, 2, 4}


def test_sampling_without_marks_is_backward_compatible():
    df = pd.DataFrame({"a": [1, 2, 3]})
    assert nonempty_row_positions(df) is None
    assert sampling_row_count(df) == 3
    assert select_row_indices(3, sample_frac=1.0) == [0, 1, 2]


def test_cities_mentioned_in_text_ignores_word_order():
    """«Новгород Великий» в задании — тот же город, что справочный «великий новгород»."""
    index = _prepared_index(
        [
            _lpu_row(
                'ООО "Секреты долголетия"',
                "г. Великий Новгород, Старорусский бульвар, 3",
                code="53ПК00046",
            ),
            _lpu_row('ООО "Чужая клиника"', "г. Томск, ул. Ленина, 1", code="70ПК00001"),
        ]
    )
    assert cities_mentioned_in_text(
        "173009, Новгородская область, Новгород Великий, Старорусский бульвар, 3",
        index,
    ) == ["великий новгород"]
    # «Новгородская» — регион, не город
    assert (
        cities_mentioned_in_text(
            "Новгородская область, Старорусский бульвар, 3", index
        )
        == []
    )


def test_wrong_city_column_does_not_block_address_city():
    """Колонка города = региональный центр (Орел), а адрес конкретно Мценск."""
    index = _prepared_index(
        [
            _lpu_row(
                'ООО "ИНВИТРО-Воронеж" Мценск Мира 20',
                "г. Мценск, ул. Мира, 20",
                code="36ПК00139-143",
            ),
            _lpu_row(
                'ООО "ИНВИТРО-Воронеж"',
                "г. Орел, ул. Комсомольская, 1",
                code="57ПК00001",
            ),
        ]
    )
    r = match_one(
        name='ООО "ИНВИТРО-Воронеж" Мценск Мира 20',
        address="Орловская область, г. Мценск, ул. Мира, д. 20",
        city="Орел",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == "36ПК00139-143", f"{got!r} status={r.status} comment={r.comment!r}"


def test_branch_name_repeats_query_beats_head_record():
    """«на Достоевского» в запросе — выбирается эта ветка, а не головной код."""
    index = _prepared_index(
        [
            _lpu_row(
                'ООО "РИА-Медоптик"',
                "г. Уфа, ул. Достоевского, д. 160, офис 41А",
                code="02ПК00057",
            ),
            _lpu_row(
                'ООО "РИА-Медоптик" на Достоевского',
                "г. Уфа, ул. Достоевского, д. 160",
                code="02ПК00057-5",
            ),
        ]
    )
    r = match_one(
        name='ООО "РИА-Медоптик" на Достоевского',
        address="г. Уфа, ул. Достоевского, д. 160",
        city="Уфа",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == "02ПК00057-5", f"{got!r} status={r.status} comment={r.comment!r}"

    bare = match_one(
        name='ООО "РИА-Медоптик"',
        address="г. Уфа, ул. Достоевского, д. 160",
        city="Уфа",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got_bare = str(bare.enrich.get("code") or "").splitlines()[0]
    assert got_bare == "02ПК00057", f"{got_bare!r} status={bare.status}"


def test_record_without_city_kept_on_exact_name():
    """В справочнике у записи не заполнен город — почти дословное имя спасает её."""
    index = _prepared_index(
        [
            _lpu_row(
                'ООО "МЕДХЕЛП" Новая Усмань',
                "ул. Ленина, 196",
                code="36ПК00161-3",
            ),
            _lpu_row(
                'ООО "МЕДХЕЛП" Воронеж',
                "г. Воронеж, ул. Кольцовская, 1",
                code="36ПК00999",
            ),
        ]
    )
    r = match_one(
        name='ООО "МЕДХЕЛП" Новая Усмань',
        address="г. Воронеж, ул. Ленина, 196",
        city="Воронеж",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == "36ПК00161-3", f"{got!r} status={r.status} comment={r.comment!r}"


def test_stub_metro_prefix_keeps_real_street_after_marker():
    """Название клиники и станция метро перед настоящей улицей не должны её подменять."""
    norm = StubAddressNormalizer()
    p = norm.normalize_address(
        "«Поликлиника. ру» Улица 1905 года м. 1905 года, "
        "Столярный переулок, д.7, к.2"
    )
    assert p.street == "столярный", p
    assert p.house == "7", p
    assert p.building == "2", p
    # метро в хвосте адреса не отменяет уже найденную улицу
    p2 = norm.normalize_address("г. Москва, ул. Ленина, д. 5, м. Парк культуры")
    assert p2.street == "ленина", p2
    assert p2.house == "5", p2


def test_stub_metro_station_named_like_street_is_not_street():
    """«м. Проспект Мира» — название станции, а не улица в хвосте адреса."""
    norm = StubAddressNormalizer()
    p = norm.normalize_address("Грохольский пер., д.31, м. Проспект Мира")
    assert p.street == "грохольский", p
    assert p.house == "31", p
    # настоящий адрес на Проспекте Мира с той же станцией в хвосте
    p2 = norm.normalize_address(
        "г. Москва, Проспект Мира, д. 26, стр. 6, м. Проспект Мира"
    )
    assert p2.street == "мира", p2
    assert p2.house == "26", p2
    assert p2.building == "6", p2
    # метро впереди: станция отбрасывается, улица после неё остаётся
    p3 = norm.normalize_address("м. Проспект Мира, Грохольский пер., д.31")
    assert p3.street == "грохольский", p3
    assert p3.house == "31", p3


def test_stub_postal_is_not_house_and_building_becomes_house():
    norm = StubAddressNormalizer()
    p = norm.normalize_address(
        "Волгоградская область, 400079, г. Волгоград, р-н. Кировский, "
        "ул. им. Никитина, стр. 64"
    )
    assert p.house == "64", p
    p2 = norm.normalize_address(
        "Кемеровская область, 650002, г. Кемерово, ул. Лядова, д. 3А"
    )
    assert p2.house == "3а", p2


def test_exact_address_wrong_name_yields_to_strong_name_same_street():
    """Сосед по зданию с точным адресом не должен бить дословное имя той же улицы."""
    index = _prepared_index(
        [
            _lpu_row(
                "ГОБУЗ НОКБ",
                "г. Великий Новгород, ул. Павла Левитта, д. 14",
                code="53БГ00007",
            ),
            _lpu_row(
                'ГОБУЗ "КГВВ"',
                "г. Великий Новгород, ул. Павла Левитта, д. 2",
                code="53БГ00020",
            ),
        ]
    )
    r = match_one(
        name="НОКБ",
        address="г. Великий Новгород, ул. Павла Левитта, д. 2",
        city="Великий Новгород",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == "53БГ00007", f"{got!r} status={r.status} comment={r.comment!r}"


def test_name_coverage_beats_shorter_name_at_equal_score():
    """При равном score (стр. 64 = д. 64) выигрывает запись, где имя запроса покрыто."""
    index = _prepared_index(
        [
            _lpu_row(
                "ФГБУЗ ВМКЦ ФМБА России",
                "г. Волгоград, ул. им. Никитина, стр. 64",
                code="34БГ00091",
            ),
            _lpu_row(
                "Клиника №1 ВолгГМУ",
                "г. Волгоград, ул. им. Никитина, д. 64",
                code="34СГ00025-3",
            ),
        ]
    )
    r = match_one(
        name="ВМКЦ ФМБА России",
        address="г. Волгоград, ул. им. Никитина, д. 64",
        city="Волгоград",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == "34БГ00091", f"{got!r} status={r.status} comment={r.comment!r}"


def test_stub_city_after_postfix_g_is_city_not_street():
    """«Белгород г, Губкина ул» — город Белгород, а не «убкина ул»."""
    norm = StubAddressNormalizer()
    p = norm.normalize_address(
        "308036, Белгородская обл, Белгород г, Губкина ул, дом № 46"
    )
    assert p.city == "белгород", p
    assert p.street == "губкина", p
    p2 = norm.normalize_address(
        "187406, Ленинградская область, р-н Волховский, г Волхов, ул Ломоносова"
    )
    assert p2.city == "волхов", p2


def test_two_legal_cards_same_address_exact_returns_single_code():
    """Две карточки одной точки: точный адрес даёт один код, вторая — альтернатива."""
    index = _prepared_index(
        [
            _lpu_row(
                'ООО "ИГЦМД" (Лермонтова 267/2)',
                "Иркутская область, 664033, г. Иркутск, ул. Лермонтова, д. 267/2",
                code="38ПК00026-1",
                name_full='ООО "Иркутский городской центр молекулярной диагностики"',
            ),
            _lpu_row(
                'ООО "Клиника ЦМД" на Лермонтова',
                "Иркутская область, 664033, г. Иркутск, ул. Лермонтова, д. 267/2",
                code="38БК00070-6",
                name_full='ООО "Клиника Центра Молекулярной Диагностики" на Лермонтова',
            ),
        ]
    )
    r = match_one(
        name='"Клиника ЦМД" ООО (Иркутский городской центр молекулярной диагностики)',
        address="664033, Иркутская обл, Иркутск г, Лермонтова ул, дом № 267/2",
        city="Иркутск",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_FOUND, (r.status, r.comment)
    assert r.confidence == 100.0, r.confidence
    codes = {
        c.strip()
        for c in str(r.enrich.get("code") or "").splitlines()
        if c.strip()
    }
    assert len(codes) == 1, codes
    chosen = next(iter(codes))
    other = (
        "38БК00070-6" if chosen == "38ПК00026-1" else "38ПК00026-1"
    )
    assert other in (r.alternatives or ""), r.alternatives


def test_street_typo_in_new_address_matches():
    """Опечатка в улице справочника («Аллейская» vs «Аллейная») — та же улица."""
    index = _prepared_index(
        [
            _lpu_row(
                "Клиника Здоровье",
                "г. Тестоград, ул. Аллейская, д. 6",
                code="38ПК00099",
            ),
        ]
    )
    r = match_one(
        name='ООО "Клиника Здоровье"',
        address="г. Тестоград, ул. Аллейная, д. 6",
        city="Тестоград",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_FOUND, (r.status, r.comment)
    assert str(r.enrich.get("code")) == "38ПК00099"


def test_brand_city_in_name_does_not_displace_address_city():
    """«РЖД-Медицина г. Иркутск» ищется в Нижнеудинске по улице из старого адреса.

    Запись без города в справочнике (21 км Байкальского тракта) не должна
    перебивать филиал в городе из адреса задания, даже если имя запроса
    содержит бренд с другим городом.
    """
    index = _prepared_index(
        [
            _lpu_row(
                'ЧУЗ " РЖД-Медицина" г.Нижнеудинск',
                "Иркутская область, 665104, г. Нижнеудинск, ул. Индустриальная, д. 3",
                code="38ПК00054",
            ),
            _lpu_row(
                'ЧУЗ " РЖД-Медицина" г.Нижнеудинск на Аллейской',
                "Иркутская область, 665104, г. Нижнеудинск",
                code="38ПК00054-1",
                address_old="Иркутская область, 665104, г. Нижнеудинск, ул. Аллейская, д. 6",
            ),
            _lpu_row(
                'ЧУЗ "КБ "РЖД-Медицина" г. Иркутск" (21 км)',
                "Иркутская область, 664042, тер. 21 км Байкальского тракта, "
                "р-н Иркутский, д. 2, стр. 1",
                code="38БК00048-5",
            ),
        ]
    )
    r = match_one(
        name='ЧУЗ "РЖД-Медицина" г. Иркутск" КБ" ЧУЗ',
        address="665106, Иркутская область, г. Нижнеудинск, ул. Аллейная, д. 6",
        city="Иркутск",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    assert r.status == STATUS_FOUND, (r.status, r.comment)
    codes = [c.strip() for c in str(r.enrich.get("code") or "").splitlines() if c.strip()]
    assert codes == ["38ПК00054-1"], codes


def test_family_branch_at_same_street_in_other_city_is_not_promoted():
    """Филиал сети в другом городе не должен вытягивать улицу запроса.

    Точка в Фокино (город только в имени записи) должна обыграть филиал
    в Арсеньеве с той же улицей/домом, что и в адресе задания.
    """
    index = _prepared_index(
        [
            _lpu_row(
                "ООО «ЮНИЛАБ-ВЛАДИВОСТОК»",
                "Приморский край, г Владивосток, Океанский пр-кт, д. 17",
                code="25ПК00051",
            ),
            _lpu_row(
                "ООО «ЮНИЛАБ-ВЛАДИВОСТОК»",
                "Приморский край, г Арсеньев, ул Клубная, д. 15",
                code="25ПК00051-6",
            ),
            _lpu_row(
                "ООО «ЮНИЛАБ-ВЛАДИВОСТОК» (ЗАТО Фокино)",
                "Приморский край, р-н Шкотовский",
                code="25ПК00051-20",
            ),
        ]
    )
    r = match_one(
        name='ООО "ЮНИЛАБ-ВЛАДИВОСТОК"',
        address="Приморский край, Фокино г, Клубная ул, д. 15",
        city="Владивосток",
        inn="",
        ogrn="",
        code="",
        index=index,
        normalizer=StubAddressNormalizer(),
    )
    got = str(r.enrich.get("code") or "").splitlines()[0]
    assert got == "25ПК00051-20", f"{got!r} status={r.status} comment={r.comment!r}"


def test_stub_settlement_and_building_marker():
    """«п. Юктали … зд. 1»: посёлок — город, «зд.» — дом, а не город."""
    norm = StubAddressNormalizer()
    p = norm.normalize_address(
        "Амурская область, 676268, п. Юктали, р-н Тындинский, ул. Сосновая, зд. 1"
    )
    assert p.city == "юктали", p
    assert p.street == "сосновая", p
    assert p.house == "1", p
