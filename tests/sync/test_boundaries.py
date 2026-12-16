"""Sync does not call aigateway, workshop/ffmpeg, object-storage SDKs, upload, door, or 0.0.0.0 binds."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _sync_files() -> list[Path]:
    files = list((ROOT / "sync").rglob("*.py"))
    assert files, "sync package must exist and contain Python modules"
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


def test_sync_does_not_import_aigateway() -> None:
    for path in _sync_files():
        assert "aigateway" not in _imports(path), f"{path} must not import aigateway"


def test_sync_does_not_import_workshop_or_invoke_ffmpeg() -> None:
    for path in _sync_files():
        assert "workshop" not in _imports(path), f"{path} must not import workshop"
        literals = {s.lower() for s in _string_literals(path)}
        assert "ffmpeg" not in literals, f"{path} must not invoke ffmpeg"
        assert "ffprobe" not in literals, f"{path} must not invoke ffprobe"


def test_sync_does_not_import_object_storage_or_http_clients() -> None:
    forbidden = {
        "boto3",
        "botocore",
        "minio",
        "s3fs",
        "fsspec",
        "httpx",
        "requests",
        "urllib",
        "aiohttp",
    }
    for path in _sync_files():
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} imports forbidden storage/HTTP module: {imported & forbidden}"


def test_sync_does_not_import_upload_or_door() -> None:
    forbidden = {"upload", "door", "fastapi"}
    for path in _sync_files():
        imported = _imports(path)
        assert not (imported & forbidden), f"{path} imports forbidden layer: {imported & forbidden}"


def test_sync_uses_safe_subprocess_env_not_ambient_os_environ() -> None:
    files = _sync_files()
    uses_scrubbed = False
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert "os.environ" not in source, f"{path} must not read or forward os.environ"
        if "safe_subprocess_env" in source:
            uses_scrubbed = True
    assert uses_scrubbed, "sync package must use config.loader.safe_subprocess_env()"


def test_sync_does_not_bind_public_zero_address() -> None:
    for path in _sync_files():
        literals = _string_literals(path)
        assert "0.0.0.0" not in literals, f"{path} must not bind to public 0.0.0.0"
