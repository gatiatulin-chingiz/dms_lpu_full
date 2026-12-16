"""Пересчитать parity JSON без листов, которые не проходят prod-гейт.

Пишет out/parity_examples_*_eligible.json и помечает исходные run'ы.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from src.parse_zadanie import load_zadanie, materialize_sheet, sheet_eligible_for_matching

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
EXAMPLES = ROOT / "examples"


def _assignment_path(ex_name: str, split: str) -> Path | None:
    root = EXAMPLES / split / ex_name
    if not root.is_dir():
        # fallback: search
        for sp in ("train", "valid", "test"):
            cand = EXAMPLES / sp / ex_name
            if cand.is_dir():
                root = cand
                break
        else:
            return None
    xlsx = list(root.glob("**/*.xls*"))
    pdfs = list(root.glob("**/*.pdf"))
    assign = [
        p
        for p in xlsx
        if "езульт" not in p.name.lower()
        and "result" not in p.name.lower()
        and "список" not in p.name.lower()
    ]
    if assign:
        return assign[0]
    if pdfs:
        return pdfs[0]
    return xlsx[0] if xlsx else None


_cache: dict[str, dict[str, bool]] = {}


def _eligible_map(ex_name: str, split: str) -> dict[str, bool]:
    key = f"{split}/{ex_name}"
    if key in _cache:
        return _cache[key]
    path = _assignment_path(ex_name, split)
    out: dict[str, bool] = {}
    if path is None:
        _cache[key] = out
        return out
    if path.suffix.lower() == ".pdf":
        # PDF: без детального гейта оставляем все (редко в nightly)
        _cache[key] = out
        return out
    try:
        doc = load_zadanie(path=path)
    except Exception as exc:  # noqa: BLE001
        print(f"  load fail {path.name}: {exc}")
        _cache[key] = out
        return out
    for sheet in doc.sheets:
        try:
            df = materialize_sheet(sheet)
            out[sheet.name] = sheet_eligible_for_matching(df, sheet.mapping)
        except Exception:  # noqa: BLE001
            out[sheet.name] = False
    _cache[key] = out
    print(f"  {key}: {sum(out.values())}/{len(out)} eligible")
    return out


def _sheet_ok(em: dict[str, bool], sheet_name: str) -> bool:
    if not em:
        # нет карты (PDF) — не фильтруем
        return True
    if sheet_name in em:
        return em[sheet_name]
    # укороченные имена в JSON
    for full, ok in em.items():
        if full.startswith(sheet_name) or sheet_name.startswith(full[:20]):
            return ok
    return False


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    return float(statistics.median(vals))


def filter_run(src: Path) -> Path:
    data = json.loads(src.read_text(encoding="utf-8"))
    print(f"Filter {src.name}")
    new_summary = []
    dropped = 0
    kept = 0
    by_split: dict[str, list[float]] = {}

    for ex in data.get("summary") or []:
        em = _eligible_map(str(ex.get("example") or ""), str(ex.get("split") or "train"))
        rates = []
        new_sheets = []
        match = compared = 0
        for sh in ex.get("sheet_rates") or []:
            name = str(sh.get("sheet") or "")
            if not _sheet_ok(em, name):
                dropped += 1
                continue
            kept += 1
            new_sheets.append(sh)
            if int(sh.get("compared") or 0) > 0:
                rates.append(float(sh.get("rate_ex_multi") or 0))
            match += int(sh.get("match") or 0)
            compared += int(sh.get("compared") or 0)
        if not new_sheets:
            continue
        med = _median(rates)
        split = str(ex.get("split") or "train")
        by_split.setdefault(split, []).append(med)
        new_summary.append(
            {
                **ex,
                "median_rate_ex_multi": round(med, 4),
                "pooled_rate_ex_multi": round((match / compared) if compared else 0.0, 4),
                "match": match,
                "compared": compared,
                "sheets": len(new_sheets),
                "sheets_with_compared": len(rates),
                "sheet_rates": new_sheets,
                "filtered_ineligible": True,
            }
        )

    data["summary"] = new_summary
    data["split_medians"] = {
        sp: round(_median(vals), 4) for sp, vals in by_split.items()
    }
    data["eligible_filter"] = {
        "dropped_sheets": dropped,
        "kept_sheets": kept,
        "note": "листам без name+address / без адресных строк — как в prod pipeline",
    }
    # items (flat) если есть
    if "items" in data:
        flat = []
        for it in data["items"]:
            if "rate_ex_multi" not in it:
                flat.append(it)
                continue
            em = _eligible_map(str(it.get("example") or ""), str(it.get("split") or "train"))
            if _sheet_ok(em, str(it.get("sheet") or "")):
                flat.append(it)
            else:
                dropped += 1
        data["items"] = flat

    dst = src.with_name(src.stem + "_eligible.json")
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"  -> {dst.name} kept={kept} dropped={dropped} "
        f"medians={data['split_medians']}"
    )
    return dst


def main() -> int:
    targets = [
        OUT / "parity_examples_20260925_043548.json",  # 10%
        OUT / "parity_examples_20260925_020729.json",  # 1%
    ]
    for t in targets:
        if t.exists():
            filter_run(t)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
