"""Find PROCESSING jobs whose worker died, and mark them FAILED."""

import psycopg
from psycopg.rows import dict_row

from domain.job import Job, JobStatus, job_abandoned
from ledger import fetch_job, save_abandoned_job, stale_processing_ids
from rail.events import announce


def sweep_stale_jobs(
    database_url: str,
    stale_after_seconds: float,
    redis_url: str | None = None,
) -> tuple[Job, ...]:
    """One pass. A job the worker finishes in the meantime keeps the worker's answer."""
    failed: list[Job] = []
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        for job_id in stale_processing_ids(conn, stale_after_seconds):
            job = fetch_job(conn, job_id)
            if job is None or job.status is not JobStatus.PROCESSING:
                continue
            abandoned = job_abandoned(job)
            if save_abandoned_job(conn, abandoned, stale_after_seconds):
                failed.append(abandoned)
    for job in failed:
        announce(job, redis_url)
    return tuple(failed)
