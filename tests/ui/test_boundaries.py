"""Stage 6 UI/OpenClaw architectural boundary tests.

UI/OpenClaw must not import workshop cook, aigateway, cloud LLM SDKs,
discovery poll, upload, config.env/os.environ, or bind 0.0.0.0.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ui_files() -> list[Path]:
    files = list((ROOT / "ui").rglob("*.py"))
    openclaw_dir = ROOT / "openclaw"
    if openclaw_dir.is_dir():
        files.extend(openclaw_dir.rglob("*.py"))
    assert files, "ui package must exist and contain Python modules"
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


def test_ui_does_not_import_workshop_or_invoke_ffmpeg() -> None:
    for path in _ui_files():
        assert "workshop" not in _imports(path), f"{path} must not import workshop"
        literals = {s.lower() for s in _string_literals(path)}
        assert "ffmpeg" not in literals, f"{path} must not invoke ffmpeg"
        assert "ffprobe" not in literals, f"{path} must not invoke ffprobe"


def test_ui_does_not_import_aigateway_or_cloud_llm_sdks() -> None:
    forbidden = {"aigateway", "google", "openai", "anthropic"}
    for path in _ui_files():
        imported = _imports(path)
        assert not (imported & forbidden), (
            f"{path} must not import cloud LLM SDKs or aigateway: {imported & forbidden}"
        )


def test_ui_does_not_import_discovery_or_upload() -> None:
    forbidden = {"discovery", "upload"}
    for path in _ui_files():
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} must not import {imported & forbidden}"


def test_ui_does_not_bind_public_zero_address() -> None:
    for path in _ui_files():
        literals = _string_literals(path)
        assert "0.0.0.0" not in literals, f"{path} must not reference 0.0.0.0"


def test_ui_does_not_read_ambient_os_environ_or_load_env() -> None:
    for path in _ui_files():
        source = path.read_text(encoding="utf-8")
        assert "os.environ" not in source, f"{path} must not read os.environ"
        assert "config.env" not in source, f"{path} must not import config.env"
