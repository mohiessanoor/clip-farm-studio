"""Cadence does not import aigateway, workshop, ffmpeg, or enqueue the cook queue."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _cadence_files() -> list[Path]:
    files = list((ROOT / "cadence").rglob("*.py"))
    assert files, "cadence package must exist and contain Python modules"
    return files


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def _string_literals(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    values: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            values.add(node.value)
    return values


def test_cadence_does_not_import_aigateway_or_workshop() -> None:
    forbidden = {"aigateway", "workshop"}
    for path in _cadence_files():
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} imports forbidden layer: {imported & forbidden}"


def test_cadence_does_not_invoke_ffmpeg_or_ffprobe() -> None:
    for path in _cadence_files():
        literals = {s.lower() for s in _string_literals(path)}
        for tool in ("ffmpeg", "ffprobe"):
            hits = {s for s in literals if tool in s}
            assert not hits, f"{path} must not invoke {tool}: {hits}"


def test_cadence_does_not_enqueue_cook_queue_or_import_rq() -> None:
    forbidden = {"rq", "redis", "rail"}
    for path in _cadence_files():
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} must not bypass door to enqueue rail/rq: {imported & forbidden}"


def test_cadence_does_not_import_playwright_or_upload_publishers() -> None:
    forbidden = {"playwright", "upload"}
    for path in _cadence_files():
        imported = _imports(path)
        assert not (imported & forbidden), (
            f"{path} must not open Playwright or import upload publishers: {imported & forbidden}"
        )
