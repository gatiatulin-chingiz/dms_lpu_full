"""Parity on examples/{train,valid,test}/Пример N.

Usage:
  python scripts/parity_examples.py                  # default: --split train
  python scripts/parity_examples.py --split valid
  python scripts/parity_examples.py --split all
  python scripts/parity_examples.py --example 1,2
  python scripts/parity_examples.py --example 1,2 --ratio 0.01

Rule: Mainslab is gold for metrics only, never match input.
Code/YAML fixes: only from train signals (not valid/test).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ahunter_client import StubAddressNormalizer
from src.file_reader import FileReadError
from src.header_detect import apply_header
from src.parity import (
    SheetParityStats,
    align_gold_codes_by_name_address,
    build_lpu_index,
    codes_from_mainslab_result_sheets,
    compare_sheet_rows,
    find_mainslab_code_column,
    has_filled_mainslab_gold,
    is_tz_sheet,
    norm_code,
    nonempty_row_positions,
    parity_sample_defaults,
    parity_sample_frac_for_rows,
    sampling_row_count,
    select_row_indices,
)
from src.parse_zadanie import (
    load_mainslab_gold_sheets,
    load_zadanie,
    materialize_sheet,
    sheet_eligible_for_matching,
)
from src.progress_bar import ProgressBar, _ascii

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logger = logging.getLogger("parity_examples")

EXAMPLES = ROOT / "examples"
LPU_DEFAULT = EXAMPLES / "СПИСОК ЛПУ.xls"
OUT_DIR = ROOT / "out"

# train = 1..5, valid = 6..8 (быстрый цикл), test = 9..11 (прогон один раз)
# train_valid = оба сплита для метрик (правки кода — только по train)
_SPLIT_DIRS = {
    "train": ("train",),
    "valid": ("valid",),
    "test": ("test",),
    "train_valid": ("train", "valid"),
    "all": ("train", "valid", "test"),
}


def _example_dirs(nums: list[int] | None, split: str = "train") -> list[Path]:
    roots = [EXAMPLES / name for name in _SPLIT_DIRS.get(split, ("train",))]
    dirs: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        dirs.extend(
            p for p in root.iterdir() if p.is_dir() and p.name.startswith("Пример")
        )
    dirs = sorted(dirs, key=lambda p: _ex_num(p.name))
    if nums:
        want = set(nums)
        dirs = [p for p in dirs if _ex_num(p.name) in want]
    return dirs


def _ex_num(name: str) -> int:
    parts = name.replace("Пример", "").strip().split()
    try:
        return int(parts[0])
    except (ValueError, IndexError):
        return 999


def _pick_files(ex_dir: Path) -> tuple[Path | None, Path | None, Path | None]:
    """(assignment_xlsx, assignment_pdf, gold_xlsx)."""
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
    if len(xlsx) == 1:
        return xlsx[0], None, xlsx[0]
    if xlsx:
        return xlsx[0], None, xlsx[0]
    if pdfs:
        return None, pdfs[0], None
    return None, None, None


def _estimate_sample_rows(
    path: Path,
    sample_frac: float,
    sample_seed: int,
) -> int:
    """Сколько строк сэмпла даст workbook (без матчинга) — для общего прогрессбара."""
    try:
        doc = load_zadanie(path=path, filename=path.name)
    except Exception:  # noqa: BLE001
        return 0
    total = 0
    for sheet in doc.sheets:
        if not is_tz_sheet(sheet.name):
            continue
        try:
            zad_df = materialize_sheet(sheet)
        except Exception:  # noqa: BLE001
            continue
        if not sheet_eligible_for_matching(zad_df, sheet.mapping):
            continue
        n_rows = sampling_row_count(zad_df)
        if n_rows <= 0:
            continue
        frac = parity_sample_frac_for_rows(n_rows, sample_frac)
        total += len(
            select_row_indices(
                n_rows,
                sample_frac=frac,
                sample_seed=sample_seed,
                eligible_indices=nonempty_row_positions(zad_df),
            )
        )
    return total


def _estimate_workload(
    ex_dirs: list[Path],
    sample_frac: float,
    sample_seed: int,
) -> dict[int, int]:
    """ex_num -> ожидаемое число строк сэмпла."""
    out: dict[int, int] = {}
    for ex_dir in ex_dirs:
        ex_n = _ex_num(ex_dir.name)
        assign_x, assign_pdf, _gold = _pick_files(ex_dir)
        path = assign_pdf or assign_x
        if not path:
            out[ex_n] = 0
            continue
        out[ex_n] = _estimate_sample_rows(path, sample_frac, sample_seed)
    return out


def _codes_from_gold_sheet(gold_path: Path, n_rows: int) -> list[str] | None:
    """Codes from result_* sheet when lengths are compatible."""
    gold_doc = load_mainslab_gold_sheets(path=gold_path)
    if not gold_doc.sheets:
        return None
    sheet = max(gold_doc.sheets, key=lambda s: len(s.raw))
    header_df = apply_header(
        sheet.raw, sheet.detection.header_row, columns=sheet.detection.columns
    )
    code_col = find_mainslab_code_column(header_df)
    if not code_col:
        return None
    codes = [norm_code(v) for v in header_df[code_col].tolist()]
    if abs(len(codes) - n_rows) > max(3, n_rows // 20):
        # PDF extract often shorter than Mainslab result — take aligned prefix
        n = min(len(codes), n_rows)
        if n < max(10, int(0.5 * min(len(codes), n_rows))):
            logger.warning(
                "Gold length %s (%s) != TZ rows (%s) — skip align",
                _ascii(sheet.name, 40),
                len(codes),
                n_rows,
            )
            return None
        logger.warning(
            "Gold length %s (%s) != TZ rows (%s) — using first %s rows",
            _ascii(sheet.name, 40),
            len(codes),
            n_rows,
            n,
        )
        return codes[:n]
    if len(codes) < n_rows:
        codes = codes + [""] * (n_rows - len(codes))
    return codes[:n_rows]


def _sheet_name_key(name: str) -> str:
    return " ".join((name or "").lower().replace("ё", "е").split())


def _find_sheet_fuzzy(sheets: list, name: str):
    """Точное имя или мягкое (обрезка Excel 31 символ / 2.11 в названии)."""
    import re

    exact = next((s for s in sheets if s.name == name), None)
    if exact is not None:
        return exact
    kn = _sheet_name_key(name)
    if not kn:
        return None
    for s in sheets:
        sk = _sheet_name_key(s.name)
        if sk == kn or sk.startswith(kn[:24]) or kn.startswith(sk[:24]):
            return s
    m = re.search(r"(\d+\.\d+)", name)
    if m:
        mark = m.group(1)
        cands = [s for s in sheets if mark in (s.name or "")]
        if len(cands) == 1:
            return cands[0]
    return None


def _codes_from_gold_named_sheet(
    gold_path: Path, sheet_name: str, n_rows: int
) -> list[str] | None:
    """Коды Mainslab с листа того же имени в gold-файле."""
    try:
        doc = load_zadanie(path=gold_path)
    except Exception:  # noqa: BLE001
        return _codes_from_gold_sheet(gold_path, n_rows)
    sheet = _find_sheet_fuzzy(doc.sheets, sheet_name)
    if sheet is None:
        # fallback: result_* лист
        return _codes_from_gold_sheet(gold_path, n_rows)
    header_df = apply_header(
        sheet.raw, sheet.detection.header_row, columns=sheet.detection.columns
    )
    code_col = find_mainslab_code_column(header_df)
    if not code_col:
        return _codes_from_gold_sheet(gold_path, n_rows)
    codes = [norm_code(v) for v in header_df[code_col].tolist()]
    if abs(len(codes) - n_rows) > max(3, n_rows // 20):
        logger.warning(
            "Gold sheet %r length %s != TZ rows %s",
            _ascii(sheet_name, 40),
            len(codes),
            n_rows,
        )
        return None
    if len(codes) < n_rows:
        codes = codes + [""] * (n_rows - len(codes))
    return codes[:n_rows]


def _run_workbook(
    assignment: Path,
    gold: Path,
    index,
    normalizer,
    sample_frac: float,
    sample_seed: int,
    progress: ProgressBar | None = None,
    ex_num: int = 0,
) -> list[SheetParityStats]:
    doc = load_zadanie(path=assignment)
    stats_all: list[SheetParityStats] = []
    for sheet in doc.sheets:
        if not is_tz_sheet(sheet.name):
            continue
        zad_df = materialize_sheet(sheet)
        # как в pipeline: без name+address лист не сверяем
        if not sheet_eligible_for_matching(zad_df, sheet.mapping):
            logger.warning(
                "Sheet %r: no name+address — skip (same as prod)",
                _ascii(sheet.name, 60),
            )
            continue
        header_df = apply_header(
            sheet.raw, sheet.detection.header_row, columns=sheet.detection.columns
        )
        code_col = find_mainslab_code_column(header_df)
        codes: list[str] | None = None
        gold_col = ""
        # 1) коды Mainslab на том же листе ТЗ
        if code_col:
            same = [norm_code(v) for v in header_df[code_col].tolist()]
            if has_filled_mainslab_gold(same):
                codes = same
                gold_col = code_col
        # 2) лист Result_* / Result_Mains_Lab_* (+ колонка «Вкладка»)
        if not codes:
            codes, gold_col = codes_from_mainslab_result_sheets(
                gold, sheet.name, zad_df
            )
        # 3) отдельный gold-файл: лист с тем же именем (классический РЕЗУЛЬТАТ)
        if not codes and assignment.resolve() != gold.resolve():
            codes = _codes_from_gold_named_sheet(gold, sheet.name, len(zad_df))
            if codes:
                gold_col = f"(gold:{sheet.name})"
        # тесты/паритет: без заполненных буквенных кодов Mainslab лист не сравниваем
        if not has_filled_mainslab_gold(codes):
            logger.warning(
                "No filled Mainslab LPU codes for sheet %r — skip",
                _ascii(sheet.name, 60),
            )
            continue
        sheet_frac = parity_sample_frac_for_rows(sampling_row_count(zad_df), sample_frac)
        if progress is not None:
            progress.set_sheet(_ascii(sheet.name, 28) or f"ex{ex_num}")
        stats, _ = compare_sheet_rows(
            sheet.name,
            zad_df,
            codes,
            index,
            normalizer,
            sample_frac=sheet_frac,
            sample_seed=sample_seed,
            mainslab_code_col=gold_col,
            progress=progress,
            show_progress=False,
        )
        stats_all.append(stats)
        if progress is None:
            print(stats.summary(), flush=True)
    return stats_all


def _run_pdf(
    pdf_path: Path,
    gold: Path | None,
    index,
    normalizer,
    sample_frac: float,
    sample_seed: int,
    progress: ProgressBar | None = None,
    ex_num: int = 0,
) -> list[SheetParityStats]:
    try:
        doc = load_zadanie(path=pdf_path, filename=pdf_path.name)
    except FileReadError as exc:
        logger.error("PDF %s: %s", _ascii(pdf_path.name, 80), exc)
        return []
    if not gold:
        logger.warning("No Excel gold next to PDF %s", _ascii(pdf_path.name, 80))
        return []
    gold_doc = load_mainslab_gold_sheets(path=gold)
    if not gold_doc.sheets:
        logger.warning("No Mainslab gold sheets in %s", _ascii(gold.name, 80))
        return []
    gold_sheet = max(gold_doc.sheets, key=lambda s: len(s.raw))
    gold_df = materialize_sheet(gold_sheet)
    gold_hdr = apply_header(
        gold_sheet.raw,
        gold_sheet.detection.header_row,
        columns=gold_sheet.detection.columns,
    )
    code_col = find_mainslab_code_column(gold_hdr)
    if not code_col:
        logger.warning("No code column in gold %s", _ascii(gold.name, 80))
        return []
    gold_codes = [norm_code(v) for v in gold_hdr[code_col].tolist()]
    n_g = min(len(gold_df), len(gold_codes))
    gold_df = gold_df.iloc[:n_g].reset_index(drop=True)
    gold_codes = gold_codes[:n_g]

    stats_all: list[SheetParityStats] = []
    for sheet in doc.sheets:
        zad_df = materialize_sheet(sheet)
        if not sheet_eligible_for_matching(zad_df, sheet.mapping):
            logger.warning(
                "PDF sheet %r: no name+address — skip (same as prod)",
                _ascii(sheet.name, 40),
            )
            continue
        codes = align_gold_codes_by_name_address(zad_df, gold_df, gold_codes)
        if not has_filled_mainslab_gold(codes):
            logger.warning(
                "PDF gold align empty for %r — skip",
                _ascii(sheet.name, 40),
            )
            continue
        nonempty = sum(1 for c in codes if c)
        if nonempty < max(5, len(zad_df) // 20):
            logger.warning(
                "PDF gold align too weak for %r (%s/%s) — skip",
                _ascii(sheet.name, 40),
                nonempty,
                len(zad_df),
            )
            continue
        sheet_frac = parity_sample_frac_for_rows(sampling_row_count(zad_df), sample_frac)
        if progress is not None:
            progress.set_sheet(_ascii(sheet.name, 28) or "PDF")
        stats, _ = compare_sheet_rows(
            sheet.name,
            zad_df,
            codes,
            index,
            normalizer,
            sample_frac=sheet_frac,
            sample_seed=sample_seed,
            mainslab_code_col=f"(pdf align:{code_col})",
            progress=progress,
            show_progress=False,
        )
        stats_all.append(stats)
        if progress is None:
            print(stats.summary(), flush=True)
    return stats_all


def main() -> int:
    import time as _time

    parser = argparse.ArgumentParser(description="Parity on examples at sample_ratio")
    parser.add_argument(
        "--example",
        default="",
        help="Comma-separated numbers (e.g. 1,2,8). Default: all in split.",
    )
    parser.add_argument(
        "--ratio",
        type=float,
        default=None,
        help="Row fraction (else parity_sample_ratio from matching.yaml)",
    )
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--lpu",
        type=Path,
        default=LPU_DEFAULT,
        help="LPU list workbook",
    )
    parser.add_argument(
        "--mapping-only",
        action="store_true",
        help="Only check column mapping (no matching)",
    )
    parser.add_argument(
        "--split",
        choices=("train", "valid", "test", "train_valid", "all"),
        default="train_valid",
        help="Default train_valid (metrics on both). Code/YAML only from train signals.",
    )
    args = parser.parse_args()

    t0 = _time.perf_counter()
    started_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    nums = None
    if args.example.strip():
        nums = [int(x.strip()) for x in args.example.split(",") if x.strip()]

    cfg_ratio, cfg_seed = parity_sample_defaults()
    sample_frac = args.ratio if args.ratio is not None else cfg_ratio
    sample_seed = args.seed if args.seed is not None else cfg_seed

    print(
        f"split={args.split} parity_sample_ratio={sample_frac} "
        f"small={parity_sample_frac_for_rows(1, sample_frac)} "
        f"(<=2000 rows) seed={sample_seed} lpu={_ascii(args.lpu.name, 60)}",
        flush=True,
    )

    if not args.lpu.exists():
        logger.error("LPU list not found: %s", args.lpu)
        return 1

    # Quiet INFO from index / header / cache (Russian messages break Windows console)
    root = logging.getLogger()
    prev_root = root.level
    root.setLevel(logging.WARNING)

    normalizer = StubAddressNormalizer()
    print("Building LPU index...", flush=True)
    index = None if args.mapping_only else build_lpu_index(args.lpu, normalizer=normalizer)
    print("Index ready.", flush=True)

    report: list[dict] = []
    ex_dirs = _example_dirs(nums, split=args.split)
    if not ex_dirs:
        print(f"No examples for split={args.split}", flush=True)
        return 1

    progress: ProgressBar | None = None
    ex_workload: dict[int, int] = {}
    if not args.mapping_only:
        print("Estimating workload for progress bar...", flush=True)
        ex_workload = _estimate_workload(ex_dirs, sample_frac, sample_seed)
        total_rows = sum(ex_workload.values())
        print(
            f"Sample rows (est.): {total_rows} across {len(ex_dirs)} examples",
            flush=True,
        )
        # non-TTY (Cursor): default interval in ProgressBar; don't force 1.2s spam
        progress = ProgressBar(total_rows, desc="Parity")

    for ex_dir in ex_dirs:
        ex_n = _ex_num(ex_dir.name)
        if progress is not None:
            progress.set_example(f"ex{ex_n}", total=ex_workload.get(ex_n, 0))
        else:
            print(f"\n######## ex{ex_n} ########", flush=True)
        assign_x, assign_pdf, gold = _pick_files(ex_dir)
        if args.mapping_only:
            path = assign_pdf or assign_x
            if not path:
                print("  no files", flush=True)
                continue
            try:
                doc = load_zadanie(path=path, filename=path.name)
            except FileReadError as exc:
                print(f"  READ ERROR: {exc}", flush=True)
                report.append({"example": ex_dir.name, "error": str(exc)})
                continue
            for sh in doc.sheets:
                m = sh.mapping
                print(
                    f"  [{_ascii(sh.name, 40)}] header={sh.detection.header_row} "
                    f"conf={sh.detection.confidence:.2f} "
                    f"name={m.get('name')!r} addr={m.get('address')!r} "
                    f"combo={m.get('name_and_address')!r} "
                    f"needs={sh.detection.needs_confirmation}",
                    flush=True,
                )
                report.append(
                    {
                        "example": ex_dir.name,
                        "sheet": sh.name,
                        "header_row": sh.detection.header_row,
                        "confidence": sh.detection.confidence,
                        "name": m.get("name"),
                        "address": m.get("address"),
                        "name_and_address": m.get("name_and_address"),
                        "needs_confirmation": sh.detection.needs_confirmation,
                    }
                )
            continue

        assert index is not None
        stats_list: list[SheetParityStats] = []
        try:
            if assign_pdf:
                stats_list = _run_pdf(
                    assign_pdf,
                    gold,
                    index,
                    normalizer,
                    sample_frac,
                    sample_seed,
                    progress=progress,
                    ex_num=ex_n,
                )
            elif assign_x and gold:
                # Пример 1: матчинг с ЗАДАНИЯ, эталон кодов из РЕЗУЛЬТАТ
                stats_list = _run_workbook(
                    assign_x,
                    gold,
                    index,
                    normalizer,
                    sample_frac,
                    sample_seed,
                    progress=progress,
                    ex_num=ex_n,
                )
            else:
                print("  nothing to run", flush=True)
                report.append({"example": ex_dir.name, "error": "no files"})
        except FileReadError as exc:
            print(f"  READ ERROR: {exc}", flush=True)
            report.append({"example": ex_dir.name, "error": str(exc)})
            continue
        except Exception as exc:  # noqa: BLE001
            logger.exception("Error on ex%s", ex_n)
            print(f"  ERROR: {exc}", flush=True)
            report.append({"example": ex_dir.name, "error": str(exc)})
            continue

        for s in stats_list:
            split_name = (
                "train"
                if "train" in str(ex_dir.parent).replace("\\", "/").lower()
                else "valid"
                if "valid" in str(ex_dir.parent).replace("\\", "/").lower()
                else "test"
                if "test" in str(ex_dir.parent).replace("\\", "/").lower()
                else args.split
            )
            report.append(
                {
                    "split": split_name,
                    "example": ex_dir.name,
                    "sheet": s.sheet,
                    "rate_ex_multi": round(s.rate_ex_multi, 4),
                    "match": s.code_match_ex_multi,
                    "compared": s.rows_compared_ex_multi,
                    "multi_excluded": s.multi_compared,
                    "member_rate_all": round(s.member_rate_all, 4),
                    "member_match": s.member_match,
                    "member_compared": s.member_compared,
                    "member_rate_ex_multi": round(s.member_rate_ex_multi, 4),
                    "member_match_ex_multi": s.member_match_ex_multi,
                    "member_compared_ex_multi": s.member_compared_ex_multi,
                    "sample_frac": sample_frac,
                }
            )

    if progress is not None:
        progress.close()
    root.setLevel(prev_root)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d_%H%M%S")
    out_path = OUT_DIR / f"parity_examples_{stamp}.json"

    # overall: median of per-sheet rates; sheets kept in items for analytics
    by_ex: dict[str, list[dict]] = {}
    for item in report:
        if "rate_ex_multi" not in item:
            continue
        by_ex.setdefault(item["example"], []).append(item)

    summary: list[dict] = []
    by_split: dict[str, list[float]] = {}
    by_split_member_all: dict[str, list[float]] = {}
    by_split_member_ex: dict[str, list[float]] = {}

    def _median(values: list[float]) -> float:
        if not values:
            return 0.0
        vals = sorted(values)
        mid = len(vals) // 2
        if len(vals) % 2:
            return vals[mid]
        return 0.5 * (vals[mid - 1] + vals[mid])

    if by_ex:
        print("\n=== Summary (median of sheets; код = эталон есть в нашем списке) ===", flush=True)
        for ex_name, items in by_ex.items():
            usable = [i for i in items if int(i.get("compared") or 0) > 0]
            rates = [float(i["rate_ex_multi"]) for i in usable]
            median = _median(rates)
            m = sum(i["match"] for i in items)
            c = sum(i["compared"] for i in items)
            pooled = (m / c) if c else 0.0

            mm = sum(i["member_match"] for i in items)
            mc = sum(i["member_compared"] for i in items)
            pooled_member = (mm / mc) if mc else 0.0
            mmx = sum(i["member_match_ex_multi"] for i in items)
            mcx = sum(i["member_compared_ex_multi"] for i in items)
            pooled_member_ex = (mmx / mcx) if mcx else 0.0
            median_member = _median([float(i["member_rate_all"]) for i in usable])
            usable_member_ex = [
                i for i in items if int(i.get("member_compared_ex_multi") or 0) > 0
            ]
            median_member_ex = _median(
                [float(i["member_rate_ex_multi"]) for i in usable_member_ex]
            )

            split_name = str(items[0].get("split") or args.split)
            by_split.setdefault(split_name, []).append(median)
            by_split_member_all.setdefault(split_name, []).append(median_member)
            by_split_member_ex.setdefault(split_name, []).append(median_member_ex)
            summary.append(
                {
                    "split": split_name,
                    "example": ex_name,
                    "median_member_rate_all": round(median_member, 4),
                    "member_rate_all": round(pooled_member, 4),
                    "member_match": mm,
                    "member_compared": mc,
                    "median_member_rate_ex_multi": round(median_member_ex, 4),
                    "member_rate_ex_multi": round(pooled_member_ex, 4),
                    "member_match_ex_multi": mmx,
                    "member_compared_ex_multi": mcx,
                    # легаси-метрика семей: нужна scripts/build_nightly_report.py
                    "median_rate_ex_multi": round(median, 4),
                    "pooled_rate_ex_multi": round(pooled, 4),
                    "match": m,
                    "compared": c,
                    "sheets": len(items),
                    "sheets_with_compared": len(usable),
                    "sheet_rates": [
                        {
                            "sheet": i["sheet"],
                            "rate_ex_multi": i["rate_ex_multi"],
                            "match": i["match"],
                            "compared": i["compared"],
                            "multi_excluded": i.get("multi_excluded", 0),
                            "member_rate_all": i.get("member_rate_all"),
                            "member_match": i.get("member_match"),
                            "member_compared": i.get("member_compared"),
                            "member_rate_ex_multi": i.get("member_rate_ex_multi"),
                            "member_match_ex_multi": i.get("member_match_ex_multi"),
                            "member_compared_ex_multi": i.get(
                                "member_compared_ex_multi"
                            ),
                        }
                        for i in items
                    ],
                }
            )
            print(
                f"  [{split_name}] ex{_ex_num(ex_name)}: "
                f"member all={pooled_member:.1%} ({mm}/{mc})  "
                f"без MULTI={pooled_member_ex:.1%} ({mmx}/{mcx})  sheets={len(items)}",
                flush=True,
            )
            for i in items:
                print(
                    f"      - {_ascii(i['sheet'], 40)}: "
                    f"member all {i.get('member_rate_all', 0):.1%} "
                    f"({i.get('member_match', 0)}/{i.get('member_compared', 0)}) "
                    f"без MULTI {i.get('member_rate_ex_multi', 0):.1%} "
                    f"({i.get('member_match_ex_multi', 0)}/{i.get('member_compared_ex_multi', 0)})",
                    flush=True,
                )

    elapsed_sec = round(_time.perf_counter() - t0, 1)
    ended_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    split_medians = {sp: round(_median(vals), 4) for sp, vals in by_split.items()}
    split_medians_member_all = {
        sp: round(_median(vals), 4) for sp, vals in by_split_member_all.items()
    }
    split_medians_member_ex = {
        sp: round(_median(vals), 4) for sp, vals in by_split_member_ex.items()
    }
    print(f"\nElapsed: {elapsed_sec}s ({elapsed_sec / 60:.1f} min)", flush=True)
    if split_medians_member_all:
        print(
            "Split medians (member all): "
            + ", ".join(f"{k}={v:.1%}" for k, v in sorted(split_medians_member_all.items())),
            flush=True,
        )
        print(
            "Split medians (member без MULTI): "
            + ", ".join(f"{k}={v:.1%}" for k, v in sorted(split_medians_member_ex.items())),
            flush=True,
        )

    out_path.write_text(
        json.dumps(
            {
                "split": args.split,
                "sample_frac": sample_frac,
                "sample_seed": sample_seed,
                "mapping_only": args.mapping_only,
                "aggregate": "median_of_sheets",
                "started_at": started_at,
                "ended_at": ended_at,
                "elapsed_sec": elapsed_sec,
                "split_medians": split_medians,
                "split_medians_member_all": split_medians_member_all,
                "split_medians_member_ex_multi": split_medians_member_ex,
                "summary": summary,
                "items": report,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nReport: {out_path}", flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
