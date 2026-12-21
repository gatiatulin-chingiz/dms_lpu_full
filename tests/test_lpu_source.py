"""Тесты порядка источников СПИСКА ЛПУ: БД → файл на сервере."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.db_source import DatabaseSourceError
from src.lpu_cache import file_content_hash
from src.lpu_source import load_db_or_server, load_lpu_from_server_file, resolve_server_path

_COLUMNS = [
    "№",
    "Код",
    "Полное наименование ЛПУ",
    "Наименование ЛПУ краткое",
    "Статус",
    "Адрес",
    "ГО/ТО",
]


def _write_lpu(path: Path, rows: list[list[str]]) -> Path:
    df = pd.DataFrame(rows, columns=_COLUMNS)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(path, index=False)
    return path


@pytest.fixture
def server_file(tmp_path) -> Path:
    return _write_lpu(
        tmp_path / "reference" / "lpu_list.xlsx",
        [
            ["1", "77А0001", "ООО «Клиника №1»", "Клиника №1", "АКТИВ",
             "г. Москва, ул. Мира, 1", "ГО"],
            ["2", "77А0002", "ООО «Клиника №1» филиал", "Клиника №1 ф-л", "АКТИВ",
             "г. Москва, ул. Мира, 2", "ТО"],
        ],
    )


def _cfg(path: Path, enabled: bool = True) -> dict:
    return {"server_file": {"enabled": enabled, "path": str(path)}}


# --- resolve_server_path ---


def test_disabled_source_has_no_path(tmp_path, monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    assert resolve_server_path({"server_file": {"enabled": False,
                                                "path": str(tmp_path / "x.xls")}}) is None


def test_relative_path_resolves_from_project_root(monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    path = resolve_server_path({"server_file": {"enabled": True,
                                                "path": "cache/reference/lpu_list.xlsx"}})
    assert path == ROOT / "cache" / "reference" / "lpu_list.xlsx"


def test_env_overrides_config_path(tmp_path, monkeypatch):
    override = tmp_path / "other" / "spravochnik.xlsx"
    monkeypatch.setenv("LPU_DEFAULT_PATH", str(override))
    assert resolve_server_path(_cfg(tmp_path / "ignored.xls")) == override


# --- load_lpu_from_server_file ---


def test_loads_server_file_and_hashes_content(server_file, monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    source = load_lpu_from_server_file(_cfg(server_file))
    assert len(source.df) == 2
    assert source.lpu_hash == file_content_hash(path=server_file)
    assert "lpu_list.xlsx" in source.label
    assert "2 строк" in source.label


def test_missing_server_file_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    with pytest.raises(DatabaseSourceError, match="не найден"):
        load_lpu_from_server_file(_cfg(tmp_path / "nope.xls"))


def test_unconfigured_server_file_raises(monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    with pytest.raises(DatabaseSourceError, match="не настроен"):
        load_lpu_from_server_file({})


# --- порядок: БД важнее серверного файла ---


def test_database_wins_over_server_file(server_file, monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    monkeypatch.setattr(
        "src.lpu_source.load_lpu_from_database",
        lambda: pd.DataFrame({"_lpu_code": ["77X0001"], "_lpu_name": ["Из базы"]}),
    )
    source = load_db_or_server(_cfg(server_file))
    assert source.label == "База данных страховой"
    assert source.lpu_hash == "db"
    assert source.note is None
    assert len(source.df) == 1


@pytest.mark.parametrize(
    "side_effect",
    [
        DatabaseSourceError("Подключение к БД страховой — заглушка."),
        RuntimeError("connection refused"),
        lambda: pd.DataFrame(),
        lambda: None,
    ],
    ids=["stub", "network", "empty", "none"],
)
def test_database_unavailable_falls_back_to_server_file(
    server_file, monkeypatch, side_effect
):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    monkeypatch.setattr("src.lpu_source.load_lpu_from_database", side_effect)
    source = load_db_or_server(_cfg(server_file))
    assert "lpu_list.xlsx" in source.label
    assert len(source.df) == 2
    assert source.note  # причина отказа от БД показывается в UI


def test_both_sources_missing_reports_both_reasons(tmp_path, monkeypatch):
    monkeypatch.delenv("LPU_DEFAULT_PATH", raising=False)
    monkeypatch.setattr(
        "src.lpu_source.load_lpu_from_database",
        lambda: (_ for _ in ()).throw(DatabaseSourceError("БД недоступна.")),
    )
    with pytest.raises(DatabaseSourceError) as exc:
        load_db_or_server(_cfg(tmp_path / "absent.xls"))
    message = str(exc.value)
    assert "БД недоступна." in message
    assert "absent.xls" in message
