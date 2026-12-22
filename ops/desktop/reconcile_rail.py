"""Hang RQ tickets for ledger PENDING rows; clear stale started jobs. Startup only."""

from __future__ import annotations

import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import psycopg
from psycopg.rows import dict_row
from redis import Redis
from rq import Queue

from config import env as envfile
from domain.job import JobStatus
from rail import QUEUE_NAME, SERIALIZER
from rail.admit import JOB_TIMEOUT_SECONDS
from rail.worker import run


def _ledger_ids(conn, status: JobStatus) -> list[str]:
    rows = conn.execute(
        "SELECT id FROM jobs WHERE status = %s ORDER BY updated_at",
        (status.value,),
    ).fetchall()
    return [row["id"] for row in rows]


def _processing_count(conn) -> int:
    row = conn.execute(
        "SELECT count(*) AS c FROM jobs WHERE status = %s",
        (JobStatus.PROCESSING.value,),
    ).fetchone()
    return int(row["c"]) if row else 0


def _ledger_ids_on_rail(queue: Queue) -> set[str]:
    """Best-effort: read run() arg from each queued RQ job description."""
    ids: set[str] = set()
    connection = queue.connection
    for rq_id in list(queue.job_ids):
        desc = connection.hget(f"rq:job:{rq_id}", "description")
        if desc is None:
            continue
        text = desc.decode() if isinstance(desc, bytes) else str(desc)
        needle = "run('"
        start = text.find(needle)
        if start < 0:
            continue
        start += len(needle)
        end = text.find("'", start)
        if end > start:
            ids.add(text[start:end])
    return ids


def _flush_started_registry(conn, queue: Queue) -> int:
    """Drop started-registry rows when no ledger job is PROCESSING (dead worker)."""
    if _processing_count(conn) > 0:
        return 0
    reg = queue.started_job_registry
    entries = reg.get_job_ids(cleanup=False)
    if not entries:
        return 0
    queue.connection.zrem(reg.key, *entries)
    return len(entries)


def reconcile() -> tuple[int, int]:
    envfile.load_env()
    database_url = os.environ["DATABASE_URL"].strip()
    redis_url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0").strip()
    connection = Redis.from_url(redis_url)
    queue = Queue(QUEUE_NAME, connection=connection, serializer=SERIALIZER)

    enqueued = 0
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        flushed = _flush_started_registry(conn, queue)
        pending = _ledger_ids(conn, JobStatus.PENDING)
        on_rail = _ledger_ids_on_rail(queue)
        for job_id in pending:
            if job_id in on_rail:
                continue
            queue.enqueue(run, job_id, job_timeout=JOB_TIMEOUT_SECONDS)
            enqueued += 1
    return enqueued, flushed


def main() -> int:
    enqueued, flushed = reconcile()
    print("reconcile_enqueued", enqueued)
    print("reconcile_started_flushed", flushed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())