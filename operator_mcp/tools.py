"""Named MCP tools. Each one is a read. None of them decide or mutate."""

from typing import Any

import psycopg

from query.candidates import search_candidates
from query.cost import search_costs, summarize_costs
from query.eval_reports import search_eval_reports
from query.jobs import job_status, search_jobs
from query.ledger import search_ledger
from query.shelf import list_shelf
from query.uploads import upload_history

Connection = psycopg.Connection[Any]

ALLOWED_TOOLS = (
    "ledger.search",
    "job.status",
    "job.search",
    "candidate.search",
    "decision.search",
    "shelf.list",
    "upload.history",
    "upload.search",
    "cost.search",
    "cost.summarize",
    "harness.report",
)

FORBIDDEN_TOOLS = frozenset(
    {
        "publish",
        "upload",
        "delete",
        "sync",
        "approve",
        "confirm",
        "admit",
        "execute",
    }
)


class InspectError(PermissionError):
    """The operator asked MCP to do work it must not do."""


def tool_specs() -> tuple[dict[str, object], ...]:
    return (
        {
            "name": "ledger.search",
            "description": "Search jobs, decisions, uploads, or clip history. Structured records only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "needle": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["jobs", "decisions", "uploads", "clips"],
                    },
                    "status": {"type": "string"},
                },
                "required": ["needle"],
            },
        },
        {
            "name": "job.status",
            "description": "View current job status, stage, and ledger snapshot. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
        },
        {
            "name": "job.search",
            "description": "Fuzzy-search jobs by id or source. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "needle": {"type": "string"},
                    "status": {"type": "string"},
                },
                "required": ["needle"],
            },
        },
        {
            "name": "candidate.search",
            "description": "Locate candidates and inspect metadata and state. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "creator": {"type": "string"},
                    "candidate_id": {"type": "string"},
                    "state": {"type": "string"},
                    "needle": {"type": "string"},
                },
            },
        },
        {
            "name": "decision.search",
            "description": "Fuzzy-search decision passage and reason. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "needle": {"type": "string"},
                    "job_id": {"type": "string"},
                },
                "required": ["needle"],
            },
        },
        {
            "name": "shelf.list",
            "description": "Current publish, carry, and remove from ledger facts. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "carry_older_than_hours": {"type": "number"},
                },
            },
        },
        {
            "name": "upload.history",
            "description": "Recently uploaded clips, failures, retries. Uses jobs.updated_at.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "status": {"type": "string"},
                    "hours": {"type": "number"},
                },
            },
        },
        {
            "name": "upload.search",
            "description": "Fuzzy-search upload errors and public URLs. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "needle": {"type": "string"},
                    "status": {"type": "string"},
                    "hours": {"type": "number"},
                },
                "required": ["needle"],
            },
        },
        {
            "name": "cost.search",
            "description": "Read billed calls from the cost ledger. Unknown units stay unknown. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "needle": {"type": "string"},
                    "job_id": {"type": "string"},
                    "fixture_id": {"type": "string"},
                    "succeeded": {"type": "boolean"},
                },
            },
        },
        {
            "name": "cost.summarize",
            "description": "Spend and failure counts by model or provider. Does not rank policy. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "group_by": {"type": "string", "enum": ["model", "provider"]},
                },
            },
        },
        {
            "name": "harness.report",
            "description": "Stored eval harness output per fixture. Does not run the harness. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "needle": {"type": "string"},
                    "fixture_id": {"type": "string"},
                },
            },
        },
    )


def call_tool(
    conn: Connection,
    name: str,
    arguments: dict[str, Any] | None = None,
) -> object:
    tool = (name or "").strip()
    if tool in FORBIDDEN_TOOLS:
        raise InspectError(f"MCP must not {tool}")
    if tool not in ALLOWED_TOOLS:
        raise InspectError(f"unknown inspect tool: {tool}")
    args = arguments or {}
    if tool == "ledger.search":
        return search_ledger(
            conn,
            needle=str(args.get("needle") or ""),
            kind=str(args.get("kind") or "jobs"),
            status=_optional_str(args.get("status")),
        )
    if tool == "job.status":
        return job_status(conn, str(args.get("job_id") or ""))
    if tool == "job.search":
        return search_jobs(
            conn,
            needle=str(args.get("needle") or ""),
            status=_optional_str(args.get("status")),
        )
    if tool == "candidate.search":
        return search_candidates(
            conn,
            creator=_optional_str(args.get("creator")),
            candidate_id=_optional_str(args.get("candidate_id")),
            state=_optional_str(args.get("state")),
            needle=_optional_str(args.get("needle")),
        )
    if tool == "decision.search":
        return search_ledger(
            conn,
            needle=str(args.get("needle") or ""),
            kind="decisions",
            job_id=_optional_str(args.get("job_id")),
        )
    if tool == "shelf.list":
        hours = args.get("carry_older_than_hours")
        return list_shelf(
            conn,
            carry_older_than_hours=None if hours is None else float(hours),
        )
    if tool == "cost.search":
        return search_costs(
            conn,
            needle=_optional_str(args.get("needle")),
            job_id=_optional_str(args.get("job_id")),
            fixture_id=_optional_str(args.get("fixture_id")),
            succeeded=_optional_bool(args.get("succeeded")),
        )
    if tool == "cost.summarize":
        return summarize_costs(
            conn,
            group_by=str(args.get("group_by") or "model"),
        )
    if tool == "harness.report":
        return search_eval_reports(
            conn,
            needle=_optional_str(args.get("needle")),
            fixture_id=_optional_str(args.get("fixture_id")),
        )
    return upload_history(
        conn,
        status=_optional_str(args.get("status")),
        hours=None if args.get("hours") is None else float(args["hours"]),
        needle=_optional_str(args.get("needle")),
    )


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_bool(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return None
