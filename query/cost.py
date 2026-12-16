"""Cost ledger read model. Structured records only. Does not cook or price."""

from typing import Any

import psycopg

from domain.cost import CostRow
from ledger.cost import search_cost_rows, summarize_cost_rows

Connection = psycopg.Connection[Any]


def search_costs(
    conn: Connection,
    *,
    needle: str | None = None,
    job_id: str | None = None,
    fixture_id: str | None = None,
    succeeded: bool | None = None,
) -> tuple[dict[str, object], ...]:
    return tuple(
        _record(row)
        for row in search_cost_rows(
            conn,
            needle=needle,
            job_id=job_id,
            fixture_id=fixture_id,
            succeeded=succeeded,
        )
    )


def summarize_costs(
    conn: Connection,
    *,
    group_by: str = "model",
) -> tuple[dict[str, object], ...]:
    return summarize_cost_rows(conn, group_by=group_by)


def _record(row: CostRow) -> dict[str, object]:
    return {
        "provider": row.provider,
        "model": row.model,
        "fixture_id": row.fixture_id,
        "job_id": row.job_id,
        "billed_units": row.billed_units,
        "unit_kind": row.unit_kind,
        "estimated_usd": row.estimated_usd,
        "wall_seconds": row.wall_seconds,
        "http_status": row.http_status,
        "succeeded": row.succeeded,
    }
