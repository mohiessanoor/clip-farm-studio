"""Architectural boundaries for the Stage 7 cost ledger."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _door_files() -> list[Path]:
    files = sorted((ROOT / "door").rglob("*.py"))
    assert files, "door package must contain Python modules"
    return files


def _eval_files() -> list[Path]:
    eval_dir = ROOT / "eval"
    assert eval_dir.is_dir(), "eval package must exist"
    files = sorted(eval_dir.rglob("*.py"))
    assert files, "eval package must contain Python modules"
    return files


def _imported_modules_and_names(path: Path) -> tuple[set[str], set[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
                modules.add(alias.name.split(".")[0])
                names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
            modules.add(node.module.split(".")[0])
            for alias in node.names:
                names.add(alias.name)
                modules.add(f"{node.module}.{alias.name}")
    return modules, names


def _string_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_till_does_not_import_cost_ledger_writer_or_eval() -> None:
    cost_ledger_module = ROOT / "ledger" / "cost.py"
    assert cost_ledger_module.is_file(), "ledger/cost.py must exist"
    for path in _door_files():
        modules, names = _imported_modules_and_names(path)
        assert "eval" not in modules, f"{path} must not import eval"
        assert "ledger.cost" not in modules, f"{path} must not import ledger.cost"
        cost_writers = {name for name in names if name.startswith("save_cost")}
        assert not cost_writers, f"{path} must not import cost ledger writers: {cost_writers}"


def test_till_does_not_insert_into_cost_ledger() -> None:
    cost_ledger_module = ROOT / "ledger" / "cost.py"
    assert cost_ledger_module.is_file(), "ledger/cost.py must exist"
    insert_pattern = re.compile(r"\binsert\s+into\s+cost_ledger\b", re.IGNORECASE)
    for path in _door_files():
        for literal in _string_literals(path):
            assert not insert_pattern.search(literal), (
                f"{path} must not INSERT into cost_ledger"
            )


def test_cost_ledger_does_not_use_redis() -> None:
    cost_ledger_module = ROOT / "ledger" / "cost.py"
    assert cost_ledger_module.is_file(), "ledger/cost.py must exist"
    modules, _ = _imported_modules_and_names(cost_ledger_module)
    forbidden = {"redis", "rq", "rail"}
    assert not (modules & forbidden), (
        f"ledger/cost.py must use Postgres, not Redis: {modules & forbidden}"
    )


def test_cost_modules_do_not_import_vendor_sdks_or_duplicate_pricing() -> None:
    domain_cost = ROOT / "domain" / "cost.py"
    ledger_cost = ROOT / "ledger" / "cost.py"
    assert domain_cost.is_file(), "domain/cost.py must exist"
    assert ledger_cost.is_file(), "ledger/cost.py must exist"
    forbidden = {
        "google",
        "openai",
        "httpx",
        "requests",
        "aigateway",
        "aigateway.quotas",
    }
    for path in (domain_cost, ledger_cost):
        modules, _ = _imported_modules_and_names(path)
        assert not (modules & forbidden), (
            f"{path} must not import vendor HTTP/SDK clients: {modules & forbidden}"
        )


def test_eval_does_not_import_upload_publisher_or_vendor_sdks() -> None:
    forbidden = {
        "upload",
        "publisher",
        "door",
        "rail",
        "ledger.uploads",
        "google",
        "openai",
        "httpx",
        "requests",
    }
    for path in _eval_files():
        modules, _ = _imported_modules_and_names(path)
        assert not (modules & forbidden), (
            f"{path} must not import upload/publisher/vendor SDKs: {modules & forbidden}"
        )


def test_eval_ingest_writes_cost_ledger_only() -> None:
    ingest_module = ROOT / "eval" / "ingest.py"
    assert ingest_module.is_file(), "eval/ingest.py must exist"
    modules, names = _imported_modules_and_names(ingest_module)
    assert "ledger.cost" in modules or "save_cost_rows" in names, (
        "eval/ingest.py must persist rows through ledger.cost / save_cost_rows"
    )
    forbidden_sql = re.compile(
        r"\b(insert\s+into|update|delete\s+from)\s+"
        r"(jobs|signals|decisions|generated_clips|uploads)\b",
        re.IGNORECASE,
    )
    for literal in _string_literals(ingest_module):
        assert not forbidden_sql.search(literal), (
            f"{ingest_module} must not mutate non-cost tables: {literal!r}"
        )
    forbidden_modules = {
        "ledger.jobs",
        "ledger.decisions",
        "ledger.signals",
        "ledger.uploads",
    }
    forbidden_names = {
        "save_job",
        "insert_job",
        "save_decisions",
        "save_signals",
        "save_upload",
    }
    assert not (modules & forbidden_modules), (
        f"{ingest_module} must not import non-cost ledger writers: {modules & forbidden_modules}"
    )
    assert not (names & forbidden_names), (
        f"{ingest_module} must not import non-cost writers: {names & forbidden_names}"
    )


def test_eval_does_not_import_aigateway_quotas() -> None:
    forbidden = {"aigateway", "aigateway.quotas"}
    for path in _eval_files():
        modules, _ = _imported_modules_and_names(path)
        assert not (modules & forbidden), (
            f"{path} must not import the quota pricing card: {modules & forbidden}"
        )
