"""Listing does not call aigateway, vendor SDKs, workshop, upload, or door."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_listing_does_not_import_aigateway() -> None:
    files = list((ROOT / "listing").rglob("*.py"))
    assert files, "listing package must exist and contain Python modules"
    for path in files:
        assert "aigateway" not in _imports(path), f"{path} must not import aigateway"


def test_listing_does_not_import_vendor_sdks_or_http_clients() -> None:
    files = list((ROOT / "listing").rglob("*.py"))
    assert files, "listing package must exist and contain Python modules"
    forbidden = {"google", "openai", "anthropic", "httpx", "requests", "urllib"}
    for path in files:
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} imports forbidden network/SDK module: {imported & forbidden}"


def test_listing_does_not_import_workshop_upload_or_door() -> None:
    files = list((ROOT / "listing").rglob("*.py"))
    assert files, "listing package must exist and contain Python modules"
    forbidden = {"workshop", "upload", "door"}
    for path in files:
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} imports forbidden layer: {imported & forbidden}"
