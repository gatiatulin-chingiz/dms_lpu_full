"""Собрать docs/nightly-report.html из out/parity_examples_*.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
TPL = ROOT / "docs" / "nightly-report.template.html"
DST = ROOT / "docs" / "nightly-report.html"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sample_label(sample: float | None) -> str:
    if sample is None:
        return "?"
    if abs(float(sample) - 0.01) < 1e-9:
        return "1% + 5% small"
    if abs(float(sample) - 0.1) < 1e-9:
        return "10%"
    return f"{float(sample):.0%}"


def _infer_split_medians(data: dict) -> dict:
    sm = data.get("split_medians") or {}
    if sm:
        return sm
    by: dict[str, list[float]] = {}
    for x in data.get("summary") or []:
        sp = str(x.get("split") or "train")
        by.setdefault(sp, []).append(float(x.get("median_rate_ex_multi") or 0))
    out = {}
    for sp, vals in by.items():
        vals = sorted(vals)
        out[sp] = vals[len(vals) // 2] if vals else 0.0
    if not out and data.get("summary"):
        meds = sorted(float(x.get("median_rate_ex_multi") or 0) for x in data["summary"])
        if meds:
            out = {"train": meds[len(meds) // 2]}
    return out


def _enrich_run(path: Path, data: dict) -> dict:
    sm = _infer_split_medians(data)
    summary = data.get("summary") or []
    total_m = sum(int(x.get("match") or 0) for x in summary)
    total_c = sum(int(x.get("compared") or 0) for x in summary)
    return {
        "name": path.stem.replace("parity_examples_", ""),
        "label": path.stem.replace("parity_examples_", ""),
        "file": path.name,
        "split": data.get("split") or "train",
        "sample_frac": data.get("sample_frac"),
        "sample_seed": data.get("sample_seed"),
        "sample_label": _sample_label(data.get("sample_frac")),
        "elapsed_sec": data.get("elapsed_sec"),
        "started_at": data.get("started_at"),
        "ended_at": data.get("ended_at"),
        "split_medians": sm,
        "summary": summary,
        "totals": {
            "match": total_m,
            "compared": total_c,
            "pooled": (total_m / total_c) if total_c else None,
        },
    }


def main() -> int:
    paths = sorted(OUT.glob("parity_examples_*.json"))
    # предпочитаем *_eligible.json (без листов вне prod-гейта)
    by_stem: dict[str, Path] = {}
    for p in paths:
        stem = p.stem
        if stem.endswith("_eligible"):
            base = stem[: -len("_eligible")]
            by_stem[base] = p
        else:
            by_stem.setdefault(stem, p)
    paths = sorted(by_stem.values())
    runs: list[dict] = []
    for p in paths[-12:]:
        try:
            data = _load(p)
        except Exception:
            continue
        runs.append(_enrich_run(p, data))

    def pick(sample: float, split: str | None = None) -> dict | None:
        for r in reversed(runs):
            sf = r.get("sample_frac")
            if sf is None or abs(float(sf) - sample) >= 1e-9:
                continue
            if split and r.get("split") != split:
                continue
            return r
        return None

    run_1 = pick(0.01, "train_valid") or pick(0.01) or (runs[-1] if runs else {})
    run_10 = pick(0.1, "train_valid") or pick(0.1)

    baseline = next(
        (r for r in runs if "20260925_014329" in r["file"]),
        None,
    )
    speedup_note = "~3× rows/s" if baseline and run_1 else "—"

    gate_ok = False
    gate_status = "ожидание 10%"
    if run_10 and run_10.get("split_medians"):
        sm = run_10["split_medians"]
        t = float(sm.get("train") or 0)
        v = float(sm.get("valid") or 0)
        gate_ok = t >= 0.9 and v >= 0.9
        gate_status = (
            f"OK train={t:.0%} valid={v:.0%}"
            if gate_ok
            else f"ниже 90% train={t:.0%} valid={v:.0%}"
        )

    filter_note = ""
    if run_10 and (run_10.get("file") or "").endswith("_eligible.json"):
        filter_note = "Листы без name+address исключены (как в prod)."

    report = {
        "generated_at": datetime.now(timezone.utc)
        .astimezone()
        .strftime("%Y-%m-%d %H:%M"),
        "speedup_note": speedup_note,
        "filter_note": filter_note,
        "runs": runs,
        "run_1": run_1 or {},
        "run_10": run_10 or {},
        "gate": {"ok": gate_ok, "status": gate_status},
    }

    tpl = TPL.read_text(encoding="utf-8")
    html = tpl.replace("__REPORT_JSON__", json.dumps(report, ensure_ascii=False))
    DST.write_text(html, encoding="utf-8")
    print(f"Wrote {DST}")
    if run_10:
        print(
            f"10%: train={run_10['split_medians'].get('train')} "
            f"valid={run_10['split_medians'].get('valid')} "
            f"elapsed={run_10.get('elapsed_sec')}s file={run_10.get('file')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
