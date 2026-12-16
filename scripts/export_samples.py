"""Выгрузка CSV-примеров из Excel-файлов проекта."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
SAMPLES.mkdir(exist_ok=True)

ZADANIE = ROOT / "ЗАДАНИЕ НА СВЕРКУ.xlsx"
LPU_LIST = ROOT / "examples" / "СПИСОК ЛПУ.xls"
RESULT = ROOT / "РЕЗУЛЬТАТ.xlsx"


def _safe_sheet_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "._- " else "_" for c in name).strip()[:60]


def export_zadanie(nrows: int = 30) -> None:
    if not ZADANIE.exists():
        print(f"Пропуск: нет файла {ZADANIE.name}")
        return
    xl = pd.ExcelFile(ZADANIE, engine="openpyxl")
    for sheet in xl.sheet_names:
        df = pd.read_excel(xl, sheet_name=sheet, header=None, nrows=nrows)
        out = SAMPLES / f"zadanie_{_safe_sheet_name(sheet)}.csv"
        df.to_csv(out, index=False, header=False, encoding="utf-8-sig")
        print(f"  {out.name}: {len(df)} строк")


def export_lpu_list(nrows: int = 50) -> None:
    if not LPU_LIST.exists():
        print(f"Пропуск: нет файла {LPU_LIST.name}")
        return
    df = pd.read_excel(LPU_LIST, engine="xlrd", nrows=nrows)
    out = SAMPLES / "lpu_list_sample.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"  {out.name}: {len(df)} строк, колонки={list(df.columns)}")


def export_result(nrows: int = 40) -> None:
    if not RESULT.exists():
        print(f"Пропуск: нет файла {RESULT.name}")
        return
    xl = pd.ExcelFile(RESULT, engine="openpyxl")
    # первый лист + Result_Mains_Lab при наличии
    sheets = [xl.sheet_names[0]]
    for name in xl.sheet_names:
        if "Result" in name or "result" in name:
            sheets.append(name)
            break
    for sheet in sheets:
        df = pd.read_excel(xl, sheet_name=sheet, header=None, nrows=nrows)
        out = SAMPLES / f"result_{_safe_sheet_name(sheet)}.csv"
        df.to_csv(out, index=False, header=False, encoding="utf-8-sig")
        print(f"  {out.name}: {len(df)} строк")


def main() -> int:
    print("Выгрузка samples...")
    export_zadanie()
    export_lpu_list()
    export_result()
    print("Готово:", SAMPLES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
