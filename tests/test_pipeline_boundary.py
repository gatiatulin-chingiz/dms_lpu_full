"""Граница прод-пайплайна: без Mainslab/parity."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORBIDDEN = (
    "parity",
    "load_mainslab_gold",
    "find_mainslab_code",
    "codes_from_mainslab",
)


def _imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names.add(mod)
            for alias in node.names:
                names.add(f"{mod}.{alias.name}" if mod else alias.name)
    return names


def test_pipeline_and_app_do_not_import_mainslab_parity():
    for rel in ("src/pipeline.py", "app.py"):
        path = ROOT / rel
        imported = _imported_names(path)
        blob = " ".join(imported).lower()
        for bad in FORBIDDEN:
            assert bad not in blob, f"{rel} imports forbidden `{bad}`: {imported}"


def test_sheet_eligible_shared_by_pipeline():
    """Гейт листа — одна функция; pipeline только делегирует."""
    import inspect

    from src import pipeline
    from src.parse_zadanie import sheet_eligible_for_matching

    src = inspect.getsource(pipeline._sheet_has_name_address)
    assert "sheet_eligible_for_matching" in src
    assert callable(sheet_eligible_for_matching)


def test_code_family_aliases_empty_in_prod_config():
    from src.config_utils import load_matching_config
    from src.match import _code_family

    cfg = load_matching_config()
    assert cfg.get("code_family_aliases") in ({}, None)
    # без алиаса семьи остаются разными
    assert _code_family("77ПК00403-1", cfg) == "77ПК00403"
    assert _code_family("77ПК00559-2", cfg) == "77ПК00559"


def test_address_norm_counters():
    from src.ahunter_client import AddressNormCounters, AddressParts

    c = AddressNormCounters()
    c.record_parts(
        [
            AddressParts(source="stub"),
            AddressParts(source="ahunter"),
            AddressParts(source="stub_fallback"),
        ]
    )
    assert c.as_dict() == {
        "ahunter": 1,
        "stub": 1,
        "stub_fallback": 1,
        "total": 3,
    }
