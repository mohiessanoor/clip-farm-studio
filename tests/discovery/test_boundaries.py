"""Discovery does not cook, and the till does not discover."""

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


def test_discovery_does_not_import_the_cook_or_the_gateway() -> None:
    files = list((ROOT / "discovery").rglob("*.py"))
    assert files
    for path in files:
        assert not _imports(path) & {"workshop", "aigateway", "door"}


def test_the_door_does_not_import_discovery() -> None:
    files = list((ROOT / "door").rglob("*.py"))
    assert files
    for path in files:
        assert "discovery" not in _imports(path)


def test_only_the_platform_providers_import_httpx() -> None:
    files = list((ROOT / "discovery").rglob("*.py"))
    assert files
    allowed = {"twitch.py", "youtube.py", "kick.py"}
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in files
        if "httpx" in _imports(path) and path.name not in allowed
    ]
    assert offenders == []


def test_discovery_does_not_import_upload() -> None:
    files = list((ROOT / "discovery").rglob("*.py"))
    assert files
    for path in files:
        assert "upload" not in _imports(path)


def test_arrange_shelf_does_not_upload_or_touch_disk() -> None:
    shelf = ROOT / "domain" / "shelf.py"
    assert shelf.is_file()
    imported = _imports(shelf)
    assert not imported & {"upload", "os", "shutil", "pathlib"}


def test_platform_providers_do_not_read_ambient_secrets() -> None:
    for name in ("twitch.py", "youtube.py", "kick.py"):
        path = ROOT / "discovery" / name
        assert path.is_file()
        imported = _imports(path)
        assert "os" not in imported
        source = path.read_text(encoding="utf-8")
        assert "config.env" not in source
        assert "os.environ" not in source
