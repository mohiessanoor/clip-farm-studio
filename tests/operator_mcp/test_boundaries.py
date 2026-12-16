"""MCP and query packages observe. They do not decide, mutate, or cook."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WRITE_SQL = re.compile(
    r"\b(insert\s+into|update\s+|delete\s+from|drop\s+table|alter\s+table)\b",
    re.IGNORECASE,
)
FORBIDDEN_ROOTS = {
    "workshop",
    "upload",
    "discovery",
    "cadence",
    "sync",
    "rail",
    "aigateway",
    "eval",
}


def _py_files(*parts: str) -> list[Path]:
    directory = ROOT.joinpath(*parts)
    files = sorted(directory.rglob("*.py"))
    assert files, f"{directory} must contain Python modules"
    return files


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
                modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
            modules.add(node.module.split(".")[0])
            for alias in node.names:
                modules.add(f"{node.module}.{alias.name}")
    return modules


def _sql_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def test_query_and_mcp_do_not_write_sql() -> None:
    for path in _py_files("query") + _py_files("operator_mcp"):
        for literal in _sql_literals(path):
            assert not WRITE_SQL.search(literal), f"{path} must not write SQL: {literal!r}"


def test_query_and_mcp_do_not_import_cook_or_mutation_packages() -> None:
    for path in _py_files("query") + _py_files("operator_mcp"):
        modules = _imported_modules(path)
        leaked = modules & FORBIDDEN_ROOTS
        assert not leaked, f"{path} must not import {leaked}"


def test_query_does_not_import_ledger_writers() -> None:
    forbidden_names = {
        "save_job",
        "insert_job",
        "save_decisions",
        "save_signals",
        "save_upload",
        "save_candidate",
        "mark_candidate",
        "delete_pending_job",
        "delete_upload",
        "admit_job",
        "save_eval_report",
    }
    for path in _py_files("query"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    names.add(alias.name)
        leaked = names & forbidden_names
        assert not leaked, f"{path} must not import writers: {leaked}"


def test_core_packages_do_not_import_operator_mcp() -> None:
    for package in (
        "discovery",
        "eval",
        "door",
        "workshop",
        "cadence",
        "sync",
        "listing",
        "rail",
        "upload",
    ):
        directory = ROOT / package
        if not directory.is_dir():
            continue
        for path in directory.rglob("*.py"):
            modules = _imported_modules(path)
            assert "operator_mcp" not in modules, f"{path} must not depend on MCP"


def test_mcp_tools_are_the_allowed_inspect_set_only() -> None:
    from operator_mcp.tools import ALLOWED_TOOLS, FORBIDDEN_TOOLS, tool_specs

    names = {str(spec["name"]) for spec in tool_specs()}
    assert names == set(ALLOWED_TOOLS)
    assert names.isdisjoint(FORBIDDEN_TOOLS)
    assert "upload.history" in names
    assert "upload" not in names


def test_mcp_server_does_not_read_ambient_environment() -> None:
    """Composition root (`__main__`) may read DATABASE_URL. serve() must not."""
    server = (ROOT / "operator_mcp" / "server.py").read_text(encoding="utf-8")
    assert "os.environ" not in server
    assert "getenv" not in server
    main = (ROOT / "operator_mcp" / "__main__.py").read_text(encoding="utf-8")
    assert "DATABASE_URL" in main
    assert "serve(database_url=" in main
