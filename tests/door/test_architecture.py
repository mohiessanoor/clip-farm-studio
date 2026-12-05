"""Boundaries of the till, the image, and the worker. None of these need Postgres or Redis."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

# Modules the API process must never load: they cook, listen, watch, or post.
COOKING_MODULES = (
    "workshop",
    "aigateway",
    "upload",
    "stable_whisper",
    "ultralytics",
    "playwright",
    "google.genai",
)


def _local_packages() -> set[str]:
    return {
        path.name
        for path in ROOT.iterdir()
        if path.is_dir() and (path / "__init__.py").is_file() and path.name != "tests"
    }


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_the_api_process_does_not_load_a_cooking_module() -> None:
    script = (
        "import json, sys\n"
        "import door.main\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    loaded = set(json.loads(completed.stdout.strip().splitlines()[-1]))
    # Not vacuous: the import really ran.
    assert "door.main" in loaded
    assert "rail" in loaded
    for banned in COOKING_MODULES:
        leaked = sorted(
            name for name in loaded if name == banned or name.startswith(f"{banned}.")
        )
        assert not leaked, f"the API process loaded {leaked}"


def test_the_image_copies_every_package_the_processes_import() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copied = {
        line.split()[1]
        for line in dockerfile.splitlines()
        if line.startswith("COPY ") and len(line.split()) == 3
    }
    local = _local_packages()
    needed: set[str] = set()
    for package in ("door", "rail", "workshop", "upload", "aigateway", "config", "ledger", "domain"):
        for path in (ROOT / package).rglob("*.py"):
            needed |= _imported_roots(path) & local
        needed.add(package)
    assert {"config", "aigateway", "upload", "domain", "door"} <= needed
    missing = sorted(needed - copied)
    assert not missing, f"Dockerfile does not COPY {missing}"


def test_one_queue_and_one_worker_keep_media_concurrency_at_one() -> None:
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    workers = [
        name
        for name, spec in services.items()
        if spec.get("command") == ["python", "-m", "rail"]
    ]
    assert workers == ["worker"]
    worker = services["worker"]
    assert "scale" not in worker
    assert worker.get("deploy", {}).get("replicas", 1) == 1

    # The till builds the one queue handle that carries cook and upload tickets.
    queue_calls = []
    for path in sorted((ROOT / "door").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Queue"
            ):
                queue_calls.append((path.name, ast.unparse(node.args[0])))
    assert queue_calls == [("api.py", "QUEUE_NAME")]

    # The worker listens on that one queue, one job at a time.
    main = ast.parse((ROOT / "rail" / "__main__.py").read_text(encoding="utf-8"))
    listens = [
        ast.unparse(node.args[0])
        for node in ast.walk(main)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SimpleWorker"
    ]
    assert listens == ["[QUEUE_NAME]"]
