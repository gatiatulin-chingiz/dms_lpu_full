"""Копия задания с колонками сервиса и флагом совпадения с Mainslab.

  python scripts/export_valid_annotated.py              # valid, 1%
  python scripts/export_valid_annotated.py --ratio 1    # весь valid

Файл пишется рядом с заданием: «<имя>_сверка_1pct.xlsx».
На коротких листах (≤2000 строк) доля как у паритета: не ниже 5%.
Строки вне выборки остаются пустыми в колонках сверки.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd

from src.ahunter_client import StubAddressNormalizer
from src.contract_lpu import (
    ContractCheck,
    build_contract_index,
    check_rows,
    combine_contract_frames,
    contract_column_names,
    materialize_contract_sheet,
)
from src.enrich import enrich_sheet
from src.export import build_column_groups, detect_filled_columns, export_filled_zadanie, export_result_workbook
from src.file_reader import FileReadError
from src.header_detect import apply_header
from src.lpu_cache import get_or_build_lpu_cache
from src.match import MatchResult, match_dataframe
from src.parity import (
    align_gold_codes_by_name_address,
    codes_equal,
    codes_from_mainslab_result_sheets,
    find_mainslab_code_column,
    has_filled_mainslab_gold,
    is_non_code_marker,
    is_tz_sheet,
    norm_code,
    parity_sample_frac_for_rows,
    select_row_indices,
)
from src.parse_lpu_list import load_lpu_list, materialize_lpu_list
from src.parse_zadanie import (
    load_mainslab_gold_sheets,
    load_zadanie,
    materialize_sheet,
    sheet_eligible_for_matching,
)

EXAMPLES = ROOT / "examples"
LPU_PATH = EXAMPLES / "СПИСОК ЛПУ.xls"
FLAG = "Совпадение с Mainslab"


def _dest_name(src: Path, ratio: float) -> Path:
    label = "full" if ratio >= 0.999 else f"{int(round(ratio * 100))}pct"
    return src.with_name(f"{src.stem}_сверка_{label}{'.xlsx' if src.suffix.lower() == '.pdf' else src.suffix}")


def _example_dirs() -> list[Path]:
    root = EXAMPLES / "valid"
    dirs = [p for p in root.iterdir() if p.is_dir() and p.name.lower().startswith("пример")]
    return sorted(dirs, key=lambda p: p.name)


def _pick(ex_dir: Path) -> tuple[Path | None, Path | None, Path | None]:
    xlsx = [
        p
        for p in ex_dir.iterdir()
        if p.suffix.lower() in {".xlsx", ".xlsm"}
        and not p.name.startswith("~$")
        and "_сверка_" not in p.name.lower()
    ]
    pdfs = [p for p in ex_dir.iterdir() if p.suffix.lower() == ".pdf"]
    zad = next(
        (
            p
            for p in xlsx
            if "задани" in p.name.lower() and "результат" not in p.name.lower()
        ),
        None,
    )
    res = next((p for p in xlsx if "результат" in p.name.lower()), None)
    if zad and res:
        return zad, None, res
    if pdfs and xlsx:
        return None, pdfs[0], xlsx[0]
    if xlsx:
        return xlsx[0], None, xlsx[0]
    if pdfs:
        return None, pdfs[0], None
    return None, None, None


def _blank_match() -> MatchResult:
    return MatchResult(status="", confidence=0.0)


def _gold_codes_xlsx(
    assignment: Path,
    gold: Path,
    sheet,
    zad_df: pd.DataFrame,
) -> list[str]:
    header_df = apply_header(
        sheet.raw, sheet.detection.header_row, columns=sheet.detection.columns
    )
    code_col = find_mainslab_code_column(header_df)
    codes: list[str] | None = None
    if code_col:
        same = [norm_code(v) for v in header_df[code_col].tolist()]
        if has_filled_mainslab_gold(same):
            codes = same
    if not codes:
        codes, _col = codes_from_mainslab_result_sheets(gold, sheet.name, zad_df)
    if not codes:
        return [""] * len(zad_df)
    if len(codes) < len(zad_df):
        codes = codes + [""] * (len(zad_df) - len(codes))
    return codes[: len(zad_df)]


def _gold_codes_pdf(pdf_df: pd.DataFrame, gold: Path | None) -> list[str]:
    if gold is None:
        return [""] * len(pdf_df)
    gdoc = load_mainslab_gold_sheets(path=gold)
    if not gdoc.sheets:
        return [""] * len(pdf_df)
    gs = max(gdoc.sheets, key=lambda s: len(s.raw))
    gdf = materialize_sheet(gs)
    hdr = apply_header(gs.raw, gs.detection.header_row, columns=gs.detection.columns)
    code_col = find_mainslab_code_column(hdr)
    if not code_col:
        return [""] * len(pdf_df)
    raw_codes = [norm_code(v) for v in hdr[code_col].tolist()]
    n = min(len(gdf), len(raw_codes))
    return align_gold_codes_by_name_address(pdf_df, gdf.iloc[:n], raw_codes[:n])


def _flag(expected: str, got: str) -> str:
    expected = "" if is_non_code_marker(expected) else norm_code(expected)
    got = norm_code(got)
    if not expected:
        return ""
    if codes_equal(expected, got):
        return "да"
    return "нет"


def _clear_unsampled(df: pd.DataFrame, sample: set[int], cols: list[str]) -> None:
    for col in cols:
        if col not in df.columns:
            continue
        for i in range(len(df)):
            if i not in sample:
                df.at[i, col] = None


def _contract_df(doc):
    frames = [
        materialize_contract_sheet(t.raw, sheet_name=str(t.name))
        for t in (doc.contract_sheets or [])
    ]
    combined = combine_contract_frames(frames)
    return None if combined is None else combined.df


def _one_sheet(sheet, zad_df, prepared, normalizer, contract_index, codes, ratio):
    n = len(zad_df)
    frac = parity_sample_frac_for_rows(n, ratio)
    indices = select_row_indices(n, sample_frac=frac, sample_seed=42)
    sample = set(indices)
    subset = zad_df.iloc[indices].reset_index(drop=True)
    print(f"  {sheet.name}: {len(indices)}/{n} ({frac:.0%})", flush=True)
    matched = match_dataframe(
        subset,
        prepared,
        normalizer=normalizer,
        sheet_name=sheet.name,
    )
    assert isinstance(matched, list)
    matches: list[MatchResult] = [_blank_match() for _ in range(n)]
    for pos, i in enumerate(indices):
        matches[i] = matched[pos]

    enriched = enrich_sheet(zad_df, matches)
    payloads = []
    for i in indices:
        m = matches[i]
        payloads.append(
            {
                "code": str(m.enrich.get("code") or ""),
                "name": str(m.matched_name or ""),
                "address": str(m.matched_address or ""),
                "task_name": str(zad_df.iloc[i].get("_lpu_name") or ""),
                "task_address": str(zad_df.iloc[i].get("_lpu_address") or ""),
            }
        )
    checks_sample, _stats = check_rows(contract_index, payloads)
    checks = [ContractCheck(status="") for _ in range(n)]
    for pos, i in enumerate(indices):
        checks[i] = checks_sample[pos]

    from src.pipeline import _attach_contract_columns

    carry = list(contract_index.carried) if contract_index is not None else []
    enriched = _attach_contract_columns(enriched, checks, carry)
    flags = [""] * n
    for i in indices:
        flags[i] = _flag(
            codes[i] if i < len(codes) else "",
            str(matches[i].enrich.get("code") or ""),
        )
    enriched[FLAG] = flags

    enrich_titles, tech_titles, _ = build_column_groups()
    contract_cols = contract_column_names(carry)
    tech_titles = [*tech_titles, FLAG]
    _clear_unsampled(
        enriched,
        sample,
        [*enrich_titles, *tech_titles, *contract_cols],
    )
    compared = [flags[i] for i in indices if flags[i]]
    yes = sum(1 for f in compared if f == "да")
    print(f"    Mainslab: {yes}/{len(compared)} да" if compared else "    Mainslab: нет эталона", flush=True)
    return {
        "header_row": sheet.detection.header_row,
        "enriched": enriched,
        "enrich_columns": enrich_titles,
        "technical_columns": tech_titles,
        "contract_columns": contract_cols,
        "fill_columns": detect_filled_columns(enriched),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ratio", type=float, default=0.01)
    args = parser.parse_args()
    ratio = args.ratio if args.ratio > 0 else 0.01

    normalizer = StubAddressNormalizer()
    lpu_raw = materialize_lpu_list(load_lpu_list(path=LPU_PATH))
    prepared, _, _ = get_or_build_lpu_cache(lpu_raw, normalizer=normalizer)

    for ex_dir in _example_dirs():
        assign_x, assign_pdf, gold = _pick(ex_dir)
        src = assign_pdf or assign_x
        if src is None:
            print(f"{ex_dir.name}: нет файла", flush=True)
            continue
        print(f"=== {ex_dir.name} {src.name}", flush=True)
        try:
            doc = load_zadanie(path=src, filename=src.name)
        except FileReadError as exc:
            print(f"  пропуск: {exc}", flush=True)
            continue
        contract_index = build_contract_index(
            _contract_df(doc),
            normalizer=normalizer,
        )
        payloads: dict[str, dict] = {}
        for sheet in doc.sheets:
            if not is_tz_sheet(sheet.name):
                continue
            zad_df = materialize_sheet(sheet)
            if not sheet_eligible_for_matching(zad_df, sheet.mapping):
                print(f"  пропуск листа {sheet.name}: нет name+address", flush=True)
                continue
            if assign_pdf is not None:
                codes = _gold_codes_pdf(zad_df, gold)
            else:
                codes = _gold_codes_xlsx(assign_x or src, gold or assign_x or src, sheet, zad_df)
            payloads[sheet.name] = _one_sheet(
                sheet, zad_df, prepared, normalizer, contract_index, codes, ratio
            )
        if not payloads:
            print("  нечего писать", flush=True)
            continue
        dest = _dest_name(src, ratio)
        if assign_x is not None and assign_x.suffix.lower() in {".xlsx", ".xlsm"}:
            export_filled_zadanie(assign_x.read_bytes(), payloads, path=dest)
        else:
            sheets = {name: p["enriched"] for name, p in payloads.items()}
            export_result_workbook(sheets, path=dest, result_sheet_name=src.stem[:31])
        print(f"  -> {dest}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
