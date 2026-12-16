"""Traceability bindings must name real tests; every FR/INV/IMP must be bound."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[1]
_TRACE = Path(__file__).resolve().parent / "traceability.yml"
_TESTS = Path(__file__).resolve().parent


def _load() -> dict:
    return yaml.safe_load(_TRACE.read_text(encoding="utf-8"))


def _test_names_in(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
    }


def _resolve(node_id: str) -> None:
    if "::" not in node_id:
        raise AssertionError(f"binding must be path::test_name, got {node_id!r}")
    rel, name = node_id.split("::", 1)
    path = _ROOT / rel
    if not path.is_file():
        raise AssertionError(f"missing test file for {node_id}: {path}")
    if name not in _test_names_in(path):
        raise AssertionError(f"missing test {name!r} in {rel}")


def test_every_fr_inv_imp_is_bound_to_existing_tests() -> None:
    doc = _load()
    uncovered: list[str] = []
    for key, row in doc["functional_requirements"].items():
        refs = row.get("checked_by") or []
        if not refs:
            uncovered.append(key)
            continue
        for ref in refs:
            _resolve(ref)
    for key, row in doc["invariants"].items():
        refs = row.get("checked_by") or []
        if not refs:
            uncovered.append(key)
            continue
        for ref in refs:
            _resolve(ref)
    for key, row in doc["impossible_states"].items():
        refs = row.get("forbidden_by") or []
        if not refs:
            uncovered.append(key)
            continue
        for ref in refs:
            _resolve(ref)
    assert uncovered == [], f"unbound traceability ids: {uncovered}"


def test_traceability_report_counts() -> None:
    doc = _load()
    fixtures = sorted(path.stem for path in (_TESTS / "corpus" / "inputs").glob("*.json"))
    report = {
        "FR": len(doc["functional_requirements"]),
        "INV": len(doc["invariants"]),
        "IMP": len(doc["impossible_states"]),
        "replay_fixtures": len(fixtures),
        "uncovered": [],
    }
    assert report["FR"] >= 1
    assert report["INV"] >= 1
    assert report["IMP"] >= 1
    assert len(fixtures) >= 5
