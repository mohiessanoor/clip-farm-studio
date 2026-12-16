"""Architectural boundary tests for CR-003 QUERY -> local_qwen (no aigateway in door).

Bindings:
- INV-TILL-NO-AIGATEWAY: Till/API process and every module in door/ (including
  door/search_policy.py) must NOT import aigateway. Cook, admit, sync, upload,
  WATCH, LINK, FILE, and QUERY remain banned from aigateway in the till.
- architecture/boundaries.yaml records the narrow QUERY -> local_qwen read-only
  carve-out, deletes the old QUERY -> aigateway carve-out, and keeps aigateway
  banned in till, door, and ui.
"""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BOUNDARIES_PATH = ROOT / "architecture" / "boundaries.yaml"

ALWAYS_BANNED_COOK_MODULES = frozenset(
    {
        "workshop",
        "upload",
        "stable_whisper",
        "ultralytics",
        "playwright",
        "google",
    }
)


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_boundaries_yaml_records_query_to_local_qwen_carveout_and_bans_aigateway() -> None:
    """INV-TILL-NO-AIGATEWAY / CR-003: architecture/boundaries.yaml must ban
    aigateway in till/door, remove the old QUERY -> aigateway carve-out, and
    record QUERY -> local_qwen read-only search instead."""
    assert BOUNDARIES_PATH.is_file(), (
        "architecture/boundaries.yaml must exist and record the QUERY -> local_qwen carve-out"
    )
    raw = BOUNDARIES_PATH.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert isinstance(data, dict), "architecture/boundaries.yaml must parse to a YAML mapping"

    till_rules = data.get("till", {})
    assert isinstance(till_rules, dict), "boundaries.yaml must declare a 'till' section"
    till_banned = set(till_rules.get("banned_modules", [])) | set(
        till_rules.get("must_not_import", [])
    )
    assert "aigateway" in till_banned, (
        "till must ban aigateway in architecture/boundaries.yaml (CR-003 removes QUERY carve-out)"
    )

    door_rules = data.get("door", {})
    if isinstance(door_rules, dict):
        allowed = door_rules.get("aigateway_allowed_files", [])
        assert not allowed, (
            f"door must not allow any file to import aigateway; found {allowed!r}"
        )

    carve_outs = []
    for section in (till_rules, door_rules if isinstance(door_rules, dict) else {}):
        entries = section.get("carve_outs", [])
        if isinstance(entries, list):
            carve_outs.extend(e for e in entries if isinstance(e, dict))

    assert not any(
        "aigateway" in str(entry.get("to", "")).lower() for entry in carve_outs
    ), "till/door carve_outs must not target aigateway"

    query_local_carveouts = [
        entry
        for entry in carve_outs
        if str(entry.get("intent", "")).upper() == "QUERY"
        and "local_qwen" in str(entry.get("to", "")).lower()
    ]
    assert query_local_carveouts, (
        "boundaries.yaml must declare a QUERY carve-out targeting local_qwen"
    )
    assert any(
        "read-only" in f"{entry.get('access', '')} {entry.get('purpose', '')}".lower()
        or "read_only" in f"{entry.get('access', '')} {entry.get('purpose', '')}".lower()
        for entry in query_local_carveouts
    ), "boundaries.yaml must record that the QUERY -> local_qwen carve-out is read-only"

    ui_rules = data.get("ui", {})
    assert isinstance(ui_rules, dict)
    assert "aigateway" in set(ui_rules.get("must_not_import", [])), (
        "ui must still ban aigateway in boundaries.yaml"
    )


def test_door_including_search_policy_must_not_import_aigateway() -> None:
    """Non-vacuous boundary proof: no module in door/ (including
    door/search_policy.py) may import aigateway or any cooking module."""
    door_dir = ROOT / "door"
    door_files = sorted(door_dir.glob("*.py"))
    assert door_files, "door package must contain Python modules"

    policy_file = door_dir / "search_policy.py"
    assert policy_file.is_file(), "door/search_policy.py must exist for the QUERY seam"

    for path in door_files:
        roots = _imported_roots(path)
        assert "aigateway" not in roots, (
            f"{path.name} must not import aigateway (INV-TILL-NO-AIGATEWAY)"
        )
        leaked_cook = sorted(roots & ALWAYS_BANNED_COOK_MODULES)
        assert not leaked_cook, f"{path.name} must not import cooking modules: {leaked_cook}"
