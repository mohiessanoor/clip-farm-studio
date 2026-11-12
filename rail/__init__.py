"""The ticket on the conveyor. The till enqueues it. The worker process takes it."""

import json
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from domain.job import CurrentStep, Job, job_at_step, job_complete, job_fail, job_snapshot
from domain.source import PathSource
from ledger import fetch_job, save_job

QUEUE_NAME = "studio"
SERIALIZER = "json"


def job_events_channel(job_id: str) -> str:
    return f"studio:job:{job_id}"


def announce(job: Job) -> None:
    """Tell listeners the row changed. A missed shout does not change the row."""
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        return
    from redis import Redis

    client = Redis.from_url(redis_url)
    try:
        client.publish(job_events_channel(job.id), json.dumps(job_snapshot(job)))
    except Exception:
        return
    finally:
        client.close()


class CookError(Exception):
    """The worker could not produce an output file."""


def cook(job: Job) -> Path:
    """A local file can enter the workshop. Anything else fails the job."""
    source = job.source
    if not isinstance(source, PathSource):
        raise CookError("source has not been acquired")
    if not source.path.is_file():
        raise CookError(f"source file is missing: {source.path}")
    from workshop.render import render_file

    return render_file(source.path)


def run(job_id: str) -> None:
    """Take one ledger id. Write PROCESSING, then COMPLETED or FAILED."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        job = fetch_job(conn, job_id)
        if job is None:
            raise RuntimeError(f"job {job_id} is not in the ledger")
        working = job_at_step(job, CurrentStep.PROBE)
        save_job(conn, working)
        announce(working)
        try:
            output = cook(working)
        except Exception as exc:
            message = str(exc).strip() or exc.__class__.__name__
            failed = job_fail(working, message)
            save_job(conn, failed)
            announce(failed)
            raise
        finished = job_complete(working, output)
        save_job(conn, finished)
        announce(finished)
