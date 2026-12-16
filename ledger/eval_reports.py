"""Bound SQL for eval harness reports. Does not cook or reprice."""

import json
from typing import Any

import psycopg

Connection = psycopg.Connection[Any]


def ensure_eval_reports(conn: Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS eval_reports (
            id SERIAL PRIMARY KEY,
            fixture_id TEXT NOT NULL,
            completed BOOLEAN NOT NULL,
            error TEXT,
            clip_count INTEGER NOT NULL,
            report_json TEXT NOT NULL,
            ran_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS eval_reports_fixture_id
        ON eval_reports (fixture_id)
        """
    )


def save_eval_report(conn: Connection, report: dict[str, Any]) -> None:
    payload = dict(report)
    fixture_id = str(payload.get("fixture_id") or "").strip()
    if not fixture_id:
        raise ValueError("eval report needs fixture_id")
    completed = bool(payload.get("completed"))
    error = payload.get("error")
    error_text = None if error is None else str(error)
    clip_count = int(payload.get("clip_count") or 0)
    conn.execute(
        """
        INSERT INTO eval_reports (
            fixture_id, completed, error, clip_count, report_json
        )
        VALUES (%s, %s, %s, %s, %s)
        """,
        (fixture_id, completed, error_text, clip_count, json.dumps(payload)),
    )
    conn.commit()


def search_eval_reports(
    conn: Connection,
    *,
    needle: str | None = None,
    fixture_id: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Operator inspect of stored harness output. Does not run the harness."""
    clauses: list[str] = []
    params: dict[str, object] = {}
    named = (fixture_id or "").strip()
    query = (needle or "").strip()
    if named:
        clauses.append("fixture_id = %(fixture_id)s")
        params["fixture_id"] = named
    if query:
        clauses.append(
            "(fixture_id ILIKE %(like)s OR COALESCE(error, '') ILIKE %(like)s)"
        )
        params["like"] = f"%{query}%"
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT fixture_id, completed, error, clip_count, report_json, ran_at
        FROM eval_reports
        {where}
        ORDER BY ran_at DESC, id DESC
        """,
        params,
    ).fetchall()
    return tuple(_record(row) for row in rows)


def _record(row: dict[str, Any]) -> dict[str, Any]:
    raw = row["report_json"]
    payload = json.loads(raw) if isinstance(raw, str) else dict(raw)
    if not isinstance(payload, dict):
        payload = {}
    payload["fixture_id"] = row["fixture_id"]
    payload["completed"] = row["completed"]
    payload["error"] = row["error"]
    payload["clip_count"] = row["clip_count"]
    payload["ran_at"] = row["ran_at"]
    return payload
