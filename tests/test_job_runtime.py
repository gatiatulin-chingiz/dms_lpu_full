"""Тесты runtime-слоя: эфемерный кэш, очистка, запись результата, очередь задач."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import runtime
from src.ahunter_client import StubAddressNormalizer
from src.job_manager import JobManager
from src.lpu_cache import (
    cache_exists,
    canonical_cache_key,
    get_or_build_lpu_cache,
    load_canonical_cache,
    save_canonical_cache,
)
from src.parse_zadanie import load_zadanie
from src.pipeline import run_matching


def _lpu_raw() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "_lpu_code": "77А0001",
                "_lpu_name": "ООО Клиника А",
                "_lpu_name_full": "ООО Клиника А",
                "_lpu_name_short": "Клиника А",
                "_lpu_address": "г. Москва, ул. Ленина, д. 1",
                "_lpu_address_old": "",
                "_lpu_address_legal": "",
                "_lpu_status": "АКТИВ",
                "_lpu_rating": "",
                "_lpu_go_to": "ГО",
                "_lpu_fozl": "",
                "_lpu_region": "Москва",
                "_lpu_vmp": "",
                "_lpu_age": "",
                "_lpu_list_no": "1",
            }
        ]
    )


def _write_task(path: Path, rows: list[list[object]] | None = None) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Задание"
    ws.append(["Наименование ЛПУ", "Адрес ЛПУ"])
    if rows is None:
        rows = [["ООО Клиника А", "г. Москва, ул. Ленина, д. 1"]]
        rows += [
            [f'ООО "Клиника {i}"', f"г. Москва, ул. Мира, д. {i}"]
            for i in range(2, 12)
        ]
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def _write_lpu(
    path: Path,
    *,
    name: str = "ООО Клиника А",
    short: str = "Клиника А",
    address: str = "г. Москва, ул. Ленина, д. 1",
) -> Path:
    df = pd.DataFrame(
        [
            [
                "1",
                "77А0001",
                name,
                short,
                "АКТИВ",
                address,
                "ГО",
            ]
        ],
        columns=[
            "№",
            "Код",
            "Полное наименование ЛПУ",
            "Наименование ЛПУ краткое",
            "Статус",
            "Адрес",
            "ГО/ТО",
        ],
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(path, index=False)
    return path


# --- эфемерный и канонический кэш ---


def test_ephemeral_lpu_prepare_writes_nothing(tmp_path, monkeypatch):
    import src.lpu_cache as lc

    folder = tmp_path / "lpu_cache"
    monkeypatch.setattr(lc, "CACHE_DIR", folder)

    prepared, key, hit = get_or_build_lpu_cache(
        _lpu_raw(),
        file_hash="abc",
        normalizer=StubAddressNormalizer(),
        persist_cache=False,
    )

    assert len(prepared) == 1
    assert key == ""
    assert hit is False
    assert not folder.exists()


def test_canonical_cache_roundtrip_and_prunes_other_versions(tmp_path, monkeypatch):
    import src.lpu_cache as lc

    folder = tmp_path / "lpu_cache"
    monkeypatch.setattr(lc, "CACHE_DIR", folder)
    norm = StubAddressNormalizer()

    prepared, _key, _hit = get_or_build_lpu_cache(
        _lpu_raw(),
        file_hash="old-file",
        normalizer=norm,
        persist_cache=False,
    )
    old_key = save_canonical_cache(
        "old-file", prepared, normalizer=norm, meta={"row_count_raw": 1}
    )
    assert cache_exists(old_key)

    # старый пользовательский/legacy-кэш тоже должен исчезнуть
    (folder / "legacy_upload.meta.json").write_text(
        json.dumps({"cache_prefix": ""}), encoding="utf-8"
    )
    (folder / "legacy_upload.parquet").write_bytes(b"legacy")

    new_key = save_canonical_cache(
        "new-file", prepared, normalizer=norm, meta={"row_count_raw": 1}
    )
    assert new_key == canonical_cache_key("new-file", "stub")
    assert cache_exists(new_key)
    assert not cache_exists(old_key)
    assert not (folder / "legacy_upload.meta.json").exists()
    assert not (folder / "legacy_upload.parquet").exists()

    loaded = load_canonical_cache("new-file", normalizer=norm)
    assert loaded is not None
    df, key, meta = loaded
    assert key == new_key
    assert len(df) == 1
    assert meta["row_count_raw"] == 1
    assert meta["cache_prefix"] == "canonical"
    assert load_canonical_cache("old-file", normalizer=norm) is None


# --- очистка runtime ---


def _write_result(folder: Path, token: str, *, size: int, created: float) -> None:
    (folder / f"{token}.xlsx").write_bytes(b"x" * size)
    runtime.atomic_write_json(
        folder / f"{token}.json",
        {"result_token": token, "created_at": created},
    )


def test_cleanup_results_ttl_protect_and_quota(tmp_path, monkeypatch):
    monkeypatch.setenv("DMS_CACHE_ROOT", str(tmp_path))
    monkeypatch.setenv("RESULT_TTL_HOURS", "1")
    monkeypatch.setenv("RESULTS_MAX_MB", "1")
    settings = runtime.load_settings()
    assert settings.results_max_mb == 1
    folder = runtime.results_dir()
    now = time.time()

    _write_result(folder, "expired_token_1", size=10, created=now - 7200)
    _write_result(folder, "expired_protect_1", size=10, created=now - 7200)
    _write_result(folder, "keep_protected_1", size=400_000, created=now - 300)
    _write_result(folder, "drop_oldest_0001", size=400_000, created=now - 200)
    _write_result(folder, "keep_newest_0002", size=400_000, created=now - 100)

    stats = runtime.cleanup_results(
        now=now,
        protect_tokens=("expired_protect_1", "keep_protected_1"),
        settings=settings,
    )

    assert not (folder / "expired_token_1.xlsx").exists()
    assert not (folder / "expired_token_1.json").exists()
    assert (folder / "expired_protect_1.xlsx").exists()
    assert (folder / "keep_protected_1.xlsx").exists()
    assert not (folder / "drop_oldest_0001.xlsx").exists()
    assert not (folder / "drop_oldest_0001.json").exists()
    assert (folder / "keep_newest_0002.xlsx").exists()
    assert stats["removed"] >= 2


def test_cleanup_stale_uploads_and_jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("DMS_CACHE_ROOT", str(tmp_path))
    monkeypatch.setenv("UPLOAD_TTL_HOURS", "1")
    settings = runtime.load_settings()
    now = time.time()

    old_session = runtime.uploads_dir() / "sess-old" / "run-old"
    old_session.mkdir(parents=True)
    old_file = old_session / "task.xlsx"
    old_file.write_bytes(b"x")
    old_ts = now - 7200
    import os

    os.utime(old_file, (old_ts, old_ts))
    os.utime(old_session, (old_ts, old_ts))
    os.utime(old_session.parent, (old_ts, old_ts))

    fresh_session = runtime.uploads_dir() / "sess-new" / "run-new"
    fresh_session.mkdir(parents=True)
    (fresh_session / "task.xlsx").write_bytes(b"x")

    old_job = runtime.jobs_dir() / "old_job_identifier"
    old_job.mkdir(parents=True)
    (old_job / "request.json").write_text("{}", encoding="utf-8")
    os.utime(old_job, (old_ts, old_ts))

    removed_uploads = runtime.cleanup_stale_uploads(now=now, settings=settings)
    removed_jobs = runtime.cleanup_stale_jobs(
        active_job_ids=(), now=now, settings=settings
    )

    assert removed_uploads >= 1
    assert not (runtime.uploads_dir() / "sess-old").exists()
    assert (fresh_session / "task.xlsx").exists()
    assert removed_jobs == 1
    assert not old_job.exists()


# --- единая запись результата ---


def test_run_matching_writes_result_file_directly(tmp_path):
    task_path = _write_task(tmp_path / "task.xlsx")
    out_path = tmp_path / "out" / "result.xlsx"

    z_doc = load_zadanie(path=task_path)
    pipe = run_matching(
        z_doc,
        _lpu_raw(),
        lpu_hash="",
        source_xlsx_name="task.xlsx",
        contract_df=None,
        source_path=task_path,
        result_path=out_path,
        persist_lpu_cache=False,
        persist_contract_cache=False,
    )

    assert pipe.result_path == str(out_path)
    assert pipe.result_bytes is None
    assert out_path.exists()
    assert not list(out_path.parent.glob(".*.tmp"))
    wb = load_workbook(out_path, data_only=True)
    names = wb.sheetnames
    assert "Сводка" in names
    assert any(n.startswith("Result") or n == "Задание" for n in names)
    summary = wb["Сводка"]
    values = [row[0] for row in summary.iter_rows(values_only=True)]
    assert any("Строк" in str(v) or "ЛПУ" in str(v) for v in values if v)


# --- менеджер задач и worker ---


def _wait_terminal(manager: JobManager, job_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    info = None
    while time.time() < deadline:
        info = manager.get(job_id)
        assert info is not None
        if info["status"] in {"done", "error", "stopped", "needs_confirmation"}:
            return info
        time.sleep(0.1)
    raise AssertionError(f"Задача не завершилась вовремя: {info}")


def test_job_manager_runs_uploaded_lpu_in_subprocess_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setenv("DMS_CACHE_ROOT", str(tmp_path / "cache"))
    monkeypatch.setenv("MAX_CONCURRENT_JOBS", "1")
    monkeypatch.setenv("MAX_ACTIVE_JOBS_PER_SESSION", "1")
    monkeypatch.setenv("JOB_MEMORY_LIMIT_MB", "2048")
    monkeypatch.setenv("JOB_TIMEOUT_SEC", "120")

    run_dir = runtime.uploads_dir() / "session_1" / "run_1"
    run_dir.mkdir(parents=True)
    task_path = _write_task(run_dir / "task.xlsx")
    lpu_path = _write_lpu(run_dir / "lpu.xlsx")

    manager = JobManager(auto_start=True)
    try:
        job_id = manager.submit(
            {
                "session_id": "session_1",
                "zadanie_path": str(task_path),
                "zadanie_name": "task.xlsx",
                "lpu_path": str(lpu_path),
                "lpu_name": "lpu.xlsx",
                "lpu_mode": "uploaded",
                "cleanup_dir": str(run_dir),
            }
        )
        info = _wait_terminal(manager, job_id)

        assert info["status"] == "done", (
            f"{info.get('status')}: {info.get('error_type')} {info.get('error')}"
        )
        assert info["result_token"]
        token = info["result_token"]
        result_file = runtime.result_path(token)
        meta_file = runtime.result_meta_path(token)
        assert result_file.exists()
        assert meta_file.exists()
        meta = runtime.read_json(meta_file)
        assert meta is not None
        assert "lpu_source" in meta
        assert "Загруженный файл" in meta["lpu_source"]
        assert meta["stats"]["total"] >= 1
        assert meta["stats"].get("found", 0) >= 1 or meta["stats"].get("found_cnt", 0) >= 1
        assert not run_dir.exists()
        assert not (runtime.jobs_dir() / job_id).exists()
        # пользовательский справочник не должен оставлять дисковый кэш
        assert not (runtime.cache_root() / "lpu_list").exists()
    finally:
        manager.shutdown()


def test_job_manager_confirmation_flow_then_done(tmp_path, monkeypatch):
    monkeypatch.setenv("DMS_CACHE_ROOT", str(tmp_path / "cache"))
    monkeypatch.setenv("MAX_CONCURRENT_JOBS", "1")
    monkeypatch.setenv("JOB_MEMORY_LIMIT_MB", "2048")
    monkeypatch.setenv("JOB_TIMEOUT_SEC", "120")

    run_dir = runtime.uploads_dir() / "session_2" / "run_1"
    run_dir.mkdir(parents=True)
    task_path = tmp_path / "ambiguous.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Задание"
    ws.append(["Колонка 1", "Колонка 2", "Колонка 3"])
    for i in range(20):
        if i % 2 == 0:
            value = (
                f'ООО "Клиника {i}" 690000, Приморский край, г. Владивосток, '
                f"ул. Ленина, д. {i + 1}"
            )
        else:
            value = (
                f"690000, Приморский край, г. Владивосток, ул. Ленина, д. {i + 1}"
            )
        ws.append([value, "Иное", "Да"])
    wb.save(task_path)
    # файл задания лежит в uploads, чтобы проверить его сохранность при подтверждении
    uploaded_task = run_dir / "ambiguous.xlsx"
    task_path.replace(uploaded_task)
    task_path = uploaded_task
    lpu_path = _write_lpu(
        run_dir / "lpu.xlsx",
        name='ООО "Клиника 0"',
        short="Клиника 0",
        address="690000, Приморский край, г. Владивосток, ул. Ленина, д. 1",
    )

    manager = JobManager(auto_start=True)
    try:
        base = {
            "session_id": "session_2",
            "zadanie_path": str(task_path),
            "zadanie_name": "ambiguous.xlsx",
            "lpu_path": str(lpu_path),
            "lpu_name": "lpu.xlsx",
            "lpu_mode": "uploaded",
            "cleanup_dir": str(run_dir),
        }
        job_id = manager.submit(base)
        info = _wait_terminal(manager, job_id)
        assert info["status"] == "needs_confirmation", info
        descriptor = info["confirmation"]
        assert descriptor and descriptor["sheets"]
        sheet_desc = descriptor["sheets"][0]
        assert sheet_desc["needs_confirmation"] is True
        assert sheet_desc["candidates"]
        assert run_dir.exists()  # ждём подтверждения пользователя
        assert not (runtime.jobs_dir() / job_id).exists()

        first_job = info
        manager.remove(job_id)
        overrides = {
            "Задание": {
                "header_row": 0,
                "mapping": {"name": "колонка 1", "address": "колонка 1"},
            }
        }
        job_id2 = manager.submit({**base, "overrides": overrides})
        info2 = _wait_terminal(manager, job_id2)
        assert info2["status"] == "done", info2
        assert info2["result_token"] != first_job["result_token"]
        assert runtime.result_path(info2["result_token"]).exists()
        assert not run_dir.exists()
    finally:
        manager.shutdown()


def test_worker_default_lpu_uses_canonical_cache_and_replaces_old(
    tmp_path, monkeypatch
):
    import src.job_worker as jw
    from src.db_source import DatabaseSourceError

    monkeypatch.setattr(
        "src.lpu_cache.CACHE_DIR", tmp_path / "lpu_cache"
    )
    ref = _write_lpu(tmp_path / "reference" / "lpu_list.xlsx")
    monkeypatch.setenv("LPU_DEFAULT_PATH", str(ref))
    monkeypatch.setattr(
        jw,
        "load_lpu_from_database",
        lambda: (_ for _ in ()).throw(DatabaseSourceError("БД недоступна")),
    )
    request = {
        "zadanie_path": str(tmp_path / "task.xlsx"),
        "zadanie_name": "task.xlsx",
    }
    z_doc = type("Doc", (), {"sheets": [], "contract_sheets": []})()
    settings = runtime.load_settings()

    first = jw._load_lpu_for_run(request, z_doc, None, settings=settings)
    assert first["lpu_prepared"] is not None
    assert first["lpu_df"] is None
    assert first["persist_lpu_cache"] is False
    assert first["lpu_prepared_from_cache"] is False
    assert first["lpu_note"] == "БД недоступна"
    folder = tmp_path / "lpu_cache"
    assert len(list(folder.glob("*.parquet"))) == 1

    second = jw._load_lpu_for_run(request, z_doc, None, settings=settings)
    assert second["lpu_prepared"] is not None
    assert second["lpu_df"] is None
    assert second["persist_lpu_cache"] is False
    assert second["lpu_prepared_from_cache"] is True
    assert second["lpu_cache_key"] == first["lpu_cache_key"]

    # новый справочник в образе — старый канонический кэш удаляется
    _write_lpu(ref, address="г. Москва, ул. Новая, д. 9")
    third = jw._load_lpu_for_run(request, z_doc, None, settings=settings)
    assert third["lpu_prepared_from_cache"] is False
    assert third["lpu_cache_key"] != first["lpu_cache_key"]
    assert len(list(folder.glob("*.parquet"))) == 1
    assert len(list(folder.glob("*.meta.json"))) == 1


def test_worker_default_lpu_missing_reports_db_note(tmp_path, monkeypatch):
    import src.job_worker as jw
    from src.db_source import DatabaseSourceError

    monkeypatch.setenv("LPU_DEFAULT_PATH", str(tmp_path / "absent.xlsx"))
    monkeypatch.setattr(
        jw,
        "load_lpu_from_database",
        lambda: (_ for _ in ()).throw(DatabaseSourceError("БД недоступна")),
    )
    request = {
        "zadanie_path": str(tmp_path / "task.xlsx"),
        "zadanie_name": "task.xlsx",
    }
    z_doc = type("Doc", (), {"sheets": [], "contract_sheets": []})()
    with pytest.raises(DatabaseSourceError) as exc:
        jw._load_lpu_for_run(request, z_doc, None, settings=runtime.load_settings())
    text = str(exc.value)
    assert "БД недоступна" in text
    assert "absent.xlsx" in text
