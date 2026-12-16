"""Автотесты паритета с Mainslab по листам РЕЗУЛЬТАТ.xlsx (train Пример 1).

Запуск вручную:
  pytest -m parity -s
  set PARITY_FULL=1&& pytest -m parity -s
  set PARITY_MAX_ROWS=200&& pytest -m parity -s

Offline CLI:
  python scripts/parity_examples.py --split train
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.parity import (
    build_lpu_index,
    compare_sheet_rows,
    default_max_rows_for_tests,
    find_mainslab_code_column,
    has_filled_mainslab_gold,
    iter_result_sheets,
    load_result_sheet_frames,
    norm_code,
)

RESULT = ROOT / "examples" / "train" / "Пример 1" / "РЕЗУЛЬТАТ.xlsx"
LPU = ROOT / "examples" / "СПИСОК ЛПУ.xls"

# Минимальная доля совпадения кода среди сравнимых строк.
# Станд/Оптима мягче: в эталоне много «чужих» кодов/доп.базы.
_MIN_RATE = {
    # Честный fuzzy без Mainslab prior; порог — регрессионный пол, не цель 90%
    "default": 0.25,
    "vip": 0.50,
    "standard": 0.25,
    "kids": 0.30,
}


def _rate_key(sheet_name: str) -> str:
    u = sheet_name.upper()
    if "ВИП" in u or "2.5" in sheet_name:
        return "vip"
    if "СТАНД" in u or "2.6" in sheet_name:
        return "standard"
    if "ДЕТ" in u or "2.11" in sheet_name:
        return "kids"
    return "default"


def _sheet_ids() -> list[str]:
    if not RESULT.exists():
        return []
    return iter_result_sheets(RESULT)


@pytest.fixture(scope="module")
def lpu_index():
    if not LPU.exists():
        pytest.skip("Нет СПИСОК ЛПУ.xls")
    return build_lpu_index(LPU, normalizer=StubAddressNormalizer())


@pytest.mark.parity
@pytest.mark.skipif(not RESULT.exists() or not LPU.exists(), reason="Нет входных xlsx/xls")
@pytest.mark.parametrize("sheet_name", _sheet_ids() or ["__no_sheets__"])
def test_parity_sheet_vs_mainslab(sheet_name: str, lpu_index):
    if sheet_name == "__no_sheets__":
        pytest.skip("Нет листов ТЗ в РЕЗУЛЬТАТ")

    zad_df, header_df, _hr, code_col = load_result_sheet_frames(RESULT, sheet_name)
    if not code_col:
        pytest.skip(f"Лист {sheet_name}: нет колонки кода Mainslab — не сравниваем")

    codes = [norm_code(v) for v in header_df[code_col].tolist()]
    if not has_filled_mainslab_gold(codes):
        pytest.skip(
            f"Лист {sheet_name}: нет заполненных буквенных кодов Mainslab — не сравниваем"
        )
    max_rows = default_max_rows_for_tests()
    stats, _ = compare_sheet_rows(
        sheet_name,
        zad_df,
        codes,
        lpu_index,
        StubAddressNormalizer(),
        max_rows=max_rows,
        mainslab_code_col=code_col,
    )
    print(stats.summary())

    assert stats.rows_compared_ex_multi >= 10, stats.summary()
    min_rate = _MIN_RATE[_rate_key(sheet_name)]
    assert stats.rate >= min_rate, stats.summary()


@pytest.mark.parity
def test_find_mainslab_code_prefers_filled_column():
    import pandas as pd

    df = pd.DataFrame(
        {
            "код лпу": [None, None, None],
            "id исх": [1, 2, 3],
            "код лпу_2": ["77БК00074-КДЦГ", "19ПК00050", "1474"],
            "статус": ["АКТИВ", "АКТИВ", "АКТИВ"],
        }
    )
    assert find_mainslab_code_column(df) == "код лпу_2"


def test_has_filled_mainslab_gold_requires_letter_codes():
    assert not has_filled_mainslab_gold(None)
    assert not has_filled_mainslab_gold([])
    assert not has_filled_mainslab_gold(["", "НЕТ ДОГОВОРА", "1", "2", "104"])
    assert has_filled_mainslab_gold(["", "77БГ00305", "3"])
    assert has_filled_mainslab_gold(["77ПК00001\n77ПК00001-2"])


def _tz_frame(names, addrs):
    import pandas as pd

    return pd.DataFrame(
        {
            "_source_row": list(range(2, 2 + len(names))),
            "_lpu_name": names,
            "_lpu_address": addrs,
        }
    )


def _gold_frame(n=30):
    import pandas as pd

    return pd.DataFrame(
        {
            "id исх": list(range(1, n + 1)),
            "наименование лпу": [f"Клиника {i}" for i in range(1, n + 1)],
            "адрес лпу": [f"ул Тестовая {i}" for i in range(1, n + 1)],
            "predicted_code": [f"77ПК{i:05d}" for i in range(1, n + 1)],
        }
    )


def test_align_by_id_detects_global_offset():
    from src.parity import align_codes_by_id_ish

    tz = _tz_frame(
        [f"Клиника {i}" for i in range(11, 21)],
        [f"ул Тестовая {i}" for i in range(11, 21)],
    )
    codes = align_codes_by_id_ish(tz, _gold_frame(), "predicted_code", "id исх")
    assert codes == [f"77ПК{i:05d}" for i in range(11, 21)]


def test_align_by_id_rejects_foreign_rows():
    from src.parity import align_codes_by_id_ish

    tz = _tz_frame(
        [f"Другая {i}" for i in range(10)],
        [f"ул Иная {i}" for i in range(10)],
    )
    assert align_codes_by_id_ish(tz, _gold_frame(), "predicted_code", "id исх") is None


def _gold_frame_concat(n=30):
    import pandas as pd

    return pd.DataFrame(
        {
            "id исх": list(range(1, n + 1)),
            "наименование лпу": [
                f"Клиника {i} ул Тестовая {i}" for i in range(1, n + 1)
            ],
            "адрес лпу": ["-"] * n,
            "predicted_code": [f"77ПК{i:05d}" for i in range(1, n + 1)],
        }
    )


def test_align_by_id_matches_name_prefix_when_gold_concatenates_address():
    from src.parity import align_codes_by_id_ish

    tz = _tz_frame(
        [f"Клиника {i}" for i in range(11, 21)],
        [f"ул Тестовая {i}" for i in range(11, 21)],
    )
    codes = align_codes_by_id_ish(
        tz, _gold_frame_concat(), "predicted_code", "id исх"
    )
    assert codes == [f"77ПК{i:05d}" for i in range(11, 21)]


def test_align_by_id_prefix_does_not_merge_distinct_numbers():
    from src.parity import align_codes_by_id_ish

    tz = _tz_frame(["Клиника 1"] * 10, [f"ул Иная {i}" for i in range(10)])
    assert (
        align_codes_by_id_ish(
            tz, _gold_frame_concat(), "predicted_code", "id исх"
        )
        is None
    )


def test_gold_code_reachable_normalizes_suffix_space():
    import pandas as pd

    from src.match import LpuIndex
    from src.parity import gold_code_reachable

    idx = LpuIndex(pd.DataFrame({"_lpu_code": ["77БК00074-КПП 2", "66МЧ00298"]}))
    assert gold_code_reachable("77БК00074-КПП2", idx)
    assert gold_code_reachable("66МЧ00298", idx)
    assert not gold_code_reachable("77ПК00559-3", idx)
