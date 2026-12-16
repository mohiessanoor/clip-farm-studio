"""Bound SQL for billed calls. Does not change jobs."""

from typing import Any

import psycopg

from domain.cost import CostError, CostRow

Connection = psycopg.Connection[Any]


def ensure_cost_ledger(conn: Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cost_ledger (
            id SERIAL PRIMARY KEY,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            fixture_id TEXT,
            job_id TEXT,
            billed_units DOUBLE PRECISION,
            unit_kind TEXT,
            estimated_usd DOUBLE PRECISION,
            wall_seconds DOUBLE PRECISION,
            http_status INTEGER,
            succeeded BOOLEAN
        )
        """
    )


def save_cost_rows(conn: Connection, rows: tuple[CostRow, ...]) -> None:
    for row in rows:
        conn.execute(
            """
            INSERT INTO cost_ledger (
                provider,
                model,
                fixture_id,
                job_id,
                billed_units,
                unit_kind,
                estimated_usd,
                wall_seconds,
                http_status,
                succeeded
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                row.provider,
                row.model,
                row.fixture_id,
                row.job_id,
                row.billed_units,
                row.unit_kind,
                row.estimated_usd,
                row.wall_seconds,
                row.http_status,
                row.succeeded,
            ),
        )
    conn.commit()


def fetch_cost_rows(
    conn: Connection,
    *,
    fixture_id: str | None = None,
    job_id: str | None = None,
) -> tuple[CostRow, ...]:
    if fixture_id is None and job_id is None:
        raise CostError("fetch_cost_rows needs fixture_id or job_id")
    clauses: list[str] = []
    params: list[str] = []
    if fixture_id is not None:
        clauses.append("fixture_id = %s")
        params.append(fixture_id)
    if job_id is not None:
        clauses.append("job_id = %s")
        params.append(job_id)
    rows = conn.execute(
        f"""
        SELECT
            provider,
            model,
            fixture_id,
            job_id,
            billed_units,
            unit_kind,
            estimated_usd,
            wall_seconds,
            http_status,
            succeeded
        FROM cost_ledger
        WHERE {" AND ".join(clauses)}
        ORDER BY id
        """,
        tuple(params),
    ).fetchall()
    return tuple(_row_from_sql(row) for row in rows)


def search_cost_rows(
    conn: Connection,
    *,
    needle: str | None = None,
    job_id: str | None = None,
    fixture_id: str | None = None,
    succeeded: bool | None = None,
) -> tuple[CostRow, ...]:
    """Operator inspect of billed calls. Does not require a fixture or job id."""
    clauses: list[str] = []
    params: dict[str, object] = {}
    query = (needle or "").strip()
    if job_id is not None and job_id.strip():
        clauses.append("job_id = %(job_id)s")
        params["job_id"] = job_id.strip()
    if fixture_id is not None and fixture_id.strip():
        clauses.append("fixture_id = %(fixture_id)s")
        params["fixture_id"] = fixture_id.strip()
    if succeeded is not None:
        clauses.append("succeeded = %(succeeded)s")
        params["succeeded"] = succeeded
    if query:
        clauses.append(
            "(model ILIKE %(like)s OR provider ILIKE %(like)s "
            "OR COALESCE(fixture_id, '') ILIKE %(like)s "
            "OR COALESCE(job_id, '') ILIKE %(like)s)"
        )
        params["like"] = f"%{query}%"
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT
            provider,
            model,
            fixture_id,
            job_id,
            billed_units,
            unit_kind,
            estimated_usd,
            wall_seconds,
            http_status,
            succeeded
        FROM cost_ledger
        {where}
        ORDER BY id
        """,
        params,
    ).fetchall()
    return tuple(_row_from_sql(row) for row in rows)


def summarize_cost_rows(
    conn: Connection,
    *,
    group_by: str = "model",
) -> tuple[dict[str, object], ...]:
    """Spend and failure counts by model or provider. Unknown USD stays unknown."""
    named = (group_by or "model").strip().lower()
    if named == "provider":
        bucket = "provider"
    else:
        bucket = "model"
    rows = conn.execute(
        f"""
        SELECT
            {bucket} AS name,
            count(*) AS calls,
            count(*) FILTER (WHERE succeeded IS TRUE) AS successes,
            count(*) FILTER (WHERE succeeded IS FALSE) AS failures,
            count(*) FILTER (WHERE estimated_usd IS NULL) AS unknown_cost_rows,
            sum(estimated_usd) AS estimated_usd,
            sum(wall_seconds) AS wall_seconds
        FROM cost_ledger
        GROUP BY {bucket}
        ORDER BY estimated_usd DESC NULLS LAST, failures DESC, calls DESC, name
        """
    ).fetchall()
    return tuple(
        {
            bucket: row["name"],
            "calls": int(row["calls"]),
            "successes": int(row["successes"]),
            "failures": int(row["failures"]),
            "unknown_cost_rows": int(row["unknown_cost_rows"]),
            "estimated_usd": row["estimated_usd"],
            "wall_seconds": row["wall_seconds"],
        }
        for row in rows
    )


def _row_from_sql(row: dict[str, Any]) -> CostRow:
    return CostRow(
        provider=row["provider"],
        model=row["model"],
        fixture_id=row["fixture_id"],
        job_id=row["job_id"],
        billed_units=row["billed_units"],
        unit_kind=row["unit_kind"],
        estimated_usd=row["estimated_usd"],
        wall_seconds=row["wall_seconds"],
        http_status=row["http_status"],
        succeeded=row["succeeded"],
    )
