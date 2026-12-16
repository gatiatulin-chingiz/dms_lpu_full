"""Тесты дедупа СПИСКА и fingerprint сырой таблицы."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.lpu_cache import (
    deduplicate_lpu_list,
    filter_lpu_by_status,
    get_or_build_lpu_cache,
    raw_table_fingerprint,
)


def _row(code: str, name: str, address: str, **extra) -> dict:
    base = {
        "_lpu_code": code,
        "_lpu_name": name,
        "_lpu_name_full": name,
        "_lpu_name_short": name,
        "_lpu_address": address,
        "_lpu_address_old": "",
        "_lpu_address_legal": "",
        "_lpu_status": "АКТИВ",
        "_lpu_rating": "",
        "_lpu_go_to": "",
        "_lpu_fozl": "",
        "_lpu_region": "",
        "_lpu_vmp": "",
        "_lpu_age": "",
        "_lpu_list_no": "",
    }
    base.update(extra)
    return base


def test_fingerprint_changes_on_cell_edit():
    df1 = pd.DataFrame([_row("A1", "Клиника", "ул. Мира, 1")])
    df2 = pd.DataFrame([_row("A1", "Клиника", "ул. Мира, 2")])
    assert raw_table_fingerprint(df1) != raw_table_fingerprint(df2)


def test_fingerprint_changes_on_row_count():
    df1 = pd.DataFrame([_row("A1", "Клиника", "ул. Мира, 1")])
    df2 = pd.DataFrame(
        [
            _row("A1", "Клиника", "ул. Мира, 1"),
            _row("A2", "Другая", "ул. Ленина, 1"),
        ]
    )
    assert raw_table_fingerprint(df1) != raw_table_fingerprint(df2)
    assert raw_table_fingerprint(df1) == raw_table_fingerprint(df1.copy())


def test_fingerprint_of_contract_frame_without_lpu_columns():
    """Лист договора без колонок _lpu_*: одинаковая длина ≠ одинаковый кэш."""
    def contract(code: str, name: str, address: str) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "_contract_code": code,
                    "_contract_name": name,
                    "_contract_address": address,
                    "_contract_variant": "Вариант",
                }
            ]
        )

    a = contract("11А00001", "Клиника Раз", "г. Москва, ул. Мира, д. 1")
    b = contract("99Я00009", "Клиника Два", "г. Сочи, пр-кт. Чайного, д. 9")
    assert raw_table_fingerprint(a) != raw_table_fingerprint(b)
    assert raw_table_fingerprint(a) == raw_table_fingerprint(a.copy())

    prepared, _key, _hit = get_or_build_lpu_cache(
        a,
        normalizer=StubAddressNormalizer(),
        cache_prefix="contract_test_fp",
        skip_dedup=True,
        fallback_columns={
            "_lpu_name": "_contract_name",
            "_lpu_address": "_contract_address",
            "_lpu_code": "_contract_code",
        },
    )
    assert prepared["_lpu_code"].tolist() == ["11А00001"]


def test_dedup_same_code_keep_last():
    df = pd.DataFrame(
        [
            _row("X1", "Старое имя", "адрес 1", _lpu_status="СТАРЫЙ"),
            _row("X1", "Новое имя", "адрес 2", _lpu_status="АКТИВ"),
        ]
    )
    out, stats = deduplicate_lpu_list(df)
    assert len(out) == 1
    assert out.iloc[0]["_lpu_name"] == "Новое имя"
    assert stats["removed_by_code"] == 1


def test_dedup_empty_code_vs_coded():
    df = pd.DataFrame(
        [
            _row("77ПК00587", "Доктор АННА", "Миклухо-Маклая, 36А"),
            _row("", "Доктор АННА", "Миклухо-Маклая, 36А"),
        ]
    )
    out, stats = deduplicate_lpu_list(df)
    assert len(out) == 1
    assert out.iloc[0]["_lpu_code"] == "77ПК00587"
    assert stats["removed_empty_vs_coded"] == 1


def test_dedup_empty_code_keep_last():
    df = pd.DataFrame(
        [
            _row("", "Без кода", "ул. А, 1"),
            _row("", "Без кода", "ул. А, 1"),
        ]
    )
    out, stats = deduplicate_lpu_list(df)
    assert len(out) == 1
    assert stats["removed_empty_dup"] == 1


def test_dedup_different_addresses_kept():
    df = pd.DataFrame(
        [
            _row("77ПК00587", "Доктор АННА", "Миклухо-Маклая, 36А"),
            _row("77ПК00587-1", "Доктор АННА", "Ленинский, 111"),
        ]
    )
    out, _ = deduplicate_lpu_list(df)
    assert len(out) == 2


def test_cache_hit_same_raw_fingerprint(tmp_path, monkeypatch):
    import src.lpu_cache as lc

    monkeypatch.setattr(lc, "CACHE_DIR", tmp_path)
    df = pd.DataFrame(
        [
            _row("A1", "Клиника", "ул. Мира, 1"),
            _row("", "Клиника", "ул. Мира, 1"),  # уйдёт дедупом
        ]
    )
    prep1, key1, from_cache1 = get_or_build_lpu_cache(
        df, file_hash="x", force_rebuild=True, normalizer=StubAddressNormalizer()
    )
    assert from_cache1 is False
    assert len(prep1) == 1

    prep2, key2, from_cache2 = get_or_build_lpu_cache(
        df.copy(), file_hash="other_file", force_rebuild=False, normalizer=StubAddressNormalizer()
    )
    assert from_cache2 is True
    assert key1 == key2
    assert len(prep2) == 1


def test_filter_status_allowed_mainslab():
    df = pd.DataFrame(
        [
            _row("A1", "Ок1", "адрес 1", _lpu_status="АКТИВ"),
            _row("A2", "Ок2", "адрес 2", _lpu_status="резерв"),
            _row("A3", "Ок3", "адрес 3", _lpu_status="РЕЗЕРВ НЕ РАБОТАЕМ"),
            _row("A4", "Нет", "адрес 4", _lpu_status="ЛИКВИДИРОВАНО"),
            _row("A5", "Ок5", "адрес 5", _lpu_status="актив"),
            _row("A6", "Ок6", "адрес 6", _lpu_status="Доп.база"),
            _row("A7", "Нет7", "адрес 7", _lpu_status="Доп.база/Не работают по ДМС"),
            _row("A8", "Нет8", "адрес 8", _lpu_status="АКТИВ нет"),
        ]
    )
    out, stats = filter_lpu_by_status(df)
    assert set(out["_lpu_code"]) == {"A1", "A2", "A3", "A5", "A6"}
    assert stats["removed"] == 3
