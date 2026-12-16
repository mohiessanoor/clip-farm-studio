"""Job read model. Status comes from the ledger, not Redis."""

from typing import Any

import psycopg

from domain.job import job_snapshot
from ledger.inspect import fetch_job_updated_at, list_job_listings
from ledger.jobs import fetch_job

Connection = psycopg.Connection[Any]


def job_status(conn: Connection, job_id: str) -> dict[str, object] | None:
    job = fetch_job(conn, job_id)
    if job is None:
        return None
    snapshot = job_snapshot(job)
    snapshot["updated_at"] = _iso(fetch_job_updated_at(conn, job.id))
    snapshot["events"] = ()
    return snapshot


def search_jobs(
    conn: Connection,
    *,
    needle: str | None = None,
    status: str | None = None,
) -> tuple[dict[str, object], ...]:
    return list_job_listings(conn, status=status, needle=needle)


def _iso(value: object) -> str | None:
    if value is None:
        return None
    iso = getattr(value, "isoformat", None)
    if callable(iso):
        return str(iso())
    return str(value)
